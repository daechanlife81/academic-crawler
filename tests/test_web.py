import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from academic_crawler.textom.client import TextomError
from academic_crawler.web import app as web


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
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
    assert list(refined.columns)[-1] == "정제데이터" and len(refined) == 2
    docs = client.get(f"/api/datasets/{meta['id']}/docs?q=농장").json()
    assert docs["total"] == 1

    assert client.delete(f"/api/datasets/{meta['id']}/versions/1").json()["ok"]
    assert client.delete(f"/api/datasets/{meta['id']}").json()["ok"]
    assert client.get(f"/api/datasets/{meta['id']}").status_code == 404


def test_upload_rejects_other_types(client):
    r = client.post("/api/upload", files={"file": ("a.txt", b"x")})
    assert r.status_code == 400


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
