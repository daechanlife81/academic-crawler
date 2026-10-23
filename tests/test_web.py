import time

import pandas as pd
import pytest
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


def test_textom_session_error_is_409(client):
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


def test_textom_routes_use_client(client):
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
    assert (meta["count"], meta["docs"], meta["analyzer"]) == (2, 1, "kiwi") and meta["pos_counts"]["noun"] == 2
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


def test_tables_extra_kinds_and_wordfile(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    q = "kinds=similarity,matrix2,edgelist&words=사과,농장,가격&rows=사과&cols=농장,가격&coef=jaccard"
    t = client.get(f"/api/datasets/{ds}/versions/1/tables?{q}").json()
    assert t["matrix2"]["rows"] == [["사과", 1, 1]] and t["similarity"]["columns"] == ["word", "사과", "농장", "가격"]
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
    assert r["paths"]["rows"][0][1] == "가격 → 사과 → 농장"
    assert client.get(f"/api/datasets/{ds}/versions/1/network?kinds=shortest").status_code == 400
    assert client.get(f"/api/datasets/{ds}/versions/1/network/download?kinds=attr").content.startswith(b"PK")


def test_topic_and_qap_jobs(client, tmp_path):
    src = textom_xlsx(tmp_path / "t.xlsx")
    up = client.post("/api/upload", files={"file": ("t.xlsx", src.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과", "content_col": "본문"}).json()["id"]
    job = wait(client, client.post(f"/api/datasets/{ds}/versions/1/topic", json={"k": 2, "n_words": 3}).json()["job_id"])
    assert job["state"] == "done", job
    assert {"topic_words", "topic_docs", "topic_map", "topic_info"} <= set(job["result"])
    perf = wait(client, client.post(f"/api/datasets/{ds}/versions/1/topic", json={"mode": "perf", "k_min": 2, "k_max": 3}).json()["job_id"])
    assert perf["result"]["topic_perf"]["total"] == 2

    w = ["a", "b", "c", "d"]
    m = pd.DataFrame([[0, 3, 1, 0], [3, 0, 2, 1], [1, 2, 0, 4], [0, 1, 4, 0]], index=pd.Index(w, name="word"), columns=w)
    m.to_excel(tmp_path / "m1.xlsx")
    (m * 2).to_excel(tmp_path / "m2.xlsx")
    files = [("files", ("m1.xlsx", (tmp_path / "m1.xlsx").read_bytes())), ("files", ("m2.xlsx", (tmp_path / "m2.xlsx").read_bytes()))]
    job = wait(client, client.post("/api/qap/corr", files=files, data={"permutations": "200"}).json()["job_id"])
    assert job["state"] == "done", job
    assert job["result"]["qap_corr"]["rows"][0][2] == 1.0
    reg = wait(client, client.post("/api/qap/reg", files=files, data={"permutations": "200"}).json()["job_id"])
    assert reg["result"]["qap_coef"]["rows"][1][0] == "m2"
    assert client.post("/api/qap/corr", files=files[:1]).status_code == 400


def test_senti_routes_bayes(client, tmp_path):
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
    assert client.get(f"/api/datasets/{ds}/versions/1/senti/template").content.startswith(b"PK")
    lab = labels().rename(columns={"text": "원문", "label": "감성"})
    lab.to_excel(tmp_path / "lab.xlsx", index=False)
    job = wait(client, client.post(f"/api/datasets/{ds}/versions/1/senti/doc", data={"method": "bayes"},
                                   files={"file": ("lab.xlsx", (tmp_path / "lab.xlsx").read_bytes())}).json()["job_id"])
    assert job["state"] == "done", job
    assert {"senti_summary", "senti_docs", "senti_metrics"} <= set(job["result"])
    assert client.post(f"/api/datasets/{ds}/versions/1/senti/doc", data={"method": "bayes"}).status_code == 400


def test_custom_files(client, tmp_path):
    from academic_crawler.local.pipeline import CUSTOM_TYPES
    for kind in CUSTOM_TYPES:
        r = client.get(f"/api/custom/example/{kind}")
        assert r.status_code == 200 and r.content.startswith(b"PK"), kind
        t = client.post("/api/tablefile", files={"file": (f"{kind}.xlsx", r.content)}).json()
        assert len(t["columns"]) >= 2 and t["rows"], kind
    assert client.get("/api/custom/example/nope").status_code == 404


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
