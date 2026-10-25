"""선택한 로컬 자료의 유사도 검색 스냅샷과 자막 가져오기."""

import json
import logging
import re
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..fileio import write_text_atomic
from ..local import embeddings, models, semantic, transcripts
from ..local.metadata import with_provenance
from .research_store import digest

router = APIRouter(prefix="/api/discovery")
logger = logging.getLogger(__name__)
_SUMMARY_SCHEMA = 1
_SUMMARY_FIELDS = {"id", "created", "query", "method", "selections", "result_count"}


def web():
    from . import app
    return app


class Selection(BaseModel):
    dataset: str = Field(pattern=r"^[0-9a-f]{12}$")
    version: int | None = Field(None, ge=1, strict=True)


class SearchInputs(BaseModel):
    selections: list[Selection] = Field(min_length=1, max_length=5)
    query: str
    limit: int = Field(20, ge=1, le=100, strict=True)

    @field_validator("selections")
    @classmethod
    def distinct_datasets(cls, value):
        if len({selection.dataset for selection in value}) != len(value):
            raise ValueError("같은 데이터셋은 한 번만 선택할 수 있습니다.")
        return value

    @field_validator("query")
    @classmethod
    def valid_query(cls, value):
        value = value.strip()
        if not 1 <= len(value) <= 500:
            raise ValueError("query: 공백을 제외하고 1~500자여야 합니다.")
        return value


class SearchRequest(SearchInputs):
    mode: Literal["lsa", "tfidf"] = "lsa"


class EmbeddingSearchRequest(SearchInputs):
    model_config = ConfigDict(extra="forbid")


def capture(selections):
    st = web().store()
    captured, documents = [], []
    with ExitStack() as stack:
        for ds in sorted(selection.dataset for selection in selections):
            stack.enter_context(st._lock(ds))
        for selection in selections:
            ds, version = selection.dataset, selection.version
            meta = st.get(ds)
            captured.append({"dataset": ds, "version": version,
                             "metadata": {k: v for k, v in meta.items() if k not in ("versions", "size")},
                             "version_metadata": st.version(ds, version) if version is not None else None})
            rows = st.rows(ds, version) if version is not None else st.docs(ds, with_provenance=True)
            documents.extend({**with_provenance(row, ds), "dataset": ds, "dataset_name": meta["name"], "version": version}
                             for row in rows)
    return {"selections": captured, "documents": documents}


def _search_path(search_id):
    if not re.fullmatch(r"[0-9a-f]{12}", search_id):
        raise KeyError("저장된 검색을 찾을 수 없습니다.")
    path = web().OUT / "searches" / f"{search_id}.json"
    if path.parent.is_symlink() or not path.is_file() or path.is_symlink():
        raise KeyError("저장된 검색을 찾을 수 없습니다.")
    return path


def _read(search_id):
    return json.loads(_search_path(search_id).read_text(encoding="utf-8"))


def _present(saved, *, stale):
    return {**{k: v for k, v in saved.items() if k != "documents"}, "stale": stale}


def _validate_summary(summary, search_id):
    if not isinstance(summary, dict) or set(summary) != _SUMMARY_FIELDS:
        raise ValueError("잘못된 검색 요약입니다.")
    if (summary["id"] != search_id or not isinstance(summary["created"], str)
            or not isinstance(summary["query"], str) or summary["method"] not in ("lsa", "tfidf", "embedding")
            or type(summary["result_count"]) is not int or summary["result_count"] < 0
            or not isinstance(summary["selections"], list) or not 1 <= len(summary["selections"]) <= 5):
        raise ValueError("잘못된 검색 요약입니다.")
    if datetime.fromisoformat(summary["created"]).tzinfo is None:
        raise ValueError("검색 시각에 시간대가 필요합니다.")
    for selection in summary["selections"]:
        if not isinstance(selection, dict) or not isinstance(selection.get("metadata"), dict):
            raise TypeError("잘못된 검색 자료입니다.")
        Selection.model_validate(selection)
    return summary


def _summary(saved, search_id):
    if not isinstance(saved, dict) or not isinstance(saved.get("results"), list):
        raise TypeError("잘못된 검색 기록입니다.")
    return _validate_summary({**{k: saved[k] for k in ("id", "created", "query", "method", "selections")},
                              "result_count": len(saved["results"])}, search_id)


def _source_stamp(path):
    stat = path.stat()
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _save_summary(path, summary, source):
    summaries = path.parent / "summaries"
    if summaries.is_symlink():
        raise ValueError("검색 요약 폴더는 심볼릭 링크일 수 없습니다.")
    write_text_atomic(summaries / path.name, json.dumps({
        "schema_version": _SUMMARY_SCHEMA, "source": source, "summary": summary,
    }, ensure_ascii=False, allow_nan=False))


def _history_summary(path):
    path = _search_path(path.stem)
    source = _source_stamp(path)
    cached = path.parent / "summaries" / path.name
    if not cached.parent.is_symlink() and not cached.is_symlink():
        try:
            record = json.loads(cached.read_text(encoding="utf-8"))
            if (isinstance(record, dict) and type(record.get("schema_version")) is int
                    and record["schema_version"] == _SUMMARY_SCHEMA and record.get("source") == source):
                return _validate_summary(record["summary"], path.stem)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError):
            pass
    summary = _summary(_read(path.stem), path.stem)
    if source != _source_stamp(path):
        raise ValueError("요약 중 검색 기록이 변경되었습니다.")
    try:
        _save_summary(path, summary, source)
    except (OSError, ValueError, TypeError):
        logger.warning("검색 요약을 저장하지 못했습니다: %s", path.stem)
    return summary


def save_search(snapshot, result, requested_mode, limit):
    result["parameters"]["limit"] = limit
    search_id = uuid.uuid4().hex[:12]
    saved = {"id": search_id, "created": datetime.now(UTC).isoformat(timespec="microseconds"),
             **snapshot, "corpus_hash": digest(snapshot),
             "input_hash": digest({**snapshot, "query": result["query"], "mode": requested_mode,
                                   "parameters": result["parameters"]}), **result}
    path = web().OUT / "searches" / f"{search_id}.json"
    write_text_atomic(path, json.dumps(saved, ensure_ascii=False, indent=1, allow_nan=False))
    try:
        _save_summary(path, _summary(saved, search_id), _source_stamp(path))
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("검색 요약을 저장하지 못했습니다: %s", search_id)
    return _present(saved, stale=False)


@router.post("/search")
def search(req: SearchRequest):
    snapshot = capture(req.selections)
    result = semantic.search(snapshot["documents"], req.query, mode=req.mode, limit=req.limit)
    return save_search(snapshot, result, req.mode, req.limit)


def _embedding_job(progress, snapshot, query, limit):
    progress("고정한 자료의 E5 구간 유사도를 계산합니다.")
    result = embeddings.search(snapshot["documents"], query, limit=limit,
                               cache_dir=web().OUT / "cache" / "embeddings")
    return save_search(snapshot, result, "embedding", limit)


@router.post("/embedding-search")
def embedding_search(req: EmbeddingSearchRequest):
    snapshot = capture(req.selections)
    texts = [text for doc in snapshot["documents"] if (text := semantic._text(doc))]
    if len(texts) > semantic.MAX_DOCUMENTS or sum(map(len, texts)) > semantic.MAX_CHARACTERS:
        raise ValueError("검색 대상은 5,000문서·5,000,000자 이하여야 합니다.")
    if texts and not models.status("e5")["ready"]:
        raise ValueError("E5가 준비되지 않았습니다. 모델 관리에서 파일을 준비하고 research-ai 설치 상태를 확인하세요.")
    return web().submit("E5 문서 탐색", _embedding_job, snapshot, req.query, req.limit, kind="embedding")


@router.get("/searches")
def searches():
    summaries = []
    for path in (web().OUT / "searches").glob("*.json"):
        if re.fullmatch(r"[0-9a-f]{12}", path.stem):
            try:
                summaries.append(_history_summary(path))
            except (OSError, UnicodeError, ValueError, KeyError, TypeError):
                logger.warning("손상되었거나 읽을 수 없는 검색 이력을 건너뜁니다: %s", path.stem)
    return sorted(summaries, key=lambda row: (row["created"], row["id"]), reverse=True)[:50]


@router.get("/searches/{search_id}")
def search_detail(search_id: str):
    saved = _read(search_id)
    selections = [Selection(dataset=row["dataset"], version=row["version"]) for row in saved["selections"]]
    try:
        stale = digest(capture(selections)) != saved["corpus_hash"]
    except (KeyError, FileNotFoundError):
        stale = True
    return _present(saved, stale=stale)


@router.get("/searches/{search_id}/export")
def search_export(search_id: str):
    return FileResponse(_search_path(search_id), filename=f"search_{search_id}.json", media_type="application/json")


@router.post("/subtitles/preview")
async def subtitles_preview(file: Annotated[UploadFile, File()]):
    data = await file.read(transcripts.MAX_BYTES + 1)
    parsed = transcripts.parse(data, file.filename or "")
    upload_id = uuid.uuid4().hex[:12]
    uploads = web().OUT / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / f"{upload_id}.{parsed['info']['format']}").write_bytes(data)
    write_text_atomic(uploads / f"{upload_id}.json", json.dumps({
        "filename": parsed["info"]["filename"], "format": parsed["info"]["format"]}, ensure_ascii=False))
    return {"upload_id": upload_id, **parsed, "documents": parsed["documents"][:20]}


class SubtitleImport(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    name: str = Field("", max_length=200)
    media_url: str = Field("", max_length=2000)


@router.post("/subtitles/import")
def subtitles_import(req: SubtitleImport):
    uploads = web().OUT / "uploads"
    info_path = uploads / f"{req.upload_id}.json"
    if not info_path.is_file() or info_path.is_symlink():
        raise KeyError("업로드한 자막을 찾을 수 없습니다.")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    format = info.get("format")
    filename = info.get("filename")
    if format not in ("srt", "vtt") or not isinstance(filename, str) or Path(filename).suffix.lower() != f".{format}":
        raise ValueError("올바른 SRT/WebVTT 업로드 정보가 필요합니다.")
    path = uploads / f"{req.upload_id}.{format}"
    if not path.is_file() or path.is_symlink():
        raise KeyError("업로드한 자막을 찾을 수 없습니다.")
    with path.open("rb") as source:
        parsed = transcripts.parse(source.read(transcripts.MAX_BYTES + 1), filename,
                                   name=req.name, media_url=req.media_url)
    # Store는 HTML을 한 번 정리하므로 이미 해독된 자막의 리터럴 <문자>를 보호한다.
    documents = [{**doc, "title": escape(doc["title"]), "content": escape(doc["content"])} for doc in parsed["documents"]]
    return web().store().create(parsed["info"]["media_title"], "local", documents, parsed["info"])
