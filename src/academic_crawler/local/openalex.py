"""OpenAlex 검색 메타데이터 수집. 기본 쪽 넘김과 명시한 요청 상한만 사용한다."""

import math
import os
from datetime import UTC, date, datetime

import httpx

from . import limits
from .scholarly import normalize_doi, normalize_openalex

URL = "https://api.openalex.org/works"
MAX_ABSTRACT_POSITIONS = 20000
SCOPE = "OpenAlex search: title, abstract, indexed fulltext and keywords; metadata and available abstracts only; no fulltext download"


class OpenAlexError(RuntimeError):
    pass


def estimate(keyword_count: int, limit: int = 1000, *, use_api_key: bool = False) -> dict:
    if type(keyword_count) is not int or not 1 <= keyword_count <= 5:
        raise ValueError("검색어는 1~5개여야 합니다.")
    if type(limit) is not int or not 1 <= limit <= limits.OPENALEX["max"]:
        raise ValueError(f"검색어별 수집 한도는 1~{limits.OPENALEX['max']}건입니다.")
    if type(use_api_key) is not bool:
        raise ValueError("use_api_key는 참/거짓이어야 합니다.")
    requests = keyword_count * math.ceil(limit / limits.OPENALEX["page"])
    return {"requests": requests, "usd": round(requests * limits.OPENALEX["search_usd"], 6),
            "auth": "account" if use_api_key else "anonymous", "prepaid_possible": use_api_key,
            "page_size": limits.OPENALEX["page"], "limit": limit}


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def abstract(inverted) -> str:
    """희소·과대한 인덱스로 배열을 만들지 않고 유효한 위치만 순서대로 복원한다."""
    if not isinstance(inverted, dict):
        return ""
    words = {}
    for word, positions in inverted.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            continue
        for position in positions:
            if type(position) is int and 0 <= position < MAX_ABSTRACT_POSITIONS:
                words.setdefault(position, word)
    return " ".join(words[p] for p in sorted(words))


def parse(work: dict) -> dict:
    if not isinstance(work, dict):
        raise TypeError("invalid_record")
    oid, doi = normalize_openalex(work.get("id")), normalize_doi(work.get("doi"))
    if not (oid or doi):
        raise ValueError("invalid_record")
    published = _text(work.get("publication_date"))
    try:
        published = date.fromisoformat(published).isoformat()
    except ValueError:
        published = ""
    location = work.get("primary_location")
    source = location.get("source") if isinstance(location, dict) else None
    doc = {"source": "openalex:work", "title": _text(work.get("title") or work.get("display_name")),
           "content": abstract(work.get("abstract_inverted_index")),
           "url": f"https://doi.org/{doi}" if doi else oid, "date": published,
           "journal": _text(source.get("display_name")) if isinstance(source, dict) else ""}
    if oid:
        doc["openalex_id"] = oid
    if doi:
        doc["doi"] = doi
    if isinstance(work.get("authorships"), list):
        authorships = []
        for entry in work["authorships"]:
            if not isinstance(entry, dict):
                continue
            author = entry.get("author") if isinstance(entry.get("author"), dict) else {}
            institutions = []
            for institution in entry.get("institutions", []) if isinstance(entry.get("institutions"), list) else []:
                if isinstance(institution, dict):
                    institutions.append({"id": normalize_openalex(institution.get("id"), "I") or "",
                                         "display_name": _text(institution.get("display_name")),
                                         "country_code": _text(institution.get("country_code"))})
            authorships.append({"author": {"id": normalize_openalex(author.get("id"), "A") or "",
                                           "display_name": _text(author.get("display_name"))}, "institutions": institutions})
        doc["authorships"] = authorships
        doc["authors"] = list(dict.fromkeys(a["author"]["display_name"] for a in authorships if a["author"]["display_name"]))
        doc["institutions"] = list(dict.fromkeys(i["display_name"] for a in authorships for i in a["institutions"] if i["display_name"]))
    if isinstance(work.get("referenced_works"), list):
        doc["referenced_works"] = list(dict.fromkeys(oid for value in work["referenced_works"] if (oid := normalize_openalex(value))))
    for field in ("cited_by_count", "authors_count"):
        if type(work.get(field)) is int and work[field] >= 0:
            doc[field] = work[field]
    for source_field, field in (("language", "language"), ("type", "work_type")):
        if isinstance(work.get(source_field), str) and work[source_field]:
            doc[field] = work[source_field]
    if type(work.get("is_retracted")) is bool:
        doc["is_retracted"] = work["is_retracted"]
    oa = work.get("open_access")
    if isinstance(oa, dict) and type(oa.get("is_oa")) is bool:
        doc["is_oa"] = oa["is_oa"]
    return doc


def collect(keywords: list[str], start_year: int, end_year: int, limit: int = 1000, *,
            use_api_key: bool = False, progress=None, start: date | None = None, end: date | None = None) -> dict:
    if not isinstance(keywords, list) or not all(isinstance(k, str) and k.strip() for k in keywords):
        raise ValueError("비어 있지 않은 검색어 목록이 필요합니다.")
    keywords = list(dict.fromkeys(k.strip() for k in keywords))
    usage = estimate(len(keywords), limit, use_api_key=use_api_key)
    if type(start_year) is not int or type(end_year) is not int or not 1900 <= start_year <= end_year <= 2100:
        raise ValueError("연도는 1900~2100 범위에서 시작 연도부터 순서대로 입력하세요.")
    if (start is None) != (end is None) or (start is not None and (
            type(start) is not date or type(end) is not date or start > end
            or start.year < start_year or end.year > end_year)):
        raise ValueError("시작일과 종료일은 지정한 연도 안에서 순서대로 함께 입력하세요.")
    filters = f"publication_year:{start_year}-{end_year}"
    if start is not None:
        filters += f",from_publication_date:{start.isoformat()},to_publication_date:{end.isoformat()}"
    headers = {}
    if use_api_key:
        key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if not key:
            raise OpenAlexError("OpenAlex API 키가 없습니다.")
        headers["Authorization"] = f"Bearer {key}"
    out, statuses, stopped = [], [], False
    with httpx.Client(timeout=30, follow_redirects=False) as http:
        for keyword in keywords:
            status = {"keyword": keyword, "total": None, "returned": 0, "requests": 0,
                      "complete": False, "reason": "not_requested" if stopped else "limit"}
            statuses.append(status)
            if stopped:
                continue
            seen, fetched, invalid, overflow = set(), 0, False, False
            for page in range(1, math.ceil(limit / usage["page_size"]) + 1):
                status["requests"] += 1
                if progress:
                    progress(f"OpenAlex {keyword}: {page}쪽")
                try:
                    response = http.get(URL, headers=headers, params={"search": keyword,
                                        "filter": filters,
                                        "per_page": usage["page_size"], "page": page})
                except httpx.TimeoutException:
                    status["reason"], stopped = "timeout", True
                    break
                except httpx.RequestError:
                    status["reason"], stopped = "network_error", True
                    break
                if not response.is_success:
                    status["reason"], stopped = f"http_{response.status_code}", True
                    break
                try:
                    body = response.json()
                    total = body["meta"]["count"]
                    records = body["results"]
                    if type(total) is not int or total < 0 or not isinstance(records, list) or len(records) > usage["page_size"]:
                        raise ValueError("malformed_response")
                except (ValueError, TypeError, KeyError):
                    status["reason"], stopped = "malformed_response", True
                    break
                if status["total"] is None:
                    status["total"] = total
                for record in records:
                    try:
                        doc = parse(record)
                    except (ValueError, TypeError):
                        invalid = True
                        continue
                    identities = {v for v in (doc.get("openalex_id"), doc.get("doi")) if v}
                    duplicate = bool(seen & identities)
                    seen.update(identities)
                    if not duplicate and status["returned"] < limit:
                        out.append({**doc, "keyword": keyword})
                        status["returned"] += 1
                    elif not duplicate:
                        overflow = True
                fetched += len(records)
                if fetched >= status["total"]:
                    status["complete"] = not invalid and not overflow
                    status["reason"] = "invalid_records" if invalid else ("limit" if overflow else "complete")
                    break
                if len(records) < usage["page_size"]:
                    status["reason"] = "invalid_records" if invalid else "incomplete_page"
                    break
            if invalid and status["reason"] == "limit":
                status["reason"] = "invalid_records"
    return {"docs": out, "keywords": statuses, "requests": sum(s["requests"] for s in statuses),
            "complete": all(s["complete"] for s in statuses), "retrieved_at": datetime.now(UTC).isoformat(),
            "scope": SCOPE, "years": [start_year, end_year], "estimate": usage}
