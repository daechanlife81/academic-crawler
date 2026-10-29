import time

import httpx
import pandas as pd
import pytest
import respx
from fastapi.testclient import TestClient

from academic_crawler.textom.client import TextomError
from academic_crawler.web import app as web


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    web.app.dependency_overrides.clear()
    yield TestClient(web.app)
    web.app.dependency_overrides.clear()


def wait(client, job_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] != "running":
            return job
        time.sleep(0.2)
    raise AssertionError("job timeout")


def textom_xlsx(path):
    pd.DataFrame({"번호": [1, 2], "제목": ["사과 가격", "사과 농장"], "본문": ["사과 가격이 올랐다", "사과 농장 체험"],
                  "채널": ["naver", "daum"], "세부채널": ["news", "blog"], "시작 날짜": ["2026-01-01"] * 2, "url": ["u1", "u2"],
                  "정제데이터": ["사과 가격 사과 가격", "사과 농장 사과 농장 체험"]}).to_excel(path, index=False)
    return path


def test_upload_import_then_refine_and_analyze(client, tmp_path):
    src = textom_xlsx(tmp_path / "textom.xlsx")
    up = client.post("/api/upload", files={"file": ("textom.xlsx", src.read_bytes())}).json()
    assert up["detected"] == {"title": "제목", "content": "본문"}

    meta = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "title_col": "제목",
                                                   "content_col": "본문"}).json()
    assert meta["count"] == 2 and meta["channels"] == {"naver:news": 1, "daum:blog": 1} and meta["period"] is None
    ds = client.get(f"/api/datasets/{meta['id']}").json()
    assert ds["versions"][0]["v"] == 1  # TEXTOM 정제데이터 → 버전 1

    job = wait(client, client.post(f"/api/datasets/{meta['id']}/refine", json={"pos": ["noun"]}).json()["job_id"])
    assert job["state"] == "done" and job["result"]["version"] == 2, job
    t = client.get(f"/api/datasets/{meta['id']}/versions/2/tables?kinds=freq,matrix&top=5").json()
    assert t["freq"]["columns"] == ["word", "freq", "percent", "cum_percent"] and t["freq"]["rows"][0][:2] == ["사과", 4]
    assert t["matrix"]["columns"][0] == "word"
    assert client.get(f"/api/datasets/{meta['id']}/versions/2/download?kinds=freq").content.startswith(b"PK")
    refined = pd.read_excel(__import__("io").BytesIO(client.get(f"/api/datasets/{meta['id']}/versions/2/refined").content))
    # TEXTOM 정제데이터 xlsx 열 + 문서 날짜
    assert list(refined.columns) == ["번호", "제목", "본문", "채널", "세부채널", "시작 날짜", "종료 날짜", "url", "정제데이터", "날짜"]
    assert refined["채널"].tolist() == ["naver", "daum"] and refined["세부채널"].tolist() == ["news", "blog"] and len(refined) == 2
    docs = client.get(f"/api/datasets/{meta['id']}/docs?q=농장").json()
    assert docs["total"] == 1

    assert client.delete(f"/api/datasets/{meta['id']}/versions/1").json()["ok"]
    assert client.delete(f"/api/datasets/{meta['id']}").json()["ok"]
    assert client.get(f"/api/datasets/{meta['id']}").status_code == 404


def test_upload_rejects_other_types(client):
    r = client.post("/api/upload", files={"file": ("a.pdf", b"x")})
    assert r.status_code == 400 and "txt" in r.json()["detail"]


def test_textom_routes_are_hidden_unless_switched_on(client, monkeypatch):
    web.app.dependency_overrides[web.get_client] = FakeTextom
    r = client.get("/api/textom/session")
    assert r.status_code == 404 and "ACRAWL_TEXTOM" in r.json()["detail"]
    assert client.get("/api/textom/cleans").status_code == 404
    monkeypatch.setenv("ACRAWL_TEXTOM", "1")
    assert client.get("/api/textom/cleans").status_code == 200


def test_textom_session_error_is_409(client, monkeypatch):
    monkeypatch.setenv("ACRAWL_TEXTOM", "1")

    def broken():
        raise TextomError("TEXTOM 세션이 만료되었습니다. 브라우저에서 다시 로그인하세요.")
    web.app.dependency_overrides[web.get_client] = broken
    r = client.get("/api/textom/cleans")
    assert r.status_code == 409 and "로그인" in r.json()["detail"]


class FakeTextom:
    def __init__(self):
        self.collected = None

    def clean_list(self, keyword, page):
        return [{"no": "1", "data_name": "사과", "state": "finish"}]

    def freq(self, sv_no):
        return [{"word": "사과", "freq": "3", "percent": "60", "cum_percent": "60"}]

    def collect(self, keywords, start, end, channels):
        self.collected = (keywords, start, end, channels)

    def download_content(self, sv_no, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        return textom_xlsx(out_dir / f"content_{sv_no}.xlsx")


def test_textom_routes_use_client(client, monkeypatch):
    monkeypatch.setenv("ACRAWL_TEXTOM", "1")
    fake = FakeTextom()
    web.app.dependency_overrides[web.get_client] = lambda: fake
    assert client.get("/api/textom/cleans").json()[0]["no"] == "1"
    res = client.get("/api/textom/results/1?kinds=freq").json()
    assert res["freq"]["rows"] == [["사과", "3", "60", "60"]]
    r = client.post("/api/textom/collect", json={"keywords": ["사과", " "], "start": "2026-10-01", "end": "2026-10-07",
                                                  "channels": ["naver_blog", "google_web"]})
    assert r.status_code == 200
    assert fake.collected == (["사과"], "2026-10-01", "2026-10-07",
                              {"target": ["naver", "google"], "category": {"naver": ["blog"], "google": ["web"]}})
    meta = client.post("/api/textom/import/1", json={"name": "사과(TEXTOM)"}).json()
    assert meta["origin"] == "textom" and client.get(f"/api/datasets/{meta['id']}").json()["versions"][0]["count"] == 2
    bad = client.post("/api/textom/collect", json={"keywords": ["사과"], "start": "2026-10-07", "end": "2026-10-01",
                                                    "channels": ["naver_blog"]})
    assert bad.status_code == 400


def test_sources_reports_key_presence_without_values(client, monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "secret-value")
    monkeypatch.delenv("NAVER_CLIENT_ID", raising=False)
    rows = {r["id"]: r for r in client.get("/api/sources").json()}
    assert rows["daum:blog"]["has_key"] and not rows["naver:blog"]["has_key"]
    assert "secret-value" not in client.get("/api/sources").text
    monkeypatch.delenv("KCI_API_KEY", raising=False)
    monkeypatch.setenv("KCI_KEY_REQUESTED", "2026-10-24")  # 신청만 하고 발급 전
    kci = {r["id"]: r for r in client.get("/api/sources").json()}["kci:article"]
    assert not kci["has_key"] and kci["requested"] == "2026-10-24"


def test_sources_gate_serper_channels_on_their_key(client, monkeypatch):
    rows = {r["id"]: r for r in client.get("/api/sources").json()}
    assert not rows["google:web"]["has_key"] and not rows["google:facebook"]["has_key"] and rows["google:news"]["has_key"]
    assert "빅카인즈" in rows["daum:news"]["unavailable"] and "unavailable" not in rows["google:web"]
    assert rows["google:web"]["serper"] and rows["google:facebook"]["serper"] and "serper" not in rows["google:news"]
    monkeypatch.setenv("SERPER_API_KEY", "serper-secret")
    res = client.get("/api/sources")
    rows = {r["id"]: r for r in res.json()}
    assert rows["google:web"]["has_key"] and rows["google:facebook"]["has_key"] and "serper-secret" not in res.text


def test_limits_route_serves_the_limit_table(client):
    from academic_crawler.local import limits
    body = client.get("/api/limits").json()
    assert body == limits.payload() and body["naver"]["month"] == 775_000 and body["serper"]["free"] == 2_500


@respx.mock
def test_serper_balance_states(client, monkeypatch):
    account = httpx.Response(200, json={"balance": 2412, "rateLimit": 5})
    route = respx.get("https://google.serper.dev/account").mock(return_value=account)
    assert client.get("/api/serper/balance").json() == {"state": "no_key"} and route.call_count == 0
    monkeypatch.setenv("SERPER_API_KEY", "serper-secret")
    assert client.get("/api/serper/balance").json() == {"state": "ok", "balance": 2412}
    sent = route.calls.last.request
    assert sent.headers["X-API-KEY"] == "serper-secret" and "serper-secret" not in str(sent.url)
    route.mock(return_value=httpx.Response(403, json={"message": "Unauthorized.", "statusCode": 403}))
    res = client.get("/api/serper/balance")
    assert res.status_code == 200 and res.json() == {"state": "error", "message": "Serper API 키가 맞지 않습니다."}
    route.mock(side_effect=httpx.ConnectTimeout("timed out"))
    res = client.get("/api/serper/balance")
    assert res.status_code == 200 and res.json()["state"] == "error" and "serper-secret" not in res.text


@respx.mock
def test_collect_estimate_numbers_balance_and_validation(client, monkeypatch):
    body = {"keywords": ["사과", "배"], "sources": ["google:web", "youtube"], "start": "2026-09-01", "end": "2026-10-31",
            "unit": "M"}
    assert client.post("/api/collect/estimate", json=body).json() == {"serper_credits": 40, "youtube_searches": 4,
                                                                      "serper_balance": None}
    monkeypatch.setenv("SERPER_API_KEY", "k")
    respx.get("https://google.serper.dev/account").mock(return_value=httpx.Response(200, json={"balance": 2412}))
    assert client.post("/api/collect/estimate", json=body).json()["serper_balance"] == 2412
    bads = ({"keywords": ["사과", "사과 "]}, {"unit": "D", "start": "2026-08-01"}, {"end": "2026-08-31"},
            {"unit": None, "start": "2020-01-01"})
    for bad in bads:
        est, real = (client.post(path, json={**body, **bad}) for path in ("/api/collect/estimate", "/api/collect"))
        assert est.status_code == real.status_code == 400 and est.json() == real.json(), bad


def test_dictionary_refine_edit_upload_merge(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문",
                                                 "title_col": "제목"}).json()["id"]
    assert client.post("/api/dict", json={"name": "과일"}).json()["ok"]
    client.post("/api/dict/과일/words", json={"words": [["농장", "과수원"], ["체험", ""]]})
    assert client.get("/api/dict").json() == [{"name": "과일", "count": 2, "used": 2}]

    opts = {"dictionary": "과일", "spam": True, "spam_rules": [{"word": "가격", "type": "exclude"}]}
    job = wait(client, client.post("/api/refine", json={"ids": [ds], "options": opts}).json()["jobs"][0])
    assert job["state"] == "done", job
    v = job["result"]["version"]
    docs = client.get(f"/api/datasets/{ds}/docs?v={v}").json()["rows"]
    # 제목+본문. 가격 문서는 스팸 제외(빈 행으로 남음), 체험은 사전에서 제거
    assert [d["tokens"] for d in docs] == ["", "사과 과수원 사과 과수원"]
    meta = client.get(f"/api/datasets/{ds}").json()["versions"][-1]
    # 품사별 단어 수는 원문 기준: 스팸으로 비운 문서의 '가격'도 센다 (사과·과수원·가격)
    assert (meta["count"], meta["docs"], meta["analyzer"]) == (2, 1, "kiwi") and meta["pos_counts"]["noun"] == 3
    assert client.get(f"/api/datasets/{ds}/versions/{v}/dict").json()["words"] == [["농장", "과수원"], ["체험", ""]]
    bad = {"dedup": False, "spam": True, "spam_columns": ["title"], "columns": ["content"], "spam_rules": [{"word": "x"}]}
    assert client.post("/api/refine", json={"ids": [ds], "options": bad}).json()["detail"].startswith("스팸 필터링 컬럼선택이")

    new = client.post(f"/api/datasets/{ds}/versions/{v}/edit", json={"changes": [["사과 과수원", "사과과수원"]]}).json()
    assert new["v"] == v + 1 and new["changes"][0]["count"] == 2
    applied = client.post(f"/api/datasets/{ds}/versions/{new['v']}/edit",
                          json={"changes": [["사과과수원", "과수원"]], "mode": "apply"}).json()
    assert applied["v"] == new["v"] and len(applied["changes"]) == 2
    assert client.get(f"/api/datasets/{ds}/versions/1/suggest?n=2").json()["columns"] == ["ngram", "freq", "score", "suggest"]

    import io
    x = pd.read_excel(io.BytesIO(client.get(f"/api/datasets/{ds}/versions/1/refined").content))
    x.loc[0, "정제데이터"] = "사과! 수정"
    buf = io.BytesIO()
    x.to_excel(buf, index=False)
    res = client.post(f"/api/datasets/{ds}/versions/1/upload", files={"file": ("r.xlsx", buf.getvalue())}).json()
    assert client.get(f"/api/datasets/{ds}/docs?v={res['v']}").json()["rows"][0]["tokens"] == "사과 수정"
    x.loc[0, "번호"] = 99
    buf = io.BytesIO()
    x.to_excel(buf, index=False)
    assert client.post(f"/api/datasets/{ds}/versions/1/upload", files={"file": ("r.xlsx", buf.getvalue())}).status_code == 400

    merged = client.post("/api/datasets/merge", json={"ids": [ds, ds], "name": "합침"}).json()
    assert merged["count"] == 4 and merged["origin"] == "merge"


def test_refined_upload_rejects_duplicate_and_fractional_numbers(client, tmp_path):
    import io
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    x = pd.read_excel(io.BytesIO(client.get(f"/api/datasets/{ds}/versions/1/refined").content))

    def upload(frame):
        buf = io.BytesIO()
        frame.to_excel(buf, index=False)
        return client.post(f"/api/datasets/{ds}/versions/1/upload", files={"file": ("r.xlsx", buf.getvalue())}).status_code
    assert upload(x) == 200
    assert upload(pd.concat([x, x.iloc[[1]]], ignore_index=True)) == 400  # 번호 1,2,2: 2번 문서가 두 번 들어간다
    assert upload(x.assign(번호=[1.0, 2.4])) == 400  # 1.0, 2.4 를 1, 2 로 받지 않는다
    assert [v["v"] for v in client.get(f"/api/datasets/{ds}").json()["versions"]] == [1, 2]  # 거절된 업로드는 버전을 만들지 않는다


def test_downloads_are_private_per_request_and_removed_after_sending(client, tmp_path, monkeypatch):
    import io
    import threading
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    downloads = tmp_path / "downloads"
    gates, write = (threading.Barrier(2), threading.Barrier(2)), web.write_tables

    def write_side_by_side(tables, path):  # 두 요청이 같이 쓰고, 둘 다 다 쓴 뒤에 보내게 한다
        gates[0].wait(timeout=5)
        write(tables, path)
        gates[1].wait(timeout=5)
    monkeypatch.setattr(web, "write_tables", write_side_by_side)
    got = {}

    def download(n):
        got[n] = client.get(f"/api/datasets/{ds}/versions/1/download?kinds=ngram&n={n}")
    threads = [threading.Thread(target=download, args=(n,)) for n in (2, 3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    for n, res in got.items():
        assert res.status_code == 200
        assert len(str(pd.read_excel(io.BytesIO(res.content)).iloc[0, 0]).split()) == n  # 요청한 N 의 N-gram 이 온다
    assert not list(downloads.glob("*"))
    monkeypatch.setattr(web, "write_tables", write)
    client.post("/api/dict", json={"name": "과일"})
    for path in (f"/api/datasets/{ds}/versions/1/refined", f"/api/datasets/{ds}/versions/1/network/download?kinds=attr",
                 "/api/dict/과일/export", "/api/dict-example", "/api/wordfile-example",
                 f"/api/datasets/{ds}/versions/1/senti/template", "/api/senti/example", "/api/custom/example/wordcloud"):
        assert client.get(path).content.startswith(b"PK"), path
        assert not list(downloads.glob("*")), path
    assert client.post("/api/xlsx", json={"name": "표", "sheets": [{"name": "s", "columns": ["a"], "rows": [[1]]}]}).content.startswith(b"PK")
    assert not list(downloads.glob("*"))


def test_tables_extra_kinds_and_wordfile(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    q = "kinds=similarity,matrix2,edgelist,similarity2&words=사과,농장,가격&rows=사과&cols=농장,가격&coef=jaccard"
    t = client.get(f"/api/datasets/{ds}/versions/1/tables?{q}").json()
    assert t["matrix2"]["rows"] == [["사과", 1, 1]] and t["similarity"]["columns"] == ["word", "사과", "농장", "가격"]
    assert t["similarity2"]["columns"] == ["word", "농장", "가격"] and t["similarity2"]["rows"][0][0] == "사과"
    assert t["edgelist"]["columns"] == ["source", "target", "weight"]
    assert client.get(f"/api/datasets/{ds}/versions/1/tables?kinds=series").status_code == 400  # 날짜 없음
    assert client.get(f"/api/datasets/{ds}/versions/1/tables?kinds=freq&coef=bad").status_code == 422
    words = pd.DataFrame({"단어": ["사과", "농장", "사과"]})
    words.to_excel(tmp_path / "w.xlsx", index=False)
    assert client.post("/api/wordfile", files={"file": ("w.xlsx", (tmp_path / "w.xlsx").read_bytes())}).json() == {"words": ["사과", "농장"]}


def test_network_route(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    r = client.get(f"/api/datasets/{ds}/versions/1/network?kinds=attr,centrality,concor,cluster,shortest&blocks=2&method=leiden"
                   f"&source=가격&target=농장").json()
    assert {"matrix", "attr", "centrality", "concor", "cluster", "cluster_info", "paths", "sankey"} <= set(r)
    assert r["paths"]["rows"][0][4] == "가격,사과,농장" and "layout" in r
    assert client.get(f"/api/datasets/{ds}/versions/1/network?kinds=shortest").status_code == 400
    assert client.get(f"/api/datasets/{ds}/versions/1/network/download?kinds=attr").content.startswith(b"PK")


def test_topic_jobs_textom_tables_and_ldavis(client, tmp_path):
    import io
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    job = wait(client, client.post(f"/api/datasets/{ds}/versions/1/topic", json={"k": 2, "n_words": 3}).json()["job_id"])
    assert job["state"] == "done", job
    r = job["result"]
    assert {"topic_words", "topic_docs", "topic_info", "ldavis"} <= set(r)
    assert r["topic_words"]["columns"] == ["토픽 구분", "토픽 포함단어", "토픽 포함확률"]
    assert r["topic_docs"]["columns"] == ["원문", "토픽 구분", "토픽 포함확률"]
    assert r["topic_docs"]["rows"][0][0] == "사과 가격 사과 가격" and r["topic_docs"]["total"] == len(r["topic_docs"]["rows"]) == 2
    assert {"mdsDat", "tinfo", "token.table", "R", "lambda.step", "plot.opts", "topic.order"} == set(r["ldavis"])
    page = client.get(f"/api/jobs/{job['id']}/ldavis")  # 새 창으로 여는 LDAVis (xlsx 옆 단독 HTML)
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "new LDAvis(" in page.text and "content-disposition" not in page.headers
    assert (tmp_path / job["id"] / "ldavis.html").is_file()
    assert client.get(f"/api/jobs/{job['id']}/ldavis?download=1").headers["content-disposition"] == "attachment"
    assert client.get("/api/jobs/0123456789ab/ldavis").status_code == 404
    sheets = pd.read_excel(io.BytesIO(client.get(f"/api/jobs/{job['id']}/download").content), sheet_name=None)
    assert {"topic_words", "topic_docs"} <= set(sheets) and len(sheets["topic_docs"]) == 2

    # 최적 토픽 성능: 토픽 수가 상한 (2 ~ k), TEXTOM 척도의 음수 Perplexity
    perf = wait(client, client.post(f"/api/datasets/{ds}/versions/1/topic", json={"mode": "perf", "k": 3, "n_words": 3}).json()["job_id"])
    t = perf["result"]["topic_perf"]
    assert t["columns"] == ["토픽 수", "Perplexity Score", "Coherence Score"]
    assert [x[0] for x in t["rows"]] == [2, 3] and all(x[1] < 0 for x in t["rows"])
    for bad in ({"k": 31}, {"iterations": 49}, {"alpha": 1.5}, {"beta": 0.001}, {"n_words": 0}):  # TEXTOM 슬라이더 범위
        assert client.post(f"/api/datasets/{ds}/versions/1/topic", json=bad).status_code == 422, bad


def test_qap_jobs_textom_tables_and_messages(client, tmp_path):
    w = ["a", "b", "c", "d"]
    m = pd.DataFrame([[0, 3, 1, 0], [3, 0, 2, 1], [1, 2, 0, 4], [0, 1, 4, 0]], index=pd.Index(w, name="word"), columns=w)
    m.to_excel(tmp_path / "m1.xlsx")
    (m * 2).to_excel(tmp_path / "m2.xlsx")
    f = lambda name: ("files", (name, (tmp_path / name).read_bytes()))  # noqa: E731
    job = wait(client, client.post("/api/qap/corr", files=[f("m1.xlsx"), f("m2.xlsx")], data={"permutations": "200"}).json()["job_id"])
    assert job["state"] == "done", job
    c, p = job["result"]["qap_corr"], job["result"]["qap_pvalue"]
    assert c["columns"] == ["", "m1", "m2"] and c["rows"][0][:2] == ["m1", 1] and c["rows"][0][2] == pytest.approx(1.0)
    assert p["columns"] == ["", "m1", "m2"] and p["rows"][0][1] == "-" and p["rows"][1][2] == "-"
    reg = wait(client, client.post("/api/qap/reg", files=[f("m1.xlsx"), f("m2.xlsx")], data={"permutations": "200"}).json()["job_id"])
    rr = reg["result"]
    assert rr["dependent"] == "m1" and [x[0] for x in rr["qap_coef"]["rows"]] == ["m2"]  # 첫 파일 = 종속, 절편 행 없음
    assert rr["qap_coef"]["columns"] == ["변수", "비표준화 계수", "표준화 계수", "P-Value", "표준오차"]
    assert rr["qap_params"]["columns"] == ["구분", "값"] and rr["qap_params"]["rows"][0] == ["단어 개수(N)", 4]

    detail = lambda res: (res.status_code, res.json()["detail"])  # noqa: E731
    assert detail(client.post("/api/qap/corr", files=[f("m1.xlsx")])) == (400, "매트릭스 파일을 두개 이상 선택 해 주세요.")
    assert detail(client.post("/api/qap/reg", files=[f("m1.xlsx")])) == (400, "종속변수 매트릭스는 1개, 독립변수 매트릭스는 1개 이상 선택 해 주세요.")
    m.to_csv(tmp_path / "m3.csv")
    assert detail(client.post("/api/qap/corr", files=[f("m1.xlsx"), f("m3.csv")])) == (400, "xlsx와 xls 확장자 파일만 사용 가능합니다.")
    assert detail(client.post("/api/qap/corr", files=[f("m1.xlsx"), f("m2.xlsx")], data={"permutations": "5001"})) == (
        400, "Permutation 값은 최대 5000까지 설정이 가능합니다.")
    m.rename(index={"d": "z"}, columns={"d": "z"}).to_excel(tmp_path / "m4.xlsx")
    assert detail(client.post("/api/qap/corr", files=[f("m1.xlsx"), f("m4.xlsx")])) == (
        400, "매트릭스 파일들의 컬럼이 동일하지 않습니다.\n파일을 확인 해 주세요.")
    m.iloc[:, :3].to_excel(tmp_path / "m5.xlsx")
    assert detail(client.post("/api/qap/corr", files=[f("m1.xlsx"), f("m5.xlsx")])) == (400, "매트릭스 형식이 아닙니다.\n파일을 확인 해 주세요.")


def test_series_tables_json_channels_and_trend(client, tmp_path):
    path = tmp_path / "s.csv"  # 보유데이터 위치 규칙: A 제목, B 본문, C 채널, D 날짜
    pd.DataFrame({"헤드": ["첫째 글", "둘째 글", "셋째 글", "넷째 글"], "내용": ["사과 농장", "사과 가격", "사과 사과", "배 농장"],
                  "출처": ["naver:blog", "naver:blog", "google:news", "naver:blog"],
                  "일자": ["2026-01-05", "2026-03-02", "2026-03-09", "2026-03-20"]}).to_csv(path, index=False)
    up = client.post("/api/upload", files={"file": ("s.csv", path.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "시계열"}).json()["id"]
    assert wait(client, client.post(f"/api/datasets/{ds}/refine", json={}).json()["job_id"])["state"] == "done"
    s = client.get(f"/api/datasets/{ds}/versions/1/tables?kinds=series&unit=M&trend=true").json()["series"]
    assert s["columns"] == ["날짜", "네이버(블로그)", "구글(뉴스)"]
    assert s["rows"] == [["2026-01", 1, 0], ["2026-02", 0, 0], ["2026-03", 2, 1]]  # 문서가 없는 달도 0
    assert set(s["trend"]) == {"네이버(블로그)", "구글(뉴스)"}
    assert s["trend"]["네이버(블로그)"] == {"equation": "y = 0.5000x + 0.0000", "r2": 0.25, "values": [0.5, 1.0, 1.5]}
    words = client.get(f"/api/datasets/{ds}/versions/1/tables?kinds=series&unit=M&words=사과,농장").json()["series"]
    assert words["columns"] == ["날짜", "사과", "농장"] and [r[1] for r in words["rows"]] == [1, 0, 3] and "trend" not in words


def test_senti_routes_bayes(client, tmp_path):
    import io
    import random
    import sys
    sys.path.insert(0, "tests")
    from test_senti import labels
    random.seed(5)
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    assert set(client.get("/api/senti/status").json()) == {"jev", "electra"}
    assert client.get(f"/api/datasets/{ds}/versions/1/senti/estimate?kind=doc").json()["requests"] == 2
    # 원문파일·예시파일: 머리글 없는 A(문장)·B(감성) — 원문파일의 B 는 비어 있다
    tpl = pd.read_excel(io.BytesIO(client.get(f"/api/datasets/{ds}/versions/1/senti/template").content), header=None)
    assert tpl.iloc[:, 0].tolist() == ["사과 가격이 올랐다", "사과 농장 체험"] and tpl.iloc[:, 1:].isna().all().all()
    ex = pd.read_excel(io.BytesIO(client.get("/api/senti/example").content), header=None)
    assert ex.shape == (3, 2) and ex[1].tolist() == ["긍정", "중립", "부정"]
    labels().to_excel(tmp_path / "lab.xlsx", index=False, header=False)  # TEXTOM 형식 학습데이터
    job = wait(client, client.post(f"/api/datasets/{ds}/versions/1/senti/doc", data={"method": "bayes"},
                                   files={"file": ("lab.xlsx", (tmp_path / "lab.xlsx").read_bytes())}).json()["job_id"])
    assert job["state"] == "done", job
    r = job["result"]
    assert r["model"] == "bayes" and {"senti_summary", "senti_docs", "senti_metrics"} <= set(r)
    assert r["senti_metrics"]["columns"] == ["구분", "정확도(%)"] and r["senti_metrics"]["rows"][0][0] == "전체(Overall Accuracy)"
    assert r["senti_summary"]["columns"] == ["구분", "빈도(건)", "비율(%)"] and r["senti_summary"]["rows"][0] == ["전체(Overall Accuracy)", 2, 100]
    assert r["senti_docs"]["columns"][:2] == ["원문", "감성분류"] and r["senti_docs"]["total"] == 2
    assert detail_of(client.post(f"/api/datasets/{ds}/versions/1/senti/doc", data={"method": "bayes"})) == "학습데이터를 업로드 해주세요."


def detail_of(res):
    assert res.status_code == 400
    return res.json()["detail"]


def test_senti_jev_job_says_model_and_hides_metrics(client, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from academic_crawler.local import senti

    async def fake(jobs, progress=None, concurrency=8):
        return [SimpleNamespace(answers={"sentiment": SimpleNamespace(choice="중립", probabilities={"긍정": 0.1, "중립": 0.8, "부정": 0.1})},
                                usage=SimpleNamespace(input_tokens=400)) for _ in jobs]
    monkeypatch.setattr(senti, "_jev_all", fake)
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    job = wait(client, client.post(f"/api/datasets/{ds}/versions/1/senti/doc", data={"method": "jev"}).json()["job_id"])
    assert job["state"] == "done", job
    r = job["result"]
    assert r["model"] == "jev" and "senti_metrics" not in r and r["senti_usage"]["rows"][2] == ["입력 토큰", 800]
    assert r["senti_summary"]["rows"][2] == ["중립", 2, 100]


def test_custom_files(client, tmp_path):
    from academic_crawler.local.pipeline import CUSTOM_TYPES
    for kind in CUSTOM_TYPES:
        r = client.get(f"/api/custom/example/{kind}")
        assert r.status_code == 200 and r.content.startswith(b"PK"), kind
        rows = client.post("/api/tablefile", files={"file": (f"{kind}.xlsx", r.content)}).json()["rows"]
        assert len(rows) > 5 and len(rows[0]) >= 2, kind
        # TEXTOM 예시파일 구조: 엣지리스트·N-gram 만 word1·word2·weight 머리글이 있다
        assert (rows[0] == ["word1", "word2", "weight"]) == (kind in ("ngramnet", "wordtree", "matrix", "network", "ego")), kind
    assert client.get("/api/custom/example/nope").status_code == 404
    # 첫 화면 견본 = 예시파일 행, 엣지리스트는 서버가 좌표·군집을 계산한다
    sample = client.get("/api/custom/sample/network").json()["rows"]
    assert sample[0] == ["word1", "word2", "weight"]
    g = client.post("/api/custom/network", json={"rows": sample[1:]}).json()
    assert g["data_list"][0]["name"] == sample[1][0] and len(g["edge_list"]) == len(sample) - 1
    assert client.get("/api/custom/sample/wordcloud").json()["rows"][0][1] > 0  # 머리글 없음


def test_jobs_list_and_analysis_routes(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    job = wait(client, client.post(f"/api/datasets/{ds}/refine", json={}).json()["job_id"])
    listed = client.get("/api/jobs?kind=refine").json()
    assert listed[0]["id"] == job["id"] and listed[0]["ds"] == ds and "result" not in listed[0]
    url = f"/api/datasets/{ds}/versions/1/analysis"
    assert client.get(f"{url}/word_freq").json() == {}
    assert client.put(f"{url}/word_freq", json={"words": ["사과"]}).json()["words"] == ["사과"]
    assert client.get(f"{url}/word_freq").json()["words"] == ["사과"]
    assert client.get(f"{url}/nope").status_code == 404
    assert client.get(f"/api/datasets/{ds}").json()["size"] > 0


def test_collect_validation_and_multi_keyword_dataset(client, monkeypatch):
    import academic_crawler.local.collect as lc
    body = {"keywords": ["사과"], "sources": ["naver:news"], "start": "2026-01-01", "end": "2026-03-31"}
    assert client.post("/api/collect", json={**body, "keywords": ["사과", "사과 "]}).json()["detail"] == "중복된 키워드가 있습니다."
    assert client.post("/api/collect", json={**body, "keywords": list("가나다라마바")}).json()["detail"] == "최대 5개까지 등록 가능"
    r = client.post("/api/collect", json={**body, "unit": "D"})
    assert r.status_code == 400 and r.json()["detail"].startswith("일 단위수집은 60일 이하로")
    assert client.post("/api/collect", json={**body, "end": "2025-12-31"}).json()["detail"] == "종료일자는 시작일자보다 커야합니다."
    seen = {}

    def fake(keywords, sources, limit, start, end, full_text, unit=None):
        seen.update(keywords=keywords, unit=unit, limit=limit)
        return [{"source": "naver:news", "title": f"{k} 기사", "content": "x", "url": f"u{k}", "date": "2026-02-01", "keyword": k}
                for k in keywords]
    monkeypatch.setattr(lc, "collect", fake)
    # TEXTOM 단어추가: 같은 조건으로 단어마다 수집리스트를 따로 만든다
    jobs = [wait(client, j) for j in client.post("/api/collect", json={**body, "keywords": ["사과", "배"], "unit": "M"}).json()["jobs"]]
    metas = [client.get(f"/api/datasets/{j['result']['dataset']}").json() for j in jobs]
    assert [m["name"] for m in metas] == ["사과", "배"] and seen["unit"] == "M" and seen["limit"] is None
    assert metas[0]["info"]["unit"] == "M" and metas[0]["info"]["keywords"] == ["사과"]
    docs = client.get(f"/api/datasets/{metas[1]['id']}/docs?src=naver:news").json()
    assert [d["keyword"] for d in docs["rows"]] == ["배"]
    chans = client.get(f"/api/datasets/{metas[0]['id']}/channels").json()
    assert chans[0]["source"] == "naver:news" and chans[0]["count"] == 1 and chans[0]["size"] > 0
    assert {j["title"] for j in client.get("/api/jobs?kind=collect").json()} == {"사과", "배"}


def test_academic_collect_and_sources(client, monkeypatch):
    from academic_crawler.local import academic
    monkeypatch.setattr(academic, "collect", lambda kws, s, e: [
        {"source": "kci:article", "title": "논문", "content": "국문 초록", "abstract_en": "English", "url": "k1",
         "date": "2024-06-01", "keyword": kws[0]}])
    job = wait(client, client.post("/api/collect/academic", json={"keywords": ["웰빙"], "start_year": 2020, "end_year": 2026}).json()["jobs"][0])
    meta = client.get(f"/api/datasets/{job['result']['dataset']}").json()
    assert meta["origin"] == "academic" and client.get(f"/api/datasets/{meta['id']}/docs").json()["rows"][0]["abstract_en"] == "English"
    rows = {r["id"]: r for r in client.get("/api/sources").json()}
    assert rows["google:news"]["has_key"] and "kci:article" in rows and rows["daum:news"]["unavailable"]


def test_counts_and_positional_upload(client, monkeypatch, tmp_path):
    import academic_crawler.local.collect as lc
    monkeypatch.setattr(lc, "counts", lambda w: [{"source": "naver:blog", "total": 12}])
    out = client.get("/api/collect/counts", params={"keyword": "사과, 배"}).json()
    assert [o["keyword"] for o in out] == ["사과", "배"] and out[0]["rows"][0]["total"] == 12
    assert client.get("/api/collect/counts", params={"keyword": "a,b,c,d,e,f"}).status_code == 400
    path = tmp_path / "mine.csv"
    pd.DataFrame({"헤드": ["제목1", "제목2"], "내용": ["본문1", "본문2"], "출처": ["news", ""], "일자": ["2022-01-31", "x"]}).to_csv(
        path, index=False, encoding="cp949")
    up = client.post("/api/upload", files={"file": ("mine.csv", path.read_bytes())}).json()
    meta = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "mine"}).json()
    rows = client.get(f"/api/datasets/{meta['id']}/docs").json()["rows"]
    assert [(r["title"], r["content"], r["source"], r["date"]) for r in rows] == [
        ("제목1", "본문1", "news", "2022-01-31"), ("제목2", "본문2", "upload", "")]
    up = client.post("/api/upload", files={"file": ("lines.txt", "첫 문서\n\n둘째 문서\n".encode())}).json()
    meta = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "lines"}).json()
    assert meta["count"] == 2


def upload_import(client, path):
    up = client.post("/api/upload", files={"file": (path.name, path.read_bytes())}).json()
    meta = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": path.stem}).json()
    return meta, client.get(f"/api/datasets/{meta['id']}/docs").json()["rows"]


def test_upload_example_keeps_channel_and_date(client, tmp_path):
    path = tmp_path / "보유데이터_예시.xlsx"
    path.write_bytes(client.get("/api/upload/example").content)
    meta, rows = upload_import(client, path)  # MCP 경로: 컬럼을 보내지 않는다
    assert [(r["source"], r["date"]) for r in rows] == [("news", "2026-01-31"), ("blog", "2026-01-31")]
    up = client.post("/api/upload", files={"file": (path.name, path.read_bytes())}).json()  # 화면 경로: 찾은 컬럼을 되돌려 보낸다
    meta = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "화면", "title_col": up["detected"]["title"],
                                                   "content_col": up["detected"]["content"]}).json()
    assert [r["source"] for r in client.get(f"/api/datasets/{meta['id']}/docs").json()["rows"]] == ["news", "blog"]


def test_bigkinds_export_is_recognised(client, tmp_path):
    path = tmp_path / "NewsResult_20240301-20240331.xlsx"
    pd.DataFrame({"뉴스 식별자": ["01100101.20240315093000001", "02100201.20240316120000002"], "일자": [20240315, 20240316],
                  "언론사": ["경향신문", "한겨레"], "기고자": ["홍길동", ""], "제목": ["디지털 웰빙 확산", "청소년 디톡스"],
                  "키워드": ["디지털,웰빙,확산", "청소년,디톡스"], "본문": ["스마트폰 사용 시간을 줄인다.", "방학 프로그램을 연다."],
                  "URL": ["https://www.khan.co.kr/1", ""]}).to_excel(path, index=False)
    meta, rows = upload_import(client, path)
    assert meta["channels"] == {"bigkinds:news": 2} and meta["period"] is not None
    assert [(r["source"], r["title"], r["content"], r["date"], r["url"]) for r in rows] == [
        ("bigkinds:news", "디지털 웰빙 확산", "스마트폰 사용 시간을 줄인다.", "2024-03-15", "https://www.khan.co.kr/1"),
        ("bigkinds:news", "청소년 디톡스", "방학 프로그램을 연다.", "2024-03-16", "")]

    meta, _ = upload_import(client, textom_xlsx(tmp_path / "textom.xlsx"))  # TEXTOM 정제 xlsx 는 그대로 채널·정제데이터
    assert meta["channels"] == {"naver:news": 1, "daum:blog": 1}
    assert client.get(f"/api/datasets/{meta['id']}").json()["versions"][0]["v"] == 1

    plain = tmp_path / "plain.xlsx"  # 뉴스 식별자가 없으면 빅카인즈가 아니다
    pd.DataFrame({"제목": ["t"], "본문": ["b"], "일자": [20240315], "언론사": ["경향신문"]}).to_excel(plain, index=False)
    assert [r["source"] for r in upload_import(client, plain)[1]] == ["upload"]

    positional = tmp_path / "pos.xlsx"  # D열 날짜가 정수 YYYYMMDD 여도 1970년이 되지 않는다
    pd.DataFrame({"헤드": ["t"], "내용": ["b"], "출처": ["news"], "날": [20240315]}).to_excel(positional, index=False)
    assert [(r["source"], r["date"]) for r in upload_import(client, positional)[1]] == [("news", "2024-03-15")]


def test_refine_merge_names_and_groups(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    ids = []
    for name in ("사과", "배"):
        up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
        ids.append(client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": name, "content_col": "본문"}).json()["id"])
    job = wait(client, client.post("/api/refine", json={"ids": ids, "merge": True, "options": {"dedup": False}}).json()["jobs"][0])
    merged = client.get(f"/api/datasets/{job['result']['dataset']}").json()
    assert merged["name"] == "사과 외 1개의 데이터" and merged["count"] == 4  # TEXTOM 통합 이름
    jobs = client.post("/api/refine", json={"ids": ids, "merge": False, "options": {}}).json()["jobs"]
    assert len(jobs) == 2 and all(wait(client, j)["state"] == "done" for j in jobs)
    vers = client.get(f"/api/datasets/{ids[0]}").json()["versions"]
    assert [(v["v"], v["root"]) for v in vers] == [(1, 1), (2, 2)]  # TEXTOM 정제데이터 v1, 새 전처리 v2 는 각자 그룹
    edited = client.post(f"/api/datasets/{ids[0]}/versions/2/edit", json={"changes": [["사과", "능금"]]}).json()
    assert edited["root"] == 2
    assert client.patch(f"/api/datasets/{ids[0]}/versions/2", json={"name": "새 이름", "memo": " 메모 "}).json()["memo"] == "메모"


def test_lan_clients_only_from_allowed_networks(monkeypatch):
    from academic_crawler.web import app as web
    monkeypatch.setattr(web, "ALLOW", web.parse_allow("192.168.1.0/24"))
    get = lambda host: TestClient(web.app, base_url="http://localhost:8765", client=(host, 50000)).get("/api/limits")  # noqa: E731
    assert get("127.0.0.1").status_code == 200 and get("192.168.1.42").status_code == 200
    blocked = get("10.0.0.7")
    assert blocked.status_code == 403 and "ACRAWL_WEB_ALLOW" in blocked.json()["detail"]
    assert get("::ffff:192.168.1.42").status_code == 200
    monkeypatch.setattr(web, "ALLOW", [])  # 비우면 이 컴퓨터만
    assert get("192.168.1.42").status_code == 403 and get("127.0.0.1").status_code == 200


def test_host_must_be_an_address_or_a_local_name(monkeypatch):
    """DNS 리바인딩: 남의 도메인 이름을 이 컴퓨터 주소로 바꿔 놓은 페이지의 요청은 접속 주소가 허용돼도 받지 않는다."""
    monkeypatch.setattr(web, "ALLOW", web.parse_allow("192.168.1.0/24"))

    def get(client, host):
        return TestClient(web.app, client=(client, 50000)).get("/api/limits", headers={"host": host}).status_code
    assert get("192.168.1.42", "evil.example") == 403 and get("127.0.0.1", "evil.example:8765") == 403
    assert get("192.168.1.42", "192.168.1.28:8765") == 200 and get("127.0.0.1", "localhost:8765") == 200
    assert get("127.0.0.1", "[::1]:8765") == 200 and get("192.168.1.42", "my-mac.local:8765") == 200
    assert get("127.0.0.1", "[::1") == 403 and get("127.0.0.1", "0.0.0.0:8765") == 403
    assert TestClient(web.app).get("/api/limits", headers={"host": "evil.example"}).status_code == 200  # 앱 안 호출(MCP stdio)


def test_mcp_without_slash_moves_to_mcp_slash():
    res = TestClient(web.app, base_url="http://localhost:8765").post("/mcp", json={}, follow_redirects=False)
    assert res.status_code == 308 and res.headers["location"] == "/mcp/"


def test_web_command_rejects_bad_allow():
    from typer.testing import CliRunner

    from academic_crawler.cli import app as cli
    r = CliRunner().invoke(cli, ["web", "--no-open", "--allow", "192.168.1.0/33"])
    assert r.exit_code == 2 and "ACRAWL_WEB_ALLOW" in r.output
