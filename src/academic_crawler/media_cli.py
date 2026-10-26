"""Persistent-web-server media commands; long jobs never belong to this process."""

import re
from pathlib import Path
from typing import Literal

import typer

from .discovery_cli import (
    DEFAULT_SERVER,
    _job_api,
    _json,
    _wait_job,
)
from .local.media import MAX_BYTES

app = typer.Typer(no_args_is_help=True, help="미디어 전사·프레임 OCR (실행 중인 acrawl web 서버 필요)")


def _id(value):
    if not re.fullmatch(r"[0-9a-f]{12}", value):
        raise typer.BadParameter("미디어·실행 ID는 12자리 소문자 16진수여야 합니다.")


def request(method, path, server, **kwargs):
    return _job_api(method, "/api/media" + path, server=server, **kwargs)


def complete(response, server):
    started = response.json()
    _json(started)
    _json(_wait_job(started["job_id"], server))


@app.command("list")
def media_list(server: str = DEFAULT_SERVER):
    _json(request("GET", "", server).json())


@app.command("show")
def show(media_id: str, server: str = DEFAULT_SERVER):
    _id(media_id)
    _json(request("GET", f"/{media_id}", server).json())


@app.command("upload")
def upload(file: Path, name: str = "", server: str = DEFAULT_SERVER):
    """최대 250MiB 로컬 파일을 스트리밍으로 서버에 보관하고 검증한다."""
    if not file.is_file() or not 0 < file.stat().st_size <= MAX_BYTES:
        raise typer.BadParameter("비어 있지 않은 250MiB 이하 파일을 선택하세요.")
    with file.open("rb") as source:
        complete(request("POST", "/upload", server, files={"file": (file.name, source)}, data={"name": name}, timeout=300), server)


@app.command("download")
def download(url: str, name: str = "", server: str = DEFAULT_SERVER):
    """공개 직접 미디어 파일만 지원한다 (로그인·사이트 추출 없음)."""
    complete(request("POST", "/download", server, json={"url": url, "name": name}), server)


@app.command("transcribe")
def transcribe(media_id: str, language: Literal["auto", "ko", "en"] = "auto", name: str = "", server: str = DEFAULT_SERVER):
    """서버에 명시적으로 준비한 Whisper 모델로 최대 30분 음성을 전사한다."""
    _id(media_id)
    complete(request("POST", f"/{media_id}/transcribe", server, json={"language": language, "name": name}), server)


@app.command("frames")
def frames(media_id: str, max_frames: int = typer.Option(10, min=1, max=30), name: str = "", server: str = DEFAULT_SERVER):
    """준비된 OCR 모델로 균등 샘플 프레임의 문자만 인식한다. 장면·사람 판정 없음."""
    _id(media_id)
    complete(request("POST", f"/{media_id}/frames", server, json={"max_frames": max_frames, "name": name}), server)


@app.command("run")
def run(media_id: str, run_id: str, server: str = DEFAULT_SERVER):
    _id(media_id)
    _id(run_id)
    _json(request("GET", f"/{media_id}/runs/{run_id}", server).json())


@app.command("export")
def export(media_id: str, run_id: str, output: Path, server: str = DEFAULT_SERVER):
    """완료 당시 원문·설정·근거 전체를 JSON으로 저장한다."""
    _id(media_id)
    _id(run_id)
    if output.suffix.lower() != ".json":
        raise typer.BadParameter("실행 결과는 .json 파일로 저장하세요.")
    response = request("GET", f"/{media_id}/runs/{run_id}/export", server)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(response.content)
    _json({"path": str(output.resolve())})
