"""저장한 조건의 무료·익명 관측. 기존 수집기의 불명확한 검색 범위도 함께 보존한다."""

import hashlib
import json
import math
import re
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import academic, limits, openalex
from . import collect as portal
from .metadata import extra_fields
from .refine import clean_text
from .scholarly import normalize_doi, normalize_openalex

FREE_SOURCES = [s for s in portal.SOURCES if s not in portal.SERPER]
COVERAGE_NOTICE = "제한된 검색 결과의 관측입니다. 누락·미검색 결과는 삭제를 뜻하지 않으며 새 발견은 새 발행과 다릅니다."
IDENTITY_NOTICE = "식별자가 없는 문서는 URL 또는 내용으로 구분합니다. URL·내용만 바뀐 문서는 새 발견으로 나타날 수 있습니다."


class MonitorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    keyword: str = Field(min_length=1, max_length=300)
    kind: Literal["portal", "academic"] = "portal"
    sources: list[str] = Field(default_factory=lambda: ["google:news"], min_length=1, max_length=5)
    provider: Literal["openalex", "kci"] = "openalex"
    interval_hours: int = Field(default=24, ge=1, le=168, strict=True)
    lookback_days: int = Field(default=7, ge=1, le=30, strict=True)
    limit: int = Field(default=100, ge=1, le=1000, strict=True)
    alert_threshold: int = Field(default=1, ge=1, le=1000, strict=True)

    @field_validator("name", "keyword", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def free_channels(self):
        if len(set(self.sources)) != len(self.sources) or any(s not in FREE_SOURCES for s in self.sources):
            raise ValueError("중복 없는 무료 채널 1~5개만 선택할 수 있습니다.")
        return self


def utc_now(value=None):
    value = datetime.now(UTC) if value is None else value
    if not isinstance(value, datetime):
        raise TypeError("now에는 datetime이 필요합니다.")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _spec(value):
    return value if isinstance(value, MonitorSpec) else MonitorSpec.model_validate(value)


def _window(spec, now):
    end = utc_now(now).date()
    return end - timedelta(days=spec.lookback_days - 1), end


def estimate(spec, *, now=None):
    spec = _spec(spec)
    start, end = _window(spec, now)
    channels = []
    if spec.kind == "academic":
        usage = openalex.estimate(1, spec.limit) if spec.provider == "openalex" else {
            "requests": len(academic.FIELDS) * math.ceil(spec.limit / limits.KCI["page"]), "usd": 0}
        channels.append({"source": "openalex:work" if spec.provider == "openalex" else "kci:article",
                         "calls_upper_bound": usage["requests"], "usd": usage["usd"]})
    else:
        for source in spec.sources:
            if source.startswith("naver:"):
                calls = math.ceil(limits.NAVER["max"] / limits.NAVER["page"])
            elif source.startswith("daum:"):
                calls = limits.DAUM["video_pages"] if source == "daum:video" else limits.DAUM["pages"]
            elif source == "youtube":
                calls = math.ceil(min(spec.limit, limits.YOUTUBE["page"] * limits.YOUTUBE["pages"]) / limits.YOUTUBE["page"])
            else:
                calls = 1
            channels.append({"source": source, "calls_upper_bound": calls, "usd": 0})
    return {"window": {"start": start.isoformat(), "end": end.isoformat()}, "channels": channels,
            "calls_upper_bound": sum(c["calls_upper_bound"] for c in channels),
            "youtube_searches": sum(c["calls_upper_bound"] for c in channels if c["source"] == "youtube"),
            "serper_credits": 0, "usd": round(sum(c["usd"] for c in channels), 6),
            "auth": "anonymous" if spec.kind == "academic" and spec.provider == "openalex" else "free",
            "coverage_notice": COVERAGE_NOTICE + (" KCI는 연도 범위로 조회한 뒤 발행 기간과의 겹침을 보수적으로 확인합니다. 월의 1일은 해당 월 전체, 1월 1일은 월 미제공과 구분할 수 없어 연도 전체로 봅니다. 날짜 미제공·해석 불가는 포함하며 정확한 발행일을 뜻하지 않습니다."
                                                     if spec.kind == "academic" and spec.provider == "kci" else ""),
            "per_day_runs_upper_bound": math.ceil(24 / spec.interval_hours)}


def safe_reason(error):
    if isinstance(error, portal.MissingKey):
        return "missing_key"
    if isinstance(error, httpx.TimeoutException):
        return "timeout"
    if isinstance(error, httpx.HTTPStatusError):
        return f"http_{error.response.status_code}"
    if isinstance(error, academic.KciError) and (match := re.fullmatch(r"KCI 응답 오류 \(HTTP (\d{3})\)", str(error))):
        return f"http_{match[1]}"
    return "collection_failed"


def _kci_overlaps(value, start, end):
    try:
        published = date.fromisoformat(value)
    except (TypeError, ValueError):
        return True
    first, last = published, published
    if published.month == published.day == 1:
        last = published.replace(month=12, day=31)
    elif published.day == 1:
        last = published.replace(day=monthrange(published.year, published.month)[1])
    return first <= end and last >= start


def collect(spec, *, now=None, progress=None):
    spec = _spec(spec)
    usage = estimate(spec, now=now)
    start, end = _window(spec, now)
    docs, channels = [], []
    if spec.kind == "academic" and spec.provider == "openalex":
        try:
            result = openalex.collect([spec.keyword], start.year, end.year, spec.limit,
                                     use_api_key=False, start=start, end=end, progress=progress)
            docs = result["docs"][:spec.limit]
            for channel in result["keywords"]:
                reason = channel["reason"]
                if not re.fullmatch(r"(?:http_\d{3}|complete|limit|timeout|network_error|malformed_response|invalid_records|incomplete_page|not_requested)", reason):
                    reason = "collection_failed"
                channels.append({"source": "openalex:work", "returned": len(docs),
                                 "complete": channel["complete"], "reason": reason})
            scope = result["scope"]
        except Exception as error:  # noqa: BLE001 - 한 채널의 실패를 숨기지 않고 안전한 상태로 보존한다.
            channels.append({"source": "openalex:work", "returned": 0, "complete": False, "reason": safe_reason(error)})
            scope = openalex.SCOPE
    else:
        sources = ["kci:article"] if spec.kind == "academic" else spec.sources
        for source in sources:
            if progress:
                progress(f"{source}: 관측")
            try:
                if not portal.has_key("kci" if source == "kci:article" else source):
                    raise portal.MissingKey()
                if source == "kci:article":
                    got = academic.collect([spec.keyword], start.year, end.year, spec.limit)
                    # 기존 KCI의 1일은 실제 발행일이 아니라 월/연도에서 만든 값이다.
                    got = [d for d in got if _kci_overlaps(d.get("date"), start, end)]
                else:
                    limit = min(spec.limit, limits.YOUTUBE["page"] * limits.YOUTUBE["pages"]) if source == "youtube" else spec.limit
                    got = portal.collect(spec.keyword, [source], limit=limit, start=start, end=end, full_text=False, unit=None)
                got = got[:spec.limit]
                docs.extend(got)
                channels.append({"source": source, "returned": len(got), "complete": None, "reason": "coverage_unknown"})
            except Exception as error:  # noqa: BLE001 - 다른 채널의 성공 결과를 보존하는 수집 경계.
                channels.append({"source": source, "returned": 0, "complete": False, "reason": safe_reason(error)})
        scope = "KCI year search followed by conservative publication-interval overlap: day 01 means full month; January 01 means ambiguous full year; missing/unparseable dates retained; unknown precision/coverage" if spec.kind == "academic" else "Bounded official search APIs/RSS; snippets only; unknown coverage"
    complete = False if any(c["complete"] is False for c in channels) else (None if any(c["complete"] is None for c in channels) else True)
    return {"docs": docs, "channels": channels, "complete": complete, "window": usage["window"],
            "estimate": usage, "scope": scope}


def normalize_document(doc):
    """Store와 동일하게 문구·선택 메타데이터를 정규화하되 원래 ID/번호도 실행 증거로 보존한다."""
    if not isinstance(doc, dict):
        raise TypeError("문서가 필요합니다.")
    for field in ("source", "title", "content", "url", "date", "abstract_en"):
        if doc.get(field) is not None and not isinstance(doc[field], str):
            raise ValueError("문서 문자열 형식이 올바르지 않습니다.")
    result = {"source": doc.get("source") or "", "title": clean_text(doc.get("title") or ""),
              "content": clean_text(doc.get("content") or ""), "url": doc.get("url") or "", "date": doc.get("date") or "",
              **extra_fields(doc)}
    for field in ("no", "id", "keyword"):
        if field in doc:
            result[field] = doc[field]
    if doc.get("abstract_en"):
        result["abstract_en"] = clean_text(doc["abstract_en"])
    return result


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _url(value):
    try:
        url = urlsplit(value)
        if url.scheme.lower() not in ("http", "https") or not url.hostname or url.username or url.password:
            return None
        port = url.port
        host = url.hostname.lower()
        host = f"[{host}]" if ":" in host else host
        if port is not None and not (url.scheme.lower() == "http" and port == 80 or url.scheme.lower() == "https" and port == 443):
            host += f":{port}"
        return urlunsplit((url.scheme.lower(), host, url.path, url.query, ""))
    except (TypeError, ValueError):
        return None


def identity(doc):
    source = str(doc.get("source") or "")
    doi = normalize_doi(doc.get("doi"))
    url = _url(doc.get("url"))
    for field in ("platform_id", "id"):
        # 기존 Store는 KCI의 raw id를 저장하지 않으므로 저장된 DOI/URL과 동일하게 해석한다.
        if field == "id" and source == "kci:article" and (doi or url):
            continue
        if isinstance(doc.get(field), (str, int)) and not isinstance(doc[field], bool) and str(doc[field]).strip():
            return json.dumps([source, field, str(doc[field]).strip()], ensure_ascii=False, separators=(",", ":"))
    oid = normalize_openalex(doc.get("openalex_id"))
    key = ["doi", doi] if doi else ["openalex", oid] if oid else ["url", url]
    if not key[1]:
        key = ["content", fingerprint(doc)]
    return json.dumps([source, *key], ensure_ascii=False, separators=(",", ":"))


def fingerprint(doc):
    result = normalize_document(doc)
    for field in ("no", "id", "provenance", "keyword"):
        result.pop(field, None)
    return _digest(result)
