import io
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import academic_crawler.web.app as web


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
    monkeypatch.setattr(web, "JOBS", {})
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    return TestClient(web.app)


def dataset():
    st = web.store()
    ds = st.create("맛 연구", "upload", [{"title": "", "content": "맛은 좋지만 가격이 비싸다.", "source": "upload:review"},
                                        {"title": "", "content": "맛은 별로다.", "source": "upload:review"}])["id"]
    st.add_version(ds, [{**d, "text": d["content"], "tokens": ["맛", "가격"]} for d in st.docs(ds)], {"options": {}})
    return ds


def wait(client, job):
    for _ in range(1500):
        result = client.get(f"/api/jobs/{job}").json()
        if result["state"] != "running":
            return result
        time.sleep(0.02)
    raise AssertionError("job timeout")


def test_review_mapping_preview_validation_and_default_import(api):
    raw = "제목,의견,별점,척도,ID\n좋아요,맛있다,4,5,001\n보통,너무 비싸다,3,5,002\n".encode()
    up = api.post("/api/upload", files={"file": ("reviews.csv", raw)}).json()
    body = {"upload_id": up["upload_id"], "preset": "review", "mapping": {
        "title": "제목", "content": "의견", "rating": "별점", "rating_scale": "척도", "platform_id": "ID"}}
    preview = api.post("/api/upload/preview", json=body)
    assert preview.status_code == 200 and preview.json()["total"] == 2 and not preview.json()["errors"]
    imported = api.post("/api/upload/import", json={**body, "name": "리뷰"})
    assert imported.status_code == 200, imported.text
    row = api.get(f"/api/datasets/{imported.json()['id']}/docs/1").json()
    assert row["rating"] == 4 and row["rating_scale"] == 5 and row["platform_id"] == "001"
    assert row["kind"] == "review"
    bad = api.post("/api/upload/preview", json={**body, "mapping": {"content": "없는열"}}).json()
    assert bad["errors"]


def test_approval_hash_budget_and_snapshot_references(api, monkeypatch):
    from academic_crawler.local import research_analysis as analysis
    ds = dataset()
    calls = []

    def execute(prepared, **kw):
        calls.append(prepared)
        return {"predictions": [{"sentence_id": s["id"], "aspect": "맛", "label": "positive", "probability": 0.9}
                                for s in prepared["sentences"]], "complete": True}

    monkeypatch.setattr(analysis, "execute", execute)
    body = {"version": 1, "taxonomy": [{"name": "맛", "description": "맛에 대한 평가"}]}
    response = api.post(f"/api/datasets/{ds}/research/prepare", json=body)
    assert response.status_code == 200, response.text
    run = response.json()
    base = f"/api/datasets/{ds}/research/{run['id']}"
    approval = {"input_hash": run["input_hash"], "approved": False, "request_budget": 100, "max_usd": 1}
    assert api.post(base + "/run", json=approval).status_code == 400
    assert api.post(base + "/run", json={**approval, "approved": True, "input_hash": "0" * 64}).status_code == 400
    assert api.post(base + "/run", json={**approval, "approved": True, "request_budget": 0}).status_code == 400
    assert not calls
    started = api.post(base + "/run", json={**approval, "approved": True})
    assert started.status_code == 200, started.text
    assert wait(api, started.json()["job_id"])["state"] == "done"
    done = api.get(base).json()
    assert done["status"] == "done" and len(calls) == 1
    assert done["summary"][0]["documents"] == 2
    assert api.post(base + "/run", json={**approval, "approved": True}).status_code == 400
    s = done["prepared"]["sentences"][0]
    annotated = api.post(base + "/annotations", json={"sentence_id": s["id"], "aspect": "맛", "label": "negative"}).json()
    assert annotated["summary"][0]["negative"] == 1
    ev = api.get(base + "/evidence", params={"aspect": "맛", "size": 1, "page": 2}).json()
    assert ev["total"] == 2 and len(ev["rows"]) == 1
    assert api.get(base + "/evidence", params={"page": 0}).status_code == 422
    web.store().delete_version(ds, 1)
    assert api.get(base).json()["stale"]
    xlsx = api.get(base + "/export", params={"fmt": "xlsx"})
    assert len(pd.read_excel(io.BytesIO(xlsx.content), sheet_name="documents")) == 2
    assert api.get(base + "/evidence", params={"aspect": "맛"}).json()["total"] == 2


def test_extra_masking_prevents_content_rewrite(api):
    ds = dataset()
    body = {"version": 1, "kind": "suggest"}
    prepared = api.post(f"/api/datasets/{ds}/research/prepare", json=body).json()
    s = prepared["prepared"]["sentences"][0]
    new = {**body, "masked_overrides": {s["id"]: "█" * len(s["masked_text"])}}
    masked = api.post(f"/api/datasets/{ds}/research/prepare", json=new)
    assert masked.status_code == 200
    assert masked.json()["input_hash"] != prepared["input_hash"]
    invalid = api.post(f"/api/datasets/{ds}/research/prepare", json={**body, "masked_overrides": {s["id"]: "다른 말"}})
    assert invalid.status_code == 400


def test_comments_use_existing_jobs_and_new_dataset(api, monkeypatch):
    from academic_crawler.local import comments
    ds = web.store().create("영상", "local", [{"source": "youtube", "title": "영상1", "content": "설명",
                                                "url": "https://www.youtube.com/watch?v=abcdefghijk"}])["id"]
    estimate = api.post(f"/api/datasets/{ds}/youtube-comments/estimate", json={}).json()
    assert estimate["max_documents"] == 100 and estimate["max_requests"] <= 100
    monkeypatch.setattr(comments, "collect", lambda *a, **k: {"docs": [
        {"source": "youtube:comment", "kind": "comment", "content": "댓글", "platform_id": "C1", "parent_id": "abcdefghijk"}],
        "videos": [{"id": "abcdefghijk", "complete": False, "reason": "request_budget"}], "requests": 1, "complete": False})
    started = api.post(f"/api/datasets/{ds}/youtube-comments", json={}).json()
    result = wait(api, started["job_id"])["result"]
    assert not result["complete"] and result["dataset"] != ds
    docs = web.store().docs(result["dataset"])
    assert docs[0]["parent_id"] == "abcdefghijk"


def test_live_word_evidence_uses_tokens_without_reanalysis(api):
    ds = dataset()
    response = api.get(f"/api/datasets/{ds}/versions/1/evidence", params={"word": "맛"})
    assert response.status_code == 200 and response.json()["total"] == 2
    assert api.get(f"/api/datasets/{ds}/versions/1/evidence", params={"topic": 1}).status_code == 400


def test_cli_and_mcp_read_the_same_research_record(api, tmp_path, monkeypatch):
    import json

    from typer.testing import CliRunner

    from academic_crawler import mcp_server, research_cli

    monkeypatch.setattr(mcp_server, "_client", lambda: api)
    ds = dataset()
    runner = CliRunner()
    made = runner.invoke(research_cli.app, ["prepare", ds, "--version", "1", "--kind", "snapshot"])
    assert made.exit_code == 0, made.output
    saved = json.loads(made.output)
    via_mcp = mcp_server.acrawl_research(ds, saved["id"])
    assert via_mcp["snapshot"] == saved["snapshot"]
    assert mcp_server.acrawl_evidence(ds, saved["id"], word="맛")["total"] == 2
    target = tmp_path / "research.zip"
    exported = runner.invoke(research_cli.app, ["export", ds, saved["id"], str(target)])
    assert exported.exit_code == 0, exported.output
    assert target.read_bytes().startswith(b"PK")
    listing = runner.invoke(research_cli.app, ["list", ds])
    assert json.loads(listing.output)["runs"][0]["id"] == saved["id"]


def test_topic_run_retains_exact_doc_assignments_after_edit(api):
    ds = dataset()
    job = web.version_topic(ds, 1, web.TopicReq(mode="lda", k=2, iterations=50))
    result = wait(api, job["job_id"])
    assert result["state"] == "done", result
    run_id = result["result"]["research_run"]
    base = f"/api/datasets/{ds}/research/{run_id}"
    saved = api.get(base).json()
    assert len(saved["result"]["topic_assignments"]) == 2
    assignments = saved["result"]["topic_assignments"]
    topic = assignments[0]["topic"]
    before = api.get(base + "/evidence", params={"topic": topic}).json()
    web.store().update_version(ds, 1, [{"no": 1, "content": "다른 내용", "tokens": ["교체"]}])
    after = api.get(base + "/evidence", params={"topic": topic}).json()
    assert after["stale"] and after["rows"] == before["rows"]


def test_suggestion_backend_failure_is_explained_without_raw_diagnostics(api, monkeypatch):
    from academic_crawler.local import research_analysis as analysis
    from academic_crawler.local.llm_backend import BackendError

    ds = dataset()

    def fail(*args, **kwargs):
        raise BackendError("generation_failed", attempts=1, errors=[
            {"backend": "copilot", "code": "authentication", "stderr": "private diagnostic"},
            {"backend": "codex", "code": "tools_not_disabled"}])

    monkeypatch.setattr(analysis, "suggest", fail)
    run = api.post(f"/api/datasets/{ds}/research/prepare", json={"kind": "suggest", "version": 1}).json()
    base = f"/api/datasets/{ds}/research/{run['id']}"
    job = api.post(base + "/run", json={"approved": True, "input_hash": run["input_hash"],
                                        "request_budget": 2, "max_usd": 0}).json()
    assert wait(api, job["job_id"])["state"] == "done"
    result = api.get(base).json()
    assert result["status"] == "partial" and "도구를 완전히 차단" in result["result"]["error"]
    assert result["result"]["errors"][0] == {"backend": "copilot", "code": "authentication"}
    assert "private diagnostic" not in str(result)
