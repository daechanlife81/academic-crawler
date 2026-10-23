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


def test_upload_textom_xlsx_autodetects_columns_and_analyzes(client, tmp_path):
    src = tmp_path / "textom.xlsx"
    pd.DataFrame({"번호": [1, 2], "제목": ["사과 가격", "사과 농장"], "본문": ["사과 가격이 올랐다", "사과 농장 체험"],
                  "채널": ["naver", "daum"], "세부채널": ["news", "blog"], "url": ["u1", "u2"]}).to_excel(src, index=False)
    up = client.post("/api/upload", files={"file": ("textom.xlsx", src.read_bytes())}).json()
    assert up["detected"] == {"title": "제목", "content": "본문"}

    job_id = client.post("/api/upload/analyze", json={
        "upload_id": up["upload_id"], "title_col": "제목", "content_col": "본문",
        "options": {"kinds": ["freq", "matrix"], "top": 5}}).json()["job_id"]
    job = wait(client, job_id)
    assert job["state"] == "done", job
    freq = job["result"]["freq"]
    assert freq["columns"] == ["word", "freq", "percent", "cum_percent"] and freq["rows"][0][:2] == ["사과", 4]
    assert job["result"]["matrix"]["columns"][0] == "word"
    assert client.get(f"/api/jobs/{job_id}/download").content.startswith(b"PK")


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
    bad = client.post("/api/textom/collect", json={"keywords": ["사과"], "start": "2026-10-07", "end": "2026-10-01",
                                                    "channels": ["naver_blog"]})
    assert bad.status_code == 400


def test_sources_reports_key_presence_without_values(client, monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "secret-value")
    monkeypatch.delenv("NAVER_CLIENT_ID", raising=False)
    rows = {r["id"]: r for r in client.get("/api/sources").json()}
    assert rows["daum:blog"]["has_key"] and not rows["naver:blog"]["has_key"]
    assert "secret-value" not in client.get("/api/sources").text
