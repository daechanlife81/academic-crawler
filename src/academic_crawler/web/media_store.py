"""Owned media sources and immutable operation manifests; no client-supplied paths."""

import hashlib
import json
import logging
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ..fileio import write_text_atomic

logger = logging.getLogger(__name__)
RUNTIME = uuid.uuid4().hex
NOTICE = "원본·프레임·실행 결과는 디스크에 계속 보존됩니다. 자동 삭제는 없습니다."


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{12}", value):
        raise KeyError("미디어 또는 실행 ID는 12자리 소문자 16진수여야 합니다.")
    return value


def owned(path):
    """Reject symlinks at every existing ancestor before reading owned artifacts."""
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("미디어 저장 경로는 심볼릭 링크일 수 없습니다.")
    return path


def read(path):
    owned(path)
    if not path.is_file():
        raise KeyError("미디어 또는 실행 기록을 찾을 수 없습니다.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise TypeError
        return value
    except (OSError, UnicodeError, ValueError, TypeError):
        raise ValueError("미디어 기록을 읽을 수 없습니다.") from None


def write(path, value):
    owned(path)
    write_text_atomic(path, json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False))


def identity(path):
    try:
        return _identity(path)
    except OSError:
        raise ValueError("미디어 파일을 읽을 수 없습니다. 디스크 권한을 확인하세요.") from None


def _identity(path):
    owned(path)
    if not path.is_file():
        raise ValueError("보관한 미디어 원본이 없습니다. 다시 가져오세요.")
    from ..local.media import MAX_BYTES
    before = path.stat()
    if not 0 < before.st_size <= MAX_BYTES:
        raise ValueError("보관한 미디어 원본 크기가 바뀌었습니다. 다시 가져오세요.")
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(64 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("보관한 미디어 원본 크기가 바뀌었습니다. 다시 가져오세요.")
            h.update(chunk)
    after = path.stat()
    if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError("보관한 미디어 원본이 변경되었습니다. 다시 가져오세요.")
    return {"bytes": size, "sha256": h.hexdigest()}


def status(record):
    result = dict(record)
    if result.get("state") in ("queued", "probing", "running") and result.get("owner_runtime") != RUNTIME:
        # Another live owner is unknown here; absence from this process's JOBS proves nothing.
        try:
            pid = result.get("owner_pid")
            if type(pid) is not int or pid < 1:
                raise ProcessLookupError
            os.kill(pid, 0)
        except ProcessLookupError:
            result.update(state="interrupted", message="이전 작업 프로세스가 종료되었습니다. 새 실행으로 다시 요청하세요.")
        except (PermissionError, OSError):
            result.update(state="unknown", message="다른 프로세스의 작업 상태를 확인할 수 없습니다.")
        else:
            result.update(state="unknown", message="다른 프로세스가 소유한 실행입니다. 완료 여부는 아직 확인되지 않았습니다.")
    return {k: v for k, v in result.items() if k not in ("owner_pid", "owner_runtime")}


class MediaStore:
    def __init__(self, root):
        self.root = Path(root)

    def directory(self, media_id):
        return owned(self.root / identifier(media_id))

    def create(self, name, filename, *, source_url=""):
        media_id = uuid.uuid4().hex[:12]
        path = self.directory(media_id)
        path.mkdir(parents=True)
        record = {"id": media_id, "name": name, "filename": filename, "created": now(),
                  "state": "queued", "owner_pid": os.getpid(), "owner_runtime": RUNTIME,
                  "source_url": source_url, "notice": [NOTICE]}
        write(path / "state.json", record)
        return record

    def get(self, media_id):
        record = read(self.directory(media_id) / "state.json")
        if (record.get("id") != media_id or not isinstance(record.get("created"), str)
                or not isinstance(record.get("name"), str)
                or record.get("state") not in ("queued", "probing", "ready", "error")):
            raise ValueError("미디어 기록이 손상되었습니다.")
        try:
            if datetime.fromisoformat(record["created"]).tzinfo is None:
                raise ValueError
        except ValueError:
            raise ValueError("미디어 기록의 시각이 손상되었습니다.") from None
        if (not isinstance(record.get("filename"), str) or not 1 <= len(record["filename"]) <= 200
                or len(record["name"]) > 200):
            raise ValueError("미디어 기록이 손상되었습니다.")
        if record["state"] == "ready":
            probe = record.get("probe")
            if (type(record.get("bytes")) is not int or record["bytes"] < 1
                    or not isinstance(record.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])
                    or not isinstance(probe, dict) or type(probe.get("duration_ms")) is not int
                    or not 1 <= probe["duration_ms"] <= 1_800_000
                    or type(probe.get("has_audio")) is not bool or type(probe.get("has_video")) is not bool):
                raise ValueError("미디어 기록이 손상되었습니다.")
        return record

    def update(self, media_id, **fields):
        record = {**self.get(media_id), **fields}
        write(self.directory(media_id) / "state.json", record)
        return record

    def summary(self, record):
        return {k: v for k, v in status(record).items()
                if k in ("id", "name", "filename", "created", "state", "message", "bytes", "sha256", "probe", "notice")}

    def list(self):
        owned(self.root)
        result = []
        for path in self.root.glob("*/state.json"):
            mid = path.parent.name
            if not re.fullmatch(r"[0-9a-f]{12}", mid):
                continue
            try:
                result.append(self.summary(self.get(mid)))
            except (OSError, KeyError, ValueError, TypeError):
                logger.warning("읽을 수 없는 미디어 기록: %s", mid)
        return sorted(result, key=lambda row: (row["created"], row["id"]), reverse=True)[:50]

    def source(self, media_id):
        record = self.get(media_id)
        if record["state"] != "ready":
            raise ValueError("검증이 완료된 미디어만 사용할 수 있습니다.")
        path = owned(self.directory(media_id) / "source.bin")
        if identity(path) != {"bytes": record.get("bytes"), "sha256": record.get("sha256")}:
            raise ValueError("보관한 미디어 원본이 변경되었습니다. 다시 가져오세요.")
        return path

    def run_dir(self, media_id, run_id):
        self.get(media_id)
        return owned(self.directory(media_id) / "runs" / identifier(run_id))

    def create_run(self, media_id, operation, config):
        run_id = uuid.uuid4().hex[:12]
        path = self.run_dir(media_id, run_id)
        path.mkdir(parents=True)
        record = {"id": run_id, "media_id": media_id, "operation": operation, "config": config,
                  "created": now(), "state": "queued", "owner_pid": os.getpid(), "owner_runtime": RUNTIME}
        write(path / "state.json", record)
        return record

    def run(self, media_id, run_id):
        record = read(self.run_dir(media_id, run_id) / "state.json")
        if (record.get("id") != run_id or record.get("media_id") != media_id
                or record.get("operation") not in ("transcribe", "frames")
                or record.get("state") not in ("queued", "running", "done", "error")
                or not isinstance(record.get("created"), str)):
            raise ValueError("미디어 실행 기록이 손상되었습니다.")
        return record

    def update_run(self, media_id, run_id, **fields):
        record = {**self.run(media_id, run_id), **fields}
        write(self.run_dir(media_id, run_id) / "state.json", record)
        return record

    def runs(self, media_id):
        root = owned(self.directory(media_id) / "runs")
        result = []
        for path in root.glob("*/state.json"):
            rid = path.parent.name
            if not re.fullmatch(r"[0-9a-f]{12}", rid):
                continue
            try:
                result.append(status(self.run(media_id, rid)))
            except (OSError, KeyError, ValueError, TypeError):
                logger.warning("읽을 수 없는 미디어 실행: %s / %s", media_id, rid)
        return sorted(result, key=lambda row: (row["created"], row["id"]), reverse=True)

    def result_path(self, media_id, run_id):
        record = self.run(media_id, run_id)
        if record["state"] not in ("done", "error"):
            raise ValueError("보관된 실행 결과가 없습니다.")
        path = owned(self.run_dir(media_id, run_id) / "result.json")
        if not path.is_file() and record["state"] == "error":
            path = owned(self.run_dir(media_id, run_id) / "evidence.json")
        if not path.is_file():
            raise KeyError("보관된 실행 결과가 없습니다.")
        return path
