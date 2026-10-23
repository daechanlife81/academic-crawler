"""acrawl 웹 화면 API. 127.0.0.1 전용 (TEXTOM 로그인 세션을 빌려 쓴다)."""

import json
import os
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..export import write_tables
from ..local.pipeline import KINDS, analyze_tables, columns_of, read_table
from ..local.refine import clean_text, parse_synonyms, parse_wordlist, refine
from ..textom.client import DOWNLOAD_METHODS, TextomClient, TextomError, parse_channels, preprocess_history
from ..textom.session import SessionError, from_cdp
from .store import Store

load_dotenv()

OUT = Path(os.environ.get("ACRAWL_WEB_OUT", "out/web"))
STATIC = Path(__file__).parent / "static"
ROW_LIMIT = 500

app = FastAPI(title="acrawl")
executor = ThreadPoolExecutor(max_workers=2)
# ponytail: 메모리 job 레지스트리 — 서버를 재시작하면 진행 중 작업 목록은 사라진다(결과 파일은 out/web 에 남음)
JOBS: dict[str, dict] = {}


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


def table_json(df: pd.DataFrame, limit: int = ROW_LIMIT) -> dict:
    if df.index.name:  # 매트릭스: 행 이름(단어)을 첫 열로
        df = df.reset_index()
    split = json.loads(df.head(limit).to_json(orient="split", index=False, force_ascii=False))
    return {"columns": split["columns"], "rows": split["data"], "total": len(df)}


# ── job ─────────────────────────────────────────────────────────────────

def _run_job(job_id: str, fn, args):
    job = JOBS[job_id]
    try:
        result = fn(lambda msg: job.update(message=msg), *args)
        if all(isinstance(v, pd.DataFrame) for v in result.values()):  # 표 묶음 → xlsx 로도 저장
            out = OUT / job_id / "results.xlsx"
            write_tables(result, out)
            job.update(file=str(out),
                       result={k: table_json(v, limit=len(v) if k == "matrix" else ROW_LIMIT) for k, v in result.items()})
        else:
            job.update(result=result)
        job.update(state="done", message="완료")
    except Exception as e:  # 작업 스레드 오류는 화면에 그대로 보여준다
        traceback.print_exc()
        job.update(state="error", message=str(e) or type(e).__name__)


def submit(title: str, fn, *args) -> dict:
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"id": job_id, "title": title, "state": "running", "message": "대기 중"}
    executor.submit(_run_job, job_id, fn, args)
    return {"job_id": job_id}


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


# ── 수집: 독립 수집 / 보유데이터(파일) → 수집리스트(데이터셋) ─────────────

SOURCE_KEYS = {"naver": ("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET"), "daum": ("KAKAO_REST_KEY",), "youtube": ("YOUTUBE_API_KEY",)}


@app.get("/api/sources")
def sources():
    from ..local.collect import SOURCES
    return [{"id": s, "has_key": all(os.environ.get(k) for k in SOURCE_KEYS[s.split(":")[0]])} for s in SOURCES]


class LocalCollect(BaseModel):
    keyword: str = Field(min_length=1)
    sources: list[str] = Field(min_length=1)
    limit: int = Field(100, ge=1, le=1000)
    start: date | None = None
    end: date | None = None
    full_text: bool = False


def _collect_job(progress, req: LocalCollect):
    from ..local.collect import collect
    progress("수집 중")
    docs = collect(req.keyword, req.sources, req.limit, req.start, req.end, req.full_text)
    if not docs:
        raise ValueError("수집된 문서가 없습니다. API 키와 소스를 확인하세요.")
    meta = store().create(f'"{req.keyword}"', "local", docs, {
        "keyword": req.keyword, "sources": req.sources, "limit": req.limit, "full_text": req.full_text,
        "start": req.start.isoformat() if req.start else "", "end": req.end.isoformat() if req.end else ""})
    return {"dataset": meta["id"]}


@app.post("/api/collect")
def local_collect(req: LocalCollect):
    return submit(f"수집_{req.keyword}", _collect_job, req)


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".csv"):
        raise ValueError("xlsx 또는 csv 파일만 올릴 수 있습니다.")
    upload_id = uuid.uuid4().hex[:12]
    path = OUT / "uploads" / f"{upload_id}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(await file.read())
    cols = columns_of(path)
    detected = ({"title": "제목", "content": "본문"} if {"제목", "본문"} <= set(cols)
                else {"title": "title" if "title" in cols else None, "content": "content" if "content" in cols else None})
    return {"upload_id": upload_id, "filename": file.filename, "columns": cols, "detected": detected}


class UploadImport(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    name: str = Field(min_length=1)
    title_col: str | None = None
    content_col: str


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
    docs = read_table(path, req.title_col or None, req.content_col)
    return _import_docs(req.name, "upload", docs, {"file": path.name, "title_col": req.title_col, "content_col": req.content_col})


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


@app.get("/api/datasets/{ds_id}/docs")
def dataset_docs(ds_id: str, q: str = "", page: int = 1, size: int = Query(50, ge=1, le=200), v: int | None = None):
    docs = store().tokens(ds_id, v) if v else store().docs(ds_id)
    if q:
        docs = [d for d in docs if q in d["title"] or q in d["content"]]
    rows = docs[(page - 1) * size: page * size]
    return {"total": len(docs), "rows": [{**d, "tokens": " ".join(d["tokens"])} if v else d for d in rows]}


# ── 데이터 전처리 → 정제리스트(버전) ────────────────────────────────────

class RefineOptions(BaseModel):
    pos: list[str] = ["noun"]
    min_len: int = Field(2, ge=1, le=10)
    dedup: bool = True
    stopwords: str = ""
    synonyms: str = ""
    user_words: str = ""


def _refine_job(progress, ds_id: str, opt: RefineOptions):
    st = store()
    docs = st.docs(ds_id)
    progress(f"형태소 분석 중 ({len(docs)}건)")
    token_docs = refine(docs, pos=tuple(dict.fromkeys(["noun", *opt.pos])), dedup=opt.dedup,
                        stopwords=parse_wordlist(opt.stopwords), synonyms=parse_synonyms(opt.synonyms),
                        user_words=parse_wordlist(opt.user_words), min_len=opt.min_len)
    meta = st.add_version(ds_id, token_docs, {"options": opt.model_dump()})
    return {"dataset": ds_id, "version": meta["v"]}


@app.post("/api/datasets/{ds_id}/refine")
def dataset_refine(ds_id: str, opt: RefineOptions):
    name = store().get(ds_id)["name"]
    return submit(f"전처리_{name}", _refine_job, ds_id, opt)


@app.delete("/api/datasets/{ds_id}/versions/{v}")
def version_delete(ds_id: str, v: int):
    store().delete_version(ds_id, v)
    return {"ok": True}


def _version_tables(ds_id: str, v: int, kinds: str, top: int, n: int, words: str = "") -> dict[str, pd.DataFrame]:
    kinds_ = kinds.split(",")
    if bad := set(kinds_) - set(KINDS):
        raise ValueError(f"알 수 없는 분석: {', '.join(bad)}")
    words_ = [w for w in words.split(",") if w]
    if words_ and not 2 <= len(words_) <= 200:
        raise ValueError("매트릭스 단어는 2개~200개 사이로 선택하세요.")
    return analyze_tables(store().tokens(ds_id, v), kinds_, top, n, words_ or None)


@app.get("/api/datasets/{ds_id}/versions/{v}/tables")
def version_tables(ds_id: str, v: int, kinds: str = "freq", top: int = Query(50, ge=2, le=200),
                   n: int = Query(2, ge=2, le=4), words: str = ""):
    return {k: table_json(t, limit=len(t)) for k, t in _version_tables(ds_id, v, kinds, top, n, words).items()}


@app.get("/api/datasets/{ds_id}/versions/{v}/download")
def version_download(ds_id: str, v: int, kinds: str = "freq", top: int = 50, n: int = 2, words: str = ""):
    meta = store().get(ds_id)
    tables = _version_tables(ds_id, v, kinds, top, n, words)
    out = OUT / "downloads" / f"{ds_id}_v{v}_{kinds.replace(',', '_')}.xlsx"
    write_tables(tables, out)
    return FileResponse(out, filename=f"{meta['name'].strip(chr(34))}_v{v}_{kinds.replace(',', '_')}.xlsx")


@app.get("/api/datasets/{ds_id}/versions/{v}/refined")
def version_refined(ds_id: str, v: int):
    """정제 데이터 다운로드 (TEXTOM 정제데이터 xlsx 형식: 번호·제목·본문·채널·url·날짜·정제데이터)."""
    meta = store().get(ds_id)
    rows = store().tokens(ds_id, v)
    df = pd.DataFrame({"번호": [r["no"] for r in rows], "제목": [r["title"] for r in rows], "본문": [r["content"] for r in rows],
                       "채널": [r["source"] for r in rows], "url": [r["url"] for r in rows], "날짜": [r["date"] for r in rows],
                       "정제데이터": [" ".join(r["tokens"]) for r in rows]})
    out = OUT / "downloads" / f"{ds_id}_v{v}_refined.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out, index=False)
    return FileResponse(out, filename=f"{meta['name'].strip(chr(34))}_v{v}_정제데이터.xlsx")


# ── TEXTOM ──────────────────────────────────────────────────────────────

@app.get("/api/textom/session")
def textom_session():
    return {"user_id": from_cdp().user_id}


@app.get("/api/textom/collects")
def textom_collects(keyword: str = "", page: int = 1, c: TextomClient = Depends(get_client)):
    return c.collect_list(keyword, page)


@app.get("/api/textom/collects/{idx}")
def textom_collect_detail(idx: int, c: TextomClient = Depends(get_client)):
    d = c.collect_table(idx)
    return {"overview": d.get("overview"), "channels": d.get("data_list2")}


@app.get("/api/textom/cleans")
def textom_cleans(keyword: str = "", page: int = 1, c: TextomClient = Depends(get_client)):
    return c.clean_list(keyword, page)


class TextomCollect(BaseModel):
    keywords: list[str] = Field(min_length=1)
    start: date
    end: date
    channels: list[str] = Field(min_length=1)


@app.post("/api/textom/collect")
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


@app.post("/api/textom/refine")
def textom_refine(req: TextomRefine, c: TextomClient = Depends(get_client)):
    c.refine(req.idx, preprocess_history(pos=tuple(req.pos), language=req.language, dedup=req.dedup))
    return {"ok": True}


@app.get("/api/textom/results/{sv_no}")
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


@app.post("/api/textom/matrix")
def textom_matrix(req: TextomMatrix, c: TextomClient = Depends(get_client)):
    return submit(f"TEXTOM매트릭스_{req.sv_no}", _textom_matrix_job, c, req)


@app.get("/api/textom/download/{sv_no}/{what}")
def textom_download(sv_no: int, what: str, c: TextomClient = Depends(get_client)):
    if what != "content" and what not in DOWNLOAD_METHODS:
        raise ValueError(f"what 은 content 또는 {', '.join(DOWNLOAD_METHODS)}")
    out_dir = OUT / "textom"
    path = c.download_content(sv_no, out_dir) if what == "content" else c.download_result(sv_no, what, out_dir)
    return FileResponse(path, filename=path.name)


class TextomImport(BaseModel):
    name: str = Field(min_length=1)


@app.post("/api/textom/import/{sv_no}")
def textom_import(sv_no: int, req: TextomImport, c: TextomClient = Depends(get_client)):
    """TEXTOM 정제 데이터 xlsx 를 받아(GET) 로컬 수집리스트에 넣는다. TEXTOM 용량은 쓰지 않는다."""
    path = c.download_content(sv_no, OUT / "textom")
    return _import_docs(req.name, "textom", read_table(path), {"sv_no": sv_no, "file": path.name})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
