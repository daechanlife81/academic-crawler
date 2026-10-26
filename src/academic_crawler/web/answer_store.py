"""Immutable answer stages and atomic, single-use approvals."""

import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path

from ..fileio import locked
from ..local import answers
from .media_store import now, owned, read, write

logger = logging.getLogger(__name__)
RUNTIME = uuid.uuid4().hex
STATES = {"prepared", "insufficient", "generating", "draft", "verifying", "complete", "partial", "error"}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{12}", value):
        raise KeyError("답변 ID는 12자리 소문자 16진수여야 합니다.")
    return value


def present(state):
    state = dict(state)
    if state["state"] in ("generating", "verifying") and state.get("owner_runtime") != RUNTIME:
        try:
            pid = state.get("owner_pid")
            if type(pid) is not int or pid < 1:
                raise ProcessLookupError
            os.kill(pid, 0)
        except ProcessLookupError:
            state.update(state="interrupted", message="작업 소유 프로세스가 종료되었습니다. 새 답변을 준비하세요.")
        except OSError:
            state.update(state="unknown", message="다른 프로세스의 작업 상태를 확인할 수 없습니다.")
        else:
            state.update(state="unknown", message="다른 프로세스가 소유한 작업입니다. 완료 여부는 아직 알 수 없습니다.")
    return {k: v for k, v in state.items() if k not in ("owner_pid", "owner_runtime")}


class AnswerStore:
    def __init__(self, root):
        self.root = Path(root)

    def directory(self, answer_id):
        return owned(self.root / identifier(answer_id))

    def lock(self, answer_id):
        path = self.directory(answer_id)
        if not path.is_dir():
            raise KeyError("저장된 답변을 찾을 수 없습니다.")
        return locked(owned(path / ".lock"))

    def _state(self, answer_id):
        state = read(self.directory(answer_id) / "state.json")
        if (state.get("id") != answer_id or state.get("state") not in STATES
                or not isinstance(state.get("created"), str)
                or not isinstance(state.get("search_id"), str)
                or not re.fullmatch(r"[0-9a-f]{12}", state["search_id"])
                or not isinstance(state.get("question"), str) or len(state["question"]) > 500):
            raise ValueError("답변 상태 기록이 손상되었습니다.")
        try:
            if datetime.fromisoformat(state["created"]).tzinfo is None:
                raise ValueError
        except ValueError:
            raise ValueError("답변 상태 기록의 시각이 손상되었습니다.") from None
        return state

    def create(self, snapshot, prepared):
        answer_id = uuid.uuid4().hex[:12]
        path = self.directory(answer_id)
        path.mkdir(parents=True)
        state = {"id": answer_id, "search_id": prepared["search_id"], "created": now(),
                 "question": prepared["masked_question"],
                 "state": "insufficient" if prepared["insufficient_evidence"] else "prepared"}
        with self.lock(answer_id):
            write(path / "snapshot.json", snapshot)
            write(path / "prepared.json", prepared)
            write(path / "state.json", state)
        return self.get(answer_id)

    def get(self, answer_id):
        with self.lock(answer_id):
            path = self.directory(answer_id)
            result = {**present(self._state(answer_id)), "snapshot": read(path / "snapshot.json"),
                      "prepared": read(path / "prepared.json")}
            for name in ("draft", "verification", "result"):
                artifact = owned(path / f"{name}.json")
                if artifact.exists():
                    result[name] = read(artifact)
        result["export"] = f"/api/answers/{answer_id}/export"
        return result

    def list(self):
        owned(self.root)
        rows = []
        for path in self.root.glob("*/state.json"):
            answer_id = path.parent.name
            if not re.fullmatch(r"[0-9a-f]{12}", answer_id):
                continue
            try:
                with self.lock(answer_id):
                    state = self._state(answer_id)
                rows.append({k: v for k, v in present(state).items()
                             if k in ("id", "search_id", "created", "question", "state", "message", "job_id")})
            except (OSError, KeyError, ValueError, TypeError):
                logger.warning("읽을 수 없는 답변 기록: %s", answer_id)
        return sorted(rows, key=lambda row: (row["created"], row["id"]), reverse=True)[:50]

    def claim(self, answer_id, stage, approval):
        with self.lock(answer_id):
            path = self.directory(answer_id)
            state = self._state(answer_id)
            expected = "prepared" if stage == "generate" else "draft"
            if state["state"] != expected:
                raise ValueError("이미 사용했거나 실행할 수 없는 단계입니다. 새 답변을 준비하세요.")
            prepared = read(path / ("prepared.json" if stage == "generate" else "verification.json"))
            answers._hash_check(prepared, "answer_generation" if stage == "generate" else "answer_verification")
            if not approval["approved"] or approval["input_hash"] != prepared["input_hash"]:
                raise ValueError("정확한 전송 해시와 명시적 승인이 필요합니다.")
            budget = approval["request_budget"]
            answers._budget(budget, 2 if stage == "generate" else 3)
            if stage == "generate":
                if (answers._generation(prepared["masked_question"], prepared["sources"]) != prepared["generation"]
                        or prepared["limits"] != answers._limits()
                        or prepared["estimate"] != {"requests": 2 if prepared["sources"] else 0,
                                                    "tokens": len(prepared["generation"]["instruction"].encode()),
                                                    "usd": 0.0, "note": answers.NOTE}):
                    raise ValueError("저장된 전송 내용이 일치하지 않습니다.")
                needed = bool(prepared["sources"])
            else:
                payload, fallback = answers._verification_payload(prepared["payload"]["state"], prepared["payload"]["model"])
                tokens = len(answers._json(payload).encode("utf-8")) + 1024
                if (payload != prepared["payload"] or fallback != prepared["fallback"]
                        or prepared["review_threshold"] != answers.THRESHOLD
                        or prepared["estimate"] != {"requests": 3, "expected_requests": 1,
                                                    "questions": len(payload["questions"]), "tokens": tokens,
                                                    "usd": tokens * answers.PRICE, "note": answers.NOTE}):
                    raise ValueError("저장된 검증 내용이 일치하지 않습니다.")
                needed = bool(payload["questions"])
                if approval["max_usd"] + 1e-12 < prepared["estimate"]["usd"]:
                    raise ValueError("승인한 USD 상한이 예상 Jev 사용량보다 작습니다.")
            if needed and budget < 1:
                raise ValueError("한 번 이상의 요청 예산이 필요합니다.")
            state.update(state="generating" if stage == "generate" else "verifying", owner_pid=os.getpid(),
                         owner_runtime=RUNTIME, **{f"{stage}_approval": {**approval, "at": now()}})
            write(path / "state.json", state)
        return prepared

    def job(self, answer_id, job_id):
        with self.lock(answer_id):
            state = self._state(answer_id)
            state["job_id"] = job_id
            write(self.directory(answer_id) / "state.json", state)

    def fail(self, answer_id, stage, code, message):
        """Terminate independently of output creation; already-saved provider usage stays immutable."""
        with self.lock(answer_id):
            path = self.directory(answer_id)
            state = self._state(answer_id)
            state.update(state="error", finished=now(), message=message, failure={"stage": stage, "code": code})
            write(path / "state.json", state)
            name = "draft" if stage == "generate" else "result"
            artifact = owned(path / f"{name}.json")
            if not artifact.exists():
                write(artifact, {"status": "error", "complete": False, "errors": [{"code": code}],
                                 "message": message})

    def finish(self, answer_id, stage, output):
        with self.lock(answer_id):
            path = self.directory(answer_id)
            state = self._state(answer_id)
            name = "draft" if stage == "generate" else "result"
            if owned(path / f"{name}.json").exists():
                raise ValueError("완료된 단계를 덮어쓸 수 없습니다.")
            write(path / f"{name}.json", output)
            if stage == "generate" and output.get("verification_prepared"):
                write(path / "verification.json", output["verification_prepared"])
            status = output.get("status")
            state["state"] = status if status in ("draft", "insufficient", "complete", "partial", "error") else "error"
            state.update(finished=now())
            if state["state"] == "error":
                state["message"] = "단계가 완료되지 않았습니다. 저장된 오류·누락 항목을 확인하고 새 답변을 준비하세요."
            write(path / "state.json", state)
        return self.get(answer_id)
