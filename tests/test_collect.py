from datetime import date

import httpx
import respx

from academic_crawler.local.collect import collect


@respx.mock
def test_naver_filters_by_date_and_skips_missing_keys(monkeypatch):
    monkeypatch.setenv("NAVER_CLIENT_ID", "id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "secret")
    monkeypatch.delenv("KAKAO_REST_KEY", raising=False)
    route = respx.get("https://naverapihub.apigw.ntruss.com/search/v1/blog").mock(return_value=httpx.Response(200, json={"items": [
        {"title": "<b>사과</b> 리뷰", "description": "맛있다", "link": "https://blog.naver.com/a/1", "postdate": "20261001"},
        {"title": "옛날 글", "description": "x", "link": "https://blog.naver.com/a/2", "postdate": "20200101"},
    ]}))
    docs = collect("사과", ["naver:blog", "daum:blog"], limit=10, start=date(2026, 1, 1))
    assert route.calls.last.request.headers["X-NCP-APIGW-API-KEY-ID"] == "id"
    assert route.calls.last.request.url.params["sort"] == "date"  # 기간이 있으면 최신순
    assert [d["url"] for d in docs] == ["https://blog.naver.com/a/1"]
    assert docs[0] | {} == docs[0] and docs[0]["date"] == "2026-10-01" and docs[0]["keyword"] == "사과"


@respx.mock
def test_daum_paginates_until_is_end(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "k")
    doc = {"title": "t", "contents": "c", "url": "u", "datetime": "2026-10-01T10:00:00.000+09:00"}
    route = respx.get("https://dapi.kakao.com/v2/search/blog").mock(side_effect=[
        httpx.Response(200, json={"documents": [doc], "meta": {"is_end": False}}),
        httpx.Response(200, json={"documents": [doc], "meta": {"is_end": True}}),
    ])
    docs = collect("사과", ["daum:blog"], limit=10)
    assert len(docs) == 2 and docs[0]["source"] == "daum:blog"
    assert route.calls.last.request.url.params["sort"] == "accuracy"  # 기간이 없으면 정확도순


@respx.mock
def test_daum_video_stops_at_page_15(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "k")
    doc = {"title": "t", "contents": "", "url": "u", "datetime": "2026-10-01T10:00:00.000+09:00"}
    route = respx.get("https://dapi.kakao.com/v2/search/vclip").mock(
        return_value=httpx.Response(200, json={"documents": [doc] * 30, "meta": {"is_end": False}}))
    docs = collect("사과", ["daum:video"], limit=1000)
    assert route.call_count == 15 and len(docs) == 450


def test_parse_query_and_periods():
    from academic_crawler.local.collect import parse_query, periods
    q = parse_query('"디지털 웰빙" +스마트폰 -광고 | 디톡스')
    assert q["naver"] == '"디지털 웰빙" 스마트폰 | 디톡스' and q["plain"] == "디지털 웰빙 스마트폰 디톡스"
    assert q["exclude"] == ["광고"] and q["phrases"] == ["디지털 웰빙"]
    assert periods(date(2026, 1, 30), date(2026, 3, 2), "M") == [
        (date(2026, 1, 30), date(2026, 1, 31)), (date(2026, 2, 1), date(2026, 2, 28)), (date(2026, 3, 1), date(2026, 3, 2))]
    assert len(periods(date(2026, 1, 1), date(2026, 1, 14), "W")) == 2 and periods(None, None, "D") == [(None, None)]


@respx.mock
def test_naver_operators_filter_and_multi_keyword(monkeypatch):
    monkeypatch.setenv("NAVER_CLIENT_ID", "id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "secret")
    route = respx.get("https://naverapihub.apigw.ntruss.com/search/v1/news").mock(return_value=httpx.Response(200, json={"items": [
        {"title": "<b>디지털</b> <b>웰빙</b> 캠페인", "description": "x", "link": "https://n/1", "pubDate": "Wed, 01 Oct 2026 10:00:00 +0900"},
        {"title": "디지털 기기 웰빙", "description": "구절 아님", "link": "https://n/2", "pubDate": "Wed, 01 Oct 2026 10:00:00 +0900"},
        {"title": "디지털 웰빙 광고", "description": "제외어", "link": "https://n/3", "pubDate": "Wed, 01 Oct 2026 10:00:00 +0900"},
    ]}))
    docs = collect(['"디지털 웰빙" -광고', "디톡스"], ["naver:news"], limit=10)
    assert route.calls[0].request.url.params["query"] == '"디지털 웰빙"'  # - 단어는 보내지 않고 받은 뒤 거른다
    assert [(d["url"], d["keyword"]) for d in docs] == [("https://n/1", '"디지털 웰빙" -광고'),
                                                       ("https://n/1", "디톡스"), ("https://n/2", "디톡스"), ("https://n/3", "디톡스")]


@respx.mock
def test_google_news_rss_units_and_dedup():
    rss = """<?xml version="1.0"?><rss><channel>
      <item><title>디지털 웰빙 확산 - 한겨레</title><link>https://news.google.com/a</link><source>한겨레</source>
        <pubDate>Thu, 01 Oct 2026 01:00:00 GMT</pubDate></item>
      <item><title>범위 밖 기사 - 조선</title><link>https://news.google.com/b</link><source>조선</source>
        <pubDate>Mon, 01 Jun 2026 01:00:00 GMT</pubDate></item></channel></rss>"""
    route = respx.get("https://news.google.com/rss/search").mock(return_value=httpx.Response(200, text=rss))
    docs = collect("디지털 웰빙", ["google:news"], start=date(2026, 9, 1), end=date(2026, 10, 31), unit="M")
    assert route.call_count == 2 and "after:2026-09-01 before:2026-10-01" in route.calls[0].request.url.params["q"]
    assert docs == [{"source": "google:news", "title": "디지털 웰빙 확산", "content": "디지털 웰빙 확산",
                     "url": "https://news.google.com/a", "date": "2026-10-01", "keyword": "디지털 웰빙"}]


def test_unavailable_channels_are_skipped():
    assert collect("사과", ["daum:news", "google:web"]) == []


def test_kci_parse_success_and_error():
    from pathlib import Path

    import pytest

    from academic_crawler.local.academic import KciError, parse
    total, docs = parse((Path(__file__).parent / "fixtures" / "kci_articles.xml").read_bytes())
    assert total == 2 and docs[0]["title"] == "청소년의 디지털웰빙 인식 연구" and docs[0]["date"] == "2024-06-01"
    assert docs[0]["content"] == "이 연구는 청소년의 디지털웰빙 인식을 살펴본다." and docs[0]["abstract_en"].startswith("This study")
    assert docs[1]["abstract_en"] == "" and docs[1]["url"].endswith("ART002990002")
    with pytest.raises(KciError, match="등록되지 않은 key"):
        parse((Path(__file__).parent / "fixtures" / "kci_error_badkey.xml").read_bytes())


@respx.mock
def test_kci_collect_unions_fields_and_dedups(monkeypatch):
    from pathlib import Path

    from academic_crawler.local import academic
    monkeypatch.setenv("KCI_API_KEY", "k")
    body = (Path(__file__).parent / "fixtures" / "kci_articles.xml").read_bytes()
    route = respx.get(academic.URL).mock(return_value=httpx.Response(200, content=body))
    docs = academic.collect(["디지털웰빙"], 2020, 2026)
    assert route.call_count == 3  # 논문명·키워드·초록, 결과가 한 쪽이라 쪽마다 1회
    params = route.calls[0].request.url.params
    assert params["title"] == "디지털웰빙" and params["dateFrom"] == "202001" and params["dateTo"] == "202612"
    # 키워드·초록 검색에도 필수 파라미터 title 을 빈 값으로 보낸다
    assert [(c.request.url.params["title"], c.request.url.params.get("keyword"), c.request.url.params.get("abstract")) for c in route.calls[1:]] \
        == [("", "디지털웰빙", None), ("", None, "디지털웰빙")]
    assert [d["id"] for d in docs] == ["ART003090001", "ART002990002"] and docs[0]["keyword"] == "디지털웰빙"
