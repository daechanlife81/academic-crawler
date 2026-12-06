"""연구 확장 API. 기존 TEXTOM 호환 API와 독립된 추가 경로."""

import math
from datetime import date
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .research_store import (
    ResearchStore,
    aspect_summary,
    digest,
    effective_predictions,
    evidence,
    export_bytes,
)

router = APIRouter()


def web():
    from . import app
    return app


def records():
    return ResearchStore(web().store())


class CommentsRequest(BaseModel):
    video_ids: list[str] | None = None
    max_videos: int = Field(10, ge=1, le=50)
    per_video: int = Field(100, ge=1, le=500)
    include_replies: bool = False
    request_budget: int = Field(100, ge=1, le=500)
    start: date | None = None
    end: date | None = None


@router.get("/api/datasets/{ds}/youtube-comments/videos")
def comment_videos(ds: str):
    from ..local.comments import video_candidates
    return {"videos": video_candidates(web().store().docs(ds))}


@router.post("/api/datasets/{ds}/youtube-comments/estimate")
def comments_estimate(ds: str, req: CommentsRequest):
    from ..local.comments import estimate
    return estimate(web().store().docs(ds), **req.model_dump())


def _comments_job(progress, ds, req):
    from ..local.comments import collect
    st = web().store()
    out = collect(st.docs(ds), **req.model_dump(), progress=progress)
    result = {k: v for k, v in out.items() if k != "docs"}
    if out["docs"]:
        parent = st.get(ds)
        meta = st.create(parent["name"] + " 댓글", "local", out["docs"],
                         {"parent_dataset": ds, "sources": ["youtube:comment"], "kind": "comment",
                          "options": req.model_dump(mode="json"), "collection": result})
        result["dataset"] = meta["id"]
    return result


@router.post("/api/datasets/{ds}/youtube-comments")
def comments_start(ds: str, req: CommentsRequest):
    comments_estimate(ds, req)
    return web().submit("YouTube 댓글 수집", _comments_job, ds, req, kind="collect", ds=ds)


class MappedPreview(BaseModel):
    upload_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    preset: Literal["review", "community", "general"] = "general"
    mapping: dict[str, str] = {}


@router.post("/api/upload/preview")
def import_preview(req: MappedPreview):
    from ..local.pipeline import preview_table
    path = next((web().OUT / "uploads").glob(f"{req.upload_id}.*"), None)
    if path is None:
        raise KeyError("업로드한 파일을 찾을 수 없습니다.")
    return preview_table(path, req.preset, req.mapping)


class PrepareRequest(BaseModel):
    version: int | None = Field(None, ge=1)
    kind: Literal["aspect", "suggest", "snapshot"] = "aspect"
    taxonomy: list[dict[str, str]] = Field(default_factory=list, max_length=10)
    mask_terms: list[str] = Field(default_factory=list, max_length=100)
    masked_overrides: dict[str, str] = {}
    exclude_nos: list[int] = []


@router.post("/api/datasets/{ds}/research/prepare")
def prepare_run(ds: str, req: PrepareRequest):
    from ..local import research_analysis as analysis
    rs = records()
    snapshot = rs.capture(ds, req.version, params={"exclude_nos": req.exclude_nos, "mask_terms_count": len(req.mask_terms)})
    docs = snapshot["documents"]
    active = [d for d in docs if d["no"] not in req.exclude_nos and ("tokens" not in d or d["tokens"])]
    if not active:
        raise ValueError("분석할 문서가 없습니다.")
    prepared = analysis.prepare(active, req.taxonomy, mask_terms=req.mask_terms, kind=req.kind)
    sentences = {s["id"]: s for s in prepared.get("sentences", [])}
    for key, masked in req.masked_overrides.items():
        if key not in sentences:
            raise ValueError("마스킹할 문장을 찾을 수 없습니다.")
        original = sentences[key]["masked_text"]
        if len(masked) != len(original) or any(a != b and b != "█" for a, b in zip(original, masked)):
            raise ValueError("추가 마스킹은 원문 길이를 유지한 █ 문자로만 할 수 있습니다.")
        sentences[key]["masked_text"] = masked
    # Approval must cover every byte of the external payload, not just the source version.
    prepared["input_hash"] = digest({k: v for k, v in prepared.items() if k not in ("input_hash", "estimate")})
    prepared["estimate"] = analysis.estimate(prepared, cache_dir=web().OUT / "research-cache")
    run = rs.create(ds, req.version, req.kind, prepared, snapshot=snapshot)
    if req.kind == "snapshot":
        run = records().finish(ds, run["id"], {"note": "원문·정제 설정 스냅샷", "predictions": []})
    return present(run)


class ApproveRequest(BaseModel):
    input_hash: str = Field(min_length=64, max_length=64)
    approved: bool = False
    request_budget: int = Field(ge=0, le=100000)
    max_usd: float = Field(ge=0, le=1000, allow_inf_nan=False)


def _research_job(progress, ds, run_id, req):
    from ..local import research_analysis as analysis
    rs = records()
    run = rs.get(ds, run_id)
    try:
        if run["kind"] == "suggest":
            result = analysis.suggest(run["prepared"], request_budget=req.request_budget, max_usd=req.max_usd, progress=progress)
        else:
            result = analysis.execute(run["prepared"], cache_dir=web().OUT / "research-cache",
                                      request_budget=req.request_budget, max_usd=req.max_usd, progress=progress)
        state = "done" if result.get("complete", True) else "partial"
        rs.finish(ds, run_id, result, status=state)
    except Exception as e:  # noqa: BLE001 -- Persist partial results at the external job boundary.
        # Do not persist third-party exception strings (they can contain source text or credentials).
        import logging
        logging.getLogger(__name__).warning("Research execution failed: %s", type(e).__name__)
        from ..local.llm_backend import BackendError
        errors = []
        if isinstance(e, BackendError):
            allowed = {"unavailable", "tools_not_disabled", "authentication", "quota", "timeout", "exit_status", "invalid_output"}
            errors = [{"backend": row["backend"], "code": row["code"]} for row in e.errors
                      if isinstance(row, dict) and row.get("backend") in ("codex", "claude")
                      and isinstance(row.get("code"), str) and row["code"] in allowed]
        message = "분석을 완료하지 못했습니다. 상태와 설정을 확인하고 새 실행으로 재시도하세요."
        if any(row["code"] == "tools_not_disabled" for row in errors):
            message += " 도구를 완전히 차단할 수 없는 CLI(Codex·Claude)는 실행하지 않았습니다."
        rs.finish(ds, run_id, {"error": message, "errors": errors,
                               "error_type": type(e).__name__, "complete": False, "predictions": []}, status="partial")
    return {"research_run": run_id, "dataset": ds, "status": rs.get(ds, run_id)["status"]}


@router.post("/api/datasets/{ds}/research/{run_id}/run")
def start_run(ds: str, run_id: str, req: ApproveRequest):
    rs = records()
    run = rs.get(ds, run_id)
    if run["kind"] not in ("suggest", "aspect"):
        raise ValueError("외부 분석 실행 대상이 아닙니다.")
    if not req.approved:
        raise ValueError("전송 문장과 예상 사용량을 확인하고 승인해 주세요.")
    est = run["prepared"]["estimate"]
    if req.request_budget < est["requests"] or req.max_usd + 1e-9 < est["usd"] or not math.isfinite(req.max_usd):
        raise ValueError("승인한 사용 상한이 예상 사용량보다 작습니다.")
    rs.claim(ds, run_id, req.input_hash, request_budget=req.request_budget, max_usd=req.max_usd)
    return web().submit("연구 속성 제안" if run["kind"] == "suggest" else "속성별 감성분석", _research_job,
                        ds, run_id, req, kind="research", ds=ds)


@router.get("/api/datasets/{ds}/research")
def research_list(ds: str):
    return {"runs": records().list(ds)}


def present(run):
    return {**run, "summary": aspect_summary(run), "effective_predictions": effective_predictions(run)}


@router.get("/api/datasets/{ds}/research/{run_id}")
def research_get(ds: str, run_id: str):
    return present(records().get(ds, run_id))


@router.get("/api/datasets/{ds}/research/{run_id}/evidence")
def research_evidence(ds: str, run_id: str, word: str = "", topic: int | None = None, aspect: str = "", source: str = "",
                      page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200)):
    return evidence(records().get(ds, run_id), word=word, topic=topic, aspect=aspect, source=source, page=page, size=size)


class Annotation(BaseModel):
    sentence_id: str
    aspect: str
    label: Literal["positive", "neutral", "negative", "mixed", "notmentioned"]
    note: str = Field("", max_length=2000)


@router.post("/api/datasets/{ds}/research/{run_id}/annotations")
def research_annotate(ds: str, run_id: str, req: Annotation):
    return present(records().annotate(ds, run_id, **req.model_dump()))


@router.get("/api/datasets/{ds}/research/{run_id}/export")
def research_export(ds: str, run_id: str, fmt: Literal["json", "xlsx", "zip"] = "zip"):
    body, media = export_bytes(records().get(ds, run_id), fmt)
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="research_{run_id}.{fmt}"'})


@router.get("/api/datasets/{ds}/docs/{no}")
def document_detail(ds: str, no: int, version: int | None = None):
    st = web().store()
    docs = st.rows(ds, version) if version is not None else st.docs(ds)
    for doc in docs:
        if doc["no"] == no:
            return doc
    raise KeyError("문서를 찾을 수 없습니다.")


@router.get("/api/datasets/{ds}/versions/{version}/evidence")
def version_evidence(ds: str, version: int, word: str = "", topic: int | None = None,
                     source: str = "", page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200)):
    """단어는 저장 토큰에서, 토픽은 저장된 실행에서 조회한다. 모델을 호출하지 않는다."""
    rows = web().store().rows(ds, version)
    if topic is not None:
        for item in records().list(ds):
            if item["version"] == version and item["kind"] == "topic_lda" and item["status"] == "done" and not item["stale"]:
                return evidence(records().get(ds, item["id"]), word=word, topic=topic, source=source, page=page, size=size)
        raise ValueError("현재 정제 버전의 LDA 실행 기록이 없습니다. LDA 분석을 실행하거나 과거 연구 기록에서 근거를 확인하세요.")
    transient = {"id": None, "stale": False, "snapshot": {"documents": rows}, "prepared": {}}
    return evidence(transient, word=word, source=source, page=page, size=size)
