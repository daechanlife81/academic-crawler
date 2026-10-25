import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event

import pytest

from academic_crawler.local.monitoring import MonitorSpec, fingerprint
from academic_crawler.web import monitor_store
from academic_crawler.web.monitor_store import MonitorStore
from academic_crawler.web.store import Store

NOW = datetime(2026, 10, 25, 5, tzinfo=UTC)
SPEC = {"name": "관측", "keyword": "건강"}


def document(number=1, **kwargs):
    return {"source": "google:news", "title": f"문서{number}", "content": "본문", "url": f"https://example.org/{number}", **kwargs}


def collected(docs, complete=None, reason="coverage_unknown"):
    return {"docs": docs, "channels": [{"source": "google:news", "returned": len(docs), "complete": complete, "reason": reason}],
            "complete": complete, "window": {"start": "2026-10-19", "end": "2026-10-25"}, "scope": "bounded"}


@pytest.fixture
def stores(tmp_path):
    store = Store(tmp_path / "datasets")
    return store, MonitorStore(store)


def test_create_paused_and_baseline_survives_original_dataset_deletion(stores):
    store, monitors = stores
    baseline = store.create("기준", "local", [document()])
    meta = monitors.create(SPEC, baseline={"dataset": baseline["id"], "documents": store.docs(baseline["id"])}, now=NOW)
    assert not meta["enabled"] and meta["next_run"] is meta["active_run"] is None
    assert meta["baseline"] == {"dataset": baseline["id"], "count": 1} and meta["unread_alerts"] == 0
    store.delete(baseline["id"])
    result = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    assert result["stats"] == {"observed": 1, "new": 0, "updated": 0, "unchanged": 1}
    assert result["dataset"] is None


@pytest.mark.parametrize("fields", [{"doi": "10.1234/abc"}, {}])
def test_existing_kci_store_baseline_matches_recollection_and_keeps_raw_id(stores, fields):
    store, monitors = stores
    original = document(id="ART123", source="kci:article", **fields)
    baseline = store.create("KCI 기준", "academic", [original])
    saved = store.docs(baseline["id"])
    assert "id" not in saved[0]
    meta = monitors.create({**SPEC, "kind": "academic", "provider": "kci"},
                           baseline={"dataset": baseline["id"], "documents": saved}, now=NOW)
    result = monitors.run(meta["id"], lambda *a, **kw: collected([original]), manual=True, now=NOW)
    assert result["stats"] == {"observed": 1, "new": 0, "updated": 0, "unchanged": 1}
    assert result["dataset"] is None and not result["alert"]
    assert result["documents"][0]["id"] == "ART123"
    updated = monitors.run(meta["id"], lambda *a, **kw: collected([{**original, "content": "바뀜"}]), manual=True, now=NOW)
    assert updated["stats"]["updated"] == 1
    different_source = monitors.run(meta["id"], lambda *a, **kw: collected([{**original, "source": "other"}]), manual=True, now=NOW)
    assert different_source["stats"]["new"] == 1


def test_id_only_kci_store_baseline_matches_recollection(stores):
    store, monitors = stores
    original = {"id": "ART123", "source": "kci:article", "title": "식별자만 있는 논문", "content": "초록"}
    baseline = store.create("KCI 기준", "academic", [original])
    saved = store.docs(baseline["id"])
    assert "id" not in saved[0] and not saved[0].get("doi") and not saved[0]["url"]
    meta = monitors.create({**SPEC, "kind": "academic", "provider": "kci"},
                           baseline={"dataset": baseline["id"], "documents": saved}, now=NOW)
    result = monitors.run(meta["id"], lambda *a, **kw: collected([original]), manual=True, now=NOW)
    assert result["stats"] == {"observed": 1, "new": 0, "updated": 0, "unchanged": 1}
    assert result["dataset"] is None and not result["alert"]
    assert result["documents"][0]["id"] == "ART123"


def test_new_repeat_updated_dedup_and_absence_is_never_deletion(stores):
    store, monitors = stores
    meta = monitors.create({**SPEC, "alert_threshold": 2}, now=NOW)
    mid = meta["id"]
    run = lambda docs: monitors.run(mid, lambda *a, **kw: collected(docs), manual=True, now=NOW)
    first = run([document(), document(), document(2, source="naver:news")])
    assert first["stats"] == {"observed": 2, "new": 2, "updated": 0, "unchanged": 0}
    assert first["alert"] and len(store.docs(first["dataset"])) == 2
    assert run([document()])["stats"] == {"observed": 1, "new": 0, "updated": 0, "unchanged": 1}
    changed = run([document(content="수정")])
    assert changed["stats"]["updated"] == 1 and changed["alert"]
    assert changed["changes"][0]["previous_fingerprint"] == fingerprint(document())
    assert run([document(content="수정")])["stats"]["unchanged"] == 1
    assert run([])["changes"] == []
    assert run([document(2, source="naver:news")])["stats"]["new"] == 0
    assert len(store.list()) == 2


def test_normalized_snapshots_keep_original_numbers_and_metadata(stores):
    store, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    original = document(no=50, title="<b>새</b>", cited_by_count=0, is_oa=False, platform_id="id")
    result = monitors.run(meta["id"], lambda *a, **kw: collected([original]), manual=True, now=NOW)
    assert result["documents"][0]["no"] == result["changes"][0]["document"]["no"] == 50
    assert result["documents"][0]["title"] == "새"
    ds = store.docs(result["dataset"])
    assert ds[0]["no"] == 1 and ds[0]["cited_by_count"] == 0 and ds[0]["is_oa"] is False
    assert store.get(result["dataset"])["info"]["run_id"] == result["id"]
    repeated = monitors.run(meta["id"], lambda *a, **kw: collected([{**original, "no": 1, "title": "새"}]), manual=True, now=NOW)
    assert repeated["stats"]["unchanged"] == 1 and not repeated["dataset"]


def test_history_restart_ack_and_immutable_results(stores):
    store, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    result = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    path = monitors.root / meta["id"] / "runs" / f"{result['id']}.json"
    original = path.read_bytes()
    result["documents"][0]["title"] = "외부 수정"
    meta["config"]["keyword"] = "외부 수정"
    second = MonitorStore(store)
    assert second.get(meta["id"])["config"]["keyword"] == SPEC["keyword"]
    assert second.get_run(meta["id"], result["id"])["documents"][0]["title"] == "문서1"
    assert second.list()[0]["unread_alerts"] == 1
    ack = second.acknowledge(meta["id"], result["id"], now=NOW + timedelta(hours=1))
    assert ack["acknowledged"] and path.read_bytes() == original
    assert second.runs(meta["id"])[0]["acknowledged"] and second.get(meta["id"])["unread_alerts"] == 0
    assert second.acknowledge(meta["id"], result["id"], now=NOW + timedelta(hours=2))["acknowledged_at"] == ack["acknowledged_at"]


def test_collector_cannot_mutate_saved_config_or_run_snapshot(stores):
    _, monitors = stores
    meta = monitors.create(SPEC, now=NOW)

    def collector(spec, **kw):
        spec.keyword = "변경"
        spec.sources.append("naver:news")
        return collected([])

    result = monitors.run(meta["id"], collector, manual=True, now=NOW)
    assert result["config"] == meta["config"] and result["config_hash"] == meta["config_hash"]


def test_paused_due_schedule_and_coalesced_next_time(stores):
    _, monitors = stores
    meta = monitors.create({**SPEC, "interval_hours": 5}, now=NOW)
    calls = []
    collector = lambda spec, **kw: calls.append((spec, kw)) or collected([])
    assert monitors.run(meta["id"], collector, now=NOW) is None
    enabled = monitors.set_enabled(meta["id"], True, now=NOW)
    assert enabled["next_run"] == NOW.isoformat()
    late = NOW + timedelta(days=2)
    assert monitors.run(meta["id"], collector, now=late)["status"] == "done"
    assert monitors.get(meta["id"])["next_run"] == (late + timedelta(hours=5)).isoformat()
    assert monitors.run(meta["id"], collector, now=late) is None and len(calls) == 1
    assert isinstance(calls[0][0], MonitorSpec) and calls[0][1]["now"] == late


def test_thread_exclusion_and_pause_remain_responsive_during_collection(stores):
    store, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    monitors.set_enabled(meta["id"], True, now=NOW)
    entered, release = Event(), Event()

    def collector(*a, **kw):
        entered.set()
        assert release.wait(5)
        return collected([document()])

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = pool.submit(monitors.run, meta["id"], collector, now=NOW)
        assert entered.wait(5)
        assert MonitorStore(store).run(meta["id"], collector, manual=True, now=NOW) is None
        assert monitors.get(meta["id"])["active_run"]
        assert not monitors.set_enabled(meta["id"], False, now=NOW)["enabled"]
        release.set()
        assert pending.result(timeout=5)["status"] == "done"
    assert monitors.get(meta["id"])["next_run"] is None and not monitors.get(meta["id"])["enabled"]


def test_stale_active_recovers_without_collecting_and_preserves_success(stores):
    _, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    first = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    path = monitors.root / meta["id"] / "meta.json"
    state = json.loads(path.read_text())
    state.update(enabled=True, next_run=NOW.isoformat(), active_run={"id": "a" * 12, "started": NOW.isoformat(), "manual": False, "sequence": 2})
    path.write_text(json.dumps(state))
    result = monitors.run(meta["id"], lambda *a, **kw: pytest.fail("must not collect during recovery"), now=NOW)
    assert result["status"] == "interrupted" and result["alert"]
    assert not monitors.get(meta["id"])["enabled"] and monitors.get(meta["id"])["active_run"] is None
    assert monitors.get_run(meta["id"], first["id"])["documents"]


def test_crash_after_result_commit_does_not_rewrite_committed_result(stores):
    _, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    result = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    path = monitors.root / meta["id"] / "meta.json"
    state = json.loads(path.read_text())
    state["active_run"] = {"id": result["id"], "started": result["started"], "manual": True}
    path.write_text(json.dumps(state))
    recovered = monitors.run(meta["id"], lambda *a, **kw: pytest.fail("no retry"), manual=True, now=NOW)
    assert recovered["status"] == "done" and recovered["id"] == result["id"]


def test_collection_errors_sanitize_preserve_seen_and_pause(stores):
    _, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    monitors.set_enabled(meta["id"], True, now=NOW)

    def fail(*a, **kw):
        raise RuntimeError("https://example.org?key=private")

    failed = monitors.run(meta["id"], fail, now=NOW)
    assert failed["status"] == "error" and failed["alert"] and "private" not in json.dumps(failed)
    assert not monitors.get(meta["id"])["enabled"]
    retry = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    assert retry["stats"]["new"] == 1


def test_partial_observations_commit_but_missing_keys_pause(stores):
    _, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    monitors.set_enabled(meta["id"], True, now=NOW)
    partial = monitors.run(meta["id"], lambda *a, **kw: collected([document()], False, "http_429"), now=NOW)
    assert partial["status"] == "partial" and partial["alert"] and not monitors.get(meta["id"])["enabled"]
    repeated = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    assert repeated["stats"]["unchanged"] == 1


@pytest.mark.parametrize("reason,enabled", [("invalid_records", False), ("incomplete_page", False), ("limit", True)])
def test_openalex_partial_response_errors_pause_but_normal_limit_continues(stores, reason, enabled):
    store, monitors = stores
    meta = monitors.create({**SPEC, "kind": "academic"}, now=NOW)
    monitors.set_enabled(meta["id"], True, now=NOW)
    original = document(source="openalex:work", openalex_id="W123")
    result = monitors.run(meta["id"], lambda *a, **kw: collected([original], False, reason), now=NOW)
    assert result["status"] == "partial" and result["alert"]
    assert monitors.get(meta["id"])["enabled"] is enabled
    assert bool(monitors.get(meta["id"])["next_run"]) is enabled
    info = store.get(result["dataset"])["info"]
    assert info["keywords"] == [SPEC["keyword"]] and info["sources"] == ["openalex:work"]
    assert info["provider"] == "openalex" and info["full_text"] is False
    assert {"start": info["start"], "end": info["end"]} == result["window"]


def test_persistence_failure_does_not_advance_seen_or_keep_orphan_dataset(stores, monkeypatch):
    store, monitors = stores
    meta = monitors.create(SPEC, now=NOW)
    write = monitor_store._write

    def fail(path, value):
        if path.parent.name == "runs":
            raise OSError("disk full")
        return write(path, value)

    monkeypatch.setattr(monitor_store, "_write", fail)
    with pytest.raises(OSError):
        monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    assert not store.list()
    monkeypatch.setattr(monitor_store, "_write", write)
    assert monitors.run(meta["id"], lambda *a, **kw: pytest.fail("recover first"), manual=True, now=NOW)["status"] == "interrupted"
    retry = monitors.run(meta["id"], lambda *a, **kw: collected([document()]), manual=True, now=NOW)
    assert retry["stats"]["new"] == 1


def test_result_and_datasets_bound_observed_rows_per_source(stores):
    _, monitors = stores
    meta = monitors.create({**SPEC, "limit": 1}, now=NOW)
    result = monitors.run(meta["id"], lambda *a, **kw: collected([document(i) for i in range(100)]), manual=True, now=NOW)
    assert result["stats"]["observed"] == 1


@pytest.mark.parametrize("method,args", [("get", ("../other",)), ("get_run", ("a" * 12, "../run")),
    ("set_enabled", ("a" * 12, "yes"))])
def test_invalid_identifiers_and_values_are_rejected(stores, method, args):
    _, monitors = stores
    with pytest.raises((KeyError, ValueError)):
        getattr(monitors, method)(*args)
