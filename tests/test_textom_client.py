"""TEXTOM 클라이언트: 2026-10-23 실측 응답 shape(docs/textom-api.md)으로 모킹."""

import json
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from academic_crawler.textom.client import WORD_PAGE, TextomClient, TextomError, parse_channels, preprocess_history
from academic_crawler.textom.session import ORIGIN, TextomSession


@pytest.fixture
def client():
    return TextomClient(TextomSession(cookies={"ci_session": "x"}, user_id="me"), delay=0)


def ok(data):
    return httpx.Response(200, json={"success": True, "message": "", "data": data, "error": ""})


def form(request):
    return parse_qs(request.content.decode())


def test_parse_channels():
    assert parse_channels("naver_blog,naver_news,google_web") == {
        "target": ["naver", "google"], "category": {"naver": ["blog", "news"], "google": ["web"]}}
    with pytest.raises(ValueError):
        parse_channels("naver_tv")


def test_preprocess_history_always_has_noun():
    h = preprocess_history(pos=("verb",), language="en")
    assert h["pos_analysis"]["pos_select"] == ["noun", "verb"]
    assert h["pos_analysis"]["pos_tagger"] == "CoreNLP"


@respx.mock(base_url=ORIGIN)
def test_collect_sends_keyword_array_and_channels_json(respx_mock, client):
    route = respx_mock.post("/collect/collect_portal_sns").mock(return_value=httpx.Response(200, text=""))
    client.collect(["사과", "배"], "2026-07-01", "2026-10-01", parse_channels("naver_blog"))
    body = form(route.calls.last.request)
    assert body["keywords[]"] == ["사과", "배"] and body["user_id"] == ["me"] and body["unit"] == ["N"]
    assert json.loads(body["channels"][0]) == {"target": ["naver"], "category": {"naver": ["blog"]}}


@respx.mock(base_url=ORIGIN)
def test_collect_list_merges_order_state(respx_mock, client):
    respx_mock.post("/collect_list/get_collect_list").mock(return_value=ok({
        "success": True, "data_list": [{"idx": "1", "state": "calc", "title": "사과", "total_size": "10"}],
        "order_res": [{"idx": "1", "wait_no": "0", "state": "finish"}]}))
    assert client.collect_list()[0]["collect_state"] == "finish"


@respx.mock(base_url=ORIGIN)
def test_freq_pages_until_short_batch(respx_mock, client):
    page = lambda n, start: ok({"data_list": [{"no": i, "detail": [f"w{i}", "1", "0.1", "0.1"]} for i in range(start, start + n)]})
    route = respx_mock.post("/analyze/get_analyzed_word_list").mock(side_effect=[page(WORD_PAGE, 0), page(3, WORD_PAGE)])
    rows = client.freq(1)
    assert len(rows) == WORD_PAGE + 3 and rows[0] == {"word": "w0", "freq": "1", "percent": "0.1", "cum_percent": "0.1"}
    assert form(route.calls[1].request)["offset"] == [str(WORD_PAGE)]


@respx.mock(base_url=ORIGIN)
def test_error_payload_raises(respx_mock, client):
    respx_mock.post("/analyze/get_matrix_data").mock(return_value=ok({"is_success": False, "error_code": 200, "error_message": "데이터가 존재하지 않습니다."}))
    with pytest.raises(TextomError, match="데이터가 존재하지"):
        client.matrix_data(1)


@respx.mock(base_url=ORIGIN)
def test_expired_session_redirect_raises(respx_mock, client):
    respx_mock.post("/clean_list/get_version_group_list").mock(return_value=httpx.Response(302, headers={"Location": "/login"}))
    with pytest.raises(TextomError, match="세션"):
        client.clean_list()


@respx.mock(base_url=ORIGIN)
def test_download_saves_attachment_name(respx_mock, client, tmp_path):
    respx_mock.get("/analyze_/download_result/7/tfidf").mock(return_value=httpx.Response(
        200, content=b"PK\x03\x04data", headers={"content-disposition": 'attachment; filename="tfidf_x.xlsx"'}))
    assert client.download_result(7, "tfidf", tmp_path).name == "tfidf_x.xlsx"


@respx.mock(base_url=ORIGIN)
def test_submit_pretreat_uses_pending_merge_idx_not_collect_idx(respx_mock, client):
    pending = {"is_success": True, "error_code": 200, "pretreat_list": {
        "keyword_type": "list", "merge_idx": "163826", "sv_no": "111966", "total_size": "63.9", "keyword_info": []}}
    respx_mock.post("/preprocess/get_pretreat_list").mock(return_value=httpx.Response(200, json=pending))
    route = respx_mock.post("/preprocess/pretreat_submit").mock(
        return_value=httpx.Response(200, json={"is_success": True, "error_code": 200, "sv_no": "111966"}))
    res = client.submit_pretreat(preprocess_history(), collect_idx=2306949)
    body = form(route.calls.last.request)
    assert body["merge_idx"] == ["163826"] and body["size"] == ["63.9"]


@respx.mock(base_url=ORIGIN)
def test_matrix_data_uses_column_list(respx_mock, client):
    respx_mock.post("/analyze/get_matrix_data").mock(return_value=ok({
        "is_success": True, "column_list": ["", "a", "b"], "data_list": [["a", 0, 3], ["b", 3, 0]], "offset": 2, "total_count": 2}))
    assert client.matrix_data(1) == [{"word": "a", "a": 0, "b": 3}, {"word": "b", "a": 3, "b": 0}]


def _client(responses):
    """responses 를 차례로 내고(예외면 던진다) 마지막 것을 반복하는 클라이언트와, 보낸 요청의 method 목록."""
    sent = []

    def handler(request):
        sent.append(request.method)
        res = responses[min(len(sent), len(responses)) - 1]
        if isinstance(res, Exception):
            raise res
        return res
    return TextomClient(TextomSession(cookies={}, user_id="me"), delay=0, transport=httpx.MockTransport(handler)), sent


def test_writes_retry_only_connection_failures(tmp_path):
    ok, args = httpx.Response(200, text=""), (["k"], "2026-01-01", "2026-01-31", parse_channels("naver_blog"))
    # 요청이 TEXTOM 에 닿은 뒤 응답만 잃었으면(읽기 시간 초과·5xx) 유료 수집이 두 번 등록되지 않게 다시 보내지 않는다
    for lost, error in ((httpx.ReadTimeout("응답 유실"), httpx.ReadTimeout), (httpx.Response(502), TextomError)):
        c, sent = _client([lost, ok])
        with pytest.raises(error):
            c.collect(*args)
        assert sent == ["POST"]
    c, sent = _client([httpx.ConnectError("연결 실패"), ok])  # 닿기 전에 실패한 요청은 다시 보낸다
    c.collect(*args)
    assert sent == ["POST", "POST"]
    c, sent = _client([httpx.ReadTimeout("x"), httpx.Response(502), httpx.Response(200, content=b"PK\x03\x04")])  # GET 은 전처럼 3번까지
    c.download_content(1, tmp_path)
    assert sent == ["GET"] * 3
