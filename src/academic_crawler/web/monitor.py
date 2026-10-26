"""저장된 무료 수집 조건과 로컬 알림. 웹 서버 수명 동안만 일정을 확인한다."""

import logging
import threading
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..local.monitoring import MonitorSpec, collect, estimate
from .monitor_store import MonitorStore
from .research_store import digest

log = logging.getLogger(__name__)
router = APIRouter()
ID = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]


def web():
    from . import app
    return app


def records():
    return MonitorStore(web().store())


class MonitorCreate(MonitorSpec):
    baseline_dataset: ID | None = None


class EnableRequest(BaseModel):
    enabled: bool
    approved: bool = False
    config_hash: str = ""


class RunRequest(BaseModel):
    approved: bool = False
    input_hash: str = ""


def preview(ms, mid, *, now=None):
    meta = ms.get(mid)
    usage = estimate(meta["config"], now=now)
    return {**usage, "config_hash": meta["config_hash"],
            "input_hash": digest({"config_hash": meta["config_hash"], "window": usage["window"]})}


@router.post("/api/monitors/estimate")
def estimate_conditions(req: MonitorSpec):
    return estimate(req)


@router.get("/api/monitors")
def monitor_list():
    scheduler = getattr(web().app.state, "monitor_scheduler", None)
    return {"monitors": records().list(), "scheduler": {
        "running": bool(scheduler and scheduler.is_running), "poll_seconds": MonitorScheduler.POLL_SECONDS,
        "notice": "웹 서버가 실행 중일 때 확인합니다. 놓친 일정은 한 번으로 합칩니다."}}


@router.post("/api/monitors")
def monitor_create(req: MonitorCreate):
    spec = MonitorSpec.model_validate(req.model_dump(exclude={"baseline_dataset"}))
    baseline = None
    if req.baseline_dataset:
        st = web().store()
        st.get(req.baseline_dataset)
        baseline = {"dataset": req.baseline_dataset, "documents": st.docs(req.baseline_dataset, with_provenance=True)}
    return records().create(spec, baseline=baseline)


@router.get("/api/monitors/{mid}")
def monitor_detail(mid: ID):
    return records().get(mid)


@router.post("/api/monitors/{mid}/estimate")
def monitor_estimate(mid: ID):
    return preview(records(), mid)


@router.post("/api/monitors/{mid}/enabled")
def monitor_enable(mid: ID, req: EnableRequest):
    ms = records()
    if req.enabled:
        meta = ms.get(mid)
        if not req.approved or req.config_hash != meta["config_hash"]:
            raise ValueError("반복 실행 조건·사용량을 확인하고 현재 config_hash로 승인해 주세요.")
    return ms.set_enabled(mid, req.enabled)


def _manual_job(progress, ms, mid, approved_at):
    result = ms.run(mid, lambda spec, now: collect(spec, now=approved_at, progress=progress), manual=True)
    if result is None:
        raise ValueError("이미 실행 중인 모니터링입니다. 기존 실행 결과를 확인해 주세요.")
    return {"monitor": mid, "run_id": result["id"], "status": result["status"], "stats": result["stats"],
            "dataset": result.get("dataset")}


@router.post("/api/monitors/{mid}/run")
def monitor_run(mid: ID, req: RunRequest):
    ms = records()
    approved_at = datetime.now(UTC)
    current = preview(ms, mid, now=approved_at)
    if not req.approved or req.input_hash != current["input_hash"]:
        raise ValueError("현재 검색 기간·조건·사용량을 확인하고 input_hash로 승인해 주세요.")
    meta = ms.get(mid)
    return web().submit(meta["config"]["name"], _manual_job, ms, mid, approved_at, kind="monitor")


@router.get("/api/monitors/{mid}/runs")
def monitor_history(mid: ID):
    return {"runs": records().runs(mid)}


@router.get("/api/monitors/{mid}/runs/{rid}")
def monitor_result(mid: ID, rid: ID, page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=100)):
    run = records().get_run(mid, rid)
    changes = run.get("changes", [])
    return {**{k: v for k, v in run.items() if k not in ("documents", "changes")},
            "changes": changes[(page - 1) * size:page * size], "total_changes": len(changes)}


@router.post("/api/monitors/{mid}/runs/{rid}/ack")
def monitor_acknowledge(mid: ID, rid: ID):
    records().acknowledge(mid, rid)
    return {"acknowledged": True}


@router.get("/api/monitors/{mid}/runs/{rid}/export")
def monitor_export(mid: ID, rid: ID):
    import json
    body = json.dumps(records().get_run(mid, rid), ensure_ascii=False, indent=1, allow_nan=False).encode()
    return Response(body, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="monitor-{mid}-{rid}.json"'})


class MonitorScheduler:
    """한 스레드에서 차례로 실행한다. 프로세스 간 중복은 MonitorStore의 실행 잠금으로 막는다."""

    POLL_SECONDS = 30

    def __init__(self, store, collector=None):
        self.records = MonitorStore(store)
        self.collector = collector if collector is not None else collect
        self.stop_event = threading.Event()
        self.thread = None

    @property
    def is_running(self):
        return bool(self.thread and self.thread.is_alive() and not self.stop_event.is_set())

    def tick(self, *, now=None):
        current = now or datetime.now(UTC)
        completed = []
        for meta in self.records.list():
            if self.stop_event.is_set():
                break
            if not meta.get("active_run"):
                if not meta.get("enabled") or not meta.get("next_run"):
                    continue
                if datetime.fromisoformat(meta["next_run"]) > current:
                    continue
            try:
                result = self.records.run(meta["id"], self.collector, now=now)
                if result is not None:
                    completed.append({"monitor": meta["id"], "run_id": result["id"], "status": result["status"]})
            except Exception as exc:  # noqa: BLE001 -- Keep other schedules available without exposing exception text.
                # Exception text can contain remote URLs or credentials.
                log.warning("모니터링 실행 기록 오류: %s", type(exc).__name__)
        return completed

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 -- Background lifecycle boundary; retry only the local scan.
                log.warning("모니터링 일정 확인 오류: %s", type(exc).__name__)
            self.stop_event.wait(self.POLL_SECONDS)

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="acrawl-monitors", daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
