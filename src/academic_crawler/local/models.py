"""명시적으로 준비하는 고정 리비전 로컬 모델. 상태 조회에는 네트워크가 없다."""

import logging
import os
from importlib import metadata
from pathlib import Path

from academic_crawler.fileio import locked

MODEL_SPECS = {
    "e5": {
        "title": "Multilingual E5 small",
        "repo": "intfloat/multilingual-e5-small",
        "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
        "files": ("config.json", "model.safetensors", "sentencepiece.bpe.model",
                  "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json"),
        "download_bytes": 500_000_000,
        "distributions": ("torch", "transformers", "tokenizers"),
    },
    "whisper": {
        "title": "Faster Whisper large v3 turbo",
        "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "revision": "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
        "files": ("config.json", "model.bin", "preprocessor_config.json",
                  "tokenizer.json", "vocabulary.json"),
        "download_bytes": 1_650_000_000,
        "distributions": ("faster-whisper",),
    },
}
INSTALL_HINT = "uv sync --extra research-ai"
_LOG = logging.getLogger(__name__)


def _spec(key):
    if not isinstance(key, str) or key not in MODEL_SPECS:
        raise ValueError("model: e5/whisper 중 하나여야 합니다.")
    return MODEL_SPECS[key]


def _cache_root():
    hub = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if hub:
        return Path(hub).expanduser()
    home = os.environ.get("HF_HOME")
    if not home:
        home = str(Path(os.environ.get("XDG_CACHE_HOME", "~/.cache")).expanduser() / "huggingface")
    return Path(home).expanduser() / "hub"


def _snapshot(key):
    spec = _spec(key)
    snapshot = _cache_root() / ("models--" + spec["repo"].replace("/", "--")) / "snapshots" / spec["revision"]
    try:
        # HF snapshots normally link each known artifact to a shared blob.
        if all((snapshot / name).is_file() and (snapshot / name).stat().st_size > 0 for name in spec["files"]):
            return snapshot
    except OSError:
        pass
    return None


def status(key=None):
    """한 모델의 공개 상태 또는 레지스트리 순서의 전체 상태 목록."""
    if key is None:
        return [status(name) for name in MODEL_SPECS]
    spec = _spec(key)
    versions = {}
    for distribution in spec["distributions"]:
        try:
            versions[distribution] = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            versions[distribution] = None
    model_ready = _snapshot(key) is not None
    runtime_ready = all(versions.values())
    return {"key": key, "title": spec["title"], "repo": spec["repo"], "revision": spec["revision"],
            "download_bytes": spec["download_bytes"], "model_ready": model_ready,
            "runtime_ready": runtime_ready, "ready": model_ready and runtime_ready,
            "runtime_versions": versions, "install_hint": INSTALL_HINT,
            "notice": ["파일 준비는 명시적 요청에서만 실행하며 상태 조회와 추론은 다운로드하지 않습니다.",
                       "다운로드 크기는 대략적인 값입니다. 모델 파일은 별도 삭제 전까지 디스크에 남습니다."]}


def path(key):
    """내부 추론용 고정 스냅샷. 이 함수는 모델을 내려받지 않는다."""
    snapshot = _snapshot(key)
    if snapshot is None:
        raise ValueError(f"{key} 모델 파일이 없거나 불완전합니다. 모델 관리에서 먼저 준비하세요.")
    return snapshot


def setup(key):
    """사용자가 요청했을 때만 허용된 데이터 파일을 고정 리비전으로 준비한다."""
    spec = _spec(key)
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        raise ValueError(f"모델 준비 도구가 없습니다. {INSTALL_HINT}로 설치하세요.") from None
    try:
        with locked(_cache_root() / f".acrawl-{key}.lock"):
            if _snapshot(key) is None:
                snapshot_download(repo_id=spec["repo"], revision=spec["revision"], token=False,
                                  allow_patterns=list(spec["files"]), cache_dir=str(_cache_root()))
            if _snapshot(key) is None:
                raise ValueError("incomplete")
    except Exception:  # noqa: BLE001 -- provisioning libraries may expose URLs, paths or secrets.
        _LOG.warning("local model setup failed: %s", key)
        raise ValueError(f"{key} 모델 준비에 실패했습니다. 네트워크·저장 권한·디스크 여유를 확인하고 다시 준비하세요.") from None
    return status(key)
