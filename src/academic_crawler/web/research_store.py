"""연구 실행 스냅샷. 정제 버전의 화면 상태와 별개로 보존한다."""

import hashlib
import io
import json
import re
import uuid
import zipfile
from datetime import UTC, datetime

import pandas as pd

from ..fileio import locked, write_text_atomic


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write(path, value):
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ResearchStore:
    def __init__(self, store):
        self.store = store

    def _root(self, ds):
        return self.store._dir(ds) / "research"

    def _dir(self, ds, run):
        if not re.fullmatch(r"[0-9a-f]{12}", run):
            raise KeyError("연구 실행을 찾을 수 없습니다.")
        path = self._root(ds) / run
        if not (path / "state.json").is_file():
            raise KeyError("연구 실행을 찾을 수 없습니다.")
        return path

    def capture(self, ds, version, *, params=None):
        st = self.store
        with st._lock(ds):
            docs = st.rows(ds, version) if version is not None else st.docs(ds)
            meta = st.get(ds)
            ver = st.version(ds, version) if version is not None else None
            return {"dataset": {k: meta[k] for k in ("id", "name", "origin", "created", "info")},
                        "version": ver, "documents": docs, "content_hash": digest(docs),
                        "dictionary": st.dict_snapshot(ds, version) if version is not None else {},
                        "params": params or {}, "format_version": 1}

    def create(self, ds, version, kind, prepared, *, params=None, snapshot=None):
        snapshot = snapshot if snapshot is not None else self.capture(ds, version, params=params)
        with self.store._lock(ds):
            run = uuid.uuid4().hex[:12]
            path = self._root(ds) / run
            state = {"id": run, "dataset": ds, "version": version, "kind": kind, "created": now(),
                     "status": "prepared", "input_hash": prepared.get("input_hash", digest(prepared))}
            _write(path / "snapshot.json", snapshot)
            _write(path / "prepared.json", prepared)
            _write(path / "annotations.json", [])
            _write(path / "state.json", state)
        return self.get(ds, run)

    def get(self, ds, run):
        path = self._dir(ds, run)
        # Read mutable state and append log together, never half an annotation update.
        with locked(path / ".lock"):
            result = {**_read(path / "state.json"), "snapshot": _read(path / "snapshot.json"),
                      "prepared": _read(path / "prepared.json"), "annotations": _read(path / "annotations.json")}
            if (path / "result.json").is_file():
                result["result"] = _read(path / "result.json")
        try:
            docs = self.store.rows(ds, result["version"]) if result["version"] is not None else self.store.docs(ds)
            result["stale"] = digest(docs) != result["snapshot"]["content_hash"]
        except (KeyError, FileNotFoundError):
            result["stale"] = True
        return result

    def list(self, ds):
        rows = []
        for path in self._root(ds).glob("*/state.json"):
            run = self.get(ds, path.parent.name)
            rows.append({k: run[k] for k in ("id", "dataset", "version", "kind", "created", "status", "stale")})
        return sorted(rows, key=lambda r: (r["created"], r["id"]), reverse=True)

    def claim(self, ds, run, input_hash, *, request_budget, max_usd):
        path = self._dir(ds, run)
        with locked(path / ".lock"):
            state = _read(path / "state.json")
            if state["status"] != "prepared":
                raise ValueError("이미 실행한 요청입니다. 재시도는 새 실행으로 준비하세요.")
            if state["input_hash"] != input_hash:
                raise ValueError("전송 내용이 바뀌었습니다. 미리보기와 예상 사용량을 다시 확인하세요.")
            state.update(status="running", started=now(), approval={"input_hash": input_hash,
                         "request_budget": request_budget, "max_usd": max_usd, "at": now()})
            _write(path / "state.json", state)

    def finish(self, ds, run, result, *, status="done"):
        path = self._dir(ds, run)
        with locked(path / ".lock"):
            state = _read(path / "state.json")
            if (path / "result.json").exists():
                raise ValueError("완료된 연구 결과는 덮어쓸 수 없습니다.")
            _write(path / "result.json", result)
            state.update(status=status, finished=now())
            _write(path / "state.json", state)
        return self.get(ds, run)

    def annotate(self, ds, run, sentence_id, aspect, label, note=""):
        path = self._dir(ds, run)
        with locked(path / ".lock"):
            state = _read(path / "state.json")
            if state["status"] not in ("done", "partial"):
                raise ValueError("완료된 판정만 수정할 수 있습니다.")
            predictions = _read(path / "result.json").get("predictions", [])
            if not any(p["sentence_id"] == sentence_id and p["aspect"] == aspect for p in predictions):
                raise ValueError("수정할 판정을 찾을 수 없습니다.")
            if label not in ("positive", "neutral", "negative", "mixed", "notmentioned"):
                raise ValueError("지원하지 않는 감성입니다.")
            log = _read(path / "annotations.json")
            log.append({"sentence_id": sentence_id, "aspect": aspect, "label": label, "note": note,
                        "at": now(), "sequence": len(log) + 1})
            _write(path / "annotations.json", log)
        return self.get(ds, run)


def effective_predictions(run):
    changes = {(a["sentence_id"], a["aspect"]): a for a in run.get("annotations", [])}
    out = []
    for p in run.get("result", {}).get("predictions", []):
        a = changes.get((p["sentence_id"], p["aspect"]))
        out.append({**p, **({"automatic_label": p["label"], "label": a["label"], "corrected": True,
                            "needs_review": False} if a else {})})
    return out


def aspect_summary(run):
    sentences = {s["id"]: s for s in run["prepared"].get("sentences", [])}
    grouped = {}
    for p in effective_predictions(run):
        if p["label"] == "notmentioned":
            continue
        s = sentences[p["sentence_id"]]
        grouped.setdefault((p["aspect"], s["doc_no"]), set()).add(p["label"])
    rows = []
    for a in run["prepared"].get("taxonomy", []):
        labels = []
        for (name, _), choices in grouped.items():
            if name == a["name"]:
                labels.append("mixed" if "mixed" in choices or {"positive", "negative"} <= choices
                              else "positive" if "positive" in choices else "negative" if "negative" in choices else "neutral")
        counts = {k: labels.count(k) for k in ("positive", "neutral", "negative", "mixed")}
        rows.append({"aspect": a["name"], "documents": len(labels), **counts,
                     "percent": {k: round(n / len(labels) * 100, 2) if labels else 0 for k, n in counts.items()}})
    return rows


def evidence(run, *, word="", topic=None, aspect="", source="", page=1, size=50):
    excluded = set(run["snapshot"].get("params", {}).get("exclude_nos", []))
    assignments = {r["no"]: r["topic"] for r in run.get("result", {}).get("topic_assignments", [])}
    docs = []
    for d in run["snapshot"]["documents"]:
        if d["no"] in excluded or ("tokens" in d and not d["tokens"]):
            continue
        if word and word not in d.get("tokens", []) and ("tokens" in d or word not in f"{d.get('title', '')} {d.get('content', '')}"):
            continue
        if topic is not None and assignments.get(d["no"]) != topic:
            continue
        if source and d.get("source") != source:
            continue
        docs.append(d)
    by_no = {d["no"]: d for d in docs}
    rows = []
    if aspect:
        sentences = {s["id"]: s for s in run["prepared"].get("sentences", [])}
        for p in effective_predictions(run):
            if p["aspect"] != aspect or p["label"] == "notmentioned":
                continue
            s = sentences[p["sentence_id"]]
            if s["doc_no"] not in by_no:
                continue
            rows.append({"document": by_no[s["doc_no"]], "sentence": s, "prediction": p})
    else:
        for d in docs:
            rows.append({"document": d, "topic": assignments.get(d["no"])})
    return {"total": len(rows), "rows": rows[(page - 1) * size:page * size], "run_id": run["id"], "stale": run["stale"]}


def export_bytes(run, fmt="json"):
    """Export snapshots without credentials; cells are data, never Excel formulas."""
    payload = {**run, "effective_predictions": effective_predictions(run), "summary": aspect_summary(run)}
    raw = json.dumps(payload, ensure_ascii=False, indent=1, allow_nan=False).encode()
    if fmt == "json":
        return raw, "application/json"

    def frame(rows):
        df = pd.DataFrame(rows)
        for col in df.columns:
            df[col] = df[col].map(lambda x: json.dumps(x, ensure_ascii=False) if isinstance(x, (list, dict)) else x)
            df[col] = df[col].map(lambda x: "'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x)
        return df

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        summaries = [{**{k: v for k, v in row.items() if k != "percent"},
                      **{f"{k}_pct": v for k, v in row["percent"].items()}} for row in payload["summary"]]
        tables = {"summary": summaries, "taxonomy": run["prepared"].get("taxonomy", []),
                  "documents": run["snapshot"]["documents"], "sentences": run["prepared"].get("sentences", []),
                  "predictions": payload["effective_predictions"], "annotations": run["annotations"],
                  "execution": [{k: v for k, v in run.items() if k not in ("snapshot", "prepared", "result", "annotations")}],
                  "settings": [{"snapshot": {k: v for k, v in run["snapshot"].items() if k != "documents"},
                                "result": {k: v for k, v in run.get("result", {}).items() if k != "predictions"}}],
                  "methodology": [{"item": "분모", "value": "속성을 언급한 고유 문서 수. 언급 없음 제외"},
                                  {"item": "혼합", "value": "혼합 판정 또는 같은 속성의 긍정·부정이 함께 있는 문서"},
                                  {"item": "재현", "value": "외부 모델 재실행 결과는 달라질 수 있음. 미기록 정보는 복원 불가"}]}
        for name, rows in tables.items():
            frame(rows).to_excel(writer, sheet_name=name, index=False)
    xlsx = buf.getvalue()
    if fmt == "xlsx":
        return xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if fmt != "zip":
        raise ValueError("형식은 json, xlsx, zip 중 하나여야 합니다.")
    files = {"research.json": raw, "results.xlsx": xlsx,
             "README.txt": ("원문과 설정, 자동 결과 및 사용자 수정 기록이 포함됩니다.\n"
                            "미기록 정보는 복원할 수 없습니다. 외부 모델 재실행 결과는 달라질 수 있습니다.\n"
                            "감성 비율의 분모는 해당 속성을 언급한 고유 문서 수이며, 언급 없음은 제외합니다.\n"
                            "혼합은 같은 속성의 긍정·부정이 함께 나타나거나 혼합으로 판정된 문서입니다.\n").encode()}
    files["manifest.json"] = json.dumps({k: hashlib.sha256(v).hexdigest() for k, v in files.items()}, indent=1).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue(), "application/zip"
