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
