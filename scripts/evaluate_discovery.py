"""Bounded relevance pilots; local E5 and pinned public downloads require opt-in."""

import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from academic_crawler.local import embeddings, models, semantic

MAX_FIXTURE_BYTES = 8 * 1024 * 1024
MAX_DOCUMENTS, MAX_QUERIES, MAX_CHARACTERS = 1000, 20, 500_000
PUBLIC_SOURCE = {
    "dataset": "mteb/MIRACLReranking", "revision": "ab6f54eff185a84bc1f6ab96b56bc7df87433228",
    "split": "dev", "language": "ko", "license": "CC-BY-SA-4.0",
    "attribution": "MIRACL / MTEB authors and Wikipedia contributors",
    "url": "https://huggingface.co/datasets/mteb/MIRACLReranking",
    "files": {
        "ko-qrels": {"path": "ko-qrels/dev-00000-of-00001.parquet", "bytes": 136127,
                     "sha256": "cc0c68981c8f7c16bbc3169b0dd23ea49181e566affa5f42cb0deafc7f0df16d"},
        "ko-queries": {"path": "ko-queries/dev-00000-of-00001.parquet", "bytes": 9995,
                       "sha256": "4d327bb942403f28b54ad4e1f9f2bd7505e13313a432569d86bb9d4c747eba18"},
        "ko-top_ranked": {"path": "ko-top_ranked/dev-00000-of-00001.parquet", "bytes": 133276,
                          "sha256": "2e9ea2ae12b30c89621b17495c756790f67632aa6a1b927e94ffbd63558fbf35"},
        "ko-corpus": {"path": "ko-corpus/dev-00000-of-00001.parquet", "bytes": 7411290,
                      "sha256": "352fbd9eae8a95552b2f3ec2b49ce5dcb888bbe41a0108a802b66d896d4f3be4"},
    },
}
PUBLIC_SELECTION = "first 3 published Korean dev queries; complete 100-candidate published pools; not full-corpus retrieval"


def synthetic_fixture():
    """Handcrafted relevance labels are a synthetic pilot, never human benchmark qrels."""
    texts = ["기후 변화와 온실가스 배출 연구", "자동차와 승용차 교통 연구", "고양이와 반려동물 연구",
             "사과 과수원 농업 연구", "바다 해양 고래 연구", "철도와 대중교통 연구"]
    queries = ["기후 변화", "motor car", "feline companion"]
    return {
        "source": {"dataset": "handcrafted synthetic pilot", "license": "CC0-1.0",
                   "attribution": "acrawl synthetic fixtures", "labels": "handcrafted equivalents; no relevance model"},
        "selection": "six synthetic documents; Korean lexical, English/Korean synonym and cross-language cases",
        "documents": [{"_id": f"d{i}", "text": text} for i, text in enumerate(texts)],
        "queries": [{"_id": f"q{i}", "text": text} for i, text in enumerate(queries)],
        "qrels": [{"query-id": f"q{i}", "corpus-id": f"d{j}", "score": int(i == j)}
                  for i in range(3) for j in range(6)],
    }


def _indexed(rows, limit, name):
    if not isinstance(rows, list) or not 1 <= len(rows) <= limit:
        raise ValueError(f"{name}: bounded nonempty list required")
    indexed = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("_id"), str) or not 1 <= len(row["_id"]) <= 200:
            raise ValueError(f"{name}: string IDs required")
        if row["_id"] in indexed:
            raise ValueError(f"{name}: duplicate ID")
        text = row.get("text")
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError(f"{name}: nonempty text required")
        if name == "queries" and len(text.strip()) > 500:
            raise ValueError("queries: maximum 500 characters")
        if not isinstance(row.get("title", ""), str):
            raise ValueError(f"{name}: title must be text")  # noqa: TRY004 -- uniform fixture validation errors.
        indexed[row["_id"]] = row
    return indexed


def validate_fixture(fixture):
    if not isinstance(fixture, dict) or not isinstance(fixture.get("source"), dict):
        raise ValueError("fixture: source metadata required")  # noqa: TRY004 -- uniform fixture validation errors.
    if not all(isinstance(fixture["source"].get(k), str) and fixture["source"][k] for k in ("dataset", "license", "attribution")):
        raise ValueError("fixture: dataset/license/attribution required")
    docs = _indexed(fixture.get("documents"), MAX_DOCUMENTS, "documents")
    queries = _indexed(fixture.get("queries"), MAX_QUERIES, "queries")
    characters = sum(len(row["text"]) + len(row.get("title", "")) for row in docs.values())
    if characters > MAX_CHARACTERS:
        raise ValueError("fixture: character limit exceeded")
    pools = {qid: list(docs) for qid in queries}
    if "pools" in fixture:
        supplied = fixture["pools"]
        if not isinstance(supplied, list) or len(supplied) != len(queries):
            raise ValueError("pools: exactly one pool per query required")
        pools = {}
        for row in supplied:
            if (not isinstance(row, dict) or not isinstance(row.get("query-id"), str)
                    or row["query-id"] not in queries or row["query-id"] in pools):
                raise ValueError("pools: unknown/duplicate query")
            ids = row.get("corpus-ids")
            if not isinstance(ids, list) or not ids or not all(isinstance(cid, str) and cid in docs for cid in ids):
                raise ValueError("pools: known document IDs required")
            if len(ids) != len(set(ids)):
                raise ValueError("pools: duplicate document")
            pools[row["query-id"]] = ids
    rows = fixture.get("qrels")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_QUERIES * MAX_DOCUMENTS:
        raise ValueError("qrels: bounded nonempty judgments required")
    qrels = {qid: {} for qid in queries}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("qrels: judgment mapping required")  # noqa: TRY004 -- uniform fixture validation errors.
        qid, cid, score = row.get("query-id"), row.get("corpus-id"), row.get("score")
        if not isinstance(qid, str) or qid not in queries or not isinstance(cid, str) or cid not in pools[qid]:
            raise ValueError("qrels: unknown query/document or document outside query pool")
        if cid in qrels[qid] or type(score) is not int or not 0 <= score <= 4:
            raise ValueError("qrels: duplicate/invalid judgment")
        qrels[qid][cid] = score
    for qid in queries:
        if set(qrels[qid]) != set(pools[qid]) or not any(qrels[qid].values()):
            raise ValueError("qrels: complete pool judgments and at least one positive per query required")
    if fixture["source"]["dataset"] == PUBLIC_SOURCE["dataset"]:
        expected_queries = [f"dev_query{i}" for i in range(3)]
        expected_pools = {qid: [f"candidate_{qid}_{j:05d}" for j in range(100)] for qid in expected_queries}
        if (fixture["source"] != PUBLIC_SOURCE or list(queries) != expected_queries or pools != expected_pools
                or len(docs) != 300 or len(rows) != 300 or characters != 76155
                or sum(score > 0 for judgments in qrels.values() for score in judgments.values()) != 5
                or set(docs) != {cid for pool in pools.values() for cid in pool}):
            raise ValueError("public fixture: pinned metadata/full published pools/counts required")
    return docs, queries, pools, qrels


def load_fixture(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_FIXTURE_BYTES + 1)
    if len(data) > MAX_FIXTURE_BYTES:
        raise ValueError("fixture: maximum 8 MiB")
    try:
        fixture = json.loads(data)
    except (ValueError, UnicodeError):
        raise ValueError("fixture: invalid JSON") from None
    validate_fixture(fixture)
    return fixture


def metrics(ranked, judgments, k=10):
    if not any(score > 0 for score in judgments.values()):
        raise ValueError("metrics require positive qrels")
    if len(ranked) != len(set(ranked)) or any(cid not in judgments for cid in ranked):
        raise ValueError("ranking contains duplicate/unknown documents")
    selected = ranked[:k]
    relevant = sum(judgments[cid] > 0 for cid in selected)
    reciprocal = next((1 / rank for rank, cid in enumerate(selected, 1) if judgments[cid] > 0), 0.0)
    dcg = sum((2 ** judgments[cid] - 1) / math.log2(rank + 1) for rank, cid in enumerate(selected, 1))
    ideal = sum((2 ** score - 1) / math.log2(rank + 1)
                for rank, score in enumerate(sorted(judgments.values(), reverse=True)[:k], 1))
    return {f"MRR@{k}": reciprocal, f"Recall@{k}": relevant / sum(v > 0 for v in judgments.values()),
            f"nDCG@{k}": dcg / ideal}


def evaluate(fixture=None, *, run_local=False, methods=("tfidf", "lsa")):
    fixture = synthetic_fixture() if fixture is None else fixture
    docs, queries, pools, qrels = validate_fixture(fixture)
    if not methods or any(method not in ("tfidf", "lsa", "embedding") for method in methods):
        raise ValueError("methods: tfidf/lsa/embedding required")
    report = {"source": fixture["source"], "selection": fixture.get("selection", "declared fixture pools"),
              "fixture_sha256": hashlib.sha256(json.dumps(fixture, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
              "input": {"queries": len(queries), "documents": len(docs), "qrels": len(fixture["qrels"])},
              "limitations": ["Limited pilot; no universal quality claim or timing pass threshold.",
                              "Only positive-score core hits are ranked; absent hits contribute zero.",
                              "Ties retain declared pool order; scores are similarities, not confidence.",
                              "Input provenance is declared; only --download-public verifies original source-file hashes."],
              "timing": "Cold clears fitted TF-IDF/LSA via core helper or uses fresh owned numeric E5 cache. "
                        "Warm immediately repeats same query/pool/method. Shared model caches are untouched; "
                        "first E5 cold includes initialization only if not already initialized in this process. "
                        "Timing alone does not prove cache hits.", "runs": []}
    if fixture["source"]["dataset"] == PUBLIC_SOURCE["dataset"]:
        report["limitations"].append("Reranks each published 100-candidate pool; does not retrieve from the full 1.5M Korean corpus.")
    e5 = models.status("e5") if run_local and "embedding" in methods else None
    report["e5"] = e5 or {"status": "not_run", "reason": "requires --run-local"}
    with TemporaryDirectory(prefix="acrawl-relevance-") as temporary:
        for qid, query in queries.items():
            candidates = [{"_id": cid, "title": docs[cid].get("title", ""), "content": docs[cid]["text"]}
                          for cid in pools[qid]]
            for method in methods:
                run = {"query_id": qid, "query": query["text"], "requested_method": method,
                       "pool_documents": len(candidates), "positive_qrels": sum(v > 0 for v in qrels[qid].values())}
                report["runs"].append(run)
                if method == "embedding" and (e5 is None or not e5["ready"]):
                    run.update(status="not_run", reason="E5 requires --run-local and ready pinned model/runtime",
                               hint="uv sync --extra research-ai; explicitly provision with acrawl discovery setup-model e5 (running web server required)")
                    continue
                semantic._clear_fit_cache()
                cache = Path(temporary) / f"numeric-{len(report['runs'])}"
                try:
                    for phase in ("cold", "warm"):
                        initialization = method == "embedding" and embeddings._ENCODER is None
                        started = perf_counter()
                        result = (embeddings.search(candidates, query["text"], limit=10, cache_dir=cache)
                                  if method == "embedding" else semantic.search(candidates, query["text"], mode=method, limit=10))
                        elapsed = perf_counter() - started
                        ranked = [hit["document"]["_id"] for hit in result["results"]]
                        run[phase] = {"seconds": elapsed, "model_initialization_included": initialization,
                                      "method": result["method"], "parameters": result["parameters"],
                                      "coverage": result["coverage"], "ranked_ids": ranked,
                                      "metrics": metrics(ranked, qrels[qid]), "notice": result.get("notice", [])}
                    run["status"] = "ok"
                except Exception:  # noqa: BLE001 -- never expose fixture text or runtime paths via errors.
                    run.update(status="error", reason="local_search_failed")
    report["macro_metrics"] = {
        method: {key: sum(row["cold"]["metrics"][key] for row in completed) / len(completed)
                 for key in ("MRR@10", "Recall@10", "nDCG@10")}
        for method in methods
        if (completed := [row for row in report["runs"] if row["requested_method"] == method and row["status"] == "ok"])
    }
    report["complete"] = all(run["status"] == "ok" for run in report["runs"])
    report["macro_coverage"] = {method: {"evaluated_queries": sum(row["requested_method"] == method and row["status"] == "ok"
                                                                for row in report["runs"]), "total_queries": len(queries)}
                                for method in methods}
    report["load_benchmark"] = {"script": "scripts/benchmark_discovery.py", "rerun": False,
                                "prior_report": ".superpowers/sdd/2026-10-25-roadmap-completion/task-1-report.md",
                                "documents": 5000, "history_records": 100}
    return report


def _public_bytes(client, url, spec):
    import httpx

    allowed_hosts = {"huggingface.co", "cdn-lfs.huggingface.co", "cdn-lfs-us-1.hf.co",
                     "cas-bridge.xethub.hf.co", "us.aws.cdn.hf.co", "us.gcp.cdn.hf.co"}
    for _ in range(6):
        target = httpx.URL(url)
        if (target.scheme != "https" or target.host not in allowed_hosts or target.username or target.password
                or target.port not in (None, 443)):
            raise ValueError("public download: redirect outside known Hugging Face hosts")
        with client.stream("GET", target, headers={"Accept-Encoding": "identity"}) as response:
            if response.is_redirect:
                url = target.join(response.headers.get("location", ""))
                continue
            response.raise_for_status()
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError("public download: unexpected content encoding")
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > spec["bytes"]:
                    raise ValueError("public download: byte limit exceeded")
        if len(data) != spec["bytes"] or hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise ValueError("public download: pinned size/hash mismatch")
        return data
    raise ValueError("public download: redirect limit exceeded")


def download_public():
    """Fetch exactly four pinned/hash-checked public files, without HF auth or dataset code."""
    try:
        from pyarrow import parquet
    except ImportError:
        raise ValueError("Optional decoder missing: uv run --with pyarrow python scripts/evaluate_discovery.py --download-public") from None
    import httpx

    tables = {}
    row_counts = {"ko-queries": 213, "ko-top_ranked": 213, "ko-qrels": 21200, "ko-corpus": 21201}
    with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
        for name, spec in PUBLIC_SOURCE["files"].items():
            url = f"{PUBLIC_SOURCE['url']}/resolve/{PUBLIC_SOURCE['revision']}/{spec['path']}"
            data = _public_bytes(client, url, spec)
            file = parquet.ParquetFile(io.BytesIO(data))
            if file.metadata.num_rows != row_counts[name]:
                raise ValueError("public download: unexpected decoded row count")
            table = file.read()
            if table.nbytes > 64 * 1024 * 1024:
                raise ValueError("public download: decoded byte limit exceeded")
            tables[name] = table.to_pylist()
    queries = tables["ko-queries"][:3]
    query_ids = {row["_id"] for row in queries}
    pools = [row for row in tables["ko-top_ranked"] if row["query-id"] in query_ids]
    ids = {cid for row in pools for cid in row["corpus-ids"]}
    fixture = {"source": PUBLIC_SOURCE, "selection": PUBLIC_SELECTION, "queries": queries, "pools": pools,
               "documents": [row for row in tables["ko-corpus"] if row["_id"] in ids],
               "qrels": [row for row in tables["ko-qrels"] if row["query-id"] in query_ids and row["corpus-id"] in ids]}
    validate_fixture(fixture)
    return fixture


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture", type=Path, help="Bounded JSON with documents/queries/qrels and optional query pools")
    source.add_argument("--download-public", action="store_true", help="Download 7,690,688 bytes in four pinned public Parquet files")
    parser.add_argument("--run-local", action="store_true", help="Also run already provisioned pinned E5; never download models")
    args = parser.parse_args(argv)
    try:
        fixture = download_public() if args.download_public else load_fixture(args.fixture) if args.fixture else None
        report = evaluate(fixture, run_local=args.run_local,
                          methods=("tfidf", "lsa", "embedding") if args.run_local else ("tfidf", "lsa"))
        if args.download_public:
            report["provenance_verification"] = "All four pinned original file byte sizes/SHA256 verified before decoding"
    except Exception as error:  # noqa: BLE001 -- sanitize network/runtime errors; validation messages are controlled.
        report = {"complete": False, "status": "error", "reason": str(error) if type(error) is ValueError else "evaluation_failed"}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
