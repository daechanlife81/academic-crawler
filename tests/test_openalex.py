import json
import traceback
from pathlib import Path

import httpx
import pytest
import respx

from academic_crawler.local import academic, limits, openalex


def work(number, **fields):
    return {"id": f"https://openalex.org/W{number}", "title": f"논문 {number}",
            "publication_date": "2025-06-01", **fields}


def payload(records, total=None):
    return {"meta": {"count": len(records) if total is None else total}, "results": records}


def test_estimate_is_bounded_and_discloses_account_cost():
    assert openalex.estimate(2, 101) == {"requests": 4, "usd": 0.004, "auth": "anonymous",
                                        "prepaid_possible": False, "page_size": 100, "limit": 101}
    assert openalex.estimate(1, 1, use_api_key=True)["prepaid_possible"]
    assert limits.payload()["openalex"] == {"page": 100, "max": 1000, "search_usd": 0.001,
                                           "basic_max": 10000, "checked": "2026-10-25"}


@pytest.mark.parametrize("keywords,start,end,limit", [([], 2020, 2026, 1000), ([" "], 2020, 2026, 1000),
    (["a"] * 5 + ["b", "c", "d", "e", "f"], 2020, 2026, 1000), (["a"], 2026, 2020, 1000),
    (["a"], 1899, 2026, 1000), (["a"], 2020, 2101, 1000), (["a"], True, 2026, 1000),
    (["a"], 2020, 2026, 0), (["a"], 2020, 2026, 1001), (["a"], 2020, 2026, True)])
def test_validation_happens_before_http(keywords, start, end, limit):
    with pytest.raises(ValueError):
        openalex.collect(keywords, start, end, limit)


@respx.mock
def test_search_paging_stays_within_estimate_and_marks_limit(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "never-send-by-default")
    route = respx.get(openalex.URL).mock(side_effect=[
        httpx.Response(200, json=payload([work(i) for i in range(100)], 450)),
        httpx.Response(200, json=payload([work(i) for i in range(100, 200)], 450))])
    result = openalex.collect([" 디지털 웰빙 ", "디지털 웰빙"], 2020, 2026, 101)
    assert len(result["docs"]) == 101 and route.call_count == result["requests"] == 2
    assert result["keywords"] == [{"keyword": "디지털 웰빙", "total": 450, "returned": 101,
                                   "requests": 2, "complete": False, "reason": "limit"}]
    for page, call in enumerate(route.calls, 1):
        assert dict(call.request.url.params) == {"search": "디지털 웰빙", "filter": "publication_year:2020-2026",
                                                  "per_page": "100", "page": str(page)}
        assert "Authorization" not in call.request.headers
        assert "never-send" not in str(call.request.url)
    assert result["scope"] and result["retrieved_at"] and not result["complete"]


@respx.mock
def test_partial_last_page_is_not_reported_complete_when_limit_discards_rows():
    respx.get(openalex.URL).respond(200, json=payload([work(i) for i in range(10)]))
    result = openalex.collect(["a"], 2020, 2026, 1)
    assert len(result["docs"]) == 1 and not result["complete"] and result["keywords"][0]["reason"] == "limit"


@respx.mock
def test_complete_results_deduplicate_ids_and_dois_only_within_keyword():
    route = respx.get(openalex.URL).respond(200, json=payload([
        work(1, doi="https://doi.org/10.1234/ONE"), work(1), work(2, doi="doi:10.1234/one"), work(3)]))
    result = openalex.collect(["a", "b"], 2020, 2026)
    assert result["complete"] and route.call_count == 2
    assert [(d["openalex_id"], d["keyword"]) for d in result["docs"]] == [
        ("https://openalex.org/W1", "a"), ("https://openalex.org/W3", "a"),
        ("https://openalex.org/W1", "b"), ("https://openalex.org/W3", "b")]
    assert [s["total"] for s in result["keywords"]] == [4, 4]


@pytest.mark.parametrize("status", [401, 403, 429, 503])
@respx.mock
def test_http_failures_preserve_earlier_page_and_stop_without_retry(status, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "test-private-key")
    route = respx.get(openalex.URL).mock(side_effect=[
        httpx.Response(200, json=payload([work(i) for i in range(100)], 500)),
        httpx.Response(status, text="test-private-key")])
    result = openalex.collect(["a", "b"], 2020, 2026, use_api_key=True)
    assert len(result["docs"]) == 100 and result["requests"] == route.call_count == 2
    assert result["keywords"][0]["reason"] == f"http_{status}"
    assert result["keywords"][1]["reason"] == "not_requested" and not result["complete"]
    assert route.calls.last.request.headers["Authorization"] == "Bearer test-private-key"
    assert "test-private-key" not in json.dumps(result) + str(route.calls.last.request.url)


@respx.mock
def test_missing_key_is_safe_and_anonymous_never_requires_key(monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    with pytest.raises(openalex.OpenAlexError) as caught:
        openalex.collect(["a"], 2020, 2026, use_api_key=True)
    assert "OPENALEX_API_KEY=" not in "".join(traceback.format_exception(caught.value))
    respx.get(openalex.URL).respond(200, json=payload([]))
    result = openalex.collect(["a"], 2020, 2026)
    assert result["complete"] and not result["docs"] and result["keywords"][0]["total"] == 0


@pytest.mark.parametrize("body", [{}, {"meta": {"count": True}, "results": []},
    {"meta": {"count": 5}, "results": {}}, {"meta": [], "results": []}, [1], None])
@respx.mock
def test_malformed_payload_is_safe_and_stops(body):
    route = respx.get(openalex.URL).respond(200, content=json.dumps(body))
    result = openalex.collect(["a"], 2020, 2026)
    assert result["keywords"][0]["reason"] == "malformed_response" and route.call_count == 1


@respx.mock
def test_timeout_is_safe_and_short_or_invalid_pages_are_incomplete():
    route = respx.get(openalex.URL).mock(side_effect=httpx.ReadTimeout("private diagnostic"))
    result = openalex.collect(["a"], 2020, 2026)
    assert result["keywords"][0]["reason"] == "timeout" and "private" not in json.dumps(result)
    route.mock(side_effect=None, return_value=httpx.Response(200, json=payload([work(1)], 200)))
    assert openalex.collect(["a"], 2020, 2026)["keywords"][0]["reason"] == "incomplete_page"
    route.mock(return_value=httpx.Response(200, json=payload([work(1), {}, None])))
    result = openalex.collect(["a"], 2020, 2026)
    assert len(result["docs"]) == 1 and result["keywords"][0]["reason"] == "invalid_records"


def test_abstract_reconstruction_is_ordered_sparse_and_bounded():
    assert openalex.abstract({"세상": [1, 4], "안녕": [0], "잘못": [-1, True, "2", 10**12],
                              "무시": "not-list"}) == "안녕 세상 세상"
    assert openalex.abstract(None) == ""


def test_parse_preserves_known_zero_false_and_unknown_metadata():
    doc = openalex.parse(work(1, doi="https://doi.org/10.1234/ABC", cited_by_count=0, authors_count=0,
        is_retracted=False, open_access={"is_oa": False}, referenced_works=[], language="ko", type="article",
        primary_location={"source": {"display_name": "학술지"}},
        authorships=[{"author": {"id": "https://openalex.org/A1", "display_name": "김"}, "institutions": [
            {"id": "https://openalex.org/I1", "display_name": "대학", "country_code": "KR"}]}]))
    assert doc["cited_by_count"] == doc["authors_count"] == 0
    assert doc["is_retracted"] is doc["is_oa"] is False and doc["referenced_works"] == []
    assert doc["authors"] == ["김"] and doc["institutions"] == ["대학"] and doc["journal"] == "학술지"
    assert doc["content"] == "" and doc["doi"] == "10.1234/abc" and doc["language"] == "ko"
    unknown = openalex.parse(work(2))
    assert not set(unknown) & {"cited_by_count", "authors_count", "is_oa", "is_retracted", "referenced_works"}


@respx.mock
def test_kci_optional_metadata_and_small_limit_keep_legacy_values(monkeypatch):
    monkeypatch.setenv("KCI_API_KEY", "fixture-key")
    body = (Path(__file__).parent / "fixtures" / "kci_articles.xml").read_bytes()
    body = body.replace(b"<articleInfo article-id=\"ART003090001\">", b"<articleInfo article-id=\"ART003090001\"><doi>10.1234/x</doi>")
    route = respx.get(academic.URL).respond(200, content=body)
    docs = academic.collect(["a"], 2020, 2026, 1)
    assert route.call_count == 1 and len(docs) == 1
    assert docs[0]["doi"] == "10.1234/x" and docs[0]["authors"] == ["홍길동(한국대학교)"]
    assert docs[0]["title"] == "청소년의 디지털웰빙 인식 연구" and docs[0]["date"] == "2024-06-01"
