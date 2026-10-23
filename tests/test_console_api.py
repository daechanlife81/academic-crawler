import io
import time

import pandas as pd
from fastapi.testclient import TestClient

import academic_crawler.web.app as web


def _client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    return TestClient(web.app)


def _wait(client, job_id):
    for _ in range(300):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("job timeout")


def test_xlsx_and_wordfile_example(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    r = client.post("/api/xlsx", json={"name": "단어/선택", "sheets": [{"name": "빈도[1]", "columns": ["단어", "빈도"], "rows": [["사과", 3]]}]})
    assert r.status_code == 200
    df = pd.read_excel(io.BytesIO(r.content), sheet_name=None)
    assert list(df) == ["빈도_1_"] and df["빈도_1_"].iloc[0].tolist() == ["사과", 3]
    words = pd.read_excel(io.BytesIO(client.get("/api/wordfile-example").content))
    assert list(words.columns) == ["단어"] and len(words) > 1


def test_version_pos_counts_recomputed_for_old_versions(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    path = tmp_path / "a.csv"
    pd.DataFrame({"제목": ["날씨가 좋다", "날씨가 좋다"], "본문": ["추운 겨울", "추운 겨울"]}).to_csv(path, index=False)
    up = client.post("/api/upload", files={"file": ("a.csv", path.read_bytes())}).json()
    ds = client.post("/api/upload/import", json={"upload_id": up["upload_id"], "name": "날씨"}).json()["id"]
    job = _wait(client, client.post("/api/refine", json={"ids": [ds], "options": {"pos": ["noun", "adjective"]}}).json()["jobs"][0])
    v = job["result"]["version"]
    first = client.get(f"/api/datasets/{ds}/versions/{v}/pos").json()
    # 품사 기준 단어 개수는 원문 기준: 중복으로 비운 둘째 문서도 센다 (같은 단어라 수는 같다)
    assert first["analyzer"] == "kiwi" and first["pos_counts"]["noun"] == 2 and first["pos_counts"]["adjective"] == 2
    # 예전 버전처럼 품사별 단어 수가 없으면 저장된 전처리 옵션으로 다시 세어 남긴다
    import json
    store = web.store()
    raw = store._dir(ds) / "versions" / f"{v}.json"
    data = json.loads(raw.read_text(encoding="utf-8"))
    data.pop("pos_counts", None)
    raw.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    again = client.get(f"/api/datasets/{ds}/versions/{v}/pos").json()
    assert again["pos_counts"] == first["pos_counts"] and "pos_counts" in store.version(ds, v)
