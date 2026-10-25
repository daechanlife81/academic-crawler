"""Explicit masked generation and separately approved citation assessment."""

import json
import logging
from typing import Annotated

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..local import answers as core
from . import discovery
from .answer_store import AnswerStore
from .media import MediaRoute
from .media_store import owned

router = APIRouter(prefix="/api/answers", route_class=MediaRoute)
logger = logging.getLogger(__name__)
FAILURE = "답변 처리에 실패했습니다. 저장된 상태를 확인하고 새 답변을 준비하세요."


def web():
    from . import app
    return app


def store():
    return AnswerStore(web().OUT / "answers")


class PrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    question: str = Field(min_length=1, max_length=500)
    ranks: list[Annotated[int, Field(strict=True, ge=1, le=100)]] | None = Field(None, max_length=10)
    mask_terms: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=100)
    masked_overrides: dict[str, str] | None = None


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved: bool = Field(False, strict=True)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_budget: int = Field(strict=True, ge=0, le=2)


class VerifyRequest(GenerateRequest):
    request_budget: int = Field(strict=True, ge=0, le=3)
    max_usd: float = Field(strict=True, ge=0, allow_inf_nan=False)


@router.post("/prepare")
def prepare(req: PrepareRequest):
    owned(discovery._search_path(req.search_id))
    try:
        snapshot = discovery._read(req.search_id)
        prepared = core.prepare(snapshot, req.question, ranks=req.ranks, mask_terms=req.mask_terms,
                                masked_overrides=req.masked_overrides)
    except (UnicodeError, json.JSONDecodeError, TypeError):
        raise ValueError("저장된 검색 기록을 읽을 수 없습니다.") from None
    return store().create(snapshot, prepared)


@router.get("")
def history():
    return store().list()


@router.get("/{answer_id}")
def detail(answer_id: str):
    return store().get(answer_id)


@router.get("/{answer_id}/export")
def export(answer_id: str):
    bundle = store().get(answer_id)
    return Response(json.dumps(bundle, ensure_ascii=False, indent=1, allow_nan=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="answer_{bundle["id"]}.json"',
                             "X-Content-Type-Options": "nosniff"})


def _run(progress, answer_id, stage, prepared, approval):
    try:
        progress("승인한 마스킹 내용으로 초안 생성" if stage == "generate" else "승인한 인용 근거 판정")
        output = (core.generate(prepared, request_budget=approval["request_budget"], progress=progress)
                  if stage == "generate" else core.verify(prepared, request_budget=approval["request_budget"],
                                                         max_usd=approval["max_usd"], progress=progress))
        result = store().finish(answer_id, stage, output)
    except Exception:  # noqa: BLE001 -- raw provider/storage exceptions must not reach the generic job logger.
        try:
            store().finish(answer_id, stage, {"status": "error", "complete": False,
                                             "errors": [{"code": "execution_failed"}], "message": FAILURE})
        except Exception:  # noqa: BLE001
            logger.warning("답변 실패 상태 저장 실패: %s", answer_id)
        raise ValueError(FAILURE) from None
    if result["state"] == "error":
        raise ValueError(FAILURE) from None
    return {"answer_id": answer_id, "state": result["state"]}


def _start(answer_id, stage, req):
    approval = req.model_dump()
    prepared = store().claim(answer_id, stage, approval)
    try:
        job = web().submit("답변 초안 생성" if stage == "generate" else "답변 인용 근거 판정",
                           _run, answer_id, stage, prepared, approval, kind="answer")
        store().job(answer_id, job["job_id"])
    except Exception:  # noqa: BLE001
        try:
            store().finish(answer_id, stage, {"status": "error", "complete": False, "message": FAILURE,
                                             "errors": [{"code": "enqueue_failed"}]})
        except Exception:  # noqa: BLE001
            logger.warning("답변 작업 등록 실패: %s", answer_id)
        raise ValueError(FAILURE) from None
    return {"answer_id": answer_id, **job}


@router.post("/{answer_id}/generate")
def generate(answer_id: str, req: GenerateRequest):
    return _start(answer_id, "generate", req)


@router.post("/{answer_id}/verify")
def verify(answer_id: str, req: VerifyRequest):
    return _start(answer_id, "verify", req)
