import json
from datetime import UTC, date, datetime, timedelta, timezone

import httpx
import pytest
import respx
from pydantic import ValidationError

from academic_crawler.local import academic, limits, monitoring, openalex

NOW = datetime(2026, 10, 25, 5, tzinfo=UTC)


@pytest.mark.parametrize("patch", [{"name": " "}, {"keyword": " "}, {"name": "x" * 201}, {"keyword": "x" * 301},
    {"sources": []}, {"sources": ["google:news"] * 2}, {"sources": ["google:web"]}, {"sources": ["google:facebook"]},
    {"sources": ["daum:news"]}, {"use_api_key": True}, {"limit": True}, {"interval_hours": 0},
    {"lookback_days": 31}, {"limit": 1001}, {"alert_threshold": 0}, {"provider": "textom"}])
def test_spec_rejects_invalid_or_paid_conditions(patch):
    with pytest.raises(ValidationError):
        monitoring.MonitorSpec(**{"name": "연구", "keyword": "건강", **patch})


def test_estimate_uses_utc_rolling_dates_and_worst_case_pagination():
    spec = monitoring.MonitorSpec(name=" 뉴스 ", keyword=" 건강 ", limit=1,
                                  sources=["naver:blog", "daum:web", "daum:video", "google:news", "youtube"], interval_hours=5)
    result = monitoring.estimate(spec, now=datetime(2026, 10, 25, 1, tzinfo=timezone(timedelta(hours=9))))
    assert spec.name == "뉴스" and spec.keyword == "건강"
    assert result["window"] == {"start": "2026-10-18", "end": "2026-10-24"}
    assert [c["calls_upper_bound"] for c in result["channels"]] == [10, 50, 15, 1, 1]
    assert result["calls_upper_bound"] == 77 and result["per_day_runs_upper_bound"] == 5
    assert result["serper_credits"] == result["usd"] == 0
    assert monitoring.estimate({"name": "x", "keyword": "x", "sources": ["youtube"], "limit": 1000}, now=NOW)["youtube_searches"] == 10


def test_academic_estimates_remain_anonymous_and_bound_kci_year_queries():
    open_result = monitoring.estimate({"name": "논문", "keyword": "x", "kind": "academic", "limit": 101}, now=NOW)
    assert open_result["auth"] == "anonymous" and open_result["calls_upper_bound"] == 2
    assert open_result["usd"] == 0.002
    kci = monitoring.estimate({"name": "논문", "keyword": "x", "kind": "academic", "provider": "kci", "limit": 101}, now=NOW)
    assert kci["calls_upper_bound"] == 6 and "KCI" in kci["coverage_notice"]


def test_channel_partial_errors_do_not_discard_success_or_leak_details(monkeypatch):
    calls = []
    monkeypatch.setattr(monitoring.portal, "has_key", lambda s: s != "naver:blog")

    def collect(keyword, sources, **kwargs):
        calls.append((keyword, sources, kwargs))
        if sources == ["daum:web"]:
            response = httpx.Response(503, request=httpx.Request("GET", "https://example.org/?key=secret"))
            raise httpx.HTTPStatusError("secret body", request=response.request, response=response)
        return [{"source": sources[0], "title": "건강", "url": "https://example.org/a"}]

    monkeypatch.setattr(monitoring.portal, "collect", collect)
    result = monitoring.collect({"name": "x", "keyword": "건강", "sources": ["naver:blog", "daum:web", "google:news"]}, now=NOW)
    assert len(calls) == 2 and len(result["docs"]) == 1 and result["complete"] is False
    assert [c["reason"] for c in result["channels"]] == ["missing_key", "http_503", "coverage_unknown"]
    assert calls[-1][2] == {"limit": 100, "start": date(2026, 10, 19), "end": date(2026, 10, 25), "full_text": False, "unit": None}
    assert "secret" not in json.dumps(result)


@pytest.mark.parametrize("error,reason", [(httpx.ReadTimeout("private"), "timeout"), (ValueError("private"), "collection_failed")])
def test_safe_failures_and_portal_zero_coverage_unknown(monkeypatch, error, reason):
    monkeypatch.setattr(monitoring.portal, "has_key", lambda s: True)
    monkeypatch.setattr(monitoring.portal, "collect", lambda *a, **kw: [])
    spec = {"name": "x", "keyword": "x"}
    result = monitoring.collect(spec, now=NOW)
    assert result["complete"] is None and result["channels"][0]["complete"] is None

    def fail(*a, **kw):
        raise error

    monkeypatch.setattr(monitoring.portal, "collect", fail)
    result = monitoring.collect(spec, now=NOW)
    assert result["channels"][0]["reason"] == reason and "private" not in json.dumps(result)


def test_youtube_collection_is_capped_at_existing_default_max(monkeypatch):
    monkeypatch.setattr(monitoring.portal, "has_key", lambda s: True)
    calls = []
    monkeypatch.setattr(monitoring.portal, "collect", lambda *a, **kw: calls.append(kw) or [])
    monitoring.collect({"name": "x", "keyword": "x", "sources": ["youtube"], "limit": 1000}, now=NOW)
    assert calls[0]["limit"] == limits.YOUTUBE["pages"] * limits.YOUTUBE["page"]


@respx.mock
def test_openalex_monitor_uses_exact_dates_and_never_key(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "private")
    route = respx.get(openalex.URL).respond(200, json={"meta": {"count": 0}, "results": []})
    result = monitoring.collect({"name": "논문", "keyword": "x", "kind": "academic"}, now=NOW)
    request = route.calls.last.request
    assert request.url.params["filter"] == "publication_year:2026-2026,from_publication_date:2026-10-19,to_publication_date:2026-10-25"
    assert "Authorization" not in request.headers and "private" not in str(request.url)
    assert result["docs"] == [] and result["complete"] is True
    assert result["channels"] == [{"source": "openalex:work", "returned": 0, "complete": True, "reason": "complete"}]
    route.respond(429, text="private")
    result = monitoring.collect({"name": "논문", "keyword": "x", "kind": "academic"}, now=NOW)
    assert result["complete"] is False and result["channels"][0]["reason"] == "http_429"


@pytest.mark.parametrize("start,end", [(date(2026, 1, 1), None), (None, date(2026, 1, 1)),
    (date(2026, 2, 1), date(2026, 1, 1)), (date(2025, 1, 1), date(2026, 1, 1)),
    (datetime(2026, 1, 1), date(2026, 2, 1)), ("2026-01-01", "2026-02-01")])
def test_openalex_exact_date_validation_before_requests(start, end):
    with pytest.raises(ValueError):
        openalex.collect(["x"], 2026, 2026, start=start, end=end)


@respx.mock
def test_openalex_legacy_year_filter_is_unchanged():
    route = respx.get(openalex.URL).respond(200, json={"meta": {"count": 0}, "results": []})
    openalex.collect(["x"], 2020, 2026)
    assert route.calls.last.request.url.params["filter"] == "publication_year:2020-2026"


def test_kci_filters_year_scope_locally_and_keeps_unknown_dates_explicit(monkeypatch):
    monkeypatch.setattr(monitoring.portal, "has_key", lambda s: True)
    calls = []
    monkeypatch.setattr(academic, "collect", lambda *a: calls.append(a) or [
        {"source": "kci:article", "date": "2026-10-18"}, {"source": "kci:article", "date": "2026-10-20"},
        {"source": "kci:article", "date": ""}])
    result = monitoring.collect({"name": "논문", "keyword": "x", "kind": "academic", "provider": "kci"}, now=NOW)
    assert calls == [(["x"], 2026, 2026, 100)] and len(result["docs"]) == 2
    assert result["complete"] is None and "year" in result["scope"]
    assert "KCI" in result["estimate"]["coverage_notice"]


@pytest.mark.parametrize("now,dates,expected", [
    (NOW, ["2026-10-01", "2026-09-01", "2026-11-01", "2026-01-01", "", "invalid"],
     ["2026-10-01", "2026-01-01", "", "invalid"]),
    (datetime(2027, 1, 3, tzinfo=UTC), ["2026-12-01", "2026-01-01", "2027-01-01", "2026-11-01", "2025-01-01"],
     ["2026-12-01", "2026-01-01", "2027-01-01"]),
])
def test_kci_synthesized_dates_use_conservative_month_and_year_overlap(monkeypatch, now, dates, expected):
    monkeypatch.setattr(monitoring.portal, "has_key", lambda s: True)
    calls = []
    monkeypatch.setattr(academic, "collect", lambda *a: calls.append(a) or [{"source": "kci:article", "date": d} for d in dates])
    result = monitoring.collect({"name": "논문", "keyword": "x", "kind": "academic", "provider": "kci"}, now=now)
    assert [d["date"] for d in result["docs"]] == expected
    assert result["complete"] is None and "conservative" in result["scope"]
    assert "1월 1일" in result["estimate"]["coverage_notice"]
    if now.year == 2027:
        assert calls == [(["x"], 2026, 2027, 100)]


def test_identity_is_source_scoped_prioritized_and_query_preserving():
    assert monitoring.identity({"source": "a", "platform_id": "1", "id": "2"}) != monitoring.identity({"source": "b", "platform_id": "1"})
    assert '"platform_id","1"' in monitoring.identity({"platform_id": "1", "id": "2"})
    assert monitoring.identity({"doi": "DOI:10.1234/ABC"}) == monitoring.identity({"doi": "https://doi.org/10.1234/abc"})
    assert monitoring.identity({"openalex_id": "w123"}) == monitoring.identity({"openalex_id": "https://openalex.org/W123"})
    assert monitoring.identity({"url": "HTTPS://EXAMPLE.ORG:443/a?x=1#part"}) == monitoring.identity({"url": "https://example.org/a?x=1#other"})
    assert monitoring.identity({"url": "https://example.org/a?x=1"}) != monitoring.identity({"url": "https://example.org/a?x=2"})
    assert monitoring.identity({"title": "<b>같음</b>"}) == monitoring.identity({"title": "같음"})


def test_fingerprint_matches_store_text_and_preserves_zero_false():
    doc = {"source": "x", "title": "<b>안녕</b>&amp;", "content": "본문", "cited_by_count": 0, "is_oa": False}
    assert monitoring.fingerprint(doc) == monitoring.fingerprint({**doc, "title": "안녕&", "no": 9, "keyword": "다름", "dataset": "abc", "retrieved_at": "later"})
    assert monitoring.fingerprint(doc) != monitoring.fingerprint({**doc, "cited_by_count": 1})
    assert monitoring.fingerprint(doc) != monitoring.fingerprint({**doc, "is_oa": True})
