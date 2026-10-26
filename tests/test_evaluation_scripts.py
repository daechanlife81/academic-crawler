"""Synthetic/fake-only evaluation contracts; no providers, weights, native tools or real data."""

import copy
import hashlib
import importlib.util
import json
import math
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

import httpx
import pytest

from academic_crawler.local import answers, research_analysis, senti


def _script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evaluate = _script("evaluate_discovery")
public = _script("check_public_sources")
local = _script("validate_local_ai")


@pytest.fixture(autouse=True)
def no_credentials_or_models(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("credential/model/native/provider helper is forbidden in this test")

    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(senti, "_load_key", forbidden)
    for module in (senti, answers, research_analysis):
        monkeypatch.setattr(module, "jev_ready", forbidden)
    monkeypatch.setattr(answers.llm_backend, "generate_json", forbidden)
    monkeypatch.setattr(evaluate.models, "status", forbidden)
    monkeypatch.setattr(evaluate.models, "setup", forbidden)
    monkeypatch.setattr(evaluate.embeddings, "search", forbidden)
    monkeypatch.setattr(local.media, "runtime_status", forbidden)
    monkeypatch.setattr(local.media, "transcribe", forbidden)
    monkeypatch.setattr(local.media, "frames", forbidden)
    monkeypatch.setattr(httpx, "HTTPTransport", forbidden)


def test_default_and_help_do_not_touch_external_helpers(capsys, monkeypatch):
    assert public.check()["status"] == local.validate()["status"] == "not_run"
    assert public.main([]) == local.main([]) == 0
    for module in (evaluate, public, local):
        with pytest.raises(SystemExit) as exit_info:
            module.main(["--help"])
        assert exit_info.value.code == 0
    monkeypatch.setattr(evaluate, "download_public", lambda: pytest.fail("implicit download"))
    assert evaluate.main([]) == 0
    assert "handcrafted synthetic pilot" in capsys.readouterr().out


def test_metrics_with_missing_hits_graded_relevance_and_positive_requirement():
    judgments = {"a": 3, "b": 1, "c": 0}
    score = evaluate.metrics(["c", "b"], judgments)
    assert score["MRR@10"] == 0.5
    assert score["Recall@10"] == 0.5
    assert score["nDCG@10"] == pytest.approx((1 / math.log2(3)) / (7 + 1 / math.log2(3)))
    assert evaluate.metrics([], judgments) == {"MRR@10": 0, "Recall@10": 0, "nDCG@10": 0}
    for ranked, qrels in [(["a", "a"], judgments), (["unknown"], judgments), ([], {"x": 0})]:
        with pytest.raises(ValueError):
            evaluate.metrics(ranked, qrels)


@pytest.mark.parametrize("mutation", [
    lambda f: f["documents"].append(f["documents"][0]),
    lambda f: f["queries"].append(f["queries"][0]),
    lambda f: f.pop("qrels"),
    lambda f: f["qrels"].append(f["qrels"][0]),
    lambda f: f["qrels"].pop(),
    lambda f: f["qrels"][0].update(score=0),
    lambda f: f["qrels"][0].update(score=True),
    lambda f: f["qrels"][0].update(**{"corpus-id": "unknown"}),
    lambda f: f["queries"][0].update(text="x" * 501),
    lambda f: f["documents"][0].update(text="x" * (evaluate.MAX_CHARACTERS + 1)),
    lambda f: f.update(source={"dataset": "unattributed"}),
    lambda f: f.update(pools=[{"query-id": "q0", "corpus-ids": ["d0", "d0"]}]),
])
def test_fixture_rejects_invalid_judgments_ids_and_bounds(mutation):
    fixture = evaluate.synthetic_fixture()
    mutation(fixture)
    with pytest.raises(ValueError):
        evaluate.validate_fixture(fixture)


def test_bounded_fixture_file(tmp_path):
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(evaluate.synthetic_fixture()))
    assert evaluate.load_fixture(path)["source"]["dataset"] == "handcrafted synthetic pilot"
    path.write_bytes(b"x" * (evaluate.MAX_FIXTURE_BYTES + 1))
    with pytest.raises(ValueError, match="8 MiB"):
        evaluate.load_fixture(path)
    path.write_bytes(b"{broken}")
    with pytest.raises(ValueError, match="invalid JSON"):
        evaluate.load_fixture(path)


def test_exact_query_pools_paired_calls_and_actual_fallback(monkeypatch):
    fixture = evaluate.synthetic_fixture()
    fixture["pools"] = [{"query-id": f"q{i}", "corpus-ids": [f"d{i}", f"d{i + 3}"]} for i in range(3)]
    fixture["qrels"] = [r for r in fixture["qrels"] if r["corpus-id"] in fixture["pools"][int(r["query-id"][1:])]["corpus-ids"]]
    calls, clears = [], []

    def search(docs, query, *, mode, limit):
        calls.append((query, mode, [doc["_id"] for doc in docs]))
        assert limit == 10
        return {"method": "tfidf", "parameters": {"n_components": 0}, "coverage": {"included": len(docs)},
                "results": [{"document": doc, "score": 0.5} for doc in docs]}

    monkeypatch.setattr(evaluate.semantic, "search", search)
    monkeypatch.setattr(evaluate.semantic, "_clear_fit_cache", lambda: clears.append(True))
    report = evaluate.evaluate(fixture)
    assert len(calls) == 12 and len(clears) == 6
    for cold, warm in zip(calls[::2], calls[1::2], strict=True):
        assert cold == warm
        assert len(cold[2]) == 2
    for run in report["runs"]:
        assert run["cold"]["method"] == "tfidf"
        assert run["cold"]["ranked_ids"][0] == fixture["pools"][int(run["query_id"][1:])]["corpus-ids"][0]
    assert report["complete"]


def test_e5_opt_in_readiness_and_owned_cache_pairing(monkeypatch):
    calls = []
    monkeypatch.setattr(evaluate.models, "status", lambda key: {"ready": False})
    report = evaluate.evaluate(run_local=True, methods=("embedding",))
    assert not report["complete"] and all(row["status"] == "not_run" for row in report["runs"])
    monkeypatch.setattr(evaluate.models, "status", lambda key: {"ready": True})

    def embedding(docs, query, *, limit, cache_dir):
        calls.append(cache_dir)
        assert "acrawl-relevance-" in str(cache_dir)
        return {"method": "embedding", "parameters": {"model": {"revision": "fake"}},
                "coverage": {"included": len(docs)}, "results": [{"document": docs[0]}]}

    monkeypatch.setattr(evaluate.embeddings, "search", embedding)
    assert evaluate.evaluate(run_local=True, methods=("embedding",))["complete"]
    assert calls[0] == calls[1] and calls[2] == calls[3] and calls[0] != calls[2]
    assert not calls[0].parent.exists()


def test_public_metadata_requires_full_published_pools():
    fixture = evaluate.synthetic_fixture()
    fixture["source"] = copy.deepcopy(evaluate.PUBLIC_SOURCE)
    with pytest.raises(ValueError, match="pinned metadata"):
        evaluate.validate_fixture(fixture)


def test_pinned_download_hash_budget_and_redirect_host(monkeypatch):
    data = b"fake-parquet"
    spec = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=data))) as client:
        assert evaluate._public_bytes(client, "https://huggingface.co/fixed", spec) == data
        with pytest.raises(ValueError, match="byte limit"):
            evaluate._public_bytes(client, "https://huggingface.co/fixed", {**spec, "bytes": 1})
        with pytest.raises(ValueError, match="size/hash"):
            evaluate._public_bytes(client, "https://huggingface.co/fixed", {**spec, "sha256": "0" * 64})
    seen = []

    def redirect(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://untrusted.example/private"})

    with (httpx.Client(transport=httpx.MockTransport(redirect)) as client,
          pytest.raises(ValueError, match="known Hugging Face")):
        evaluate._public_bytes(client, "https://huggingface.co/fixed", spec)
    assert len(seen) == 1
    assert sum(spec["bytes"] for spec in evaluate.PUBLIC_SOURCE["files"].values()) == 7690688


def test_public_download_builder_selects_full_three_pools_before_evaluation(monkeypatch):
    queries = [{"_id": f"dev_query{i}", "text": f"synthetic query {i}"} for i in range(4)]
    pools = [{"query-id": q["_id"], "corpus-ids": [f"candidate_{q['_id']}_{j:05d}" for j in range(100)]}
             for q in queries]
    docs = [{"_id": cid, "text": "x" * (508 if i == j == 0 else 253), "title": ""}
            for i, pool in enumerate(pools) for j, cid in enumerate(pool["corpus-ids"])]
    qrels = [{"query-id": pool["query-id"], "corpus-id": cid, "score": int(j < (2 if i < 2 else 1))}
             for i, pool in enumerate(pools) for j, cid in enumerate(pool["corpus-ids"])]
    tables = {"ko-queries": queries, "ko-top_ranked": pools, "ko-qrels": qrels, "ko-corpus": docs}
    row_counts = {"ko-queries": 213, "ko-top_ranked": 213, "ko-qrels": 21200, "ko-corpus": 21201}
    calls = []

    class ParquetFile:
        def __init__(self, stream):
            self.key = stream.read().decode()
            self.metadata = SimpleNamespace(num_rows=row_counts[self.key])

        def read(self):
            return SimpleNamespace(nbytes=1000, to_pylist=lambda: tables[self.key])

    arrow = ModuleType("pyarrow")
    arrow.parquet = SimpleNamespace(ParquetFile=ParquetFile)
    monkeypatch.setitem(sys.modules, "pyarrow", arrow)
    original_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original_client(transport=httpx.MockTransport(_fake_public)))

    def checked_bytes(client, url, spec):
        key = next(key for key, value in evaluate.PUBLIC_SOURCE["files"].items() if spec == value)
        assert evaluate.PUBLIC_SOURCE["revision"] in url
        calls.append(key)
        return key.encode()

    monkeypatch.setattr(evaluate, "_public_bytes", checked_bytes)
    fixture = evaluate.download_public()
    assert len(calls) == 4 and fixture["queries"] == queries[:3]
    assert len(fixture["documents"]) == len(fixture["qrels"]) == 300
    assert fixture["pools"] == pools[:3]
    assert sum(r["score"] for r in fixture["qrels"]) == 5
    row_counts["ko-qrels"] = 10**9
    with pytest.raises(ValueError, match="decoded row count"):
        evaluate.download_public()


def _fake_public(request):
    if request.url.host == "news.google.com":
        return httpx.Response(200, content=b"<rss><channel><item><title>Climate change evidence</title><link>https://example.org/news</link></item></channel></rss>")
    assert request.url.params["per_page"] == "3" and request.url.params["page"] == "1"
    assert "authorization" not in request.headers and "api_key" not in request.url.params
    return httpx.Response(200, json={"meta": {"count": 1}, "results": [
        {"id": "https://openalex.org/W123", "title": "Climate change study", "publication_date": "2025-01-01"}]})


def test_two_free_requests_use_production_collection_store_search_evidence():
    report = public.check(run_live=True, transport_factory=lambda: httpx.MockTransport(_fake_public))
    assert report["requests"] == 2 and report["complete"]
    assert report["credentialed_providers"]["status"] == "not_run"
    assert report["sources"][0]["complete"] is False
    assert report["sources"][1]["complete"] is True
    for row in report["sources"]:
        assert row["pipeline"]["dataset_documents"] == row["pipeline"]["evidence"] == 1
        assert row["pipeline"]["provenance_retained"]
        assert row["pipeline"]["external_answer_requests"] == 0


@pytest.mark.parametrize(("case", "reason", "count", "source_complete", "exit_code"), [
    ("partial_invalid", "invalid_records", 1, False, 1),
    ("incomplete_page", "incomplete_page", 1, False, 1),
    ("malformed_response", "malformed_response", 0, False, 1),
    ("http_error", "http_403", 0, False, 1),
    ("bounded_limit", "limit", 3, False, 0),
    ("complete", "complete", 1, True, 0),
])
def test_public_cli_propagates_provider_failures_but_allows_valid_bounded_samples(
        case, reason, count, source_complete, exit_code, monkeypatch, capsys):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.host == "news.google.com":
            return _fake_public(request)
        if case == "http_error":
            return httpx.Response(403, text="private provider error body")
        valid = {"id": "https://openalex.org/W123", "title": "Climate change study"}
        bodies = {
            "partial_invalid": {"meta": {"count": 2}, "results": [valid, {}]},
            "incomplete_page": {"meta": {"count": 10}, "results": [valid]},
            "malformed_response": {"meta": {"count": "invalid"}, "results": [valid]},
            "bounded_limit": {"meta": {"count": 10}, "results": [
                {**valid, "id": f"https://openalex.org/W{123 + index}"} for index in range(3)]},
            "complete": {"meta": {"count": 1}, "results": [valid]},
        }
        return httpx.Response(200, json=bodies[case])

    original_check = public.check
    monkeypatch.setattr(public, "check", lambda **kwargs: original_check(
        **kwargs, transport_factory=lambda: httpx.MockTransport(handler)))
    assert public.main(["--run-live"]) == exit_code
    report = json.loads(capsys.readouterr().out)
    assert len(requests) == report["requests"] == 2
    assert report["complete"] is (exit_code == 0)
    assert report["status"] == ("ok" if exit_code == 0 else "incomplete")
    assert report["sources"][0]["status"] == "ok"
    row = report["sources"][1]
    assert (row["reason"], row["count"], row["complete"]) == (reason, count, source_complete)
    assert row["status"] == ("ok" if exit_code == 0 else "incomplete")
    assert row["production_status"][0]["reason"] == reason
    if count:
        assert row["pipeline"]["dataset_documents"] == count
        assert row["pipeline"]["evidence"] == count
        assert row["pipeline"]["provenance_retained"]
    assert "private provider error body" not in json.dumps(report)


@pytest.mark.parametrize("response", [httpx.Response(403, text="secret payload"), httpx.Response(200, content=b"x" * (public.MAX_RESPONSE_BYTES + 1))])
def test_public_errors_no_retries_no_false_pass_or_raw_payload(response):
    report = public.check(run_live=True, transport_factory=lambda: httpx.MockTransport(lambda request: response))
    assert report["requests"] == 2 and not report["complete"]
    assert "secret payload" not in json.dumps(report)
    assert all(row["status"] != "ok" for row in report["sources"])


def test_public_empty_result_is_not_pass():
    def empty(request):
        return (httpx.Response(200, content=b"<rss/>") if request.url.host == "news.google.com" else
                httpx.Response(200, json={"meta": {"count": 0}, "results": []}))

    report = public.check(run_live=True, transport_factory=lambda: httpx.MockTransport(empty))
    assert not report["complete"] and [row["status"] for row in report["sources"]] == ["empty", "empty"]


def test_public_transport_enforces_budget_endpoint_and_auth_before_forwarding():
    forwarded, receipts = [], []
    transport = public.PublicTransport(httpx.MockTransport(lambda request: forwarded.append(request) or _fake_public(request)), receipts)
    valid = "https://news.google.com/rss/search?q=climate%20change"
    transport.handle_request(httpx.Request("GET", valid))
    for request in (httpx.Request("GET", valid), httpx.Request("GET", "https://untrusted.example/"),
                    httpx.Request("GET", "https://api.openalex.org/works?search=climate%20change&per_page=3&page=1",
                                  headers={"Authorization": "Bearer fake"})):
        with pytest.raises(ValueError):
            transport.handle_request(request)
    assert len(forwarded) == len(receipts) == 1


def test_error_rates_normalization_and_honest_korean_error():
    assert local.error_rates("Hello, WORLD!", "hello world")["WER"] == 0
    result = local.error_rates("다리 밑 수직", "다리 및 수직")
    assert result["CER"] == pytest.approx(1 / 5)
    assert result["WER"] == pytest.approx(1 / 3)
    assert local.error_rates("a", "")["CER"] == 1
    with pytest.raises(ValueError):
        local.error_rates("!!!", "text")


def _assets(tmp_path, monkeypatch):
    asr, manifest_rows = {}, []
    for config, original in local.ASR_ASSETS.items():
        record = {**original}
        data = config.encode()
        record.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        asr[config] = record
        manifest_rows.append({**record, "config": config, "dataset": "google/fleurs", "revision": local.FLEURS_REVISION,
                              "row": 0, "license": "CC-BY-4.0", "attribution": "test public fixture"})
        (tmp_path / record["filename"]).write_bytes(data)
    data = b"synthetic video"
    ocr = {**local.OCR_ASSET, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    (tmp_path / ocr["filename"]).write_bytes(data)
    monkeypatch.setattr(local, "ASR_ASSETS", asr)
    monkeypatch.setattr(local, "OCR_ASSET", ocr)
    manifest = {"version": 1, "asr": manifest_rows, "ocr": {**ocr, "license": "CC0-1.0", "attribution": "test synthetic fixture"}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return manifest


def test_manifest_hash_and_pinned_metadata_checked_before_runtime(tmp_path, monkeypatch):
    manifest = _assets(tmp_path, monkeypatch)
    local.load_assets(tmp_path)
    path = tmp_path / manifest["asr"][0]["filename"]
    path.write_bytes(b"x" * path.stat().st_size)
    with pytest.raises(ValueError, match="SHA256"):
        local.validate(run_local=True, assets=tmp_path)
    path.unlink()
    path.symlink_to(tmp_path / manifest["asr"][1]["filename"])
    with pytest.raises(ValueError, match="missing file"):
        local.load_assets(tmp_path)


def test_local_validation_fake_cores_keep_reference_recognition_settings(tmp_path, monkeypatch):
    _assets(tmp_path, monkeypatch)
    monkeypatch.setattr(local.models, "status", lambda: [{"key": key, "ready": True} for key in ("e5", "whisper", "ocr")])
    monkeypatch.setattr(local.media, "runtime_status", lambda: {key: {"ready": True, "version": "fake"} for key in ("ffmpeg", "ffprobe", "tesseract")})
    monkeypatch.setattr(local.embeddings, "search", lambda docs, query, **kwargs: {
        "results": [{"document": docs[1], "score": 0.2}], "method": "embedding", "parameters": {"model": "fake"}, "coverage": {"included": 3}})
    called = []

    def transcribe(path, *, work_dir, language):
        called.append(language)
        text = local.ASR_ASSETS["ko_kr" if language == "ko" else "en_us"]["ground_truth"].replace("밑", "및")
        return {"documents": [{"content": text}], "info": {"settings": {"language": language}, "model": "fake"}}

    monkeypatch.setattr(local.media, "transcribe", transcribe)
    monkeypatch.setattr(local.media, "frames", lambda path, **kwargs: {
        "frames": [{"text": "연구 자료 검색\nRESEARCH EVIDENCE 2026", "time_ms": 0}],
        "info": {"settings": {"max_frames": kwargs["max_frames"]}}})
    report = local.validate(run_local=True, assets=tmp_path)
    assert report["complete"] and called == ["ko", "en"]
    assert report["asr"][0]["quality"]["CER"] > 0
    assert "밑" in report["asr"][0]["reference"] and "및" in report["asr"][0]["recognized"]
    assert report["e5"]["ranked_ids"] == ["cat"]  # A worse-than-expected result remains visible.
    assert all(report["ocr"]["expected_text_present"].values())
    assert report["ocr"]["info"]["settings"]["max_frames"] == 2
    assert report["downloads"] == report["external_inference_requests"] == 0


def test_local_missing_readiness_is_not_run(tmp_path, monkeypatch):
    _assets(tmp_path, monkeypatch)
    monkeypatch.setattr(local.models, "status", lambda: [{"key": key, "ready": False} for key in ("e5", "whisper", "ocr")])
    monkeypatch.setattr(local.media, "runtime_status", lambda: {key: {"ready": False} for key in ("ffmpeg", "ffprobe", "tesseract")})
    report = local.validate(run_local=True, assets=tmp_path)
    assert not report["complete"]
    assert all(row["status"] == "not_run" for row in [report["e5"], *report["asr"], report["ocr"]])
