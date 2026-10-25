import io
import json
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from typer.testing import CliRunner

from academic_crawler import cli, mcp_server, research_cli
from academic_crawler.local import academic, openalex
from academic_crawler.web import app as web


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path)
    monkeypatch.setattr(web, "JOBS", {})
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    client = TestClient(web.app)
    monkeypatch.setattr(mcp_server, "_client", lambda: client)
    return client


def wait(client, job):
    for _ in range(500):
        value = client.get(f"/api/jobs/{job}").json()
        if value["state"] != "running":
            assert value["state"] == "done", value
            return value["result"]
        time.sleep(0.01)
    raise AssertionError("job timeout")


BODY = {"keywords": ["digital wellbeing"], "start_year": 2020, "end_year": 2026, "provider": "openalex", "limit": 101}


def partial(docs=None):
    return {"docs": docs if docs is not None else [{"title": "Paper", "content": "Abstract", "source": "openalex:work",
             "doi": "10.1234/paper", "openalex_id": "https://openalex.org/W1", "cited_by_count": 0}],
            "keywords": [{"keyword": BODY["keywords"][0], "total": 500, "returned": 1, "requests": 2,
                          "complete": False, "reason": "http_429"}], "requests": 2, "complete": False,
            "retrieved_at": "2026-10-25T00:00:00Z", "scope": "metadata only"}


def test_openalex_estimate_and_explicit_account_approval(api, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "FAKE-SECRET")
    estimate = api.post("/api/collect/academic/estimate", json={**BODY, "use_api_key": True})
    assert estimate.status_code == 200
    assert estimate.json()["requests"] == 2 and estimate.json()["usd"] == 0.002
    assert estimate.json()["prepaid_possible"]
    assert "FAKE-SECRET" not in estimate.text
    assert api.post("/api/collect/academic", json={**BODY, "use_api_key": True}).status_code == 400
    assert not web.JOBS
    monkeypatch.delenv("OPENALEX_API_KEY")
    assert api.post("/api/collect/academic", json={**BODY, "use_api_key": True, "approved_usage": True}).status_code == 400
    sources = {s["id"]: s for s in api.get("/api/sources").json()}
    assert sources["openalex:work"] == {"id": "openalex:work", "has_key": False, "anonymous": True}


def test_openalex_partial_results_are_saved_with_scope_and_status(api, monkeypatch):
    seen = []
    def collect(*args, **kwargs):
        seen.append((args, kwargs))
        return partial()
    monkeypatch.setattr(openalex, "collect", collect)
    started = api.post("/api/collect/academic", json=BODY)
    result = wait(api, started.json()["jobs"][0])
    assert not result["complete"] and result["keywords"][0]["reason"] == "http_429"
    meta = web.store().get(result["dataset"])
    assert meta["origin"] == "academic" and meta["info"]["collection"]["requests"] == 2
    assert web.store().docs(meta["id"])[0]["cited_by_count"] == 0
    assert seen[0][0] == (BODY["keywords"], 2020, 2026, 101)
    assert seen[0][1]["use_api_key"] is False
    listed = api.get("/api/jobs", params={"kind": "academic"}).json()[0]
    assert listed["state"] == "done" and listed["result"]["dataset"] == meta["id"]
    assert listed["result"] == {k: result[k] for k in ("dataset", "complete", "requests", "keywords")}
    # 수집리스트는 저장된 데이터셋이 있으면 별도의 완료 작업 행을 만들지 않는다.
    assert not (listed["state"] != "done" or not listed["result"].get("dataset"))


@pytest.mark.parametrize("complete,reason", [(True, "complete"), (False, "http_429")])
def test_zero_results_keep_status_without_empty_dataset(api, monkeypatch, complete, reason):
    output = partial([])
    output["complete"] = complete
    output["keywords"][0].update(total=0 if complete else 500, returned=0, complete=complete, reason=reason)
    monkeypatch.setattr(openalex, "collect", lambda *a, **kw: output)
    result = wait(api, api.post("/api/collect/academic", json=BODY).json()["jobs"][0])
    assert result["complete"] is complete and "dataset" not in result and not web.store().list()
    listed = api.get("/api/jobs").json()[0]
    assert listed["state"] == "done" and "dataset" not in listed["result"]
    assert listed["result"]["complete"] is complete and listed["result"]["keywords"][0]["reason"] == reason
    assert listed["result"]["keywords"][0]["returned"] == 0


def test_kci_default_call_and_validation_remain_compatible(api, monkeypatch):
    calls = []
    def collect(words, start, end):
        calls.append((words, start, end))
        return [{"source": "kci:article", "title": "KCI paper", "content": "초록"}]
    monkeypatch.setattr(academic, "collect", collect)
    legacy = {k: v for k, v in BODY.items() if k not in ("provider", "limit")}
    result = wait(api, api.post("/api/collect/academic", json=legacy).json()["jobs"][0])
    assert calls == [(BODY["keywords"], 2020, 2026)]
    assert web.store().get(result["dataset"])["info"]["sources"] == ["kci:article"]
    listed = api.get("/api/jobs").json()[0]
    assert listed["state"] == "done" and listed["result"] == {"dataset": result["dataset"]}
    for bad in ({"provider": "other"}, {"limit": 1001}, {"start_year": 2027}, {"keywords": ["x", "x"]}):
        assert api.post("/api/collect/academic", json={**BODY, **bad}).status_code in (400, 422)


def test_jobs_list_exposes_only_small_academic_status_and_preserves_other_jobs(api):
    common = {"title": "fixture", "state": "done", "message": "완료", "ds": "", "created": "2026-10-25T00:00:00",
              "file": "/private/results.xlsx"}
    web.JOBS["academic"] = {**common, "id": "academic", "kind": "academic", "result": {
        "dataset": "123456abcdef", "complete": False, "requests": 2, "docs": [{"content": "large"}],
        "table": {"rows": ["large"]}, "file": "/private/analysis.json", "scope": "not needed in job list",
        "keywords": [{"keyword": str(i), "total": 1000, "returned": 1, "requests": 2, "complete": False,
                      "reason": "http_429", "file": "/private/detail.json", "table": ["large"]} for i in range(8)]}}
    web.JOBS["analysis"] = {**common, "id": "analysis", "kind": "analysis", "result": {"table": ["large"]}}
    rows = {row["id"]: row for row in api.get("/api/jobs").json()}
    assert "file" not in rows["academic"] and "file" not in rows["analysis"] and "result" not in rows["analysis"]
    summary = rows["academic"]["result"]
    assert set(summary) == {"dataset", "complete", "requests", "keywords"} and len(summary["keywords"]) == 5
    assert all(set(k) == {"keyword", "total", "returned", "requests", "complete", "reason"} for k in summary["keywords"])
    assert "/private/" not in json.dumps(rows)
    assert [r["id"] for r in api.get("/api/jobs", params={"kind": "analysis"}).json()] == ["analysis"]


def academic_datasets():
    st = web.store()
    a = st.create("KCI", "academic", [{"source": "kci:article", "title": "=not a formula", "content": "국문 초록",
                  "doi": "DOI:10.1234/PAPER", "authors": ["동명이인"]}])["id"]
    b = st.create("OpenAlex", "academic", [{"source": "openalex:work", "title": "Global", "content": "Abstract",
                  "doi": "https://doi.org/10.1234/paper", "openalex_id": "https://openalex.org/W1",
                  "cited_by_count": 0, "referenced_works": []}])["id"]
    return a, b


def test_comparison_preserves_originals_and_cli_mcp_share_results(api, tmp_path):
    a, b = academic_datasets()
    before = {ds: web.store().docs(ds) for ds in (a, b)}
    data = api.post("/api/academic/analyze", json={"dataset_ids": [a, b]}).json()
    assert data["summary"]["input_rows"] == 2 and data["summary"]["unique_works"] == 1
    assert {r["dataset"] for r in data["works"][0]["records"]} == {a, b}
    assert data["works"][0]["cited_by_count"] == 0
    assert "국가" in data["methodology"]["comparison"]
    via_mcp = mcp_server.acrawl_academic_analysis([a, b])
    assert via_mcp["input_hash"] == data["input_hash"]
    runner = CliRunner()
    out = runner.invoke(research_cli.app, ["academic", a, b])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["summary"] == data["summary"]
    target = tmp_path / "comparison.json"
    saved = runner.invoke(research_cli.app, ["academic", a, b, "-o", str(target)])
    assert saved.exit_code == 0, saved.output
    assert json.loads(target.read_text())["input_hash"] == data["input_hash"]
    assert before == {ds: web.store().docs(ds) for ds in (a, b)}


def test_export_preserves_snapshot_and_escapes_spreadsheet_formulas(api):
    a, b = academic_datasets()
    response = api.get("/api/academic/export", params={"dataset_ids": [a, b], "fmt": "xlsx"})
    assert response.status_code == 200, response.text[:100]
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook["works"].cell(2, 7).data_type != "f"
    assert not any(c.data_type == "f" for sheet in workbook for row in sheet for c in row)
    chunks = pd.read_excel(io.BytesIO(response.content), sheet_name="snapshot").sort_values("part")
    payload = json.loads("".join(chunks["json"].map(lambda s: s.removeprefix("json:"))))
    assert payload["works"][0]["title"] == "=not a formula"
    assert payload["summary"]["unique_works"] == 1
    for params in ({"dataset_ids": [a, a]}, {"dataset_ids": ["bad"]}, {"dataset_ids": [a] * 6}, {"dataset_ids": [a], "fmt": "zip"}):
        assert api.get("/api/academic/export", params=params).status_code in (400, 422)


def test_cli_openalex_estimate_anonymous_and_account_opt_in(api, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(openalex, "collect", lambda *a, **kw: calls.append(kw) or partial())
    runner = CliRunner()
    args = ["local", "academic", "-k", "test", "--start-year", "2020", "--end-year", "2026", "--provider", "openalex", "--limit", "101"]
    assert runner.invoke(cli.app, args + ["--estimate-only"]).exit_code == 0
    assert not calls
    output = tmp_path / "papers.jsonl"
    anonymous = runner.invoke(cli.app, args + ["-o", str(output)])
    assert anonymous.exit_code == 0, anonymous.output
    assert calls[-1]["use_api_key"] is False and output.is_file()
    assert not json.loads(output.with_suffix(".jsonl.meta.json").read_text())["complete"]
    before = len(calls)
    declined = runner.invoke(cli.app, args + ["--use-api-key"], input="n\n")
    assert declined.exit_code == 1 and len(calls) == before


def test_xlsx_snapshot_handles_long_and_formula_boundary_text(api):
    from academic_crawler.web.scholarly import analyze_datasets, export_analysis
    a, _ = academic_datasets()
    data = analyze_datasets([a])
    data["works"][0]["records"][0]["content"] = "x" * 35000 + "=unsafe()"
    body, _ = export_analysis(data, "xlsx")
    chunks = pd.read_excel(io.BytesIO(body), sheet_name="snapshot").sort_values("part")
    payload = json.loads("".join(chunks["json"].map(lambda s: s.removeprefix("json:"))))
    assert payload == data
