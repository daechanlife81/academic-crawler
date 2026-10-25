import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from academic_crawler import mcp_server, monitor_cli
from academic_crawler.web import app as web
from academic_crawler.web import monitor as mon

SPEC = {"name": "웰빙 관측", "keyword": "wellbeing", "sources": ["google:news"], "limit": 10}
NOW = datetime(2026, 10, 25, 3, tzinfo=UTC)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
    monkeypatch.setattr(web, "JOBS", {})
    client = TestClient(web.app)
    monkeypatch.setattr(mcp_server, "_client", lambda: client)
    return client


def observed(content="본문", complete=None):
    return {"docs": [{"source": "google:news", "title": "원문", "content": content, "url": "https://example.org/1", "date": "2026-10-25"}],
            "complete": complete, "channels": [{"source": "google:news", "returned": 1, "complete": complete, "reason": "coverage_unknown"}],
            "scope": "모의 관측"}


def wait(api, job_id):
    for _ in range(500):
        job = api.get(f"/api/jobs/{job_id}").json()
        if job["state"] != "running":
            assert job["state"] == "done", job
            return job["result"]
        time.sleep(0.01)
    raise AssertionError("job timeout")


def create(api, **values):
    response = api.post("/api/monitors", json={**SPEC, **values})
    assert response.status_code == 200, response.text
    return response.json()


def run(api, mid):
    estimate = api.post(f"/api/monitors/{mid}/estimate").json()
    started = api.post(f"/api/monitors/{mid}/run", json={"approved": True, "input_hash": estimate["input_hash"]})
    assert started.status_code == 200, started.text
    return wait(api, started.json()["job_id"])


def test_creation_and_estimates_are_paused_and_network_free(api, monkeypatch):
    called = []
    monkeypatch.setattr(mon, "collect", lambda *a, **k: called.append(1))
    made = create(api)
    assert not made["enabled"] and made["next_run"] is None and not called
    estimate = api.post(f"/api/monitors/{made['id']}/estimate").json()
    assert estimate["calls_upper_bound"] == 1 and estimate["serper_credits"] == 0
    assert estimate["input_hash"] and estimate["config_hash"] == made["config_hash"]
    assert not api.get("/api/monitors").json()["scheduler"]["running"]
    for bad in ({"sources": ["google:web"]}, {"sources": ["google:facebook"]}, {"use_api_key": True}, {"interval_hours": 0}, {"keyword": " "}):
        assert api.post("/api/monitors", json={**SPEC, **bad}).status_code == 422
    assert not called


def test_activation_and_manual_execution_require_matching_preview(api, monkeypatch):
    called = []
    monkeypatch.setattr(mon, "collect", lambda *a, **k: called.append(1) or observed())
    made = create(api); mid = made["id"]
    assert api.post(f"/api/monitors/{mid}/enabled", json={"enabled": True}).status_code == 400
    assert api.post(f"/api/monitors/{mid}/run", json={"approved": True, "input_hash": "stale"}).status_code == 400
    assert not web.JOBS and not called
    approved = api.post(f"/api/monitors/{mid}/enabled", json={"enabled": True, "approved": True, "config_hash": made["config_hash"]})
    assert approved.status_code == 200 and approved.json()["enabled"]
    assert api.post(f"/api/monitors/{mid}/enabled", json={"enabled": False}).json()["enabled"] is False
    result = run(api, mid)
    assert called == [1] and result["stats"]["new"] == 1


def test_changes_alert_ack_export_and_original_data_preservation(api, monkeypatch):
    original = web.store().create("원래 데이터", "local", observed()["docs"])["id"]
    baseline = web.store().docs(original)
    made = create(api, baseline_dataset=original); mid = made["id"]
    monkeypatch.setattr(mon, "collect", lambda *a, **k: observed())
    unchanged = run(api, mid)
    assert unchanged["stats"]["new"] == 0 and unchanged["dataset"] is None
    monkeypatch.setattr(mon, "collect", lambda *a, **k: observed("변경된 본문"))
    changed = run(api, mid)
    assert changed["stats"]["updated"] == 1 and changed["dataset"] != original
    assert web.store().docs(original) == baseline
    base = f"/api/monitors/{mid}/runs/{changed['run_id']}"
    detail = api.get(base).json()
    assert detail["changes"][0]["kind"] == "updated" and detail["total_changes"] == 1
    assert "documents" not in detail and detail["alert"]
    exported = api.get(base + "/export").json()
    assert exported["documents"][0]["content"] == "변경된 본문"
    assert exported["config_hash"] == made["config_hash"]
    assert api.get(f"/api/monitors/{mid}").json()["unread_alerts"] == 1
    assert api.post(base + "/ack").json()["acknowledged"]
    assert api.get(f"/api/monitors/{mid}").json()["unread_alerts"] == 0
    assert api.get(base).json()["acknowledged"]


def test_history_pagination_and_safe_path_validation(api, monkeypatch):
    monkeypatch.setattr(mon, "collect", lambda *a, **k: {**observed(), "docs": [
        {**observed()["docs"][0], "url": f"https://example.org/{i}"} for i in range(5)]})
    mid = create(api)["id"]
    result = run(api, mid)
    base = f"/api/monitors/{mid}/runs/{result['run_id']}"
    part = api.get(base, params={"page": 2, "size": 2}).json()
    assert len(part["changes"]) == 2 and part["total_changes"] == 5
    assert len(api.get(f"/api/monitors/{mid}/runs").json()["runs"]) == 1
    assert api.get("/api/monitors/bad").status_code == 422
    assert api.get(base, params={"size": 101}).status_code == 422


def test_scheduler_due_coalescing_and_lock_sharing(api):
    ms = mon.records()
    made = ms.create(SPEC, now=NOW)
    ms.set_enabled(made["id"], True, now=NOW - timedelta(days=3))
    calls = []
    scheduler = mon.MonitorScheduler(web.store(), collector=lambda spec, **k: calls.append(spec) or observed())
    result = scheduler.tick(now=NOW)
    assert len(result) == len(calls) == 1
    assert scheduler.tick(now=NOW) == [] and len(calls) == 1
    assert datetime.fromisoformat(ms.get(made["id"])["next_run"]) == NOW + timedelta(hours=24)
    paused = ms.create({**SPEC, "name": "paused"}, now=NOW)
    assert paused["id"] not in {r["monitor"] for r in scheduler.tick(now=NOW)}


def test_manual_job_keeps_approved_window_when_queue_crosses_midnight(api, monkeypatch):
    class Clock:
        value = NOW
        @classmethod
        def now(cls, tz):
            return cls.value
    monkeypatch.setattr(mon, "datetime", Clock)
    saved = create(api); mid = saved["id"]
    preview = mon.preview(mon.records(), mid, now=NOW)
    pending = []
    monkeypatch.setattr(web, "submit", lambda title, fn, *args, **kw: pending.append((fn, args)) or {"job_id": "queued"})
    observed_dates = []
    def collector(spec, *, now, **kwargs):
        observed_dates.append(now.date())
        return {**observed(), "window": {"start": (now - timedelta(days=6)).date().isoformat(), "end": now.date().isoformat()}}
    monkeypatch.setattr(mon, "collect", collector)
    started = api.post(f"/api/monitors/{mid}/run", json={"approved": True, "input_hash": preview["input_hash"]})
    assert started.status_code == 200
    Clock.value = NOW + timedelta(days=1)
    fn, args = pending[0]
    completed = fn(lambda message: None, *args)
    assert observed_dates == [NOW.date()]
    assert mon.records().get_run(mid, completed["run_id"])["window"] == preview["window"]


def test_scheduler_recovers_stale_active_even_when_disabled(api):
    ms = mon.records(); made = ms.create(SPEC, now=NOW)
    path = ms._dir(made["id"]) / "meta.json"
    meta = json.loads(path.read_text()); meta["active_run"] = {"id": "a" * 12, "started": NOW.isoformat(), "manual": True}
    path.write_text(json.dumps(meta))
    calls = []
    scheduler = mon.MonitorScheduler(web.store(), collector=lambda *a, **k: calls.append(1))
    recovered = scheduler.tick(now=NOW)
    assert recovered[0]["status"] == "interrupted" and not calls
    assert not ms.get(made["id"])["enabled"]


def test_scheduler_lifecycle_stops_without_waiting_for_next_poll(api):
    completed = threading.Event()
    scheduler = mon.MonitorScheduler(web.store(), collector=lambda *a, **k: None)
    scheduler.tick = lambda: completed.set()
    scheduler.start()
    assert completed.wait(2) and scheduler.is_running
    scheduler.stop()
    assert not scheduler.is_running and not scheduler.thread.is_alive()


def test_cli_mcp_read_create_estimate_and_approval(api, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(mon, "collect", lambda *a, **k: calls.append(1) or observed())
    runner = CliRunner()
    file = tmp_path / "monitor.json"; file.write_text(json.dumps(SPEC))
    created = runner.invoke(monitor_cli.app, ["create", str(file)])
    assert created.exit_code == 0, created.output
    made = json.loads(created.output); mid = made["id"]
    assert not calls and mcp_server.acrawl_monitors()["monitors"][0]["id"] == mid
    assert mcp_server.acrawl_monitor_estimate(SPEC)["calls_upper_bound"] == 1
    assert mcp_server.acrawl_monitor_create({**SPEC, "name": "MCP"})["enabled"] is False
    declined = runner.invoke(monitor_cli.app, ["run", mid], input="n\n")
    assert declined.exit_code == 1 and not calls
    preview = api.post(f"/api/monitors/{mid}/estimate").json()
    result = runner.invoke(monitor_cli.app, ["run", mid, "--approve-hash", preview["input_hash"]])
    assert result.exit_code == 0, result.output
    history = mcp_server.acrawl_monitors(mid)["runs"]
    assert history[0]["stats"]["new"] == 1
    output = tmp_path / "run.json"
    exported = runner.invoke(monitor_cli.app, ["export", mid, history[0]["id"], str(output)])
    assert exported.exit_code == 0 and json.loads(output.read_text())["documents"]
    assert runner.invoke(monitor_cli.app, ["list"]).exit_code == 0
