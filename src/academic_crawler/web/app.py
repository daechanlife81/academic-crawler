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
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..export import write_tables
from ..local.pipeline import KINDS, analyze_tables, columns_of, documents_table, read_table
from ..local.refine import parse_synonyms, parse_wordlist, refine
from ..textom.client import DOWNLOAD_METHODS, TextomClient, TextomError, parse_channels, preprocess_history
from ..textom.session import SessionError, from_cdp

load_dotenv()

OUT = Path(os.environ.get("ACRAWL_WEB_OUT", "out/web"))
STATIC = Path(__file__).parent / "static"
ROW_LIMIT = 500

app = FastAPI(title="acrawl")
executor = ThreadPoolExecutor(max_workers=2)
# ponytail: 메모리 job 레지스트리 — 서버를 재시작하면 진행 중 작업 목록은 사라진다(결과 파일은 out/web 에 남음)
JOBS: dict[str, dict] = {}


@app.exception_handler(SessionError)
@app.exception_handler(TextomError)
async def _textom_error(_: Request, e: Exception):
    return JSONResponse(status_code=409, content={"detail": str(e)})


@app.exception_handler(ValueError)
async def _value_error(_: Request, e: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(e)})


def get_client() -> TextomClient:
    return TextomClient(from_cdp())


def table_json(df: pd.DataFrame, limit: int = ROW_LIMIT) -> dict:
    if df.index.name:  # 매트릭스: 행 이름(단어)을 첫 열로
        df = df.reset_index()
    split = json.loads(df.head(limit).to_json(orient="split", index=False, force_ascii=False))
    return {"columns": split["columns"], "rows": split["data"], "total": len(df)}


# ── job ─────────────────────────────────────────────────────────────────

def _run_job(job_id: str, fn, args):
    job = JOBS[job_id]
    try:
        tables = fn(lambda msg: job.update(message=msg), *args)
        out = OUT / job_id / "results.xlsx"
        write_tables(tables, out)
        job.update(state="done", message="완료", file=str(out),
                   result={k: table_json(v, limit=len(v) if k == "matrix" else ROW_LIMIT) for k, v in tables.items()})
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


# ── 로컬 정제·분석 옵션 (독립 수집 / 파일 분석 공용) ─────────────────────

class AnalyzeOptions(BaseModel):
    pos: list[str] = ["noun"]
    min_len: int = Field(2, ge=1, le=10)
    dedup: bool = True
    stopwords: str = ""
    synonyms: str = ""
    user_words: str = ""
    kinds: list[str] = list(KINDS)
    top: int = Field(50, ge=2, le=200)
    n: int = Field(2, ge=2, le=5)


def _refine_and_analyze(progress, docs: list[dict], opt: AnalyzeOptions) -> dict[str, pd.DataFrame]:
    if bad := set(opt.kinds) - set(KINDS):
        raise ValueError(f"알 수 없는 분석: {', '.join(bad)}")
    progress(f"형태소 분석 중 ({len(docs)}건)")
    token_docs = refine(docs, pos=tuple(opt.pos), dedup=opt.dedup, stopwords=parse_wordlist(opt.stopwords),
                        synonyms=parse_synonyms(opt.synonyms), user_words=parse_wordlist(opt.user_words),
                        min_len=opt.min_len)
    progress(f"분석 중 ({len(token_docs)}건)")
    tables = analyze_tables(token_docs, opt.kinds, opt.top, opt.n)
    tables["documents"] = documents_table(token_docs)
    return tables


# ── 독립 수집 ───────────────────────────────────────────────────────────

SOURCE_KEYS = {"naver": ("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET"), "daum": ("KAKAO_REST_KEY",), "youtube": ("YOUTUBE_API_KEY",)}


@app.get("/api/sources")
def sources():
    from ..local.collect import SOURCES
    return [{"id": s, "has_key": all(os.environ.get(k) for k in SOURCE_KEYS[s.split(":")[0]])} for s in SOURCES]


class LocalRun(BaseModel):
    keyword: str = Field(min_length=1)
    sources: list[str] = Field(min_length=1)
    limit: int = Field(100, ge=1, le=1000)
    start: date | None = None
    end: date | None = None
    full_text: bool = False
    options: AnalyzeOptions = AnalyzeOptions()


def _local_job(progress, req: LocalRun):
    from ..local.collect import collect
    progress("수집 중")
    docs = collect(req.keyword, req.sources, req.limit, req.start, req.end, req.full_text)
    if not docs:
        raise ValueError("수집된 문서가 없습니다. API 키와 소스를 확인하세요.")
    return _refine_and_analyze(progress, docs, req.options)


@app.post("/api/local/run")
def local_run(req: LocalRun):
    return submit(f"독립수집_{req.keyword}", _local_job, req)


# ── 파일 분석 ───────────────────────────────────────────────────────────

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


class UploadAnalyze(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    title_col: str | None = None
    content_col: str
    options: AnalyzeOptions = AnalyzeOptions()


def _upload_job(progress, path: Path, req: UploadAnalyze):
    progress("파일 읽는 중")
    return _refine_and_analyze(progress, read_table(path, req.title_col or None, req.content_col), req.options)


@app.post("/api/upload/analyze")
def upload_analyze(req: UploadAnalyze):
    path = next((OUT / "uploads").glob(f"{req.upload_id}.*"), None)
    if path is None:
        raise HTTPException(404, "업로드한 파일을 찾을 수 없습니다.")
    return submit(f"파일분석_{path.stem}", _upload_job, path, req)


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


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
