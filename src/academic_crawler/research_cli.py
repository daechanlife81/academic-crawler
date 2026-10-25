"""연구 실행 준비·검토·실행과 댓글 수집 CLI. 웹과 같은 API를 사용한다."""
# ruff: noqa: B008 -- Typer declares CLI options in function defaults.

import json
from pathlib import Path

import typer

app = typer.Typer(no_args_is_help=True, help="연구 기록·속성 감성·댓글 수집 (기존 분석 유지)")


def _api(method, path, **kwargs):
    from .mcp_server import _api as request
    return request(method, path, **kwargs)


def _json(value):
    typer.echo(json.dumps(value, ensure_ascii=False, indent=1))


@app.command("prepare")
def prepare(ds: str, version: int | None = None, taxonomy: Path | None = None,
            kind: str = typer.Option("aspect", help="aspect | suggest | snapshot"),
            mask: list[str] = typer.Option([], help="추가로 가릴 단어"),
            masked: Path | None = typer.Option(None, help="문장 ID → █ 추가 마스킹 JSON")):
    """전송 문장과 견적을 저장한다. 아직 외부 호출은 하지 않는다."""
    body = {"version": version, "kind": kind, "taxonomy": json.loads(taxonomy.read_text()) if taxonomy else [],
            "mask_terms": mask, "masked_overrides": json.loads(masked.read_text()) if masked else {}}
    _json(_api("POST", f"/api/datasets/{ds}/research/prepare", json=body).json())


@app.command("suggest")
def suggest(ds: str, version: int | None = None, mask: list[str] = typer.Option([])):
    """자동 속성 제안의 전송 표본을 준비한다. 검토 후 run 명령으로 실행한다."""
    prepare(ds, version, None, "suggest", mask, None)


@app.command("run")
def run(ds: str, run_id: str, approve_hash: str | None = typer.Option(None, help="검토한 input_hash를 명시해 승인"),
        request_budget: int | None = None, max_usd: float | None = None):
    """마스킹된 전송 문장과 예상 사용량을 확인한 뒤 실행한다."""
    saved = _api("GET", f"/api/datasets/{ds}/research/{run_id}").json()
    for s in saved["prepared"].get("sentences", []):
        typer.echo(f"[{s['id']}] {s['masked_text']}")
    est = saved["prepared"]["estimate"]
    _json({"taxonomy": saved["prepared"].get("external_taxonomy", saved["prepared"].get("taxonomy", [])),
           "estimate": est, "input_hash": saved["input_hash"]})
    if approve_hash and approve_hash != saved["input_hash"]:
        raise typer.BadParameter("검토한 input_hash가 현재 준비 내용과 다릅니다.")
    if not approve_hash and not typer.confirm("위 문장·속성 기준의 외부 전송과 예상 사용량을 승인합니까?"):
        raise typer.Abort()
    _json(_api("POST", f"/api/datasets/{ds}/research/{run_id}/run", json={
        "input_hash": saved["input_hash"], "approved": True,
        "request_budget": request_budget if request_budget is not None else est["requests"],
        "max_usd": max_usd if max_usd is not None else est["usd"]}).json())
    # TestClient jobs use threads; persist the result before this CLI process exits.
    import time
    while True:
        current = _api("GET", f"/api/datasets/{ds}/research/{run_id}").json()
        if current["status"] != "running":
            _json(current)
            break
        time.sleep(0.3)


@app.command("list")
def list_runs(ds: str):
    _json(_api("GET", f"/api/datasets/{ds}/research").json())


@app.command("show")
def show(ds: str, run_id: str):
    _json(_api("GET", f"/api/datasets/{ds}/research/{run_id}").json())


@app.command("academic")
def academic(dataset_ids: list[str] = typer.Argument(..., help="비교할 데이터셋 ID 1~5개"),
             output: Path | None = typer.Option(None, "-o", help="json 또는 xlsx 내보내기")):
    """저장된 학술자료의 DOI 중복·인용·공저자·출처를 비교한다. 외부 호출 없음."""
    if output is None:
        _json(_api("POST", "/api/academic/analyze", json={"dataset_ids": dataset_ids}).json())
        return
    fmt = output.suffix.lstrip(".").lower()
    if fmt not in ("json", "xlsx"):
        raise typer.BadParameter("출력 확장자는 json 또는 xlsx여야 합니다.")
    response = _api("GET", "/api/academic/export", params={"dataset_ids": dataset_ids, "fmt": fmt})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(response.content)
    typer.echo(str(output.resolve()))


@app.command("export")
def export(ds: str, run_id: str, output: Path):
    fmt = output.suffix.lstrip(".")
    if fmt not in ("json", "xlsx", "zip"):
        raise typer.BadParameter("출력 확장자는 json, xlsx, zip 중 하나여야 합니다.")
    body = _api("GET", f"/api/datasets/{ds}/research/{run_id}/export", params={"fmt": fmt})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(body.content)
    typer.echo(str(output.resolve()))


@app.command("comments")
def comments(ds: str, video: list[str] = typer.Option([], help="영상 ID (생략하면 처음 10개)"),
             per_video: int = 100, replies: bool = False, request_budget: int = 100,
             estimate_only: bool = typer.Option(False, "--estimate-only")):
    """수집된 영상에서 댓글을 별도 데이터셋으로 가져온다."""
    body = {"video_ids": video or None, "per_video": per_video, "include_replies": replies, "request_budget": request_budget}
    _json(_api("POST", f"/api/datasets/{ds}/youtube-comments/estimate", json=body).json())
    if estimate_only:
        return
    if not typer.confirm("위 상한으로 YouTube 댓글을 수집합니까?"):
        raise typer.Abort()
    job = _api("POST", f"/api/datasets/{ds}/youtube-comments", json=body).json()
    import time
    while True:
        result = _api("GET", f"/api/jobs/{job['job_id']}").json()
        if result["state"] != "running":
            _json(result)
            break
        time.sleep(0.3)


@app.command("import")
def import_data(file: Path, mapping: Path, preset: str = "general", name: str | None = None):
    """열 매핑 JSON으로 리뷰·댓글 파일을 검증하고 가져온다."""
    up = _api("POST", "/api/upload", files={"file": (file.name, file.read_bytes())}).json()
    body = {"upload_id": up["upload_id"], "preset": preset, "mapping": json.loads(mapping.read_text())}
    preview = _api("POST", "/api/upload/preview", json=body).json()
    if preview["errors"]:
        _json(preview)
        raise typer.Exit(1)
    _json(_api("POST", "/api/upload/import", json={**body, "name": name or file.stem}).json())
