"""선택적인 연구 메타데이터와 원문 출처. 기존 문서 형식은 그대로 둔다."""

import math
from copy import deepcopy

FIELDS = ("kind", "platform_id", "parent_id", "parent_url", "parent_title", "published_at", "rating", "rating_scale",
          "engagement", "provenance", "journal", "doi", "authors", "institutions", "openalex_id", "authorships",
          "referenced_works", "cited_by_count", "language", "work_type", "authors_count", "is_retracted", "is_oa",
          "cue_id", "start_ms", "end_ms")


def _authorships(value) -> bool:
    if not isinstance(value, list):
        return False
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != {"author", "institutions"}:
            return False
        author, institutions = entry["author"], entry["institutions"]
        if not isinstance(author, dict) or set(author) != {"id", "display_name"} \
                or not all(isinstance(v, str) for v in author.values()):
            return False
        if not isinstance(institutions, list) or not all(isinstance(i, dict) and set(i) == {"id", "display_name", "country_code"}
                and all(isinstance(v, str) for v in i.values()) for i in institutions):
            return False
    return True


def extra_fields(doc: dict) -> dict:
    out = {}
    for field in FIELDS:
        if field not in doc or doc[field] is None or doc[field] == "":
            continue
        value = doc[field]
        if field in ("rating", "rating_scale"):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{field}: 유한한 숫자가 필요합니다.")
            if value < 0 or (field == "rating_scale" and value == 0):
                raise ValueError(f"{field}: 허용 범위를 벗어났습니다.")
        elif field == "kind":
            if value not in ("document", "review", "comment", "transcript"):
                raise ValueError("kind: document/review/comment/transcript 중 하나여야 합니다.")
        elif field in ("authors", "institutions"):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{field}: 문자열 목록이 필요합니다.")
        elif field == "referenced_works":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError("referenced_works: 문자열 목록이 필요합니다.")
        elif field in ("cited_by_count", "authors_count", "start_ms", "end_ms"):
            if type(value) is not int or value < 0:
                raise ValueError(f"{field}: 음수가 아닌 정수가 필요합니다.")
        elif field in ("is_retracted", "is_oa"):
            if type(value) is not bool:
                raise ValueError(f"{field}: 참/거짓이 필요합니다.")
        elif field == "authorships":
            if not _authorships(value):
                raise ValueError("authorships: author/institutions 목록이 필요합니다.")
        elif field == "engagement":
            if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, (int, float))
                    and not isinstance(v, bool) and math.isfinite(v) and v >= 0 for k, v in value.items()):
                raise ValueError("engagement: 음수가 아닌 숫자 사전이 필요합니다.")
        elif field == "provenance":
            if not isinstance(value, list) or not all(isinstance(v, dict) and set(v) == {"dataset", "no"}
                    and isinstance(v["dataset"], str) and bool(v["dataset"])
                    and type(v["no"]) is int and v["no"] > 0 for v in value):
                raise ValueError("provenance: dataset/no 원문 참조 목록이 필요합니다.")
        elif not isinstance(value, str):
            raise ValueError(f"{field}: 문자열이 필요합니다.")
        out[field] = deepcopy(value)
    if "rating" in out and "rating_scale" in out and out["rating"] > out["rating_scale"]:
        raise ValueError("rating: rating_scale 보다 클 수 없습니다.")
    if ("start_ms" in out) != ("end_ms" in out):
        raise ValueError("start_ms/end_ms: 시작과 종료 시간이 함께 필요합니다.")
    if "start_ms" in out and out["end_ms"] <= out["start_ms"]:
        raise ValueError("end_ms: start_ms 보다 커야 합니다.")
    return out


def with_provenance(doc: dict, dataset_id: str, no: int | None = None) -> dict:
    """기존 출처가 있으면 유지한다. 합친 데이터의 새 번호로 원문 참조를 덮어쓰지 않는다."""
    extra = extra_fields(doc)
    refs = extra.get("provenance") or [{"dataset": dataset_id, "no": no if no is not None else doc["no"]}]
    return {**doc, "provenance": deepcopy(refs)}
