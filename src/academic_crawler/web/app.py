"""acrawl 웹 화면 API. 기본은 이 컴퓨터(127.0.0.1)만 쓴다.
ACRAWL_WEB_ALLOW 에 적은 대역(예: 192.168.1.0/24)의 다른 컴퓨터도 받는다 (로그인이 없어 TEXTOM 세션·API 키를 함께 쓰게 된다)."""

import ipaddress
import json
import os
import re
import traceback
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import pandas as pd
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from ..export import write_tables
from ..local import dictionary, limits
from ..local.edit import apply_edits, suggest
from ..local.pipeline import (ALL_KINDS, CUSTOM_TYPES, analyze_tables, columns_of, custom_example, network_tables,
                              read_rows, read_table)
from ..local.refine import clean_text, refine
from .. import textom
from ..textom.client import DOWNLOAD_METHODS, TextomClient, TextomError, parse_channels, preprocess_history
from ..textom.session import SessionError, from_cdp
from .research import router as research_router
from .scholarly import router as scholarly_router
from .monitor import MonitorScheduler, router as monitor_router
from .discovery import router as discovery_router
from .media import router as media_router
from .answers import router as answers_router
from .models import router as models_router
from .store import Store

load_dotenv()

OUT = Path(os.environ.get("ACRAWL_WEB_OUT", "out/web"))
STATIC = Path(__file__).parent / "static"
ROW_LIMIT = 500
LONG_TABLES = {"documents"}  # 화면에는 앞 ROW_LIMIT 행만 (전체는 xlsx). 토픽·감성 문서표는 화면이 100행씩 나눠 그리므로 다 보낸다


@asynccontextmanager
async def _lifespan(application):
    from mcp.server.transport_security import TransportSecuritySettings

    from ..mcp_server import server
    # 세션 매니저는 한 번만 run 할 수 있어 켤 때마다 새로 만든다. SDK 의 Host 검사는 정확한 host:port 만 맞춰 보므로
    # 끄고, 모든 경로의 Host 를 _only_allowed_clients 가 본다. 도구는 요청마다 끝나고 작업은 작업 id 로 따라가므로
    # 세션 없이(stateless) 연다 → 30분 유휴로 세션이 지워지거나 서버를 다시 켜도 클라이언트가 다시 연결할 필요가 없다
    mcp = server.streamable_http_app(streamable_http_path="/", stateless_http=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    async with server.session_manager.run():
        scheduler = MonitorScheduler(store())
        application.state.monitor_scheduler = scheduler
        scheduler.start()
        try:
            yield {"mcp": mcp}
        finally:
            scheduler.stop()


app = FastAPI(title="acrawl", lifespan=_lifespan)
executor = ThreadPoolExecutor(max_workers=2)
# ponytail: 메모리 job 레지스트리 — 서버를 재시작하면 진행 중 작업 목록은 사라진다(결과 파일은 out/web 에 남음)
JOBS: dict[str, dict] = {}


def parse_allow(spec: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """'192.168.1.0/24, 10.0.0.5' → 허용 대역 목록."""
    try:
        return [ipaddress.ip_network(n.strip(), strict=False) for n in spec.split(",") if n.strip()]
    except ValueError as e:
        raise ValueError(f"ACRAWL_WEB_ALLOW 형식이 맞지 않습니다 (예: 192.168.1.0/24): {e}") from e


ALLOW = parse_allow(os.environ.get("ACRAWL_WEB_ALLOW", ""))


def refusal(client: str | None, host: str) -> str | None:
    """받지 않을 요청이면 그 이유. 접속한 주소는 이 컴퓨터이거나 ACRAWL_WEB_ALLOW 대역이어야 하고, Host 는 IP·localhost·*.local
    이어야 한다 (남의 도메인 이름을 이 컴퓨터 주소로 바꿔 브라우저가 API 를 부르게 하는 DNS 리바인딩을 막는다)."""
    try:
        ip = ipaddress.ip_address(client or "")
    except ValueError:  # 소켓을 거치지 않는 앱 안 호출(TestClient·MCP)은 주소가 이름이다
        return None
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if not (ip.is_loopback or any(ip in net for net in ALLOW)):
        return "이 주소에서는 acrawl 에 접속할 수 없습니다 (ACRAWL_WEB_ALLOW)."
    with suppress(ValueError):  # 깨진 Host(괄호가 맞지 않는 IPv6 등)도 받지 않는다
        name = urlsplit(f"//{host}").hostname or ""
        if name == "localhost" or name.endswith(".local"):
            return None
        if not ipaddress.ip_address(name).is_unspecified:  # IP 로 접속하면 바꿔칠 도메인 이름이 없다 (0.0.0.0 은 빼고)
            return None
    return f"'{host}' 이름으로는 acrawl 에 접속할 수 없습니다. IP 주소나 localhost, <컴퓨터 이름>.local 로 접속하세요."


@app.middleware("http")
async def _only_allowed_clients(request: Request, call_next):
    if reason := refusal(request.client.host if request.client else None, request.headers.get("host", "")):
        return JSONResponse(status_code=403, content={"detail": reason})
    return await call_next(request)


@app.middleware("http")
async def _no_cache_static(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):  # 화면 파일을 고치면 새로고침만으로 반영되게
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(SessionError)
@app.exception_handler(TextomError)
async def _textom_error(_: Request, e: Exception):
    return JSONResponse(status_code=409, content={"detail": str(e)})


@app.exception_handler(ValueError)
async def _value_error(_: Request, e: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(e)})


@app.exception_handler(KeyError)
async def _key_error(_: Request, e: KeyError):
    return JSONResponse(status_code=404, content={"detail": e.args[0] if e.args else "없음"})


def get_client() -> TextomClient:
    return TextomClient(from_cdp())


def store() -> Store:
    return Store(OUT / "datasets")


def table_json(df: pd.DataFrame, limit: int = ROW_LIMIT, precision: int = 10) -> dict:
    """{columns, rows, total} + 표에 붙은 값(df.attrs, 예: 시계열 trend). precision: 소수 자릿수 (to_json 최대 15)."""
    extra = dict(df.attrs)
    if df.index.name:  # 매트릭스: 행 이름(단어)을 첫 열로
        df = df.reset_index()
    split = json.loads(df.head(limit).to_json(orient="split", index=False, force_ascii=False, double_precision=precision))
    return {"columns": split["columns"], "rows": split["data"], "total": len(df), **extra}


# ── job ─────────────────────────────────────────────────────────────────

def _run_job(job_id: str, fn, args):
    job = JOBS[job_id]
    try:
        result = fn(lambda msg: job.update(message=msg), *args)
        tables = {k: v for k, v in result.items() if isinstance(v, pd.DataFrame)}
        if tables:  # 표 → xlsx 로도 저장. 표가 아닌 값(감성 모델 이름·LDAvis 데이터 등)은 그대로 넘긴다
            out = OUT / job_id / "results.xlsx"
            write_tables(tables, out)
            job.update(file=str(out))
            # 분석 결과 값은 반올림하지 않고 보낸다 (TEXTOM 처럼 원값)
            result = {k: table_json(v, limit=ROW_LIMIT if k in LONG_TABLES else len(v), precision=15) if k in tables else v
                      for k, v in result.items()}
        if "ldavis" in result:  # LDAvis 단독 HTML 을 xlsx 옆에 둔다 (GET /api/jobs/{id}/ldavis)
            from ..local.topic import ldavis_html
            (OUT / job_id / "ldavis.html").write_text(ldavis_html(result["ldavis"]), encoding="utf-8")
        job.update(result=result, state="done", message="완료")
    except Exception as e:  # 작업 스레드 오류는 화면에 그대로 보여준다
        traceback.print_exc()
        job.update(state="error", message=str(e) or type(e).__name__)


def submit(title: str, fn, *args, kind: str = "", ds: str = "") -> dict:
    """kind·ds 는 수집리스트·정제리스트·대시보드에 '수집중/정제중' 행을 보여 주는 데 쓴다."""
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"id": job_id, "title": title, "state": "running", "message": "대기 중", "kind": kind, "ds": ds,
                    "created": datetime.now().isoformat(timespec="seconds")}
    executor.submit(_run_job, job_id, fn, args)
    return {"job_id": job_id}


@app.get("/api/jobs")
def jobs_list(kind: str = ""):
    # created 는 초 단위라 같은 초에 만든 작업은 나중에 만든 것이 앞에 오도록 최신 순으로 훑은 뒤 안정 정렬한다
    rows = []
    for job in reversed(JOBS.values()):
        if kind and job["kind"] != kind:
            continue
        row = {k: v for k, v in job.items() if k not in ("file", "result")}
        if job["kind"] == "academic" and isinstance(job.get("result"), dict):
            result = job["result"]
            row["result"] = {k: result[k] for k in ("dataset", "complete", "requests") if k in result}
            if isinstance(result.get("keywords"), list):
                row["result"]["keywords"] = [
                    {k: item[k] for k in ("keyword", "total", "returned", "requests", "complete", "reason") if k in item}
                    for item in result["keywords"][:5] if isinstance(item, dict)]
        rows.append(row)
    return sorted(rows, key=lambda j: j["created"], reverse=True)[:50]


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "작업을 찾을 수 없습니다 (서버가 재시작됐을 수 있음).")
    return {k: v for k, v in JOBS[job_id].items() if k != "file"}


@app.get("/api/jobs/{job_id}/download")
def job_download(job_id: str):
    job = JOBS.get(job_id)
    if not job or job["state"] != "done":
        raise HTTPException(404, "다운로드할 결과가 없습니다.")
    return FileResponse(job["file"], filename=f"{job['title']}.xlsx")


@app.get("/api/jobs/{job_id}/ldavis")
def job_ldavis(job_id: str, download: bool = False):
    """LDA 토픽모델링의 LDAvis 화면 (단독 HTML). 기본은 브라우저에서 바로 열고, download=1 이면 파일로 내려받는다.
    파일로 두므로 서버를 다시 켜도 열린다."""
    path = OUT / job_id / "ldavis.html"
    if not re.fullmatch(r"[0-9a-f]{12}", job_id) or not path.is_file():
        raise HTTPException(404, "LDAvis 결과가 없습니다.")
    # 파일 이름은 화면의 <a download> 가 정하게 attachment 만 붙인다
    return FileResponse(path, media_type="text/html", headers={"Content-Disposition": "attachment"} if download else None)


# ── 수집: 독립 수집 / 보유데이터(파일) → 수집리스트(데이터셋) ─────────────

# TEXTOM 수집단위별 최대 기간 (단위 없음은 3년)
UNIT_LIMITS = {
    "D": (lambda s, e: (e - s).days > 60, "일 단위수집은 60일 이하로 생성 가능합니다."),
    "W": (lambda s, e: (e.year - s.year) * 12 + e.month - s.month > 6, "주 단위수집은 6개월 이하로 생성 가능합니다."),
    "M": (lambda s, e: (e.year - s.year) * 12 + e.month - s.month > 36, "월 단위수집은 36개월 이하로 생성 가능합니다."),
    "Y": (lambda s, e: e.year - s.year > 10, "년 단위수집은 10년 이하로 생성 가능합니다."),
}
UNIT_TAIL = " 분석과정에서 함께 분석이 가능하니 수집과정에서는 별개로 수집을 진행해주세요."


@app.get("/api/sources")
def sources():
    """채널별 키 유무 (값은 내보내지 않는다). unavailable: 공식 API 가 없어 수집할 수 없는 TEXTOM 채널.
    KCI 는 키를 신청해 두었으면 신청일(KCI_KEY_REQUESTED)을 함께 돌려준다 → 수집 화면에 '신청 중'으로 보인다.
    serper: Serper 크레딧을 쓰는 채널 (크레딧이 떨어지면 화면에서 막는다)."""
    from ..local.collect import SERPER, SOURCES, UNAVAILABLE, has_key
    return ([{"id": s, "has_key": has_key(s), **({"serper": True} if s in SERPER else {})} for s in SOURCES]
            + [{"id": "kci:article", "has_key": has_key("kci:article"), "requested": os.environ.get("KCI_KEY_REQUESTED", "").strip()}]
            + [{"id": "openalex:work", "has_key": bool(os.environ.get("OPENALEX_API_KEY", "").strip()), "anonymous": True}]
            + [{"id": s, "has_key": False, "unavailable": note} for s, note in UNAVAILABLE.items()])


@app.get("/api/limits")
def api_limits():
    """API 한도 수치 (수집 화면 안내가 이 값으로 그려진다)."""
    return limits.payload()


@app.get("/api/serper/balance")
def serper_credits():
    """포털/채널 탭의 Serper 남은 크레딧. 키가 없으면 요청하지 않는다. 실패해도 200 으로 이유만 돌려준다 (키는 넣지 않는다)."""
    from ..local.collect import MissingKey, SerperError, serper_balance
    try:
        return {"state": "ok", "balance": serper_balance()}
    except MissingKey:
        return {"state": "no_key"}
    except SerperError as e:
        return {"state": "error", "message": str(e)}


def _keywords(words: list[str]) -> list[str]:
    words = [w.strip() for w in words if w.strip()]
    if not words:
        raise ValueError("키워드를 입력해주세요")
    if len(words) > 5:
        raise ValueError("최대 5개까지 등록 가능")
    if len(set(words)) != len(words):
        raise ValueError("중복된 키워드가 있습니다.")
    return words


class LocalCollect(BaseModel):
    keywords: list[str] = Field(min_length=1)
    sources: list[str] = Field(min_length=1)
    start: date
    end: date
    unit: str | None = Field(None, pattern="^[DWMY]$")
    full_text: bool = False


def _collect_job(progress, req: LocalCollect, keyword: str):
    from ..local.collect import collect
    progress("수집 중")
    docs = collect([keyword], req.sources, None, req.start, req.end, req.full_text, unit=req.unit)
    if not docs:
        raise ValueError("수집된 문서가 없습니다. API 키와 채널을 확인하세요.")
    meta = store().create(keyword, "local", docs, {
        "keywords": [keyword], "sources": req.sources, "unit": req.unit, "full_text": req.full_text,
        "start": req.start.isoformat(), "end": req.end.isoformat()})
    return {"dataset": meta["id"]}


def _validate_collect(req: LocalCollect) -> list[str]:
    """수집 조건 검사. 통과하면 수집 단어 목록."""
    keywords = _keywords(req.keywords)
    if req.end < req.start:
        raise ValueError("종료일자는 시작일자보다 커야합니다.")
    if req.unit:
        too_long, msg = UNIT_LIMITS[req.unit]
        if too_long(req.start, req.end):
            raise ValueError(msg + UNIT_TAIL)
    elif req.end.toordinal() - req.start.toordinal() > 3 * 366:
        raise ValueError("수집기간은 최대 3년까지 설정 가능합니다.")
    return keywords


@app.post("/api/collect")
def local_collect(req: LocalCollect):
    keywords = _validate_collect(req)
    # TEXTOM 단어추가: 같은 수집조건으로 단어마다 수집리스트를 따로 만든다
    return {"jobs": [submit(kw, _collect_job, req, kw, kind="collect")["job_id"] for kw in keywords]}


@app.post("/api/collect/estimate")
def collect_estimate(req: LocalCollect):
    """수집리스트생성 확인창: Serper 크레딧·YouTube 검색 최대 횟수. Serper 채널을 골랐고 키가 있으면 남은 크레딧도 (실패하면 null)."""
    from ..local.collect import MissingKey, SerperError, estimate, serper_balance
    est = estimate(len(_validate_collect(req)), req.sources, req.start, req.end, req.unit)
    balance = None
    if est["serper_credits"]:
        with suppress(MissingKey, SerperError):
            balance = serper_balance()
    return {**est, "serper_balance": balance}


@app.get("/api/collect/counts")
def collect_counts(keyword: str):
    """단어 검색량 자리: 쉼표로 나눈 단어(최대 5개)마다 채널별 검색 결과 수."""
    from ..local.collect import counts
    words = [w.strip() for w in keyword.split(",") if w.strip()]
    if not words:
        raise ValueError("키워드를 입력 해 주세요.")
    if len(words) > 5:
        raise ValueError("네이버 API 제한으로 인해, 5개 이하의 키워드만 동시에 미리보기가 가능합니다.")
    return [{"keyword": w, "rows": counts(w)} for w in words]


class AcademicCollect(BaseModel):
    keywords: list[str] = Field(min_length=1)
    start_year: int = Field(ge=1900, le=2100)
    end_year: int = Field(ge=1900, le=2100)
    provider: Literal["kci", "openalex"] = "kci"
    limit: int = Field(1000, ge=1, le=1000)
    use_api_key: bool = False
    approved_usage: bool = False


def _validate_academic(req: AcademicCollect):
    keywords = _keywords(req.keywords)
    if req.end_year < req.start_year:
        raise ValueError("종료일자는 시작일자보다 커야합니다.")
    if req.provider == "kci" and req.use_api_key:
        raise ValueError("use_api_key는 OpenAlex 계정 사용 옵션입니다. KCI는 기존 인증키를 사용합니다.")
    return keywords


@app.post("/api/collect/academic/estimate")
def academic_estimate(req: AcademicCollect):
    keywords = _validate_academic(req)
    if req.provider == "openalex":
        from ..local.openalex import estimate
        return {"provider": req.provider, "keywords": keywords,
                **estimate(len(keywords), req.limit, use_api_key=req.use_api_key)}
    return {"provider": "kci", "keywords": keywords, "limit": req.limit,
            "requests": len(keywords) * 3 * ((req.limit + limits.KCI["page"] - 1) // limits.KCI["page"]),
            "usd": 0, "auth": "kci", "prepaid_possible": False}


def _academic_job(progress, req: AcademicCollect, keyword: str):
    from ..local import academic
    if req.provider == "openalex":
        from ..local import openalex
        out = openalex.collect([keyword], req.start_year, req.end_year, req.limit,
                               use_api_key=req.use_api_key, progress=progress)
        result = {k: v for k, v in out.items() if k != "docs"}
        if out["docs"]:
            meta = store().create(keyword, "academic", out["docs"], {
                "keywords": [keyword], "sources": ["openalex:work"], "provider": "openalex",
                "start": str(req.start_year), "end": str(req.end_year), "collection": result,
                "options": {"limit": req.limit, "use_api_key": req.use_api_key}})
            result["dataset"] = meta["id"]
        return result
    progress("KCI 논문 수집 중")
    docs = (academic.collect([keyword], req.start_year, req.end_year) if req.limit == limits.KCI["max"]
            else academic.collect([keyword], req.start_year, req.end_year, req.limit))
    if not docs:
        raise ValueError("수집된 논문이 없습니다.")
    meta = store().create(keyword, "academic", docs, {
        "keywords": [keyword], "sources": ["kci:article"], "start": str(req.start_year), "end": str(req.end_year)})
    return {"dataset": meta["id"]}


@app.post("/api/collect/academic")
def academic_collect(req: AcademicCollect):
    keywords = _validate_academic(req)
    if req.use_api_key:
        if not req.approved_usage:
            raise ValueError("계정 사용량 견적을 확인하고 approved_usage=true로 승인해 주세요. 선불 잔액이 차감될 수 있습니다.")
        if not os.environ.get("OPENALEX_API_KEY", "").strip():
            raise ValueError("OPENALEX_API_KEY가 없습니다. 익명 검색을 사용하거나 기존 키를 설정해 주세요.")
    return {"jobs": [submit(kw, _academic_job, req, kw, kind="academic")["job_id"] for kw in keywords]}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".csv", ".txt"):
        raise ValueError("xlsx,csv,txt 확장자 파일만 사용 가능합니다.")
    upload_id = uuid.uuid4().hex[:12]
    path = OUT / "uploads" / f"{upload_id}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    cols = columns_of(path)
    detected = ({"title": "제목", "content": "본문"} if {"제목", "본문"} <= set(cols)
                else {"title": "title" if "title" in cols else None, "content": "content" if "content" in cols else None})
    return {"upload_id": upload_id, "filename": file.filename, "columns": cols, "detected": detected}


@app.get("/api/upload/example")
def upload_example():
    """보유데이터 예시파일 (A 제목, B 본문, C 채널, D 날짜)."""
    path = OUT / "uploads" / "보유데이터_예시.xlsx"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"제목": ["디지털 웰빙 확산", "청소년 디지털 디톡스"],
                      "본문": ["스마트폰 사용 시간을 줄이려는 사람이 늘고 있다.", "방학을 맞아 학교들이 디지털 디톡스 프로그램을 연다."],
                      "채널": ["news", "blog"], "날짜": ["2026-01-31", "2026-01-31"]}).to_excel(path, index=False)
    return FileResponse(path, filename=path.name)


class UploadImport(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    name: str = Field(min_length=1)
    title_col: str | None = None
    content_col: str | None = None  # 없으면 TEXTOM 보유데이터 규칙(제목/본문 머리글, 아니면 A·B·C·D 위치)
    preset: str | None = Field(None, pattern="^(review|community|general)$")
    mapping: dict[str, str] | None = None


def _import_docs(name: str, origin: str, docs: list[dict], info: dict) -> dict:
    """데이터셋을 만들고, TEXTOM 정제데이터가 있으면 그것을 정제 버전 1로 넣는다."""
    st = store()
    meta = st.create(name, origin, docs, info)
    if any(d.get("refined") for d in docs):
        refined = [{**r, "text": clean_text(f"{r['title']} {r['content']}"), "tokens": d.get("refined", "").split()}
                   for r, d in zip(st.docs(meta["id"]), docs)]
        st.add_version(meta["id"], refined, {"options": {"source": "TEXTOM 정제데이터"}})
    return meta


@app.post("/api/upload/import")
def upload_import(req: UploadImport):
    path = next((OUT / "uploads").glob(f"{req.upload_id}.*"), None)
    if path is None:
        raise HTTPException(404, "업로드한 파일을 찾을 수 없습니다.")
    if req.preset is not None or req.mapping is not None:
        docs = read_table(path, req.title_col or None, req.content_col or None, preset=req.preset, mapping=req.mapping)
    else:
        docs = read_table(path, req.title_col or None, req.content_col or None)
    return _import_docs(req.name, "upload", docs, {"file": path.name, "title_col": req.title_col, "content_col": req.content_col,
                       **({"preset": req.preset, "mapping": req.mapping} if req.preset or req.mapping else {})})


# ── 수집리스트 ──────────────────────────────────────────────────────────

@app.get("/api/datasets")
def datasets():
    return store().list()


@app.get("/api/datasets/{ds_id}")
def dataset(ds_id: str):
    return store().get(ds_id)


class Rename(BaseModel):
    name: str = Field(min_length=1)


@app.patch("/api/datasets/{ds_id}")
def dataset_rename(ds_id: str, req: Rename):
    store().rename(ds_id, req.name)
    return {"ok": True}


@app.delete("/api/datasets/{ds_id}")
def dataset_delete(ds_id: str):
    store().delete(ds_id)
    return {"ok": True}


@app.get("/api/datasets/{ds_id}/channels")
def dataset_channels(ds_id: str):
    """수집리스트 '데이터 선택' 표: 채널(섹션)별 수집량과 용량."""
    return store().channel_sizes(ds_id)


@app.get("/api/datasets/{ds_id}/docs")
def dataset_docs(ds_id: str, q: str = "", page: int = 1, size: int = Query(50, ge=1, le=200), v: int | None = None,
                 src: str = ""):
    docs = store().rows(ds_id, v) if v else store().docs(ds_id)
    if src:
        docs = [d for d in docs if d["source"] == src]
    if q:
        docs = [d for d in docs if q in d["title"] or q in d["content"]]
    rows = docs[(page - 1) * size: page * size]
    return {"total": len(docs), "rows": [{**d, "tokens": " ".join(d["tokens"])} if v else d for d in rows]}


# ── 데이터 전처리 → 정제리스트(버전) ────────────────────────────────────

class SpamRule(BaseModel):
    word: str
    type: str = Field("include", pattern="^(include|exclude)$")
    op: str = Field("and", pattern="^(and|or)$")  # 앞 규칙과 잇는 방법 (첫 규칙은 무시)


class RefineOptions(BaseModel):
    """TEXTOM 데이터 전처리 옵션. 불용어·유의어·사용자 단어는 사용자사전으로 통일했다 (CLI 에는 남아 있다)."""
    columns: list[str] = Field(["title", "content"], min_length=1)
    morph: bool = True
    language: str = Field("ko", pattern="^(ko|en)$")
    pos: list[str] = ["noun"]
    dictionary: str | None = None  # 사용자 사전 '사전 지정' (그룹 하나)
    clean: bool = True  # 데이터 정제 옵션선택 / 선택안함
    dedup: bool = True
    dedup_columns: list[str] = ["title", "content"]
    spam: bool = False
    spam_columns: list[str] = ["title", "content"]
    spam_rules: list[SpamRule] = []


COLUMNS = {"title", "content", "abstract_en"}


def _check_refine(opt: RefineOptions) -> None:
    if bad := set(opt.columns) - COLUMNS:
        raise ValueError(f"컬럼은 {', '.join(sorted(COLUMNS))} 만: {', '.join(bad)}")
    if opt.clean and opt.dedup and not set(opt.dedup_columns) <= set(opt.columns):
        raise ValueError("중복제거 컬럼선택이 전체 컬럼선택 옵션에 포함되지 않습니다.")
    if opt.clean and opt.spam:
        if not opt.spam_columns:
            raise ValueError("스팸 필터링 컬럼을 하나 이상 선택해주세요.")
        if not set(opt.spam_columns) <= set(opt.columns):
            raise ValueError("스팸 필터링 컬럼선택이 전체 컬럼선택 옵션에 포함되지 않습니다.")
        if not opt.spam_rules or any(not r.word.strip() for r in opt.spam_rules):
            raise ValueError("필터링할 키워드를 입력하세요.")
        if len(opt.spam_rules) > 5:
            raise ValueError("스팸 필터링 키워드는 5개까지 등록 가능합니다.")


def _refine_job(progress, ds_id: str, opt: RefineOptions):
    st = store()
    docs = st.docs(ds_id)
    progress(f"형태소 분석 중 ({len(docs)}건)")
    spam = ({"columns": opt.spam_columns, "rules": [r.model_dump() for r in opt.spam_rules]}
            if opt.clean and opt.spam else None)
    pairs = dictionary.pairs([opt.dictionary]) if opt.morph and opt.dictionary else []
    stats: dict = {}
    token_docs = refine(docs, columns=tuple(opt.columns), pos=tuple(dict.fromkeys(["noun", *opt.pos])),
                        dedup=opt.clean and opt.dedup, morph=opt.morph, language=opt.language, dictionary=pairs,
                        dedup_columns=tuple(opt.dedup_columns), spam=spam, stats=stats)
    if not any(d["tokens"] for d in token_docs):
        raise ValueError("정제 후 남은 문서가 없습니다. 스팸 필터링 조건을 확인하세요.")
    analyzer = "kiwi" if opt.morph and opt.language == "ko" else "en_token" if opt.morph else "-"
    meta = st.add_version(ds_id, token_docs, {"options": opt.model_dump(), "analyzer": analyzer,
                                              "pos_counts": stats["pos_counts"]})
    if pairs:  # 정제 때의 사전 내용을 남긴다 (정제리스트 '사용자사전' 보기)
        st.save_dict_snapshot(ds_id, meta["v"], {"name": opt.dictionary, "words": pairs})
    return {"dataset": ds_id, "version": meta["v"]}


class RefineRequest(BaseModel):
    ids: list[str] = Field(min_length=1)
    merge: bool = True  # 데이터 통합하기
    options: RefineOptions = RefineOptions()


@app.post("/api/refine")
def refine_datasets(req: RefineRequest):
    """데이터 전처리하기. 여러 데이터는 '데이터 통합하기'면 하나로 합쳐 정제하고, 아니면 데이터마다 정제한다."""
    _check_refine(req.options)
    st = store()
    metas = [st.get(i) for i in dict.fromkeys(req.ids)]
    if len(metas) > 1 and req.merge:
        docs = [d for m in metas for d in st.docs(m["id"], with_provenance=True)]
        metas = [st.create(f"{metas[0]['name']} 외 {len(metas) - 1}개의 데이터", "merge", docs,
                           {"merged": [{"id": m["id"], "name": m["name"]} for m in metas]})]
    return {"jobs": [submit(f"전처리_{m['name']}", _refine_job, m["id"], req.options, kind="refine", ds=m["id"])["job_id"]
                     for m in metas]}


@app.post("/api/datasets/{ds_id}/refine")
def dataset_refine(ds_id: str, opt: RefineOptions):
    _check_refine(opt)
    name = store().get(ds_id)["name"]
    return submit(f"전처리_{name}", _refine_job, ds_id, opt, kind="refine", ds=ds_id)


@app.get("/api/datasets/{ds_id}/versions/{v}/pos")
def version_pos(ds_id: str, v: int):
    """분석 정보의 품사별 고유 단어 수. 예전 버전은 저장된 전처리 옵션으로 한 번 다시 세어 남긴다."""
    st = store()
    meta = st.get(ds_id)
    ver = next(x for x in meta["versions"] if x["v"] == v) if any(x["v"] == v for x in meta["versions"]) else st.version(ds_id, v)
    if "pos_counts" in ver:
        return {"analyzer": ver.get("analyzer", "-"), "pos_counts": ver["pos_counts"]}
    root = st.version(ds_id, ver.get("root", v))
    opt = root.get("options") or {}
    if opt.get("source") or "columns" not in opt:  # TEXTOM 에서 가져온 정제데이터는 품사 정보가 없다
        return {"analyzer": "-", "pos_counts": None}
    o = RefineOptions(**{k: val for k, val in opt.items() if k in RefineOptions.model_fields})
    stats: dict = {}
    refine(st.docs(ds_id), columns=tuple(o.columns), pos=tuple(dict.fromkeys(["noun", *o.pos])), dedup=False, morph=o.morph,
           language=o.language, dictionary=dictionary.pairs([o.dictionary]) if o.morph and o.dictionary else [], stats=stats)
    analyzer = "kiwi" if o.morph and o.language == "ko" else "en_token" if o.morph else "-"
    st.set_version_fields(ds_id, v, pos_counts=stats["pos_counts"], analyzer=analyzer)
    return {"analyzer": analyzer, "pos_counts": stats["pos_counts"]}


@app.get("/api/datasets/{ds_id}/versions/{v}/dict")
def version_dict(ds_id: str, v: int):
    """정제 때 쓴 사용자 사전 (없으면 빈 값)."""
    return store().dict_snapshot(ds_id, v)


class VersionPatch(BaseModel):
    memo: str | None = Field(None, max_length=200)
    name: str | None = Field(None, min_length=1, max_length=200)  # 정제 그룹 이름 (그룹 첫 버전에 둔다)


@app.patch("/api/datasets/{ds_id}/versions/{v}")
def version_patch(ds_id: str, v: int, req: VersionPatch):
    return store().set_version_fields(ds_id, v, **{k: val.strip() for k, val in req.model_dump().items() if val is not None})


@app.delete("/api/datasets/{ds_id}/versions/{v}")
def version_delete(ds_id: str, v: int):
    store().delete_version(ds_id, v)
    return {"ok": True}


# ── 분석 콘솔 상태 (메뉴별 마지막 선택·파라미터·결과) ─────────────────

CONSOLE_SUBS = {f"{m}_{s}" for m, subs in {"word": ("freq", "ngram", "tfidf", "series"), "topic": ("perf", "lda"),
                "matrix": ("mode1", "mode2"), "network": ("attr", "centrality", "ego", "shortest", "concor", "cluster"),
                "qap": ("corr", "reg"), "senti": ("doc", "word")}.items() for s in subs}


def _console_sub(sub: str) -> str:
    if sub not in CONSOLE_SUBS:
        raise HTTPException(404, "알 수 없는 분석 메뉴")
    return sub


@app.get("/api/datasets/{ds_id}/versions/{v}/analysis/{sub}")
def analysis_get(ds_id: str, v: int, sub: str):
    return store().analysis(ds_id, v, _console_sub(sub))


@app.put("/api/datasets/{ds_id}/versions/{v}/analysis/{sub}")
def analysis_put(ds_id: str, v: int, sub: str, patch: dict):
    return store().save_analysis(ds_id, v, _console_sub(sub), patch)


# ── 키워드 정제 (바로편집) · 정제 업로드 ─────────────────────────────────

class Edit(BaseModel):
    changes: list[tuple[str, str]] = []
    drop: list[str] = []  # 이 단어를 포함한 데이터 제거
    mode: str = Field("new", pattern="^(new|apply)$")  # 신규버전 생성 / 기존버전 적용
    memo: str = ""


def _carry(base: dict) -> dict:
    """키워드 정제·정제 업로드로 만든 버전은 원본 버전의 정제 그룹(root)·분석기·품사별 단어 수를 물려받는다."""
    return {"root": base.get("root", base["v"]), **{k: base[k] for k in ("analyzer", "pos_counts") if k in base}}


@app.post("/api/datasets/{ds_id}/versions/{v}/edit")
def version_edit(ds_id: str, v: int, req: Edit):
    st = store()
    base = st.version(ds_id, v)
    pairs = [(b.strip(), a.strip()) for b, a in req.changes if b.strip()]
    drop = [w.strip() for w in req.drop if w.strip()]
    if not pairs and not drop:
        raise ValueError("수정내역이 없습니다.")
    docs, changes = apply_edits(st.rows(ds_id, v), pairs, drop)
    if req.mode == "apply":
        return st.update_version(ds_id, v, docs, changes=changes, **({"memo": req.memo} if req.memo else {}))
    return st.add_version(ds_id, docs, {"options": base.get("options", {}), "from": v, **_carry(base),
                                        "changes": base.get("changes", []) + changes, "memo": req.memo})


@app.get("/api/datasets/{ds_id}/versions/{v}/suggest")
def version_suggest(ds_id: str, v: int, n: int = Query(2, ge=2, le=4), top: int = Query(100, ge=1, le=500)):
    return table_json(suggest(store().tokens(ds_id, v), n, top))


@app.post("/api/datasets/{ds_id}/versions/{v}/upload")
async def version_upload(ds_id: str, v: int, file: UploadFile = File(...)):
    """정제 업로드: [다운로드]로 받은 정제데이터 xlsx 를 고쳐 올리면 새 버전이 된다 (번호가 같아야 함)."""
    st = store()
    base = {d["no"]: d for d in st.rows(ds_id, v)}
    path = OUT / "uploads" / f"refined_{uuid.uuid4().hex[:12]}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    df = pd.read_excel(path, dtype={"정제데이터": str})
    if not {"번호", "정제데이터"} <= set(df.columns):
        raise ValueError("'번호'와 '정제데이터' 열이 있어야 합니다. 정제리스트의 [다운로드] 파일을 고쳐서 올리세요.")
    df["정제데이터"] = df["정제데이터"].fillna("")
    nos = df["번호"].tolist()
    if Counter(nos) != Counter(base.keys()):  # 번호가 겹치거나(1,2,2) 소수(2.4)면 원래 번호와 다른 것이다
        raise ValueError("번호(A열)가 정제 데이터와 다릅니다. 번호를 바꾸지 말고 올려 주세요.")
    # 특수문자는 단어 구분자로 쓰지 않고 지운다 (TEXTOM 정제 업로드와 같음)
    docs = [{**base[int(n)], "tokens": [w for w in re.sub(r"[^\w\s]", "", t).split() if w]}
            for n, t in zip(nos, df["정제데이터"].astype(str))]
    base_meta = st.version(ds_id, v)
    return st.add_version(ds_id, docs, {"options": base_meta.get("options", {}), "from": v, **_carry(base_meta),
                                        "memo": f"정제 업로드 ({file.filename})"})


class Merge(BaseModel):
    ids: list[str] = Field(min_length=2)
    name: str = Field(min_length=1)


@app.post("/api/datasets/merge")
def dataset_merge(req: Merge):
    """데이터 통합: 여러 수집 데이터를 하나로 합친다."""
    st = store()
    metas = [st.get(i) for i in req.ids]
    docs = [d for i in req.ids for d in st.docs(i)]
    return st.create(req.name, "merge", docs, {"merged": [{"id": m["id"], "name": m["name"]} for m in metas]})


def _send_xlsx(write, filename: str) -> FileResponse:
    """요청마다 새 파일에 써서 보내고, 보낸 뒤 지운다 (이름을 같이 쓰면 동시 요청이 서로의 파일을 덮고, 안 지우면 쌓인다)."""
    path = OUT / "downloads" / f"{uuid.uuid4().hex[:12]}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write(path)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path, filename=filename, background=BackgroundTask(path.unlink, missing_ok=True))


def _xlsx_response(df: pd.DataFrame, name: str, header: bool = True) -> FileResponse:
    return _send_xlsx(lambda p: df.to_excel(p, index=False, header=header), name)


# ── 사용자사전 ──────────────────────────────────────────────────────────

class DictName(BaseModel):
    name: str


class DictWords(BaseModel):
    words: list[tuple[str, str]] = Field(min_length=1)


class DictPick(BaseModel):
    befores: list[str] = Field(min_length=1)
    use: bool = True


@app.get("/api/dict")
def dict_groups():
    return dictionary.groups()


@app.post("/api/dict")
def dict_create(req: DictName):
    dictionary.create(req.name.strip())
    return {"ok": True}


@app.delete("/api/dict/{name}")
def dict_delete(name: str):
    dictionary.delete(name)
    return {"ok": True}


@app.get("/api/dict/{name}")
def dict_rows(name: str):
    return dictionary.load(name)


@app.post("/api/dict/{name}/words")
def dict_add(name: str, req: DictWords):
    return {"added": dictionary.add(name, req.words)}


@app.post("/api/dict/{name}/remove")
def dict_remove(name: str, req: DictPick):
    dictionary.remove(name, req.befores)
    return {"ok": True}


@app.post("/api/dict/{name}/use")
def dict_use(name: str, req: DictPick):
    dictionary.set_use(name, req.befores, req.use)
    return {"ok": True}


class DictMove(BaseModel):
    befores: list[str] = Field(min_length=1)
    to: str


@app.post("/api/dict/{name}/move")
def dict_move(name: str, req: DictMove):
    return {"moved": dictionary.move(name, req.befores, req.to)}


@app.post("/api/dict/{name}/rename")
def dict_rename(name: str, req: DictName):
    dictionary.rename(name, req.name.strip())
    return {"ok": True}


@app.post("/api/dict/{name}/import")
async def dict_import(name: str, file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise ValueError("xlsx, xls, csv 파일만 올릴 수 있습니다.")
    path = OUT / "uploads" / f"dict_{uuid.uuid4().hex[:12]}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    return {"added": dictionary.import_table(name, path)}


@app.get("/api/dict/{name}/export")
def dict_export(name: str):
    return _send_xlsx(lambda p: dictionary.export_table(name, p), f"사용자사전_{name}.xlsx")


@app.get("/api/dict-example")
def dict_example():
    return _xlsx_response(pd.DataFrame({"변경할단어": ["디지털 웰빙", "핸드폰", "것"], "수정단어": ["디지털웰빙", "스마트폰", ""]}),
                          "사용자사전_예시.xlsx")


class TableQuery(BaseModel):
    """분석 표 요청. words: 매트릭스·계수·시계열 단어, rows/cols: 2-mode, coef: 계수, unit: 시계열 기간."""
    kinds: str = "freq"
    top: int = Field(50, ge=2, le=200)
    n: int = Field(2, ge=2, le=4)
    words: str = ""
    rows: str = ""
    cols: str = ""
    coef: str = Field("cosine", pattern="^(pearson|euclidean|cosine|jaccard)$")
    unit: str = Field("M", pattern="^[DWMY]$")
    trend: bool = False


def _words(spec: str) -> list[str]:
    return [w for w in spec.split(",") if w]


def _version_tables(ds_id: str, v: int, q: TableQuery) -> dict[str, pd.DataFrame]:
    kinds = q.kinds.split(",")
    if bad := set(kinds) - set(ALL_KINDS):
        raise ValueError(f"알 수 없는 분석: {', '.join(bad)}")
    words, rows, cols = _words(q.words), _words(q.rows), _words(q.cols)
    if "series" not in kinds and words and not 2 <= len(words) <= 200:
        raise ValueError("매트릭스 단어는 2개~200개 사이로 선택하세요.")
    if len(rows) > 200 or len(cols) > 200:
        raise ValueError("2-mode 행·열 단어는 각각 200개까지입니다.")
    return analyze_tables(store().tokens(ds_id, v), kinds, q.top, q.n, words or None, rows or None, cols or None,
                          q.coef, q.unit, q.trend)


@app.get("/api/datasets/{ds_id}/versions/{v}/tables")
def version_tables(ds_id: str, v: int, q: TableQuery = Depends()):
    return {k: table_json(t, limit=len(t)) for k, t in _version_tables(ds_id, v, q).items()}


@app.get("/api/datasets/{ds_id}/versions/{v}/download")
def version_download(ds_id: str, v: int, q: TableQuery = Depends()):
    meta = store().get(ds_id)
    tables = _version_tables(ds_id, v, q)
    tag = q.kinds.replace(",", "_") + (f"_{q.coef}" if "similarity" in q.kinds else "")
    return _send_xlsx(lambda p: write_tables(tables, p), f"{meta['name'].strip(chr(34))}_v{v}_{tag}.xlsx")


class NetworkQuery(BaseModel):
    kinds: str = "attr"
    top: int = Field(30, ge=2, le=200)
    words: str = ""
    ego: str = ""
    source: str = ""
    target: str = ""
    blocks: int = Field(4, ge=2, le=16)
    method: str = Field("louvain", pattern="^(louvain|leiden|girvan_newman|cnm)$")


def _network(ds_id: str, v: int, q: NetworkQuery) -> dict[str, pd.DataFrame]:
    words = _words(q.words)
    if words and not 2 <= len(words) <= 200:
        raise ValueError("분석단어는 2개~200개 사이로 선택하세요.")
    return network_tables(store().tokens(ds_id, v), q.kinds.split(","), q.top, words or None, q.ego or None,
                          q.source or None, q.target or None, q.blocks, q.method)


@app.get("/api/datasets/{ds_id}/versions/{v}/network")
def version_network(ds_id: str, v: int, q: NetworkQuery = Depends()):
    return {k: table_json(t, limit=len(t)) for k, t in _network(ds_id, v, q).items()}


@app.get("/api/datasets/{ds_id}/versions/{v}/network/download")
def version_network_download(ds_id: str, v: int, q: NetworkQuery = Depends()):
    meta = store().get(ds_id)
    tables = _network(ds_id, v, q)
    tag = q.kinds.replace(",", "_")
    return _send_xlsx(lambda p: write_tables(tables, p), f"{meta['name'].strip(chr(34))}_v{v}_네트워크_{tag}.xlsx")


# ── 토픽 분석 · QAP ─────────────────────────────────────────────────────

class TopicReq(BaseModel):
    """TEXTOM 토픽 분석 슬라이더 5개 (범위·기본값 TEXTOM 과 같음). perf 는 토픽 수 2 ~ k 를 계산하고 토픽 단어 수로 Coherence 를 낸다."""
    mode: str = Field("lda", pattern="^(lda|perf)$")
    k: int = Field(10, ge=2, le=30)
    alpha: float = Field(0.5, ge=0.01, le=1)
    beta: float = Field(0.01, ge=0.01, le=1)
    iterations: int = Field(50, ge=50, le=2000)
    n_words: int = Field(30, ge=1, le=100)
    random: bool = False  # 랜덤 값 사용 (False 면 seed 고정)


def _topic_job(progress, ds_id: str, v: int, req: TopicReq):
    from ..local import topic
    from .research_store import ResearchStore
    rs = ResearchStore(store())
    run = rs.create(ds_id, v, "topic_" + req.mode, {"taxonomy": [], "sentences": []}, params=req.model_dump())
    docs = [d for d in run["snapshot"]["documents"] if d["tokens"]]
    try:
        if req.mode == "perf":
            result = topic.performance(docs, req.k, req.alpha, req.beta, req.iterations, req.n_words, req.random, progress)
        else:
            progress(f"LDA 토픽모델링 중 (토픽 {req.k}개, {len(docs)}건)")
            result = topic.lda(docs, req.k, req.alpha, req.beta, req.iterations, req.n_words, req.random)
        saved = {k: table_json(t, limit=len(t), precision=15) if isinstance(t, pd.DataFrame) else t for k, t in result.items()}
        if req.mode == "lda":
            saved["topic_assignments"] = [{"no": d["no"], "topic": int(t)} for d, t in zip(docs, result["topic_docs"]["토픽 구분"])]
        rs.finish(ds_id, run["id"], saved)
    except Exception:  # noqa: BLE001 -- Save a failed research snapshot before propagating the job error.
        rs.finish(ds_id, run["id"], {"error": "토픽 분석을 완료하지 못했습니다."}, status="partial")
        raise
    return {**result, "research_run": run["id"]}


@app.post("/api/datasets/{ds_id}/versions/{v}/topic")
def version_topic(ds_id: str, v: int, req: TopicReq):
    store().version(ds_id, v)
    name = store().get(ds_id)["name"].strip('"')
    return submit(f"{name}_v{v}_{'최적토픽' if req.mode == 'perf' else 'LDA'}", _topic_job, ds_id, v, req, kind="topic", ds=ds_id)


def _qap_job(progress, mode: str, mats: dict[str, pd.DataFrame], kind: str, permutations: int):
    from ..local import qap
    progress(f"순열 {permutations}회 계산 중")
    if mode == "corr":
        return qap.qap_corr(mats, kind, permutations)
    dep = next(iter(mats))
    return {"dependent": dep, **qap.qap_reg(dep, mats, permutations)}  # dependent: 계수표 머리글의 종속변수 파일 이름


@app.post("/api/qap/{mode}")
async def qap_run(mode: str, files: list[UploadFile] = File(...), kind: str = Form("pearson"),
                  permutations: int = Form(3000)):
    """QAP 상관(corr) · 회귀(reg). 회귀는 첫 파일이 종속변수 매트릭스, 나머지가 독립변수 매트릭스.
    표 이름은 파일 이름(확장자 뺌). 파일을 바로 읽어 검사하고, 알림 문구는 TEXTOM 원문을 쓴다."""
    from ..local import qap
    if mode not in ("corr", "reg"):
        raise HTTPException(404, "corr 또는 reg")
    if permutations > 5000:
        raise ValueError("Permutation 값은 최대 5000까지 설정이 가능합니다.")
    if permutations < 1:
        raise ValueError("Permutation 값은 1 이상으로 설정해 주세요.")
    if any(Path(f.filename or "").suffix.lower() not in (".xlsx", ".xls") for f in files):
        raise ValueError("xlsx와 xls 확장자 파일만 사용 가능합니다.")
    if len(files) < 2:
        raise ValueError(qap.FILES_ERROR if mode == "corr" else qap.REG_ERROR)
    if len(files) > 5:
        raise ValueError("매트릭스 파일은 5개까지 올릴 수 있습니다.")
    if mode == "corr" and kind not in qap.KINDS:
        raise ValueError(f"파라미터는 {', '.join(qap.KINDS)} 중 하나")
    mats = {}
    for f in files:
        path = OUT / "uploads" / f"qap_{uuid.uuid4().hex[:12]}{Path(f.filename).suffix.lower()}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(await f.read())
        name = Path(f.filename).stem
        mats[name if name not in mats else f"{name}_{len(mats) + 1}"] = qap.read_matrix(path)
    qap.align(mats)  # 단어가 다른 파일은 작업을 만들기 전에 알린다
    return submit(f"QAP_{'상관' if mode == 'corr' else '회귀'}", _qap_job, mode, mats, kind, permutations)


# ── 감성분석 ────────────────────────────────────────────────────────────

@app.get("/api/senti/status")
def senti_status():
    from ..local import senti
    return {"jev": senti.jev_ready(), "electra": senti.electra_ready()}


@app.get("/api/datasets/{ds_id}/versions/{v}/senti/estimate")
def senti_estimate(ds_id: str, v: int, kind: str = Query("doc", pattern="^(doc|word)$"), top: int = Query(300, ge=10, le=2000)):
    from ..local import senti
    docs = store().tokens(ds_id, v)
    return senti.estimate([senti.doc_text(d) for d in docs]) if kind == "doc" else senti.estimate_words(docs, top)


# 원문파일·예시파일: TEXTOM 처럼 머리글 없는 A열(문장)·B열(감성)
@app.get("/api/datasets/{ds_id}/versions/{v}/senti/template")
def senti_template(ds_id: str, v: int):
    from ..local import senti
    return _xlsx_response(senti.label_template(store().tokens(ds_id, v)), "감성분석_원문파일.xlsx", header=False)


@app.get("/api/senti/example")
def senti_example():
    from ..local import senti
    return _xlsx_response(senti.label_example(), "감성분석_예시파일.xlsx", header=False)


def _senti_doc_job(progress, ds_id: str, v: int, method: str, label_path: Path | None):
    """결과에 model(electra·jev·bayes)을 넣는다. 화면은 모델마다 결과를 따로 저장한다."""
    from ..local import senti
    docs = store().tokens(ds_id, v)
    if method == "jev":
        return {"model": method, **senti.jev_docs(docs, progress)}
    labels = senti.read_labels(label_path)
    return {"model": method, **(senti.bayes_docs if method == "bayes" else senti.electra_docs)(docs, labels, progress)}


@app.post("/api/datasets/{ds_id}/versions/{v}/senti/doc")
async def senti_doc(ds_id: str, v: int, method: str = Form(...), file: UploadFile | None = File(None)):
    """문서분류 감성분석. method: jev | bayes | electra (bayes·electra 는 라벨 파일 필요)."""
    if method not in ("jev", "bayes", "electra"):
        raise ValueError("method 는 jev, bayes, electra 중 하나")
    store().version(ds_id, v)
    path = None
    if method != "jev":
        if file is None or not file.filename:
            raise ValueError("학습데이터를 업로드 해주세요.")
        ext = Path(file.filename).suffix.lower()
        if ext not in (".xlsx", ".xls", ".csv"):
            raise ValueError("xlsx, xls, csv 파일만 올릴 수 있습니다.")
        path = OUT / "uploads" / f"labels_{uuid.uuid4().hex[:12]}{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(await file.read())
    name = {"jev": "Jev", "bayes": "베이지안", "electra": "ELECTRA"}[method]
    return submit(f"감성분석_{name}", _senti_doc_job, ds_id, v, method, path, kind="senti", ds=ds_id)


class SentiWord(BaseModel):
    top: int = Field(300, ge=10, le=2000)


def _senti_word_job(progress, ds_id: str, v: int, top: int):
    from ..local import senti
    return senti.jev_words(store().tokens(ds_id, v), top, progress)


@app.post("/api/datasets/{ds_id}/versions/{v}/senti/word")
def senti_word(ds_id: str, v: int, req: SentiWord):
    store().version(ds_id, v)
    return submit("감성어휘", _senti_word_job, ds_id, v, req.top, kind="senti", ds=ds_id)


# ── 커스터마이징 ────────────────────────────────────────────────────────

@app.post("/api/tablefile")
async def tablefile(file: UploadFile = File(...)):
    """시각화 파일 → {rows} (첫 시트, 머리글 구분 없이 모든 행. 엣지리스트의 머리글 행은 화면이 건너뛴다)."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise ValueError("xlsx, xls, csv 파일만 올릴 수 있습니다.")
    path = OUT / "uploads" / f"viz_{uuid.uuid4().hex[:12]}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    return {"rows": read_rows(path)}


@app.get("/api/custom/sample/{kind}")
def custom_sample(kind: str):
    """커스터마이징 첫 화면의 견본 데이터 = 예시파일의 행 (TEXTOM 은 파일을 비우면 예시 데이터로 그린다)."""
    if kind not in CUSTOM_TYPES:
        raise HTTPException(404, "알 수 없는 시각화")
    df, header = custom_example(kind)
    return {"rows": ([list(df.columns)] if header else []) + json.loads(df.to_json(orient="values", force_ascii=False))}


class CustomNet(BaseModel):
    rows: list[list[Any]] = Field(..., max_length=100_000)


@app.post("/api/custom/network")
def custom_network(req: CustomNet):
    """에고네트워크 · 매트릭스 · 네트워크: 엣지리스트 → 노드 좌표 · 군집 (머리글 행은 화면이 빼고 보낸다)."""
    from ..local import network
    return network.edge_graph(req.rows)


@app.get("/api/custom/example/{kind}")
def custom_example_file(kind: str):
    if kind not in CUSTOM_TYPES:
        raise HTTPException(404, "알 수 없는 시각화")
    df, header = custom_example(kind)
    return _xlsx_response(df, f"예시파일_{kind}.xlsx", header=header)


@app.post("/api/wordfile")
async def wordfile(file: UploadFile = File(...)):
    """단어 목록 파일 (xlsx·csv 첫 열) → 단어 리스트. 매트릭스 '파일 업로드'에 쓴다."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise ValueError("xlsx, xls, csv 파일만 올릴 수 있습니다.")
    path = OUT / "uploads" / f"words_{uuid.uuid4().hex[:12]}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    df = pd.read_csv(path, header=None, dtype=str, encoding="utf-8-sig") if ext == ".csv" else pd.read_excel(path, header=None, dtype=str)
    words = [w.strip() for w in df[0].dropna().astype(str) if w.strip()]
    if words and words[0] in ("단어", "word"):
        words = words[1:]
    return {"words": list(dict.fromkeys(words))}


@app.get("/api/datasets/{ds_id}/versions/{v}/refined")
def version_refined(ds_id: str, v: int):
    """정제 데이터 다운로드. TEXTOM 정제데이터 xlsx 열(번호·제목·본문·채널·세부채널·시작 날짜·종료 날짜·url·정제데이터)에
    문서 날짜를 맨 끝에 더한다. 중복·스팸으로 비운 행은 정제데이터가 빈 칸이다."""
    meta = store().get(ds_id)
    rows = store().rows(ds_id, v)
    start, end = (meta["info"].get("start"), meta["info"].get("end")) if meta["info"].get("start") else (meta["period"] or ["", ""])
    df = pd.DataFrame({"번호": [r["no"] for r in rows], "제목": [r["title"] for r in rows], "본문": [r["content"] for r in rows],
                       "채널": [r["source"].partition(":")[0] for r in rows], "세부채널": [r["source"].partition(":")[2] for r in rows],
                       "시작 날짜": start, "종료 날짜": end, "url": [r["url"] for r in rows],
                       "정제데이터": [" ".join(r["tokens"]) for r in rows], "날짜": [r["date"] for r in rows]})
    return _xlsx_response(df, f"{meta['name'].strip(chr(34))}_v{v}_정제데이터.xlsx")


@app.get("/api/wordfile-example")
def wordfile_example():
    """매트릭스 '파일 업로드' 예시파일 (A열에 분석할 단어)."""
    return _xlsx_response(pd.DataFrame({"단어": ["디지털웰빙", "스마트폰", "청소년", "건강"]}), "단어파일_예시.xlsx")


class XlsxReq(BaseModel):
    name: str = Field("결과", max_length=100)
    sheets: list[dict] = Field(min_length=1)  # [{name, columns, rows}]


@app.post("/api/xlsx")
def make_xlsx(req: XlsxReq):
    """화면의 표를 그대로 엑셀로 (콘솔 '선택 다운로드' 등)."""
    def write(path: Path) -> None:
        with pd.ExcelWriter(path) as w:
            for i, sh in enumerate(req.sheets):
                pd.DataFrame(sh.get("rows", []), columns=sh.get("columns")).to_excel(
                    w, sheet_name=re.sub(r"[\\/*?:\[\]]", "_", str(sh.get("name") or f"Sheet{i + 1}"))[:31], index=False)
    return _send_xlsx(write, f"{re.sub(r'[\\/:*?"<>|]', '_', req.name)}.xlsx")


# ── TEXTOM ──────────────────────────────────────────────────────────────

def _textom_on():
    if not textom.enabled():
        raise HTTPException(404, "TEXTOM 계정 기능이 꺼져 있습니다. .env 에 ACRAWL_TEXTOM=1 을 넣고 서버를 다시 켜세요.")


textom_router = APIRouter(prefix="/api/textom", dependencies=[Depends(_textom_on)])


@textom_router.get("/session")
def textom_session():
    return {"user_id": from_cdp().user_id}


@textom_router.get("/collects")
def textom_collects(keyword: str = "", page: int = 1, c: TextomClient = Depends(get_client)):
    return c.collect_list(keyword, page)


@textom_router.get("/collects/{idx}")
def textom_collect_detail(idx: int, c: TextomClient = Depends(get_client)):
    d = c.collect_table(idx)
    return {"overview": d.get("overview"), "channels": d.get("data_list2")}


@textom_router.get("/cleans")
def textom_cleans(keyword: str = "", page: int = 1, c: TextomClient = Depends(get_client)):
    return c.clean_list(keyword, page)


class TextomCollect(BaseModel):
    keywords: list[str] = Field(min_length=1)
    start: date
    end: date
    channels: list[str] = Field(min_length=1)


@textom_router.post("/collect")
def textom_collect(req: TextomCollect, c: TextomClient = Depends(get_client)):
    if req.start > req.end:
        raise ValueError("시작일이 종료일보다 늦습니다.")
    c.collect([k.strip() for k in req.keywords if k.strip()], req.start.isoformat(), req.end.isoformat(),
              parse_channels(",".join(req.channels)))
    return {"ok": True}


class TextomRefine(BaseModel):
    idx: int
    pos: list[str] = ["noun"]
    language: str = Field("ko", pattern="^(ko|en)$")
    dedup: bool = True


@textom_router.post("/refine")
def textom_refine(req: TextomRefine, c: TextomClient = Depends(get_client)):
    c.refine(req.idx, preprocess_history(pos=tuple(req.pos), language=req.language, dedup=req.dedup))
    return {"ok": True}


@textom_router.get("/results/{sv_no}")
def textom_results(sv_no: int, kinds: str = "freq,tfidf,ngram", c: TextomClient = Depends(get_client)):
    fns = {"freq": "freq", "tfidf": "tfidf", "ngram": "bigram"}
    if bad := set(kinds.split(",")) - set(fns):
        raise ValueError(f"알 수 없는 분석: {', '.join(bad)}")
    return {k: table_json(pd.DataFrame(getattr(c, fns[k])(sv_no))) for k in kinds.split(",")}


class TextomMatrix(BaseModel):
    sv_no: int
    top: int = Field(50, ge=2, le=200)


def _textom_matrix_job(progress, c: TextomClient, req: TextomMatrix):
    progress("TEXTOM 매트릭스 분석 대기 중")
    return {"matrix": pd.DataFrame(c.matrix(req.sv_no, req.top)).set_index("word")}


@textom_router.post("/matrix")
def textom_matrix(req: TextomMatrix, c: TextomClient = Depends(get_client)):
    return submit(f"TEXTOM매트릭스_{req.sv_no}", _textom_matrix_job, c, req)


@textom_router.get("/download/{sv_no}/{what}")
def textom_download(sv_no: int, what: str, c: TextomClient = Depends(get_client)):
    if what != "content" and what not in DOWNLOAD_METHODS:
        raise ValueError(f"what 은 content 또는 {', '.join(DOWNLOAD_METHODS)}")
    out_dir = OUT / "textom"
    path = c.download_content(sv_no, out_dir) if what == "content" else c.download_result(sv_no, what, out_dir)
    return FileResponse(path, filename=path.name)


class TextomImport(BaseModel):
    name: str = Field(min_length=1)


@textom_router.post("/import/{sv_no}")
def textom_import(sv_no: int, req: TextomImport, c: TextomClient = Depends(get_client)):
    """TEXTOM 정제 데이터 xlsx 를 받아(GET) 로컬 수집리스트에 넣는다. TEXTOM 용량은 쓰지 않는다."""
    path = c.download_content(sv_no, OUT / "textom")
    return _import_docs(req.name, "textom", read_table(path), {"sv_no": sv_no, "file": path.name})


async def _mcp(scope, receive, send):
    """MCP Streamable HTTP (/mcp/). 다른 컴퓨터의 Claude Code·Codex 가 이 서버의 acrawl 도구를 쓴다."""
    await scope["state"]["mcp"](scope, receive, send)


@app.api_route("/mcp", methods=["GET", "POST", "DELETE"], include_in_schema=False)
def _mcp_no_slash():
    """'/' 를 빼고 등록해도 붙게 /mcp/ 로 넘긴다 (308 은 POST 본문을 그대로 다시 보낸다)."""
    return RedirectResponse("/mcp/", status_code=308)


app.include_router(textom_router)
app.include_router(research_router)
app.include_router(scholarly_router)
app.include_router(monitor_router)
app.include_router(discovery_router)
app.include_router(media_router)
app.include_router(answers_router)
app.include_router(models_router)
app.mount("/mcp", _mcp)
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
