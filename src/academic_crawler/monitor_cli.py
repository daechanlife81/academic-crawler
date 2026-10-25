"""저장 조건·사용량을 검토한 뒤 활성화하는 로컬 모니터링 CLI."""

import json
import time
from pathlib import Path

import typer

app = typer.Typer(no_args_is_help=True, help="무료·익명 수집 모니터링과 앱 내 알림")


def _api(method, path, **kwargs):
    from .mcp_server import _api as request
    return request(method, path, **kwargs)


def _json(value):
    typer.echo(json.dumps(value, ensure_ascii=False, indent=1))


@app.command("create")
def create(file: Path, baseline: str | None = typer.Option(None, help="기준으로 삼을 기존 데이터셋 ID")):
    """조건 JSON을 일시정지 상태로 저장한다. 아직 외부 수집을 실행하지 않는다."""
    body = json.loads(file.read_text(encoding="utf-8"))
    if baseline:
        body["baseline_dataset"] = baseline
    _json(_api("POST", "/api/monitors", json=body).json())


@app.command("list")
def list_monitors():
    _json(_api("GET", "/api/monitors").json())


@app.command("show")
def show(mid: str):
    _json(_api("GET", f"/api/monitors/{mid}").json())


@app.command("estimate")
def estimate(mid: str):
    """현재 검색 기간과 1회·반복 실행 사용량 상한. 외부 요청 없음."""
    _json(_api("POST", f"/api/monitors/{mid}/estimate").json())


def _approve(mid, approve_hash, recurring):
    preview = _api("POST", f"/api/monitors/{mid}/estimate").json()
    _json(preview)
    expected = preview["config_hash"] if recurring else preview["input_hash"]
    if approve_hash and approve_hash != expected:
        raise typer.BadParameter("승인 해시가 현재 조건과 다릅니다. 견적을 다시 확인해 주세요.")
    question = ("위 조건·주기·사용량 상한으로 반복 수집을 활성화합니까?" if recurring
                else "위 검색 기간·조건·사용량 상한으로 한 번 수집합니까?")
    if not approve_hash and not typer.confirm(question):
        raise typer.Abort()
    return expected


@app.command("enable")
def enable(mid: str, approve_hash: str | None = None):
    """반복 실행을 승인한다. 웹 서버 또는 명시적 tick이 실행될 때 일정을 확인한다."""
    approved = _approve(mid, approve_hash, True)
    _json(_api("POST", f"/api/monitors/{mid}/enabled", json={
        "enabled": True, "approved": True, "config_hash": approved}).json())


@app.command("disable")
def disable(mid: str):
    """새 자동 실행을 멈춘다. 이미 진행 중인 수집은 기록을 마친다."""
    _json(_api("POST", f"/api/monitors/{mid}/enabled", json={"enabled": False}).json())


@app.command("run")
def run(mid: str, approve_hash: str | None = None):
    """견적 승인 후 한 번 실행한다. 일시정지 상태에서도 사용할 수 있다."""
    approved = _approve(mid, approve_hash, False)
    started = _api("POST", f"/api/monitors/{mid}/run", json={"approved": True, "input_hash": approved}).json()
    while True:
        job = _api("GET", f"/api/jobs/{started['job_id']}").json()
        if job["state"] != "running":
            _json(job)
            if job["state"] == "error" or (job.get("result") or {}).get("status") in ("error", "interrupted"):
                raise typer.Exit(1)
            return
        time.sleep(0.2)


@app.command("history")
def history(mid: str):
    _json(_api("GET", f"/api/monitors/{mid}/runs").json())


@app.command("ack")
def acknowledge(mid: str, run_id: str):
    _json(_api("POST", f"/api/monitors/{mid}/runs/{run_id}/ack").json())


@app.command("export")
def export(mid: str, run_id: str, output: Path):
    """실행 당시 문서·변화·수집 범위 전체를 JSON으로 저장한다."""
    result = _api("GET", f"/api/monitors/{mid}/runs/{run_id}/export")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(result.content)
    typer.echo(str(output.resolve()))


@app.command("tick")
def tick():
    """이미 승인·활성화한 일정 중 실행 시각이 된 것만 한 번 확인한다."""
    from .mcp_server import _client
    _client()
    from .web.app import store
    from .web.monitor import MonitorScheduler
    _json({"completed": MonitorScheduler(store()).tick()})
