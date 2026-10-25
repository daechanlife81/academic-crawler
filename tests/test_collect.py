import ipaddress
import json
from datetime import date

import httpx
import pytest
import respx

from academic_crawler.local.collect import collect


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """conftest 가 DNS 를 막는다 → 이름은 공인 주소로 풀린 셈 치고, IP 리터럴은 그대로 (그래서 루프백은 거절된다)."""
    from academic_crawler.local import collect as C

    def resolve(host):
        try:
            return [str(ipaddress.ip_address(host))]
        except ValueError:
            return ["93.184.216.34"]
    monkeypatch.setattr(C, "_addresses", resolve, raising=False)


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
    assert collect("사과", ["daum:news"]) == []


SERPER = "https://google.serper.dev/search"


def organic(prefix, n, date=""):
    return {"organic": [{"title": f"{prefix} {i}", "link": f"https://{prefix}.kr/{i}", "snippet": f"{prefix} 요약 {i}", "date": date}
                        for i in range(n)], "credits": 1}


@respx.mock
def test_serper_sends_key_in_header_and_splits_months(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "serper-secret")
    route = respx.post(SERPER).mock(side_effect=[
        httpx.Response(200, json={"organic": [{"title": "구월 글", "link": "https://a.kr/1", "snippet": "요약", "date": "2026. 9. 15."},
                                              {"title": "겹친 글", "link": "https://a.kr/both", "snippet": "요약"}]}),
        httpx.Response(200, json={"organic": [{"title": "겹친 글", "link": "https://a.kr/both", "snippet": "요약"}]}),
    ])
    docs = collect('"디지털 웰빙" -광고', ["google:web"], start=date(2026, 9, 1), end=date(2026, 10, 31), unit="M")
    assert route.call_count == 2  # 달마다 1쪽, 10건보다 적어 다음 쪽은 묻지 않는다
    for call in route.calls:
        assert call.request.headers["X-API-KEY"] == "serper-secret" and "serper-secret" not in str(call.request.url)
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert bodies[0] == {"q": '"디지털 웰빙" -광고', "gl": "kr", "hl": "ko", "num": 10, "page": 1,
                         "tbs": "cdr:1,cd_min:9/1/2026,cd_max:9/30/2026"}
    assert bodies[1]["tbs"] == "cdr:1,cd_min:10/1/2026,cd_max:10/31/2026"
    assert docs == [{"source": "google:web", "title": "구월 글", "content": "요약", "url": "https://a.kr/1", "date": "2026-09-15",
                     "keyword": '"디지털 웰빙" -광고'},
                    {"source": "google:web", "title": "겹친 글", "content": "요약", "url": "https://a.kr/both", "date": "",
                     "keyword": '"디지털 웰빙" -광고'}]


@respx.mock
def test_serper_facebook_suffix_limit_and_short_page(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "k")
    page_of = lambda req: json.loads(req.content)["page"]  # noqa: E731
    route = respx.post(SERPER).mock(side_effect=lambda req: httpx.Response(200, json=organic(f"p{page_of(req)}", 10)))
    docs = collect("웰빙", ["google:facebook"], limit=15)
    body = json.loads(route.calls[0].request.content)
    assert body["q"] == "웰빙 site:facebook.com" and "tbs" not in body
    assert route.call_count == 2 and len(docs) == 15 and {d["source"] for d in docs} == {"google:facebook"}


@respx.mock
def test_serper_stops_at_short_page(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "k")
    pages = [httpx.Response(200, json=organic("a", 10)), httpx.Response(200, json=organic("b", 4))]
    route = respx.post(SERPER).mock(side_effect=pages)
    assert len(collect("웰빙", ["google:web"])) == 14 and route.call_count == 2  # 최대 10쪽이지만 짧은 쪽에서 멈춘다


@respx.mock
def test_serper_out_of_credits_keeps_earlier_pages(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "k")
    respx.post(SERPER).mock(side_effect=[httpx.Response(200, json=organic("a", 10)),
                                         httpx.Response(400, json={"message": "Not enough credits", "statusCode": 400})])
    docs = collect("웰빙", ["google:web"])
    assert [d["url"] for d in docs] == [f"https://a.kr/{i}" for i in range(10)]


@respx.mock
def test_serper_without_key_sends_nothing():
    route = respx.post(SERPER).mock(return_value=httpx.Response(200, json=organic("a", 3)))
    assert collect("웰빙", ["google:web", "google:facebook"]) == [] and route.call_count == 0


def test_full_text_skips_facebook_pages(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "k")
    with respx.mock(assert_all_called=False) as mock:
        mock.post(SERPER).mock(side_effect=lambda req: httpx.Response(200, json=organic(
            "facebook" if "site:facebook.com" in json.loads(req.content)["q"] else "web", 1)))
        web = mock.get("https://web.kr/0").mock(return_value=httpx.Response(200, text="<main>원문 본문</main>"))
        fb = mock.get("https://facebook.kr/0").mock(return_value=httpx.Response(200, text="<main>로그인</main>"))
        docs = collect("웰빙", ["google:web", "google:facebook"], full_text=True, delay=0)
    assert web.call_count == 1 and fb.call_count == 0
    assert [d["content"] for d in docs] == ["원문 본문", "facebook 요약 0"]


def test_serper_date_formats():
    from academic_crawler.local.collect import _serper_date
    today = date(2026, 10, 24)
    cases = {"2024. 10. 1.": date(2024, 10, 1), "2024-10-01": date(2024, 10, 1), "2024년 10월 1일": date(2024, 10, 1),
             "Oct 1, 2024": date(2024, 10, 1), "1 Oct 2024": date(2024, 10, 1), "3일 전": date(2026, 10, 21),
             "5시간 전": today, "30분 전": today, "1주 전": date(2026, 10, 17), "2개월 전": date(2026, 8, 25),
             "1년 전": date(2025, 10, 24), "어제": date(2026, 10, 23), "2 days ago": date(2026, 10, 22), "5 hours ago": today,
             "yesterday": date(2026, 10, 23), "2024. 13. 1.": None, "곧": None, "": None}
    assert {t: _serper_date(t, today) for t in cases} == cases


def test_estimate_counts_serper_credits_and_youtube_searches():
    from academic_crawler.local.collect import estimate
    two_months = (date(2026, 9, 1), date(2026, 10, 31))
    assert estimate(2, ["google:web", "youtube", "naver:blog"], *two_months, "M") == {"serper_credits": 40, "youtube_searches": 4}
    no_unit = estimate(1, ["youtube", "google:web", "google:facebook"], *two_months, None)
    assert no_unit == {"serper_credits": 20, "youtube_searches": 10}  # YouTube 는 수집단위가 없으면 검색 10회
    assert estimate(3, ["google:web", "youtube"], *two_months, "M", limit=15) == {"serper_credits": 12, "youtube_searches": 6}
    assert estimate(5, ["naver:news"], *two_months, "D") == {"serper_credits": 0, "youtube_searches": 0}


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



@respx.mock
def test_youtube_daily_limit_stops_youtube_only(monkeypatch):
    import pytest
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    monkeypatch.setenv("KAKAO_REST_KEY", "k")
    video = {"id": {"videoId": "v1"}, "snippet": {"title": "구월 영상", "description": "d", "publishedAt": "2026-09-10T00:00:00Z"}}
    quota = {"error": {"code": 403, "errors": [{"domain": "youtube.quota", "reason": "quotaExceeded"}]}}
    yt = respx.get("https://www.googleapis.com/youtube/v3/search").mock(side_effect=[
        httpx.Response(200, json={"items": [video]}), httpx.Response(403, json=quota)])
    respx.get("https://dapi.kakao.com/v2/search/blog").mock(return_value=httpx.Response(200, json={
        "documents": [{"title": "t", "contents": "c", "url": "u", "datetime": "2026-10-01T10:00:00.000+09:00"}], "meta": {"is_end": True}}))
    docs = collect("웰빙", ["youtube", "daum:blog"], start=date(2026, 9, 1), end=date(2026, 11, 30), unit="M")
    assert yt.call_count == 2  # 9월은 받고 10월에서 한도 → 11월은 묻지 않는다
    assert [(d["source"], d["title"]) for d in docs] == [("youtube", "구월 영상"), ("daum:blog", "t")]
    yt.mock(side_effect=None, return_value=httpx.Response(403, json={"error": {"errors": [{"reason": "keyInvalid"}]}}))
    with pytest.raises(httpx.HTTPStatusError):  # 한도 말고 다른 거절은 그대로 실패
        collect("웰빙", ["youtube"])


@respx.mock
def test_http_errors_do_not_leak_api_keys(monkeypatch):
    import traceback

    import pytest

    from academic_crawler.local import academic
    monkeypatch.setenv("YOUTUBE_API_KEY", "FAKE-YT-KEY")
    monkeypatch.setenv("KCI_API_KEY", "FAKE-KCI-KEY")
    respx.get("https://www.googleapis.com/youtube/v3/search").mock(
        return_value=httpx.Response(400, json={"error": {"errors": [{"reason": "keyInvalid"}]}}))
    respx.get(academic.URL).mock(return_value=httpx.Response(503, text="busy"))
    # YouTube·KCI 는 key 를 URL 파라미터로 보낸다 → 작업 메시지(str)와 로그(traceback)에 URL 이 남으면 안 된다
    with pytest.raises(httpx.HTTPStatusError) as yt:
        collect("웰빙", ["youtube"])
    assert "FAKE-YT-KEY" not in "".join(traceback.format_exception(yt.value)) and "400" in str(yt.value)
    with pytest.raises(academic.KciError) as kci:
        academic.collect(["웰빙"], 2024, 2025)
    assert "FAKE-KCI-KEY" not in "".join(traceback.format_exception(kci.value)) and "503" in str(kci.value)


def test_readme_and_collect_page_numbers_come_from_limits():
    import re
    from pathlib import Path

    from academic_crawler.local import limits as L
    root = Path(__file__).parent.parent
    readme = (root / "README.md").read_text(encoding="utf-8")
    table = readme[readme.index("### API 한도"):]
    for phrase in (f"최근 {L.NAVER['max']:,}건", f"월 {L.NAVER['month']:,}회", f"보통 {L.DAUM['typical_max']:,}건 미만",
                   f"하루 {L.DAUM['day']:,}회", f"하루 {L.DAUM['day_total']:,}회", f"최대 {L.DAUM['video_page'] * L.DAUM['video_pages']:,}건",
                   f"하루 검색 {L.YOUTUBE['day_searches']:,}회", f"최대 {L.YOUTUBE['page'] * L.YOUTUBE['pages']:,}건",
                   f"약 {L.GOOGLE_NEWS['per_request']:,}건", f"최대 {L.SERPER['page'] * L.SERPER['pages']:,}건",
                   f"무료 {L.SERPER['free']:,}개", f"최대 {L.KCI['max']:,}건"):
        assert phrase in table, phrase
    js = (root / "src/academic_crawler/web/static/js/collect.js").read_text(encoding="utf-8")
    assert not re.findall(r"\d{1,3},\d{3}", js)  # 화면의 API 수치는 /api/limits 에서 온다


def test_full_text_refuses_redirects_to_private_addresses(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "k")
    with respx.mock(assert_all_called=False) as mock:
        mock.post(SERPER).mock(return_value=httpx.Response(200, json={"organic": [
            {"title": "a", "link": "https://blog.kr/leak", "snippet": "요약 1"}, {"title": "b", "link": "https://blog.kr/moved", "snippet": "요약 2"}]}))
        mock.get("https://blog.kr/leak").mock(return_value=httpx.Response(302, headers={"location": "http://127.0.0.1:3001/api/datasets"}))
        internal = mock.get("http://127.0.0.1:3001/api/datasets").mock(return_value=httpx.Response(200, text="<main>비밀</main>"))
        mock.get("https://blog.kr/moved").mock(return_value=httpx.Response(302, headers={"location": "/post"}))
        mock.get("https://blog.kr/post").mock(return_value=httpx.Response(200, text="<main>원문</main>"))
        docs = collect("k", ["google:web"], full_text=True, delay=0)
    # 이 컴퓨터(루프백)로 가는 이동은 요청조차 하지 않고 요약을 남긴다. 공개 주소로 가는 이동은 따라간다
    assert internal.call_count == 0 and [d["content"] for d in docs] == ["요약 1", "원문"]


@respx.mock
def test_naver_pages_past_limit_when_early_pages_are_out_of_range(monkeypatch):
    monkeypatch.setenv("NAVER_CLIENT_ID", "id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "secret")
    # 최신순 1쪽(100건)은 모두 기간보다 새 글이고 2쪽부터 기간 안 → limit=100 이어도 2쪽을 받아야 한다
    page = lambda req: httpx.Response(200, json={"items": [  # noqa: E731
        {"title": "t", "description": "d", "link": f"https://b/{req.url.params['start']}/{i}",
         "postdate": "20260301" if req.url.params["start"] == "1" else "20260115"} for i in range(100)]})
    route = respx.get("https://naverapihub.apigw.ntruss.com/search/v1/blog").mock(side_effect=page)
    docs = collect("k", ["naver:blog"], limit=100, start=date(2026, 1, 1), end=date(2026, 1, 31))
    assert [int(c.request.url.params["start"]) for c in route.calls] == [1, 101] and len(docs) == 100


@respx.mock
def test_youtube_requests_no_more_searches_than_estimated(monkeypatch):
    from academic_crawler.local.collect import estimate
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")

    def page(req):  # 50건을 청했는데 25건 + nextPageToken 이 온다
        token = req.url.params.get("pageToken")
        items = [{"id": {"videoId": f"{token}{i}"}, "snippet": {"title": "t", "publishedAt": "2026-01-01T00:00:00Z"}} for i in range(25)]
        return httpx.Response(200, json={"items": items, **({} if token else {"nextPageToken": "p2"})})
    route = respx.get("https://www.googleapis.com/youtube/v3/search").mock(side_effect=page)
    day = (date(2026, 1, 1), date(2026, 1, 1))
    docs = collect("k", ["youtube"], start=day[0], end=day[1], unit="D")
    # 수집 전에 알린 검색 횟수(하루 1회)를 넘지 않는다. 60일치면 하루 한도 100회를 약속하고 200회를 쓰게 된다
    assert route.call_count == estimate(1, ["youtube"], *day, "D")["youtube_searches"] == 1 and len(docs) == 25
