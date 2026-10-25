"""모니터 조건·실행 증거·알림. 실행 잠금과 짧은 메타데이터 잠금을 분리한다."""

import fcntl
import json
import re
import uuid
from collections import Counter
from copy import deepcopy
from datetime import timedelta

from ..fileio import locked, write_text_atomic
from ..local.monitoring import (
    COVERAGE_NOTICE,
    IDENTITY_NOTICE,
    MonitorSpec,
    _digest,
    estimate,
    fingerprint,
    identity,
    normalize_document,
    safe_reason,
    utc_now,
)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path, value):
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False))


def _stamp(value):
    return utc_now(value).isoformat()


class MonitorStore:
    def __init__(self, store):
        self.store = store
        self.root = store.root.parent / "monitors"

    def _dir(self, mid):
        if not isinstance(mid, str) or not re.fullmatch(r"[0-9a-f]{12}", mid):
            raise KeyError("모니터를 찾을 수 없습니다.")
        path = self.root / mid
        if not (path / "meta.json").is_file():
            raise KeyError("모니터를 찾을 수 없습니다.")
        return path

    def _run_path(self, path, rid):
        if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{12}", rid):
            raise KeyError("실행을 찾을 수 없습니다.")
        result = path / "runs" / f"{rid}.json"
        if not result.is_file():
            raise KeyError("실행을 찾을 수 없습니다.")
        return result

    def _runs(self, path):
        return sorted((_read(p) for p in (path / "runs").glob("*.json")),
                      key=lambda r: (r.get("sequence", 0), r["started"], r["id"]), reverse=True)

    def _acks(self, path):
        return _read(path / "acknowledgements.json")

    def _view(self, result, acks):
        return {**result, "acknowledged": result["id"] in acks,
                "acknowledged_at": acks.get(result["id"])}

    def _meta(self, path):
        meta = _read(path / "meta.json")
        results, acks = self._runs(path), self._acks(path)
        return {**meta, "config": _read(path / "config.json"),
                "unread_alerts": sum(bool(r["alert"]) and r["id"] not in acks for r in results),
                "last_run": self._summary(self._view(results[0], acks)) if results else None}

    @staticmethod
    def _summary(result):
        return {k: result[k] for k in ("id", "monitor_id", "started", "finished", "status", "stats", "dataset", "alert", "acknowledged")}

    def create(self, spec, *, baseline=None, now=None):
        spec = spec if isinstance(spec, MonitorSpec) else MonitorSpec.model_validate(spec)
        config = spec.model_dump(mode="json")
        mid, created = uuid.uuid4().hex[:12], _stamp(now)
        path = self.root / mid
        if baseline is not None:
            if not isinstance(baseline, dict) or not isinstance(baseline.get("dataset"), str) or not isinstance(baseline.get("documents"), list):
                raise ValueError("기준 데이터의 dataset/documents가 필요합니다.")
            baseline = {"dataset": baseline["dataset"], "documents": [normalize_document(d) for d in baseline["documents"]]}
        meta = {"id": mid, "name": spec.name, "created": created, "enabled": False, "next_run": None,
                "active_run": None, "run_count": 0, "config_hash": _digest(config),
                "baseline": {"dataset": baseline["dataset"], "count": len(baseline["documents"])} if baseline else None,
                "coverage_notice": COVERAGE_NOTICE, "identity_notice": IDENTITY_NOTICE}
        _write(path / "config.json", config)
        _write(path / "baseline.json", baseline)
        _write(path / "acknowledgements.json", {})
        _write(path / "meta.json", meta)
        return self.get(mid)

    def list(self):
        if not self.root.is_dir():
            return []
        return sorted((self.get(p.parent.name) for p in self.root.glob("*/meta.json")),
                      key=lambda m: (m["created"], m["id"]), reverse=True)

    def get(self, mid):
        path = self._dir(mid)
        with locked(path / ".lock"):
            return self._meta(path)

    def set_enabled(self, mid, enabled, *, now=None):
        if type(enabled) is not bool:
            raise ValueError("enabled에는 참/거짓이 필요합니다.")
        path = self._dir(mid)
        with locked(path / ".lock"):
            meta = _read(path / "meta.json")
            meta.update(enabled=enabled, next_run=_stamp(now) if enabled else None)
            _write(path / "meta.json", meta)
            return self._meta(path)

    def runs(self, mid):
        path = self._dir(mid)
        with locked(path / ".lock"):
            acks = self._acks(path)
            return [self._summary(self._view(r, acks)) for r in self._runs(path)]

    def get_run(self, mid, rid):
        path = self._dir(mid)
        with locked(path / ".lock"):
            return self._view(_read(self._run_path(path, rid)), self._acks(path))

    def acknowledge(self, mid, rid, *, now=None):
        path = self._dir(mid)
        with locked(path / ".lock"):
            result = _read(self._run_path(path, rid))
            acks = self._acks(path)
            acks.setdefault(rid, _stamp(now))
            _write(path / "acknowledgements.json", acks)
            return self._view(result, acks)

    def _seen(self, path):
        # 불변 결과가 커밋 지점이다. 별도 인덱스를 먼저 갱신해 재시도 때 발견을 잃지 않는다.
        baseline = _read(path / "baseline.json")
        seen = {identity(d): fingerprint(d) for d in baseline["documents"]} if baseline else {}
        for run in reversed(self._runs(path)):
            if run["status"] in ("done", "partial"):
                seen.update({identity(d): fingerprint(d) for d in run["documents"]})
        return seen

    def _result(self, mid, rid, started, spec, config_hash, now, collection, seen):
        docs, changes, encountered, per_source = [], [], set(), Counter()
        raw = collection.get("docs", [])
        if not isinstance(raw, list):
            raise TypeError("잘못된 수집 결과입니다.")
        cap = spec.limit * (len(spec.sources) if spec.kind == "portal" else 1)
        for original in raw:
            document = normalize_document(original)
            key = identity(document)
            if key in encountered or per_source[document["source"]] >= spec.limit or len(docs) >= cap:
                continue
            encountered.add(key)
            per_source[document["source"]] += 1
            document.setdefault("no", len(docs) + 1)
            docs.append(document)
            value = fingerprint(document)
            if key not in seen:
                changes.append({"kind": "new", "identity": key, "document": document})
            elif seen[key] != value:
                changes.append({"kind": "updated", "identity": key, "document": document, "previous_fingerprint": seen[key]})
        counts = Counter(c["kind"] for c in changes)
        failed = collection.get("complete") is False
        status = "partial" if failed and docs else "error" if failed else "done"
        return {"id": rid, "monitor_id": mid, "started": started, "finished": _stamp(now), "status": status,
                "config_hash": config_hash, "config": spec.model_dump(mode="json"),
                "window": collection.get("window", estimate(spec, now=now)["window"]),
                "collection": {k: deepcopy(v) for k, v in collection.items() if k != "docs"},
                "documents": docs, "changes": changes,
                "stats": {"observed": len(docs), "new": counts["new"], "updated": counts["updated"], "unchanged": len(docs) - len(changes)},
                "dataset": None, "alert": counts["new"] >= spec.alert_threshold or counts["updated"] > 0 or failed,
                "acknowledged": False}

    def _recover(self, path, meta, now):
        active = meta["active_run"]
        target = path / "runs" / f"{active['id']}.json"
        if target.is_file():
            result = _read(target)
        else:
            spec = MonitorSpec.model_validate(_read(path / "config.json"))
            result = self._result(meta["id"], active["id"], active["started"], spec, meta["config_hash"], now,
                                  {"docs": [], "complete": False, "reason": "interrupted", "channels": []}, {})
            result.update(status="interrupted", alert=True)
            result["sequence"] = active.get("sequence", meta.get("run_count", 0))
            _write(target, result)
        meta.update(active_run=None, enabled=False, next_run=None, recovery="interrupted")
        _write(path / "meta.json", meta)
        return self._view(result, self._acks(path))

    def run(self, mid, collector, *, now=None, manual=False):
        path = self._dir(mid)
        current = utc_now(now)
        with (path / ".execution.lock").open("a") as execution:
            try:
                fcntl.flock(execution, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return None
            with locked(path / ".lock"):
                meta = _read(path / "meta.json")
                if meta["active_run"]:
                    return self._recover(path, meta, current)
                if not manual and (not meta["enabled"] or not meta["next_run"] or meta["next_run"] > _stamp(current)):
                    return None
                spec = MonitorSpec.model_validate(_read(path / "config.json"))
                rid, started = uuid.uuid4().hex[:12], _stamp(current)
                meta["run_count"] = meta.get("run_count", 0) + 1
                meta["active_run"] = {"id": rid, "started": started, "manual": manual, "sequence": meta["run_count"]}
                _write(path / "meta.json", meta)
            dataset = None
            try:
                seen = self._seen(path)
                try:
                    collection = collector(spec.model_copy(deep=True), now=current)
                    if not isinstance(collection, dict):
                        raise TypeError("잘못된 수집 결과입니다.")
                    finished = current if now is not None else utc_now()
                    result = self._result(mid, rid, started, spec, meta["config_hash"], finished, collection, seen)
                except Exception as error:  # noqa: BLE001 - 수집 경계의 오류는 비밀 없는 불변 결과로 남긴다.
                    finished = current if now is not None else utc_now()
                    result = self._result(mid, rid, started, spec, meta["config_hash"], finished,
                                          {"docs": [], "channels": [], "complete": False, "reason": safe_reason(error)}, seen)
                result["sequence"] = meta["run_count"]
                if result["changes"]:
                    info = {"monitor_id": mid, "run_id": rid, "collection": result["collection"], "window": result["window"],
                            "keywords": [spec.keyword], "sources": [c["source"] for c in estimate(spec, now=current)["channels"]],
                            "start": result["window"]["start"], "end": result["window"]["end"], "full_text": False,
                            **({"provider": spec.provider} if spec.kind == "academic" else {})}
                    dataset = self.store.create(f"{spec.name} · {result['finished']}", "academic" if spec.kind == "academic" else "local",
                                                [c["document"] for c in result["changes"]], info)
                    result["dataset"] = dataset["id"]
                _write(path / "runs" / f"{rid}.json", result)
            except Exception:
                if dataset is not None:
                    self.store.delete(dataset["id"])
                # 유지한 active_run을 다음 명시적 접근에서 복구한다. 발견 인덱스는 전진하지 않았다.
                with locked(path / ".lock"):
                    meta = _read(path / "meta.json")
                    meta.update(enabled=False, next_run=None)
                    _write(path / "meta.json", meta)
                raise
            with locked(path / ".lock"):
                meta = _read(path / "meta.json")
                errors = [c.get("reason", "") for c in result["collection"].get("channels", [])]
                pause = result["status"] == "error" or any(r == "missing_key" or r == "timeout" or r == "collection_failed"
                         or r.startswith("http_") or r in ("network_error", "malformed_response", "invalid_records", "incomplete_page") for r in errors)
                meta["enabled"] = meta["enabled"] and not pause
                meta.update(active_run=None, next_run=_stamp(finished + timedelta(hours=spec.interval_hours)) if meta["enabled"] else None)
                _write(path / "meta.json", meta)
                return self._view(result, self._acks(path))
