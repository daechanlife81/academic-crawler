import builtins
import hashlib
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from threading import Barrier, Event
from types import SimpleNamespace

import pytest

from academic_crawler.local import models


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "_cache_root", lambda: tmp_path)
    monkeypatch.setattr(models, "_ocr_root", lambda: tmp_path / "ocr")
    monkeypatch.setattr(models, "_tesseract_version", lambda: None)
    return tmp_path


def artifacts(cache, key="e5", *, links=False):
    spec = models.MODEL_SPECS[key]
    snapshot = cache / ("models--" + spec["repo"].replace("/", "--")) / "snapshots" / spec["revision"]
    snapshot.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(spec["files"]):
        if links:
            blob = cache / "blobs" / str(index)
            blob.parent.mkdir(exist_ok=True)
            blob.write_bytes(b"model data")
            (snapshot / name).symlink_to(blob)
        else:
            (snapshot / name).write_bytes(b"model data")
    return snapshot


def test_registry_has_only_pinned_data_artifacts_and_required_runtimes():
    assert set(models.MODEL_SPECS) == {"e5", "whisper", "ocr"}
    e5, whisper = (models.MODEL_SPECS[key] for key in ("e5", "whisper"))
    assert (e5["repo"], e5["revision"]) == (
        "intfloat/multilingual-e5-small", "614241f622f53c4eeff9890bdc4f31cfecc418b3")
    assert e5["files"] == ("config.json", "model.safetensors", "sentencepiece.bpe.model",
                           "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json")
    assert (whisper["repo"], whisper["revision"]) == (
        "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf")
    assert whisper["files"] == ("config.json", "model.bin", "preprocessor_config.json",
                                "tokenizer.json", "vocabulary.json")
    assert e5["distributions"] == ("torch", "transformers", "tokenizers")
    assert whisper["distributions"] == ("faster-whisper",)
    assert all(spec["download_bytes"] > 0 and spec["title"] for spec in models.MODEL_SPECS.values())


def test_status_is_json_safe_offline_and_never_imports_optional_runtimes(cache, monkeypatch):
    imported = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in {"torch", "transformers", "tokenizers", "huggingface_hub", "faster_whisper"}:
            raise AssertionError("status must use metadata only")
        return imported(name, *args, **kwargs)

    def absent(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setattr(models.metadata, "version", absent)
    records = models.status()
    assert [record["key"] for record in records] == ["e5", "whisper", "ocr"]
    assert set(records[0]) == {"key", "title", "repo", "revision", "download_bytes", "model_ready",
                               "runtime_ready", "ready", "runtime_versions", "install_hint", "notice"}
    assert all(not record["ready"] and not record["runtime_ready"] for record in records)
    assert records[0]["runtime_versions"] == {"torch": None, "transformers": None, "tokenizers": None}
    encoded = json.dumps(records, allow_nan=False)
    assert str(cache) not in encoded and "research-ai" in encoded


def test_tokenizers_native_version_changes_frozen_embedding_cache_identity(cache, monkeypatch):
    from academic_crawler.local import embeddings

    versions = {"torch": "2.6.0", "transformers": "4.50.0", "tokenizers": "0.21.0"}
    monkeypatch.setattr(models.metadata, "version", versions.__getitem__)
    first = embeddings._parameters()
    assert first["runtime_versions"]["tokenizers"] == "0.21.0"
    versions["tokenizers"] = "0.21.1"
    second = embeddings._parameters()
    assert second["runtime_versions"]["tokenizers"] == "0.21.1"
    assert first != second
    assert {**first["runtime_versions"], "tokenizers": "0.21.1"} == second["runtime_versions"]


def test_missing_tokenizers_makes_e5_runtime_unready(cache, monkeypatch):
    def installed(name):
        if name == "tokenizers":
            raise metadata.PackageNotFoundError(name)
        return "1.2.3"

    monkeypatch.setattr(models.metadata, "version", installed)
    record = models.status("e5")
    assert record["runtime_versions"] == {"torch": "1.2.3", "transformers": "1.2.3", "tokenizers": None}
    assert record["runtime_ready"] is False


def test_readiness_requires_every_nonempty_file_and_allows_hf_blob_links(cache, monkeypatch):
    snapshot = artifacts(cache, links=True)
    monkeypatch.setattr(models.metadata, "version", lambda name: "1.2.3")
    assert models.path("e5") == snapshot
    assert models.status("e5")["ready"] is True
    (snapshot / "config.json").resolve().write_bytes(b"")
    assert models.status("e5")["model_ready"] is False
    with pytest.raises(ValueError, match="먼저 준비") as error:
        models.path("e5")
    assert str(cache) not in str(error.value)
    (snapshot / "config.json").unlink()
    assert models.status("e5")["model_ready"] is False


def test_unpinned_snapshot_is_not_ready(cache):
    snapshot = artifacts(cache)
    snapshot.rename(snapshot.parent / "main")
    assert models.status("e5")["model_ready"] is False


def test_model_path_is_independent_from_runtime_installation(cache, monkeypatch):
    snapshot = artifacts(cache)

    def absent(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(models.metadata, "version", absent)
    record = models.status("e5")
    assert record["model_ready"] and not record["runtime_ready"] and not record["ready"]
    assert models.path("e5") == snapshot


@pytest.mark.parametrize("key", ["other", "../e5", "", [], True])
def test_unknown_keys_fail_before_provisioning_or_cache_access(key, monkeypatch):
    def forbidden():
        raise AssertionError("unknown models must not touch cache")

    monkeypatch.setattr(models, "_cache_root", forbidden)
    for operation in (models.status, models.path, models.setup):
        with pytest.raises(ValueError, match="e5/whisper"):
            operation(key)


def test_setup_pins_revision_filters_files_and_never_sends_auth(cache, monkeypatch):
    calls = []

    def download(**kwargs):
        calls.append(kwargs)
        artifacts(cache)

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    record = models.setup("e5")
    spec = models.MODEL_SPECS["e5"]
    assert calls == [{"repo_id": spec["repo"], "revision": spec["revision"], "token": False,
                      "allow_patterns": list(spec["files"]), "cache_dir": str(cache)}]
    assert record["model_ready"] and "path" not in record
    assert models.setup("e5") == record
    assert len(calls) == 1


def test_concurrent_setup_downloads_only_once(cache, monkeypatch):
    started, release, barrier, calls = Event(), Event(), Barrier(3), []

    def download(**kwargs):
        calls.append(kwargs)
        started.set()
        assert release.wait(10)
        artifacts(cache, "whisper")

    def run():
        barrier.wait(timeout=10)
        return models.setup("whisper")

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(run) for _ in range(3)]
        try:
            assert started.wait(10)
            assert len(calls) == 1
        finally:
            release.set()
        results = [future.result(timeout=10) for future in futures]
    assert all(record["model_ready"] for record in results) and len(calls) == 1


@pytest.mark.parametrize("failure", [OSError, RuntimeError])
def test_setup_errors_and_logs_are_sanitized(cache, monkeypatch, caplog, failure):
    def download(**kwargs):
        raise failure("https://secret.invalid/token=private /private/user/cache")

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    with pytest.raises(ValueError, match="준비에 실패") as error:
        models.setup("e5")
    assert "secret" not in str(error.value) + caplog.text
    assert "/private" not in str(error.value) + caplog.text
    assert "e5" in caplog.text


def test_setup_detects_incomplete_download_and_missing_hub(cache, monkeypatch):
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=lambda **kwargs: None))
    with pytest.raises(ValueError, match="준비에 실패"):
        models.setup("e5")
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    with pytest.raises(ValueError, match="uv sync --extra research-ai"):
        models.setup("e5")


def test_hf_cache_environment_precedence(tmp_path, monkeypatch):
    for name in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_HOME", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert models._cache_root() == tmp_path / "xdg/huggingface/hub"
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    assert models._cache_root() == tmp_path / "hf/hub"
    monkeypatch.setenv("HUGGINGFACE_HUB_CACHE", str(tmp_path / "legacy"))
    assert models._cache_root() == tmp_path / "legacy"
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    assert models._cache_root() == tmp_path / "hub"


def test_ocr_registry_has_fixed_revision_exact_sizes_and_hashes():
    spec = models.MODEL_SPECS["ocr"]
    assert spec["repo"] == "tesseract-ocr/tessdata_fast"
    assert spec["revision"] == "87416418657359cb625c412a48b6e1d6d41c29bd"
    assert spec["files"] == ("kor.traineddata", "eng.traineddata")
    assert models.OCR_FILES == {
        "kor.traineddata": (1677415, "6b85e11d9bbf07863b97b3523b1b112844c43e713df8b66418a081fd1060b3b2"),
        "eng.traineddata": (4113088, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    }
    assert spec["download_bytes"] == sum(size for size, _ in models.OCR_FILES.values())


@pytest.fixture
def ocr_cache(cache, monkeypatch):
    payloads = {"kor.traineddata": b"fake Korean data", "eng.traineddata": b"fake English data"}
    monkeypatch.setattr(models, "OCR_FILES", {name: (len(data), hashlib.sha256(data).hexdigest())
                                             for name, data in payloads.items()})
    target = models._ocr_root() / models.MODEL_SPECS["ocr"]["revision"]
    return target, payloads


def test_ocr_status_and_path_check_hashes_and_never_download(ocr_cache, monkeypatch):
    target, payloads = ocr_cache
    assert not models.status("ocr")["model_ready"]
    with pytest.raises(ValueError, match="먼저 준비"):
        models.path("ocr")
    target.mkdir(parents=True)
    for name, data in payloads.items():
        (target / name).write_bytes(data)
    assert models.path("ocr") == target
    assert models.status("ocr")["model_ready"] and not models.status("ocr")["runtime_ready"]
    monkeypatch.setattr(models, "_tesseract_version", lambda: "5.5.2")
    assert models.status("ocr")["ready"]
    (target / "kor.traineddata").write_bytes(b"x" * len(payloads["kor.traineddata"]))
    assert not models.status("ocr")["model_ready"]
    (target / "kor.traineddata").unlink()
    (target / "kor.traineddata").symlink_to(target / "eng.traineddata")
    assert not models.status("ocr")["model_ready"]


def test_ocr_setup_only_fixed_public_urls_hashes_bytes_and_atomic_cleanup(ocr_cache, monkeypatch):
    target, payloads = ocr_cache
    requests = []

    class Connection:
        def __init__(self, host, timeout):
            assert (host, timeout) == ("raw.githubusercontent.com", 10)

        def request(self, method, url, headers):
            requests.append((method, url, headers))
            self.name = url.rsplit("/", 1)[-1]

        def getresponse(self):
            response = io.BytesIO(payloads[self.name])
            response.status = 200
            return response

        def close(self):
            pass

    monkeypatch.setattr(models.http.client, "HTTPSConnection", Connection)
    assert models.setup("ocr")["model_ready"]
    assert len(requests) == 2
    revision = models.MODEL_SPECS["ocr"]["revision"]
    assert requests == [("GET", f"/tesseract-ocr/tessdata_fast/{revision}/{name}", {"Accept-Encoding": "identity"})
                        for name in payloads]
    assert sorted(p.name for p in target.iterdir()) == sorted(payloads)
    models.setup("ocr")
    assert len(requests) == 2
    (target / "kor.traineddata").unlink()
    payloads["kor.traineddata"] = b"oversized untrusted payload"
    with pytest.raises(ValueError, match="준비에 실패") as error:
        models.setup("ocr")
    assert not (target / "kor.traineddata").exists()
    assert not list(target.glob(".ocr-*")) and str(target) not in str(error.value)


@pytest.mark.parametrize("result,output,expected", [(0, b"tesseract 5.5.2\n secret path", "5.5.2"),
                                                  (1, b"tesseract 5.5.2", None),
                                                  (0, b"untrusted /secret", None)])
def test_tesseract_version_is_bounded_and_sanitized(monkeypatch, result, output, expected):
    monkeypatch.setattr(models.shutil, "which", lambda name: "/fake/tesseract")

    def run(args, **kwargs):
        assert args == ["/fake/tesseract", "--version"] and kwargs["timeout"] == 5
        kwargs["stdout"].write(output)
        return SimpleNamespace(returncode=result)

    monkeypatch.setattr(models.subprocess, "run", run)
    assert models._tesseract_version() == expected
    monkeypatch.setattr(models.shutil, "which", lambda name: None)
    assert models._tesseract_version() is None
