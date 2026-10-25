"""Local media import, explicit ASR/OCR jobs and durable owned evidence."""

import hashlib
import logging
import re
import shutil
from html import escape
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..local import media, media_download, models
from .media_store import MediaStore, identity, now, owned, read, status, write


class MediaRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def sanitized(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                # Pydantic's default input echo may include signed source URLs.
                detail = [{k: item[k] for k in ("loc", "msg", "type")} for item in error.errors()]
                raise HTTPException(422, detail=detail) from None
        return sanitized


router = APIRouter(prefix="/api/media", route_class=MediaRoute)
logger = logging.getLogger(__name__)
NOSNIFF = {"X-Content-Type-Options": "nosniff"}
IMPORT_ERROR = "미디어 가져오기·검증에 실패했습니다. 공개 직접 파일 주소, 지원 형식·250MiB·30분 한도와 FFmpeg 설치를 확인하세요."
RUN_ERROR = "미디어 처리에 실패했습니다. 원본 변경 여부, 모델 준비·실행 환경과 파일 형식을 확인한 뒤 새 실행으로 요청하세요."


def web():
    from . import app
    return app


def store():
    return MediaStore(web().OUT / "media")


def _name(value):
    value = value.strip()
    if len(value) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("자료 이름은 제어문자 없이 200자 이하여야 합니다.")
    return value


def _filename(value):
    value = Path((value or "media.bin").replace("\\", "/")).name
    value = re.sub(r"[\x00-\x1f\x7f]", "", value)[:200]
    return value if value not in ("", ".", "..") else "media.bin"


def _progress(callback):
    def report(event):
        # The shared job service accepts strings; core events never become arbitrary summaries.
        stage = event.get("stage") if isinstance(event, dict) else None
        message = {"download": "공개 미디어 파일을 내려받습니다.", "decode": "음성을 로컬 PCM으로 변환합니다.",
                   "transcribe": "로컬 음성 인식을 진행합니다.", "frames": "샘플 프레임의 문자를 인식합니다."}.get(stage)
        if message:
            if stage == "transcribe" and type(event.get("segments")) is int and 0 <= event["segments"] <= 5000:
                message += f" ({event['segments']}구간)"
            if (stage == "frames" and type(event.get("frame")) is int and type(event.get("total")) is int
                    and 1 <= event["frame"] <= event["total"] <= 30):
                message += f" ({event['frame']}/{event['total']})"
            if stage == "download" and type(event.get("bytes")) is int and 0 <= event["bytes"] <= media.MAX_BYTES:
                message += f" ({event['bytes']}바이트)"
            callback(message)
    return report


def _failure(st, media_id, message, run_id=None):
    try:
        if run_id is None:
            st.update(media_id, state="error", message=message, finished=now())
        else:
            st.update_run(media_id, run_id, state="error", message=message, finished=now())
    except Exception:  # noqa: BLE001 -- storage failures must not leak server paths either.
        logger.warning("미디어 실패 상태를 기록하지 못했습니다: %s / %s", media_id, run_id or "-")
    raise ValueError(message) from None


def _import_job(progress, media_id, download_url=None):
    st = store()
    try:
        st.update(media_id, state="probing")
        path = owned(st.directory(media_id) / "source.bin")
        if download_url is not None:
            transport = media_download.download(download_url, path, progress=_progress(progress))
            st.update(media_id, **transport)
        progress("보관한 미디어 형식과 길이를 검증합니다.")
        stamp = identity(path)
        record = st.get(media_id)
        if stamp != {"bytes": record.get("bytes"), "sha256": record.get("sha256")}:
            raise ValueError("source changed")
        probe = media.probe(path)
        if identity(path) != stamp:
            raise ValueError("source changed")
        record = st.update(media_id, **stamp, probe=probe, state="ready", finished=now())
        return {"media_id": media_id, **st.summary(record)}
    except Exception:  # noqa: BLE001 -- sanitize native/transport exceptions before the shared job logger.
        _failure(st, media_id, IMPORT_ERROR)


@router.get("/runtime")
def runtime():
    return {"tools": media.runtime_status(), "install_hint": "FFmpeg(ffmpeg·ffprobe)와 Tesseract 5를 설치하세요. macOS: brew install ffmpeg tesseract"}


@router.post("/upload")
async def upload(file: Annotated[UploadFile, File()], name: Annotated[str, Form(max_length=200)] = ""):
    filename = _filename(file.filename)
    name = _name(name) or _name(Path(filename).stem[:200])
    st = store()
    record = st.create(name, filename)
    media_id = record["id"]
    path = st.directory(media_id)
    size, h = 0, hashlib.sha256()
    try:
        with owned(path / "source.bin").open("xb") as target:
            while chunk := await file.read(64 * 1024):
                size += len(chunk)
                if size > media.MAX_BYTES:
                    raise ValueError("미디어 파일은 최대 250MiB입니다.")
                target.write(chunk)
                h.update(chunk)
        if size == 0:
            raise ValueError("빈 미디어 파일은 가져올 수 없습니다.")
        st.update(media_id, bytes=size, sha256=h.hexdigest())
    except Exception as error:
        try:
            shutil.rmtree(owned(path))
        except OSError:
            raise ValueError("미디어 임시 파일을 정리하지 못했습니다. 디스크 권한을 확인하세요.") from None
        if isinstance(error, ValueError):
            raise error from None
        raise ValueError("미디어 파일을 보관하지 못했습니다. 디스크 여유와 권한을 확인하세요.") from None
    return {"media_id": media_id, **web().submit("미디어 검증", _import_job, media_id, kind="media")}


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2000)
    name: str = Field("", max_length=200)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        return _name(value)


@router.post("/download")
def download(req: DownloadRequest):
    record = store().create(req.name or "다운로드 미디어", "media.bin", source_url=req.url)
    return {"media_id": record["id"], **web().submit("미디어 다운로드·검증", _import_job, record["id"], req.url, kind="media")}


@router.get("")
def media_list():
    return store().list()


@router.get("/{media_id}")
def detail(media_id: str):
    st = store()
    return {**st.summary(st.get(media_id)), "runs": st.runs(media_id),
            "source": f"/api/media/{media_id}/source"}


@router.get("/{media_id}/source")
def source(media_id: str):
    st = store()
    path = st.source(media_id)
    return FileResponse(path, filename=_filename(st.get(media_id)["filename"]),
                        media_type="application/octet-stream", headers=NOSNIFF)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("", max_length=200)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        return _name(value)


class TranscribeRequest(RunRequest):
    language: Literal["auto", "ko", "en"] = "auto"


class FramesRequest(RunRequest):
    max_frames: int = Field(10, strict=True, ge=1, le=30)


def _run_summary(record, result=None):
    summary = status(record)
    if result is not None:
        summary.update({k: result[k] for k in ("dataset", "document_count", "notice", "manifest")})
    return summary


def _recognize(st, media_id, run_id, src, record, progress):
    work = st.run_dir(media_id, run_id)
    snapshot = owned(work / "input.bin")
    created = False
    try:
        # A bounded private copy closes the source-check/inference mutation window.
        with st.source(media_id).open("rb") as source, snapshot.open("xb") as target:
            created = True
            size = 0
            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > media.MAX_BYTES:
                    raise ValueError("source changed")
                target.write(chunk)
        if identity(snapshot) != {"bytes": src["bytes"], "sha256": src["sha256"]}:
            raise ValueError("source changed")
        st.source(media_id)
        config = record["config"]
        call = media.transcribe if record["operation"] == "transcribe" else media.frames
        kwargs = {k: v for k, v in config.items() if k != "name"}
        return call(snapshot, work_dir=work, name=config["name"], media_url=src.get("source_url", ""),
                    progress=_progress(progress), **kwargs)
    finally:
        if created:
            snapshot.unlink(missing_ok=True)


def _run_job(progress, media_id, run_id):
    st = store()
    try:
        record = st.update_run(media_id, run_id, state="running")
        src = st.get(media_id)
        work = st.run_dir(media_id, run_id)
        config = record["config"]
        output = _recognize(st, media_id, run_id, src, record, progress)
        st.source(media_id)
        if output["info"]["media_sha256"] != src["sha256"]:
            raise ValueError("source changed")
        documents = [{**doc, "media_id": media_id, "run_id": run_id} for doc in output["documents"]]
        info = {**output["info"], "media_id": media_id, "run_id": run_id}
        dataset = None
        if documents:
            # Core output is plaintext; Store's HTML cleaner must receive escaped literals.
            rows = [{**doc, **{k: escape(doc[k]) for k in ("title", "content", "abstract_en") if k in doc}}
                    for doc in documents]
            # Dataset summaries are public to ordinary lists; references stay in owned evidence.
            dataset_info = {k: v for k, v in info.items() if k not in ("media_url", "source_url", "final_url")}
            dataset = web().store().create(config["name"], "local", rows, dataset_info)["id"]
        manifest = f"/api/media/{media_id}/runs/{run_id}/export"
        result = {"media_id": media_id, "run_id": run_id, "config": config, "source": src,
                  "documents": documents, "info": info, "notice": output.get("notice", []),
                  "frames": output.get("frames", []), "dataset": dataset,
                  "document_count": len(documents), "manifest": manifest}
        result_path = owned(work / "result.json")
        if result_path.exists():
            raise ValueError("result already exists")
        write(result_path, result)
        state = st.update_run(media_id, run_id, state="done", finished=now(), dataset=dataset,
                              document_count=len(documents), manifest=manifest)
        return _run_summary(state, result)
    except Exception:  # noqa: BLE001 -- sanitize native/model exceptions before the shared job logger.
        _failure(st, media_id, RUN_ERROR, run_id)


def _start(media_id, operation, req):
    st = store()
    record = st.get(media_id)
    st.source(media_id)
    stream = "audio" if operation == "transcribe" else "video"
    if not record["probe"].get(f"has_{stream}"):
        raise ValueError("이 미디어에는 필요한 음성 또는 영상 스트림이 없습니다.")
    key = "whisper" if operation == "transcribe" else "ocr"
    tools = media.runtime_status()
    required = ("ffmpeg", "ffprobe") + (("tesseract",) if operation == "frames" else ())
    if not all(tools[t]["ready"] for t in required):
        raise ValueError("FFmpeg(ffmpeg·ffprobe)와 OCR용 Tesseract 5 설치 상태를 확인하세요.")
    if not models.status(key)["ready"]:
        raise ValueError(f"{key} 모델·실행 환경이 준비되지 않았습니다. 모델 관리에서 파일 준비와 설치 안내를 확인하세요.")
    config = {**req.model_dump(), "name": req.name or record["name"]}
    run = st.create_run(media_id, operation, config)
    started = web().submit("미디어 음성 전사" if operation == "transcribe" else "미디어 프레임 OCR",
                           _run_job, media_id, run["id"], kind="media")
    return {"media_id": media_id, "run_id": run["id"], **started}


@router.post("/{media_id}/transcribe")
def transcribe(media_id: str, req: TranscribeRequest):
    return _start(media_id, "transcribe", req)


@router.post("/{media_id}/frames")
def frames(media_id: str, req: FramesRequest):
    return _start(media_id, "frames", req)


@router.get("/{media_id}/runs/{run_id}")
def run_detail(media_id: str, run_id: str):
    st = store()
    record = st.run(media_id, run_id)
    result = read(st.result_path(media_id, run_id)) if record["state"] == "done" else None
    response = {**_run_summary(record), "result": result, "source": f"/api/media/{media_id}/source"}
    if result:
        response["frame_links"] = [{"index": frame["index"], "url": f"/api/media/{media_id}/runs/{run_id}/frames/{frame['index']}"}
                                   for frame in result["frames"]]
        response["dataset_link"] = f"/#/collects?ds={result['dataset']}" if result["dataset"] else None
    return response


@router.get("/{media_id}/runs/{run_id}/export")
def export(media_id: str, run_id: str):
    return FileResponse(store().result_path(media_id, run_id), filename=f"media_{media_id}_{run_id}.json",
                        media_type="application/json", headers=NOSNIFF)


@router.get("/{media_id}/runs/{run_id}/frames/{frame_index}")
def frame(media_id: str, run_id: str, frame_index: str):
    if not re.fullmatch(r"(?:[1-9]|[12][0-9]|30)", frame_index):
        raise KeyError("프레임 번호는 1~30 정수여야 합니다.")
    st = store()
    result = read(st.result_path(media_id, run_id))
    item = next((row for row in result["frames"] if row["index"] == int(frame_index)), None)
    filename = f"frame-{int(frame_index):03}.png"
    if item is None or item["filename"] != filename:
        raise KeyError("보관한 프레임을 찾을 수 없습니다.")
    path = owned(st.run_dir(media_id, run_id) / filename)
    if identity(path)["sha256"] != item["sha256"]:
        raise ValueError("보관한 프레임이 변경되었습니다.")
    with path.open("rb") as image:
        if image.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("보관한 PNG 프레임이 아닙니다.")
    return FileResponse(path, media_type="image/png", headers=NOSNIFF)
