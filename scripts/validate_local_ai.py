"""Opt-in offline E5/ASR/OCR validation of an owned public/synthetic asset manifest."""

import argparse
import hashlib
import json
import os
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from academic_crawler.local import embeddings, media, models

FLEURS_REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
ASR_ASSETS = {
    "ko_kr": {"filename": "fleurs-ko_kr-0.wav", "split": "test", "id": 1883, "bytes": 798778,
              "sha256": "e6bc095e55046de927d7c937f036f96ebb506570648ad9ae7c6576febfc4746a",
              "ground_truth": "다리 밑 수직 간격은 15미터이며, 공사는 2011년 8월에 마무리되었으며, 해당 다리의 통행금지는 2017년 3월까지이다."},
    "en_us": {"filename": "fleurs-en_us-validation-0.wav", "split": "validation", "id": 1548, "bytes": 418618,
              "sha256": "048169439c0328b758349af74aeb54a82a7a476e309709eb791dced06db25d48",
              "ground_truth": "When you call someone who is thousands of miles away, you are using a satellite."},
}
OCR_ASSET = {"filename": "frame-ocr.mp4", "bytes": 11718,
             "sha256": "86cc289ea18ecca7318b4e040eb3b6baffe03cebc4f2c6840924179c7e258125",
             "expected_text": ["연구 자료 검색", "RESEARCH EVIDENCE 2026"], "duration_ms": 3000}
NORMALIZATION = "Unicode NFC, casefold, remove Unicode P* punctuation, collapse whitespace; CER additionally removes spaces. " \
                "WER uses whitespace tokens; insertions/deletions/substitutions each cost one."


def _asset(root, record):
    name = record.get("filename")
    if not isinstance(name, str) or Path(name).name != name or name in ("", ".", ".."):
        raise ValueError("assets: plain filenames only")
    path = root / name
    if path.is_symlink() or not path.is_file() or path.stat().st_size != record["bytes"]:
        raise ValueError("assets: missing file or pinned byte count mismatch")
    with path.open("rb") as stream:
        data = stream.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("assets: pinned SHA256 mismatch")
    return path


def load_assets(path):
    path = Path(path)
    if path.is_dir():
        path = path / "manifest.json"
    if path.is_symlink():
        raise ValueError("assets: manifest symlinks are not accepted")
    with path.open("rb") as stream:
        data = stream.read(32769)
    if len(data) > 32768:
        raise ValueError("assets: manifest exceeds 32 KiB")
    manifest = json.loads(data)
    if not isinstance(manifest, dict) or type(manifest.get("version")) is not int or manifest["version"] != 1:
        raise ValueError("assets: version 1 manifest required")
    rows = manifest.get("asr")
    if not isinstance(rows, list) or len(rows) != 2:
        raise ValueError("assets: exactly two pinned FLEURS references required")
    seen, validated = set(), []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("config"), str) or row["config"] not in ASR_ASSETS:
            raise ValueError("assets: known FLEURS configuration required")
        config = row["config"]
        if (config in seen or row.get("dataset") != "google/fleurs" or row.get("revision") != FLEURS_REVISION
                or row.get("license") != "CC-BY-4.0" or type(row.get("row")) is not int or row["row"] != 0
                or not row.get("attribution") or any(row.get(key) != value for key, value in ASR_ASSETS[config].items())):
            raise ValueError("assets: pinned FLEURS metadata mismatch")
        seen.add(config)
        validated.append((row, _asset(path.parent, row)))
    ocr = manifest.get("ocr")
    if (not isinstance(ocr, dict) or ocr.get("license") != "CC0-1.0" or not ocr.get("attribution")
            or any(ocr.get(key) != value for key, value in OCR_ASSET.items())):
        raise ValueError("assets: pinned synthetic OCR metadata mismatch")
    return validated, (ocr, _asset(path.parent, ocr))


def normalize(text):
    text = unicodedata.normalize("NFC", text).casefold()
    return " ".join("".join(ch for ch in text if not unicodedata.category(ch).startswith("P")).split())


def _distance(reference, recognized):
    previous = list(range(len(recognized) + 1))
    for index, token in enumerate(reference, 1):
        current = [index]
        for other, actual in enumerate(recognized, 1):
            current.append(min(current[-1] + 1, previous[other] + 1, previous[other - 1] + (token != actual)))
        previous = current
    return previous[-1]


def error_rates(reference, recognized):
    if not isinstance(reference, str) or not isinstance(recognized, str) or max(len(reference), len(recognized)) > 10000:
        raise ValueError("quality sample: text must be bounded to 10,000 characters")
    expected, actual = normalize(reference), normalize(recognized)
    chars, words = expected.replace(" ", ""), expected.split()
    if not chars or not words:
        raise ValueError("quality sample: nonempty normalized reference required")
    return {"CER": _distance(chars, actual.replace(" ", "")) / len(chars),
            "WER": _distance(words, actual.split()) / len(words),
            "normalized_reference": expected, "normalized_recognized": actual}


def validate(*, run_local=False, assets=None):
    report = {"status": "not_run", "complete": False, "downloads": 0, "external_inference_requests": 0,
              "models": {"status": "not_run"}, "runtime": {"status": "not_run"},
              "e5": {"status": "not_run"}, "asr": [], "ocr": {"status": "not_run"},
              "normalization": NORMALIZATION,
              "limitations": ["Two FLEURS utterances and one synthetic video are tiny runtime/quality pilots.",
                              "Retain recognition errors; no language-wide accuracy claim or pass threshold.",
                              "No provisioning/downloads; install runtime and explicitly prepare pinned models separately."]}
    if not run_local:
        report["reason"] = "requires --run-local --assets <owned public/synthetic manifest directory>"
        return report
    if assets is None:
        raise ValueError("--assets is required with --run-local")
    asr, ocr = load_assets(assets)
    statuses = models.status()
    report["models"], report["runtime"] = statuses, media.runtime_status()
    ready = {row["key"]: row["ready"] for row in statuses}
    native_ready = all(report["runtime"][tool]["ready"] for tool in ("ffmpeg", "ffprobe"))
    with TemporaryDirectory(prefix="acrawl-local-validation-") as temporary:
        root = Path(temporary)
        if ready["e5"]:
            try:
                started = perf_counter()
                result = embeddings.search([
                    {"_id": "car", "content": "자동차와 승용차 교통 연구"},
                    {"_id": "cat", "content": "고양이와 반려동물 연구"},
                    {"_id": "sea", "content": "바다 해양 고래 연구"},
                ], "motor car", limit=3, cache_dir=root / "e5")
                report["e5"] = {"status": "ok", "seconds": perf_counter() - started,
                                "fixture": "handcrafted synthetic English/Korean equivalent; expected car; no human benchmark",
                                "query": "motor car", "ranked_ids": [hit["document"]["_id"] for hit in result["results"]],
                                "scores": [hit["score"] for hit in result["results"]],
                                "method": result["method"], "parameters": result["parameters"], "coverage": result["coverage"]}
                if not result["results"]:
                    report["e5"]["status"] = "empty"
            except Exception:  # noqa: BLE001 -- omit raw model/runtime exceptions.
                report["e5"] = {"status": "error", "reason": "local_e5_failed"}
        else:
            report["e5"]["reason"] = "pinned E5 model/runtime missing; uv sync --extra research-ai; acrawl discovery setup-model e5 (running web server required)"
        for record, path in asr:
            row = {"status": "not_run", "source": record}
            report["asr"].append(row)
            if not ready["whisper"] or not native_ready:
                row["reason"] = "pinned Whisper/runtime or ffmpeg/ffprobe missing; explicitly prepare before retry"
                continue
            try:
                work = root / record["config"]
                work.mkdir()
                started = perf_counter()
                result = media.transcribe(path, work_dir=work, language="ko" if record["config"] == "ko_kr" else "en")
                text = " ".join(doc["content"] for doc in result["documents"])
                row.update(status="ok" if text else "empty", seconds=perf_counter() - started,
                           reference=record["ground_truth"], recognized=text, info=result["info"],
                           quality=error_rates(record["ground_truth"], text))
            except Exception:  # noqa: BLE001 -- retain only closed failure reasons.
                row.update(status="error", reason="local_asr_failed")
        record, path = ocr
        report["ocr"] = {"status": "not_run", "source": record}
        if ready["ocr"] and native_ready and report["runtime"]["tesseract"]["ready"]:
            try:
                work = root / "ocr"
                work.mkdir()
                started = perf_counter()
                result = media.frames(path, work_dir=work, max_frames=2)
                text = "\n".join(frame["text"] for frame in result["frames"])
                report["ocr"].update(status="ok" if text.strip() else "empty", seconds=perf_counter() - started,
                                     recognized=text, info=result["info"], frames=result["frames"],
                                     expected_text_present={expected: normalize(expected) in normalize(text)
                                                            for expected in record["expected_text"]})
            except Exception:  # noqa: BLE001 -- retain only closed failure reasons.
                report["ocr"].update(status="error", reason="local_ocr_failed")
        else:
            report["ocr"]["reason"] = "pinned OCR data or Tesseract/ffmpeg/ffprobe missing; explicitly prepare before retry"
    report["complete"] = all(row["status"] == "ok" for row in [report["e5"], *report["asr"], report["ocr"]])
    report["status"] = "ok" if report["complete"] else "incomplete"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-local", action="store_true", help="Authorize offline model inference and native processes; never provision models")
    parser.add_argument("--assets", type=Path, help="Owned manifest.json or its directory; pinned public FLEURS + synthetic video only")
    args = parser.parse_args(argv)
    try:
        report = validate(run_local=args.run_local, assets=args.assets)
    except Exception:  # noqa: BLE001 -- input paths/JSON/runtime exception text are private.
        report = {"complete": False, "status": "error", "reason": "invalid_assets_or_local_runtime; --assets requires pinned public manifest"}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(args.run_local and not report["complete"])


if __name__ == "__main__":
    raise SystemExit(main())
