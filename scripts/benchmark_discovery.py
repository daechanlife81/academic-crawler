"""Temporary synthetic retrieval/history benchmark; never uses the user's OUT."""

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from academic_crawler.fileio import write_text_atomic
from academic_crawler.local import semantic
from academic_crawler.web import discovery
from academic_crawler.web.store import Store


def benchmark(documents=5000, history_records=100):
    if not 3 <= documents <= semantic.MAX_DOCUMENTS or not 1 <= history_records <= 1000:
        raise ValueError("Use 3..5000 synthetic documents and 1..1000 history records.")
    topics = ("사과 배 과수원 apple pear orchard", "고래 바다 해양 whale ocean marine",
              "고양이 강아지 동물 cat dog animal", "기차 버스 교통 train bus transport")
    with TemporaryDirectory(prefix="acrawl-discovery-benchmark-") as temporary:
        out = Path(temporary) / "web"
        store = Store(out / "datasets")
        dataset = store.create("합성 벤치마크", "local", [
            {"title": f"합성 문서 {n}", "content": f"{topics[n % len(topics)]} 연구 {n % 97} 지역 {n % 31}"}
            for n in range(documents)
        ])["id"]
        with patch.object(discovery, "web", return_value=SimpleNamespace(OUT=out, store=lambda: store)):
            snapshot = discovery.capture([discovery.Selection(dataset=dataset)])
            semantic._clear_fit_cache()
            with patch.object(semantic, "_fit", wraps=semantic._fit) as fitted:
                started = perf_counter()
                cold = semantic.search(snapshot["documents"], "사과 과수원", mode="lsa")
                cold_seconds, cold_fits = perf_counter() - started, fitted.call_count
                started = perf_counter()
                warm = semantic.search(snapshot["documents"], "바다 해양", mode="lsa")
                warm_seconds, warm_fits = perf_counter() - started, fitted.call_count - cold_fits
            assert cold_fits == 1 and warm_fits == 0
            assert cold["coverage"]["characters"] < semantic.MAX_CHARACTERS
            moment = datetime(2026, 10, 25, tzinfo=UTC)
            for n in range(history_records):
                search_id = f"{n:012x}"
                saved = {"id": search_id, "created": (moment + timedelta(microseconds=n)).isoformat(),
                         **snapshot, **cold}
                write_text_atomic(out / "searches" / f"{search_id}.json",
                                  json.dumps(saved, ensure_ascii=False, allow_nan=False))
            source_bytes = sum(path.stat().st_size for path in (out / "searches").glob("*.json"))
            with patch.object(discovery, "_read", wraps=discovery._read) as bodies:
                started = perf_counter()
                cold_history = discovery.searches()
                history_cold_seconds, cold_reads = perf_counter() - started, bodies.call_count
                started = perf_counter()
                warm_history = discovery.searches()
                history_warm_seconds = perf_counter() - started
                warm_reads = bodies.call_count - cold_reads
            assert cold_history == warm_history and cold_reads == history_records and warm_reads == 0
            return {
                "input": {"documents": documents, "searchable_characters": cold["coverage"]["characters"],
                          "history_records": history_records, "history_source_bytes": source_bytes},
                "search": {"mode": cold["method"], "components": cold["parameters"]["n_components"],
                           "cold": {"seconds": cold_seconds, "fits": cold_fits, "results": len(cold["results"])},
                           "warm": {"seconds": warm_seconds, "fits": warm_fits, "results": len(warm["results"])},
                           "queries": [cold["query"], warm["query"]]},
                "history": {"returned": len(warm_history),
                            "cold": {"seconds": history_cold_seconds, "body_reads": cold_reads},
                            "warm": {"seconds": history_warm_seconds, "body_reads": warm_reads}},
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=5000)
    parser.add_argument("--history-records", type=int, default=100)
    arguments = parser.parse_args()
    print(json.dumps(benchmark(arguments.documents, arguments.history_records), ensure_ascii=False, indent=2))
