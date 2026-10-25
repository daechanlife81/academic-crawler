"""다운로드 없는 모델 상태와 명시적 준비 작업."""

from typing import Literal

from fastapi import APIRouter

from ..local import models

ModelKey = Literal["e5", "whisper", "ocr"]

router = APIRouter(prefix="/api/models")


def web():
    from . import app
    return app


@router.get("")
def model_status(key: ModelKey | None = None):
    return models.status(key)


def _setup_job(progress, key):
    progress(f"{key} 모델의 고정 파일을 준비합니다. 최초 실행은 무료 다운로드가 필요합니다.")
    try:
        return models.setup(key)
    except Exception:  # noqa: BLE001 -- provisioning failures must not expose paths or credentials.
        raise ValueError(f"{key} 모델 준비에 실패했습니다. 네트워크·디스크 여유와 {models.INSTALL_HINT} 설치를 확인하세요.") from None


@router.post("/{key}/setup")
def setup_model(key: str):
    if key not in models.MODEL_SPECS:
        raise ValueError("model: e5/whisper/ocr 중 하나여야 합니다.")
    return web().submit(f"{key} 모델 준비", _setup_job, key, kind="model")
