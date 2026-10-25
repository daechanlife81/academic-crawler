"""Opt-in smoke check: at most two anonymous/free metadata requests, no fulltext."""

import argparse
import json
import os
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

import httpx

from academic_crawler.local import answers, collect, openalex, semantic
from academic_crawler.web.store import Store

ENDPOINTS = ("https://news.google.com/rss/search", openalex.URL)
MAX_RESPONSE_BYTES = 1024 * 1024
QUERY = "climate change"


class PublicTransport(httpx.BaseTransport):
    """Budget checks run before forwarding; receipts contain no content/auth/exception text."""

    def __init__(self, upstream, receipts):
        self.upstream, self.receipts = upstream, receipts

    def handle_request(self, request):
        endpoint = str(request.url.copy_with(query=None))
        if (request.method != "GET" or endpoint not in ENDPOINTS or len(self.receipts) >= 2
                or any(row["endpoint"] == endpoint for row in self.receipts)
                or any(name in request.headers for name in ("authorization", "cookie", "proxy-authorization"))):
            raise ValueError("public request budget/endpoint/auth violation")
        if endpoint == openalex.URL and (request.url.params.get("per_page") != "3"
                                        or request.url.params.get("page") != "1"
                                        or request.url.params.get("search") != QUERY
                                        or "api_key" in request.url.params):
            raise ValueError("anonymous OpenAlex request must be first page/three records")
        if endpoint == ENDPOINTS[0] and request.url.params.get("q") != QUERY:
            raise ValueError("RSS request must use the fixed query")
        receipt = {"endpoint": endpoint, "status_code": None, "bytes": 0}
        self.receipts.append(receipt)
        request.headers["Accept-Encoding"] = "identity"
        response = self.upstream.handle_request(request)
        receipt["status_code"] = response.status_code
        data = bytearray()
        try:
            if response.headers.get("content-encoding", "identity") != "identity":
                raise ValueError("public response uses unexpected content encoding")
            for block in (response.content,) if response.is_stream_consumed else response.iter_raw():
                data.extend(block)
                receipt["bytes"] = len(data)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise ValueError("public response exceeds 1 MiB")
        finally:
            response.close()
        return httpx.Response(response.status_code, headers=response.headers, content=bytes(data), request=request)

    def close(self):
        self.upstream.close()


def _evidence(docs, root):
    store = Store(root / "datasets")
    meta = store.create("Public source smoke sample", "local", docs)
    rows = store.docs(meta["id"], with_provenance=True)
    result = semantic.search(rows, QUERY, mode="tfidf", limit=3)
    prepared = answers.prepare({"id": "000000000001", **result}, QUERY)
    return {"dataset_documents": meta["count"], "method": result["method"], "coverage": result["coverage"],
            "results": len(result["results"]), "evidence": len(prepared["evidence"]),
            "provenance_retained": all(row.get("provenance") == [{"dataset": meta["id"], "no": row["no"]}]
                                       for row in rows),
            "external_answer_requests": 0}


def check(*, run_live=False, transport_factory=None):
    report = {"status": "not_run", "complete": False, "query": QUERY, "request_budget": 2,
              "requests": 0, "receipts": [], "sources": [],
              "credentialed_providers": {"status": "not_run", "reason": "credentials/accounts/paid calls outside this check"},
              "complete_kind": "Both bounded sample pipelines produced evidence without provider/data errors; does not mean exhaustive provider coverage",
              "scope": "Bounded anonymous metadata samples; no paging/retries/fulltext/model inference",
              "openalex_documentation": "https://help.openalex.org/api/authentication/"}
    if not run_live:
        report["reason"] = "requires --run-live (at most two free requests)"
        return report
    original_client = httpx.Client
    factory = transport_factory or partial(httpx.HTTPTransport, retries=0)

    def client(**kwargs):
        kwargs.update(transport=PublicTransport(factory(), report["receipts"]), trust_env=False, follow_redirects=False)
        return original_client(**kwargs)

    with (TemporaryDirectory(prefix="acrawl-public-check-") as temporary,
          patch.object(httpx, "Client", client), patch.dict(openalex.limits.OPENALEX, {"page": 3})):
        for index, endpoint in enumerate(ENDPOINTS):
            row = {"endpoint": endpoint, "source": "google:news" if index == 0 else "openalex:work",
                   "status": "error", "count": 0, "complete": False}
            report["sources"].append(row)
            try:
                if index == 0:
                    docs = collect.collect(QUERY, ["google:news"], limit=3, full_text=False)
                    row.update(reason="bounded_sample", complete=False)
                else:
                    result = openalex.collect([QUERY], 2020, 2026, limit=3, use_api_key=False)
                    docs = result["docs"]
                    row.update(complete=result["complete"], reason=result["keywords"][0]["reason"],
                               production_status=result["keywords"], estimate=result["estimate"])
                row["count"] = len(docs)
                if docs:
                    row["pipeline"] = _evidence(docs, Path(temporary) / str(index))
                    row["status"] = ("ok" if row["pipeline"]["evidence"] and row["pipeline"]["provenance_retained"]
                                     else "no_evidence")
                else:
                    row["status"] = "empty"
                if row["reason"] not in ("bounded_sample", "complete", "limit"):
                    row["status"] = "incomplete"
            except Exception:  # noqa: BLE001 -- omit raw exceptions, provider payloads and source text.
                row["reason"] = "request_or_local_pipeline_failed"
    report["requests"] = len(report["receipts"])
    report["complete"] = all(row["status"] == "ok" for row in report["sources"])
    report["status"] = "ok" if report["complete"] else "incomplete"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-live", action="store_true", help="Authorize at most one RSS + one anonymous OpenAlex free request")
    args = parser.parse_args(argv)
    report = check(run_live=args.run_live)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(args.run_live and not report["complete"])


if __name__ == "__main__":
    raise SystemExit(main())
