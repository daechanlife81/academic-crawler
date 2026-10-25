"""웹 화면과 같은 저장소를 쓰는 로컬 문서·자막 탐색 CLI."""

import json
import re
import time
from pathlib import Path
from typing import Annotated, Literal

import typer

app = typer.Typer(no_args_is_help=True, help="로컬 문서 유사도 검색·저장 이력·SRT/WebVTT 가져오기")
MAX_WAIT_SECONDS = 30 * 60


def _api(method, path, **kwargs):
    from .mcp_server import _api as request
    return request(method, path, **kwargs)


def _json(value):
    typer.echo(json.dumps(value, ensure_ascii=False, indent=1))


def _json_output(output):
    if output is not None and output.suffix.lower() != ".json":
        raise typer.BadParameter("검색 결과는 .json 파일로 저장하세요.")


def _save(search_id, output):
    _search_id(search_id)
    response = _api("GET", f"/api/discovery/searches/{search_id}/export")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(response.content)


def _search_id(search_id):
    if not re.fullmatch(r"[0-9a-f]{12}", search_id):
        raise typer.BadParameter("검색 ID는 12자리 소문자 16진수여야 합니다.")


def _wait_job(job_id):
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while time.monotonic() < deadline:
        job = _api("GET", f"/api/jobs/{job_id}").json()
        if job["state"] == "done":
            return job["result"]
        if job["state"] == "error":
            typer.echo(f"작업 {job_id} 실패: {job['message']}", err=True)
            raise typer.Exit(1)
        time.sleep(0.3)
    typer.echo(f"작업 {job_id} 대기 시간이 초과되었습니다. 작업은 취소되지 않았습니다. 작업 상태를 확인하세요.", err=True)
    raise typer.Exit(1)


@app.command("search")
def search(
    datasets: Annotated[list[str], typer.Argument(help="검색할 데이터셋 ID 1~5개")],
    query: Annotated[str, typer.Option("--query")],
    mode: Literal["lsa", "tfidf", "embedding"] = "lsa",
    version: Annotated[int | None, typer.Option(min=1, help="데이터셋 하나를 고른 경우의 정제 버전")] = None,
    limit: Annotated[int, typer.Option(min=1, max=100)] = 20,
    output: Annotated[Path | None, typer.Option("-o", help="전체 검색 스냅샷 .json")] = None,
):
    _json_output(output)
    if version is not None and len(datasets) != 1:
        raise typer.BadParameter("--version은 데이터셋 하나를 고른 경우에만 지정할 수 있습니다.")
    body = {
        "selections": [{"dataset": ds, "version": version} for ds in datasets],
        "query": query, "limit": limit}
    if mode == "embedding":
        started = _api("POST", "/api/discovery/embedding-search", json=body).json()
        result = _wait_job(started["job_id"])
    else:
        result = _api("POST", "/api/discovery/search", json={**body, "mode": mode}).json()
    if output is not None:
        _save(result["id"], output)
    _json(result)


@app.command("models")
def model_status(key: Annotated[Literal["e5", "whisper"] | None, typer.Argument()] = None):
    """로컬 모델·실행 환경 상태를 조회한다. 다운로드하지 않는다."""
    _json(_api("GET", "/api/models", params={"key": key} if key else {}).json())


@app.command("setup-model")
def setup_model(key: Literal["e5", "whisper"]):
    """알려진 무료 모델을 한 번 다운로드한다. 이후 추론은 로컬에서 실행한다."""
    _json(_wait_job(_api("POST", f"/api/models/{key}/setup").json()["job_id"]))


@app.command("history")
def history():
    _json(_api("GET", "/api/discovery/searches").json())


@app.command("show")
def show(search_id: str):
    _search_id(search_id)
    _json(_api("GET", f"/api/discovery/searches/{search_id}").json())


@app.command("export")
def export(search_id: str, output: Path):
    """검색 당시 원문·설정·결과 전체를 JSON으로 저장한다."""
    _json_output(output)
    _save(search_id, output)
    _json({"path": str(output.resolve())})


@app.command("subtitles")
def subtitles(file: Path, name: str = "", media_url: str = "", preview_only: bool = False):
    """자막을 미리 보고 별도 로컬 데이터셋으로 가져온다. 미디어를 다운로드하지 않는다."""
    if file.suffix.lower() not in (".srt", ".vtt"):
        raise typer.BadParameter("SRT 또는 WebVTT(.srt/.vtt) 파일만 지원합니다.")
    if not file.is_file():
        raise typer.BadParameter("자막 파일을 찾을 수 없습니다.")
    with file.open("rb") as source:
        data = source.read(2 * 1024 * 1024 + 1)
    preview = _api("POST", "/api/discovery/subtitles/preview", files={"file": (file.name, data)}).json()
    _json(preview)
    if not preview_only:
        _json(_api("POST", "/api/discovery/subtitles/import", json={
            "upload_id": preview["upload_id"], "name": name, "media_url": media_url}).json())
