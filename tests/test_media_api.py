"""Media service contracts with fake native cores and isolated owned stores."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette import formparsers
from typer.testing import CliRunner

from academic_crawler import discovery_cli, media_cli
from academic_crawler.web import app as web
from academic_crawler.web import media
from academic_crawler.web.media_store import RUNTIME, MediaStore, read, write

PNG = b"\x89PNG\r\n\x1a\nsynthetic-frame"
TEXT = '<친구> & "자료"'
PROBE = {"duration_ms": 2000, "format": "wav", "has_audio": True, "has_video": True,
         "audio": {"channels": 1, "sample_rate": 16000}, "video": {"width": 20, "height": 20}}


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    monkeypatch.setattr(media.media, "probe", lambda path: dict(PROBE))
    monkeypatch.setattr(media.media, "runtime_status", lambda: {k: {"ready": True, "version": "1"}
                                                             for k in ("ffmpeg", "ffprobe", "tesseract")})
    monkeypatch.setattr(media.models, "status", lambda key=None: {"ready": True})
    return TestClient(web.app)


@pytest.fixture
def queued(monkeypatch):
    work = []
    monkeypatch.setattr(web, "executor", SimpleNamespace(submit=lambda fn, *args: work.append((fn, args))))
    return work


def finish(queued):
    fn, args = queued.pop(0)
    fn(*args)


def upload(client, queued, **kwargs):
    response = client.post("/api/media/upload", files={"file": ("../input.mp4", b"media-source")}, **kwargs)
    assert response.status_code == 200, response.text
    started = response.json()
    finish(queued)
    assert client.get(f"/api/jobs/{started['job_id']}").json()["state"] == "done"
    return started["media_id"]


def fake_core(operation, *, empty=False):
    def call(path, *, work_dir, name, media_url, progress, **kwargs):
        digest = sha(path.read_bytes())
        progress({"stage": "decode", "url": "secret"})
        progress({"stage": "transcribe", "segments": 1, "url": "secret"})
        doc = {"source": "media:asr" if operation == "transcribe" else "media:ocr",
               "kind": "transcript" if operation == "transcribe" else "visual_text", "title": TEXT,
               "content": TEXT, "abstract_en": TEXT, "url": media_url, "date": "", "parent_title": name,
               "media_sha256": digest}
        info = {"kind": doc["kind"], "media_sha256": digest, "media_url": media_url, "probe": dict(PROBE),
                "model": {"repo": "frozen", "revision": "immutable"}, "settings": kwargs}
        frames = []
        if operation == "frames":
            (work_dir / "frame-001.png").write_bytes(PNG)
            frames = [{"index": 1, "time_ms": 0, "filename": "frame-001.png", "sha256": sha(PNG),
                       "width": 20, "height": 20, "text": "" if empty else TEXT,
                       "words": [] if empty else [{"text": TEXT, "x": 0, "y": 0, "width": 10, "height": 10, "confidence": 90}],
                       "confidence": None if empty else 90}]
            doc.update(frame_index=1, time_ms=0, frame_sha256=sha(PNG))
        else:
            doc.update(start_ms=0, end_ms=1500, cue_id=digest + ":1")
            info["decoded_duration_ms"] = 1999.9375
        return {"documents": [] if empty else [doc], "info": info, "notice": ["가짜 코어 근거"], "frames": frames}
    return call


def start_run(client, queued, monkeypatch, mid, operation="transcribe", empty=False):
    monkeypatch.setattr(media.media, operation, fake_core(operation, empty=empty))
    response = client.post(f"/api/media/{mid}/{operation}", json={})
    assert response.status_code == 200, response.text
    started = response.json()
    finish(queued)
    job = client.get(f"/api/jobs/{started['job_id']}").json()
    assert job["state"] == "done", job
    return started, client.get(f"/api/media/{mid}/runs/{started['run_id']}").json()


def test_upload_hash_name_bounded_stream_cleanup_and_no_empty_store(client, queued, monkeypatch):
    mid = upload(client, queued, data={"name": "이름"})
    record = media.store().get(mid)
    assert record["name"] == "이름" and record["filename"] == "input.mp4"
    assert record["sha256"] == sha(b"media-source") and record["bytes"] == 12
    assert media.store().source(mid).read_bytes() == b"media-source"
    assert not web.store().list()
    for data in (b"", b"12345"):
        monkeypatch.setattr(media.media, "MAX_BYTES", 4)
        response = client.post("/api/media/upload", files={"file": ("x.wav", data)})
        assert response.status_code == 400
        assert len(list((web.OUT / "media").iterdir())) == 1
    assert not queued
    assert client.post("/api/media/upload", files={"file": ("x", b"1")}, data={"name": "x" * 201}).status_code == 422


def multipart(parts):
    return b"".join(b"--test\r\nContent-Disposition: form-data; name=\"" + name.encode()
                    + b'"' + (b'; filename="input.wav"' if file else b"") + b"\r\n\r\n"
                    + content + b"\r\n" for name, file, content in parts) + b"--test--\r\n"


def streamed_upload(body, *, length=None, chunk_size=24):
    chunks = [body[i:i + chunk_size] for i in range(0, len(body), chunk_size)]
    messages, consumed = [], []
    headers = [(b"content-type", b"multipart/form-data; boundary=test")]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/api/media/upload", "raw_path": b"/api/media/upload",
             "query_string": b"", "headers": headers, "server": ("test", 80), "client": ("test", 1)}
    async def receive():
        index = len(consumed)
        if index == len(chunks):
            return {"type": "http.disconnect"}
        consumed.append(index)
        return {"type": "http.request", "body": chunks[index], "more_body": index + 1 < len(chunks)}
    async def send(message):
        messages.append(message)
    asyncio.run(web.app(scope, receive, send))
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    content = b"".join(m.get("body", b"") for m in messages)
    return status, content, len(consumed), len(chunks)


@pytest.fixture
def spools(monkeypatch):
    files = []
    original = formparsers.SpooledTemporaryFile
    def spool(*args, **kwargs):
        kwargs["max_size"] = 1  # Exercise actual rolled disk spools with tiny bodies.
        file = original(*args, **kwargs)
        files.append(file)
        return file
    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", spool)
    return files


@pytest.mark.parametrize("length", [None, 1, 9999])
def test_receive_cap_before_spooling_stops_stream_and_closes_partial_files(client, queued, monkeypatch, spools, length):
    monkeypatch.setattr(media.media, "MAX_BYTES", 128)
    monkeypatch.setattr(media, "UPLOAD_OVERHEAD", 128)
    monkeypatch.setattr(media.media, "probe", lambda *_: pytest.fail("rejected upload must not probe"))
    body = multipart([("file", True, b"x" * 600)])
    status, content, consumed, total = streamed_upload(body, length=length)
    assert status == 413 and consumed < total
    if length == 9999:
        assert consumed == 0 and not spools
    else:
        assert spools and all(file.closed and file._rolled for file in spools)
    assert "Traceback" not in content.decode()
    assert not queued and not media.store().list() and not web.store().list()
    assert not list((web.OUT / "media").glob("*/source.bin"))


@pytest.mark.parametrize("parts", [
    [("file", True, b"x"), ("extra", True, b"x"), ("tail", False, b"x" * 600)],
    [("file", True, b"x"), ("name", False, b"n"), ("extra", False, b"x" * 600)],
    [("file", True, b"x"), ("name", False, b"x" * 1000)],
])
def test_upload_bounds_extra_multipart_parts_and_fields_closes_spools(client, queued, monkeypatch, spools, parts):
    monkeypatch.setattr(media.media, "MAX_BYTES", 128)
    monkeypatch.setattr(media, "UPLOAD_OVERHEAD", 2048)
    status, _, consumed, total = streamed_upload(multipart(parts))
    assert status == 400 and consumed < total
    assert spools and all(file.closed for file in spools)
    assert not queued and not media.store().list() and not web.store().list()


def test_upload_exact_file_and_body_boundaries_and_validation_close_spools(client, queued, monkeypatch, spools):
    monkeypatch.setattr(media.media, "MAX_BYTES", 128)
    body = multipart([("file", True, b"x" * 128), ("name", False, b"valid")])
    monkeypatch.setattr(media, "UPLOAD_OVERHEAD", len(body) - 128)
    status, content, consumed, total = streamed_upload(body)
    assert status == 200 and consumed == total
    assert all(file.closed for file in spools)
    mid = json.loads(content)["media_id"]
    assert (media.store().directory(mid) / "source.bin").read_bytes() == b"x" * 128
    finish(queued)
    assert media.store().get(mid)["state"] == "ready"
    status, _, _, _ = streamed_upload(multipart([("file", True, b"x" * 129)]))
    assert status == 400 and all(file.closed for file in spools)
    status, _, _, _ = streamed_upload(multipart([("wrong", True, b"x")]))
    assert status == 422 and all(file.closed for file in spools)
    assert len(media.store().list()) == 1 and not queued


def test_incomplete_multipart_closes_unfinished_file_without_publication(client, queued, spools):
    body = multipart([("file", True, b"secret-incomplete")]).removesuffix(b"\r\n--test--\r\n")
    status, content, _, _ = streamed_upload(body)
    assert status == 422 and b"secret-incomplete" not in content
    assert spools and all(file.closed for file in spools)
    assert not queued and not media.store().list()


def test_upload_probe_rejection_is_durable_private_and_source_not_served(client, queued, monkeypatch, capsys):
    monkeypatch.setattr(media.media, "probe", lambda _: (_ for _ in ()).throw(RuntimeError("/private/secret?token=secret")))
    started = client.post("/api/media/upload", files={"file": ("x.wav", b"input")}).json()
    finish(queued)
    job = client.get(f"/api/jobs/{started['job_id']}")
    assert job.json()["state"] == "error" and "secret" not in job.text
    assert "secret" not in capsys.readouterr().err
    detail = client.get(f"/api/media/{started['media_id']}").json()
    assert detail["state"] == "error" and "secret" not in json.dumps(detail)
    assert client.get(f"/api/media/{started['media_id']}/source").status_code == 400


def test_upload_identity_changes_between_ingestion_and_probe_fail(client, queued):
    started = client.post("/api/media/upload", files={"file": ("x.wav", b"input")}).json()
    (media.store().directory(started["media_id"]) / "source.bin").write_bytes(b"changed")
    finish(queued)
    assert media.store().get(started["media_id"])["state"] == "error"


@pytest.mark.parametrize("operation", ["transcribe", "frames"])
def test_download_forwarding_preserves_signed_provenance_without_summary_leak(client, queued, monkeypatch, operation):
    calls = []
    url = "https://public.example/media.wav?token=secret"
    final = "https://cdn.example/file?signature=private"
    def download(url, destination, *, progress):
        calls.append((url, destination))
        progress({"stage": "download", "bytes": 12, "url": url})
        destination.write_bytes(b"media-source")
        return {"source_url": url, "final_url": final, "bytes": 12, "sha256": sha(b"media-source"), "content_type": "audio/wav"}
    monkeypatch.setattr(media.media_download, "download", download)
    started = client.post("/api/media/download", json={"url": url}).json()
    finish(queued)
    mid = started["media_id"]
    assert calls == [(url, media.store().directory(mid) / "source.bin")]
    assert media.store().get(mid)["final_url"] == final
    for response in (client.get("/api/media"), client.get("/api/jobs"), client.get(f"/api/jobs/{started['job_id']}"),
                     client.get(f"/api/media/{mid}")):
        assert "secret" not in response.text and "signature" not in response.text
    run, detail = start_run(client, queued, monkeypatch, mid, operation)
    result = detail["result"]
    assert result["source"]["source_url"] == url
    assert result["info"]["media_url"] == url and result["documents"][0]["url"] == url
    frozen = client.get(result["manifest"]).json()
    assert frozen["source"]["source_url"] == url and frozen["source"]["final_url"] == final
    assert frozen["info"]["media_url"] == url and frozen["documents"][0]["url"] == url
    datasets = client.get("/api/datasets")
    assert "secret" not in datasets.text and "signature" not in datasets.text
    dataset_info = next(row["info"] for row in datasets.json() if row["id"] == result["dataset"])
    assert dataset_info == {k: v for k, v in result["info"].items() if k != "media_url"}
    assert not {"media_url", "source_url", "final_url"} & dataset_info.keys()
    assert web.store().docs(result["dataset"])[0]["url"] == url

    from academic_crawler import mcp_server
    monkeypatch.setattr(mcp_server, "_api", client.request)
    for listing in (mcp_server.acrawl_datasets(), mcp_server.acrawl_datasets(result["dataset"])):
        assert "secret" not in json.dumps(listing) and "signature" not in json.dumps(listing)
    for response in (client.get("/api/media"), client.get("/api/jobs"), client.get(f"/api/jobs/{run['job_id']}")):
        assert "secret" not in response.text and "signature" not in response.text


@pytest.mark.parametrize("stage", ["download", "probe"])
def test_download_failure_persists_no_source_route(client, queued, monkeypatch, stage):
    def download(url, destination, **kwargs):
        if stage == "download":
            raise ValueError("private secret address")
        destination.write_bytes(b"media-source")
        return {"source_url": url, "final_url": url, "bytes": 12, "sha256": sha(b"media-source")}
    monkeypatch.setattr(media.media_download, "download", download)
    monkeypatch.setattr(media.media, "probe", lambda _: (_ for _ in ()).throw(ValueError("native secret")))
    started = client.post("/api/media/download", json={"url": "https://example.org/direct"}).json()
    finish(queued)
    assert media.store().get(started["media_id"])["state"] == "error"
    assert client.get(f"/api/media/{started['media_id']}/source").status_code == 400
    assert "secret" not in client.get(f"/api/jobs/{started['job_id']}").text


@pytest.mark.parametrize("operation", ["transcribe", "frames"])
@pytest.mark.parametrize("empty", [False, True])
def test_runs_plaintext_metadata_empty_frames_frozen_restart_and_dataset_deletion(client, queued, monkeypatch, operation, empty):
    mid = upload(client, queued)
    started, detail = start_run(client, queued, monkeypatch, mid, operation, empty)
    result = detail["result"]
    assert detail["state"] == "done" and result["document_count"] == (0 if empty else 1)
    assert result["info"]["media_id"] == mid and result["info"]["run_id"] == started["run_id"]
    if not empty:
        ds = result["dataset"]
        rows = web.store().docs(ds)
        for field in ("title", "content", "abstract_en"):
            assert rows[0][field] == TEXT
        assert rows[0]["media_sha256"] == sha(b"media-source")
        assert rows[0]["media_id"] == mid and rows[0]["run_id"] == started["run_id"]
        assert web.store().get(ds)["info"]["kind"] == ("transcript" if operation == "transcribe" else "visual_text")
        if operation == "frames":
            assert {key: rows[0][key] for key in ("frame_index", "time_ms", "frame_sha256")} == {
                "frame_index": 1, "time_ms": 0, "frame_sha256": sha(PNG)}
            assert "start_ms" not in rows[0]
        else:
            assert result["info"]["decoded_duration_ms"] == 1999.9375
        web.store().delete(ds)
    else:
        assert result["dataset"] is None and not web.store().list()
    frozen = client.get(result["manifest"])
    assert frozen.status_code == 200 and frozen.headers["content-type"] == "application/json"
    if operation == "frames":
        image = client.get(detail["frame_links"][0]["url"])
        assert image.content == PNG and image.headers["content-type"] == "image/png"
        assert image.headers["x-content-type-options"] == "nosniff"
        assert len(result["frames"]) == 1
    assert not queued
    monkeypatch.setattr(media.media, operation, lambda *a, **kw: pytest.fail("reading must not recalculate"))
    web.JOBS.pop(started["job_id"])
    restarted = TestClient(web.app)
    assert restarted.get(result["manifest"]).content == frozen.content
    assert restarted.get(f"/api/media/{mid}/runs/{started['run_id']}").json() == detail
    source = restarted.get(f"/api/media/{mid}/source")
    assert source.content == b"media-source" and source.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in source.headers["content-disposition"]


@pytest.mark.parametrize("failure", ["evidence", "result", "done"])
@pytest.mark.parametrize("operation", ["transcribe", "frames"])
def test_finalization_failure_retains_immutable_evidence_and_dataset_without_retry(
    client, queued, monkeypatch, capsys, caplog, failure, operation,
):
    from academic_crawler.web import media_store

    mid = upload(client, queued)
    calls, published, frozen, failures = [], [], {}, []
    core = fake_core(operation)
    def recognize(*args, **kwargs):
        calls.append(operation)
        return core(*args, **kwargs)
    monkeypatch.setattr(media.media, operation, recognize)
    started = client.post(f"/api/media/{mid}/{operation}", json={}).json()
    rid = started["run_id"]
    directory = media.store().run_dir(mid, rid)
    original_create = type(web.store()).create
    def create(self, *args, **kwargs):
        evidence = read(directory / "evidence.json")
        assert evidence["documents"][0]["content"] == TEXT and evidence["dataset"] is None
        dataset = original_create(self, *args, **kwargs)
        published.append(dataset["id"])
        return dataset
    monkeypatch.setattr(type(web.store()), "create", create)
    original_write = media_store.write
    def fail_once(path, value):
        target = path.name == f"{failure}.json" or (failure == "done" and path.name == "state.json" and value.get("state") == "done")
        if target and not failures:
            failures.append(path.name)
            raise OSError("SECRET-FINALIZATION-/private/path")
        original_write(path, value)
        if path.name in ("evidence.json", "result.json"):
            frozen[path.name] = path.read_bytes()
    monkeypatch.setattr(media, "write", fail_once)
    monkeypatch.setattr(media_store, "write", fail_once)
    finish(queued)
    base = f"/api/media/{mid}/runs/{rid}"
    job = client.get(f"/api/jobs/{started['job_id']}").json()
    detail = client.get(base).json()
    assert failures and calls == [operation] and not queued
    assert job["state"] == detail["state"] == "error"
    assert detail["message"] == media.FINALIZE_ERROR
    assert len(published) == (0 if failure == "evidence" else 1)
    assert len(web.store().list()) == len(published)
    if failure == "evidence":
        assert detail["result"] is None and client.get(base + "/export").status_code == 404
    else:
        assert detail["dataset"] == published[0]
        assert detail["dataset_link"] == f"/#/collects?ds={published[0]}"
        result = detail["result"]
        assert result["documents"][0]["content"] == TEXT
        assert result["info"]["model"] == {"repo": "frozen", "revision": "immutable"}
        assert result["dataset"] == (None if failure == "result" else published[0])
        if failure == "result":
            assert result["artifact_kind"] == "recognition_evidence_before_dataset_publication"
            assert "증거 전용" in result["publication_notice"]
        else:
            assert "artifact_kind" not in result  # Completed result schema stays unchanged.
        path = MediaStore(web.OUT / "media").result_path(mid, rid)
        expected = "evidence.json" if failure == "result" else "result.json"
        assert path.name == expected and path.read_bytes() == frozen[expected]
        assert client.get(base + "/export").content == frozen[expected]
        if operation == "frames":
            assert result["frames"][0]["words"][0]["text"] == TEXT
            assert client.get(base + "/frames/1").content == PNG
        monkeypatch.setattr(media.media, operation, lambda *a, **kw: pytest.fail("read must not infer"))
        web.JOBS.pop(started["job_id"])
        monkeypatch.setattr(media, "store", lambda: MediaStore(web.OUT / "media"))
        restarted = TestClient(web.app)
        assert restarted.get(base).json() == detail
        assert restarted.get(base + "/export").content == frozen[expected]
        if operation == "frames":
            assert restarted.get(base + "/frames/1").content == PNG
        assert MediaStore(web.OUT / "media").run(mid, rid)["dataset"] == published[0]
        assert web.store().docs(published[0])[0]["content"] == TEXT
        assert all((directory / name).read_bytes() == data for name, data in frozen.items())
    assert "SECRET-FINALIZATION" not in json.dumps(detail) + json.dumps(job) + caplog.text + capsys.readouterr().err


@pytest.mark.parametrize("field,value", [("max_frames", True), ("max_frames", 0), ("max_frames", 31), ("max_frames", 1.0), ("max_frames", "1")])
def test_strict_frame_count(client, queued, field, value):
    mid = upload(client, queued)
    assert client.post(f"/api/media/{mid}/frames", json={field: value}).status_code == 422
    assert not queued


def test_preflight_missing_stream_runtime_model_and_changed_source_do_not_enqueue(client, queued, monkeypatch):
    mid = upload(client, queued)
    assert client.post(f"/api/media/{mid}/transcribe", json={"language": "fr"}).status_code == 422
    monkeypatch.setattr(media.models, "status", lambda key: {"ready": False})
    assert client.post(f"/api/media/{mid}/transcribe", json={}).status_code == 400
    monkeypatch.setattr(media.models, "status", lambda key: {"ready": True})
    monkeypatch.setattr(media.media, "runtime_status", lambda: {k: {"ready": False} for k in ("ffmpeg", "ffprobe", "tesseract")})
    assert client.post(f"/api/media/{mid}/frames", json={}).status_code == 400
    media.store().update(mid, probe={**PROBE, "has_audio": False})
    assert client.post(f"/api/media/{mid}/transcribe", json={}).status_code == 400
    (media.store().directory(mid) / "source.bin").write_bytes(b"changed")
    assert client.post(f"/api/media/{mid}/frames", json={}).status_code == 400
    assert not queued


def test_changed_source_after_enqueue_or_core_hash_fails_without_dataset(client, queued, monkeypatch):
    mid = upload(client, queued)
    monkeypatch.setattr(media.media, "transcribe", lambda *a, **kw: pytest.fail("changed source must fail before inference"))
    started = client.post(f"/api/media/{mid}/transcribe", json={}).json()
    source = media.store().directory(mid) / "source.bin"
    source.write_bytes(b"changed")
    finish(queued)
    assert client.get(f"/api/jobs/{started['job_id']}").json()["state"] == "error"
    assert media.store().run(mid, started["run_id"])["state"] == "error"
    assert not web.store().list()
    source.write_bytes(b"media-source")
    def bad(*args, **kwargs):
        result = fake_core("transcribe")(*args, **kwargs)
        result["info"]["media_sha256"] = "0" * 64
        return result
    monkeypatch.setattr(media.media, "transcribe", bad)
    started = client.post(f"/api/media/{mid}/transcribe", json={}).json()
    finish(queued)
    assert client.get(f"/api/jobs/{started['job_id']}").json()["state"] == "error" and not web.store().list()


def test_native_error_is_sanitized_and_never_auto_retries(client, queued, monkeypatch, capsys):
    mid = upload(client, queued)
    calls = []
    def bad(*a, **kw):
        calls.append(1)
        raise RuntimeError("native /private/token=secret")
    monkeypatch.setattr(media.media, "frames", bad)
    started = client.post(f"/api/media/{mid}/frames", json={}).json()
    finish(queued)
    detail = client.get(f"/api/media/{mid}/runs/{started['run_id']}")
    assert detail.json()["state"] == "error" and "secret" not in detail.text
    assert "secret" not in capsys.readouterr().err
    assert calls == [1] and not queued


def test_owned_ids_artifact_hash_symlinks_and_recorded_filenames(client, queued, monkeypatch, tmp_path):
    mid = upload(client, queued)
    started, _detail = start_run(client, queued, monkeypatch, mid, "frames")
    base = f"/api/media/{mid}/runs/{started['run_id']}"
    for number in ("0", "31", "01", "1.0", "-1", "x"):
        assert client.get(base + f"/frames/{number}").status_code == 404
    assert client.get("/api/media/invalid").status_code == 404
    work = media.store().run_dir(mid, started["run_id"])
    image = work / "frame-001.png"
    image.write_bytes(PNG + b"changed")
    assert client.get(base + "/frames/1").status_code == 400
    image.unlink(); image.symlink_to(tmp_path / "secret.png")
    assert client.get(base + "/frames/1").status_code == 400
    image.unlink(); image.write_bytes(PNG)
    result = read(work / "result.json")
    result["frames"][0]["filename"] = "../../secret.png"
    write(work / "result.json", result)
    assert client.get(base + "/frames/1").status_code == 404
    (work / "result.json").unlink(); (work / "result.json").symlink_to(tmp_path / "secret.json")
    assert client.get(base + "/export").status_code == 400
    source = media.store().directory(mid) / "source.bin"
    source.unlink(); source.symlink_to(tmp_path / "secret")
    assert client.get(f"/api/media/{mid}/source").status_code == 400
    assert client.get(base + "/export?filename=/etc/passwd").status_code == 400


def test_list_skips_corruption_symlink_ancestors_and_sorts_latest(client, queued, caplog, tmp_path):
    mids = [upload(client, queued) for _ in range(2)]
    for mid in mids:
        media.store().update(mid, created="2026-10-25T01:02:03.000001+00:00")
    bad = media.store().directory("a" * 12); bad.mkdir()
    (bad / "state.json").write_text('{"secret":"private"}')
    assert [row["id"] for row in client.get("/api/media").json()] == sorted(mids, reverse=True)
    assert "a" * 12 in caplog.text and "private" not in caplog.text
    root = web.OUT / "media"
    moved = tmp_path / "moved"
    root.rename(moved); root.symlink_to(moved, target_is_directory=True)
    assert client.get(f"/api/media/{mids[0]}").status_code == 400


def test_owner_process_restart_semantics_do_not_depend_on_jobs(client, queued, monkeypatch):
    mid = upload(client, queued)
    started = client.post(f"/api/media/{mid}/frames", json={}).json()
    rid = started["run_id"]
    web.JOBS.pop(started["job_id"])
    assert client.get(f"/api/media/{mid}/runs/{rid}").json()["state"] == "queued"
    media.store().update_run(mid, rid, owner_runtime="foreign", owner_pid=os.getpid())
    assert client.get(f"/api/media/{mid}/runs/{rid}").json()["state"] == "unknown"
    monkeypatch.setattr(os, "kill", lambda *a: (_ for _ in ()).throw(ProcessLookupError()))
    assert client.get(f"/api/media/{mid}/runs/{rid}").json()["state"] == "interrupted"
    assert media.store().run(mid, rid)["state"] == "queued"
    assert RUNTIME != "foreign"


def test_concurrent_runs_have_distinct_work_and_frozen_configs(client, queued, monkeypatch):
    mid = upload(client, queued)
    barrier = threading.Barrier(2)
    paths = []
    def core(path, **kwargs):
        paths.append(kwargs["work_dir"])
        barrier.wait(timeout=3)
        return fake_core("frames")(path, **kwargs)
    monkeypatch.setattr(media.media, "frames", core)
    jobs = [client.post(f"/api/media/{mid}/frames", json={"max_frames": count, "name": f"run{count}"}).json() for count in (1, 2)]
    work = list(queued); queued.clear()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fn, *args) for fn, args in work]
        for future in futures:
            future.result(timeout=5)
    assert len(set(paths)) == 2
    results = [client.get(f"/api/media/{mid}/runs/{job['run_id']}").json() for job in jobs]
    assert [r["result"]["config"]["max_frames"] for r in results] == [1, 2]
    assert all(r["state"] == "done" for r in results)


def test_progress_maps_only_closed_strings():
    messages = []
    report = media._progress(messages.append)
    for event in ({"stage": "decode", "secret": "private"}, {"stage": "frames", "frame": "secret"},
                  {"stage": "unknown", "url": "secret"}, "private"):
        report(event)
    assert len(messages) == 2 and all(isinstance(m, str) and "secret" not in m for m in messages)


def test_cli_all_media_calls_use_same_persistent_server_and_upload_stream(tmp_path, monkeypatch):
    calls = []
    server = "http://localhost:4321"
    mid, rid, jid = "a" * 12, "b" * 12, "c" * 12
    file = tmp_path / "x.wav"; file.write_bytes(b"input")
    def api(method, path, **kwargs):
        if "files" in kwargs:
            assert hasattr(kwargs["files"]["file"][1], "read")
            assert kwargs["files"]["file"][1].read() == b"input"
        calls.append((method, path, kwargs))
        if method == "POST":
            return httpx.Response(200, json={"media_id": mid, "run_id": rid, "job_id": jid})
        if path.endswith("/export"):
            return httpx.Response(200, content=b'{"frozen":true}')
        return httpx.Response(200, json=[] if path == "/api/media" else {"id": mid})
    monkeypatch.setattr(media_cli, "_job_api", api)
    monkeypatch.setattr(media_cli, "_wait_job", lambda job, address: {"job": job, "server": address})
    runner = CliRunner()
    commands = [["list"], ["show", mid], ["upload", str(file)], ["download", "https://example.org/file"],
                ["transcribe", mid, "--language", "ko"], ["frames", mid, "--max-frames", "2"],
                ["run", mid, rid], ["export", mid, rid, str(tmp_path / "export.json")]]
    for command in commands:
        result = runner.invoke(media_cli.app, [*command, "--server", server])
        assert result.exit_code == 0, result.exception
    assert all(kwargs["server"] == server for _, _, kwargs in calls)
    assert next(kwargs for _, path, kwargs in calls if path.endswith("/upload"))["timeout"] == 300
    assert (tmp_path / "export.json").read_bytes() == b'{"frozen":true}'
    assert runner.invoke(media_cli.app, ["frames", mid, "--max-frames", "31"]).exit_code == 2
    assert runner.invoke(media_cli.app, ["show", "bad"]).exit_code == 2


def test_cli_shared_poll_timeout_and_error_include_job_id(monkeypatch):
    monkeypatch.setattr(media_cli, "_job_api", lambda *a, **kw: httpx.Response(200, json={"job_id": "c" * 12}))
    monkeypatch.setattr(discovery_cli, "MAX_WAIT_SECONDS", 0)
    result = CliRunner().invoke(media_cli.app, ["download", "https://example.org/file"])
    assert result.exit_code == 1 and "c" * 12 in result.output and "서버에서 계속" in result.output
    monkeypatch.setattr(discovery_cli, "MAX_WAIT_SECONDS", 5)
    monkeypatch.setattr(discovery_cli, "_job_api", lambda *a, **kw: httpx.Response(200, json={"state": "error", "message": "실패"}))
    result = CliRunner().invoke(media_cli.app, ["download", "https://example.org/file"])
    assert result.exit_code == 1 and "실패" in result.output


def test_ui_guards_and_prefill_do_not_autorun_node(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node unavailable")
    module = Path(__file__).resolve().parents[1] / "src/academic_crawler/web/static/js/media.js"
    script = r'''
const fs = require("fs"), vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8").replace(/^import .*$/m, "").replace(/export /g, "");
const elements = new Map(); const element = (key) => { if (!elements.has(key)) elements.set(key, { dataset: {}, value: "", innerHTML: "", textContent: "", disabled: false }); return elements.get(key); };
let resolveModels; const requests = [];
const main = { isConnected: true, innerHTML: "" };
const context = { main, console, setTimeout, URLSearchParams, Set, Promise,
  $: element, esc: (x) => String(x), fmt: (x) => String(x),
  api: async (path, opts) => { requests.push({ path, opts });
    if (path === "/api/models") return new Promise((resolve) => { resolveModels = resolve; });
    if (path === "/api/media/runtime") return { tools: {}, install_hint: "hint" };
    if (path === "/api/media") return [];
    if (path.endsWith("/runs/bbbbbbbbbbbb")) return { id: "bbbbbbbbbbbb", media_id: "aaaaaaaaaaaa", state: "queued", result: null };
    return { id: path.split("/").pop(), state: "ready", probe: {has_audio: true, has_video: true, duration_ms: 2000}, runs: [], name: "input" };
  }, elements, requests };
vm.createContext(context); vm.runInContext(source + ";globalThis.renderPage = render; globalThis.leavePage = leave;", context);
(async () => {
 const pending = context.renderPage(main, { media: "aaaaaaaaaaaa" });
 await new Promise(setImmediate);
 if (!element("[data-detail]").innerHTML.includes("input")) throw new Error("independent initial detail blocked by models");
 if (requests.some((r) => r.opts)) throw new Error("prefill triggered mutation");
 context.leavePage();
 resolveModels([{ key: "ocr", model_ready: false, title: "late", download_bytes: 1 }]);
 await pending;
 if (element("[data-models]").innerHTML.includes("late")) throw new Error("late response rendered after leave");
})().catch((e) => { console.error(e); process.exitCode = 1; });
'''
    completed = subprocess.run([node, "-e", script, str(module)], capture_output=True, text=True, timeout=10, check=False)
    assert completed.returncode == 0, completed.stderr


def test_ui_retained_error_evidence_shows_state_dataset_and_export():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node unavailable")
    module = Path(__file__).resolve().parents[1] / "src/academic_crawler/web/static/js/media.js"
    script = r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const source=fs.readFileSync(process.argv[1],'utf8').replace(/^import .*$/m,'').replace(/export /g,'');
const elements=new Map(),$=(s)=>{
 if(!elements.has(s))elements.set(s,{value:'',innerHTML:'',textContent:'',disabled:false});
 return elements.get(s);
};
const mid='a'.repeat(12),rid='b'.repeat(12),ds='c'.repeat(12),base='/api/media/'+mid+'/runs/'+rid;
const api=async(url,opts)=>{
 assert.equal(opts,undefined,'retained output only reads');
 if(url==='/api/models'||url==='/api/media')return [];
 if(url==='/api/media/runtime')return {tools:{},install_hint:''};
 if(url==='/api/media/'+mid)return {id:mid,name:'media',state:'ready',probe:{},runs:[]};
 if(url===base)return {id:rid,media_id:mid,state:'error',message:'finalization failed',dataset:ds,
  result:{dataset:null,document_count:1,notice:[],documents:[],info:{kind:'visual_text'},
   frames:[{index:1,time_ms:0,text:'retained OCR',confidence:90,words:[],sha256:'f'.repeat(64)}]}};
 throw Error(url);
};
const {render}=new Function('$','api','esc','fmt',source+'\nreturn {render};')($,api,String,String);
(async()=>{
 await render({isConnected:true},{media:mid});
 $('[data-history]').onclick({target:{dataset:{run:rid}}});await new Promise(r=>setImmediate(r));
 const html=$('[data-result]').innerHTML;
 assert.match(html,/error · finalization failed/);assert.match(html,/저장 단계 오류/);
 assert.ok(html.includes('#/collects?ds='+ds));assert.ok(html.includes(base+'/export'));
 assert.ok(html.includes(base+'/frames/1'));assert.match(html,/retained OCR/);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([node, "-e", script, str(module)], capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr


def test_validation_errors_do_not_echo_signed_urls(client, queued):
    response = client.post("/api/media/download", json={"url": "https://public.example/file?token=private" + "x" * 2000})
    assert response.status_code == 422 and "private" not in response.text and "input" not in response.text
    assert not queued


def test_persistence_failure_does_not_replace_sanitized_native_job_error(client, queued, monkeypatch, capsys):
    mid = upload(client, queued)
    monkeypatch.setattr(media.media, "frames", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("secret native path")))
    started = client.post(f"/api/media/{mid}/frames", json={}).json()
    original = MediaStore.update_run
    def update(self, media_id, run_id, **fields):
        if fields.get("state") == "error":
            raise OSError("/private/secret/failure")
        return original(self, media_id, run_id, **fields)
    monkeypatch.setattr(MediaStore, "update_run", update)
    finish(queued)
    response = client.get(f"/api/jobs/{started['job_id']}")
    assert response.json()["state"] == "error" and "secret" not in response.text
    assert "secret" not in capsys.readouterr().err


def test_processing_uses_verified_private_snapshot_not_mutable_source(client, queued, monkeypatch):
    mid = upload(client, queued)
    source = media.store().directory(mid) / "source.bin"
    seen = []
    def core(path, **kwargs):
        assert path != source and path.parent == kwargs["work_dir"]
        assert path.read_bytes() == b"media-source"
        source.write_bytes(b"mutated-original")
        assert path.read_bytes() == b"media-source"
        seen.append(path)
        return fake_core("transcribe")(path, **kwargs)
    monkeypatch.setattr(media.media, "transcribe", core)
    started = client.post(f"/api/media/{mid}/transcribe", json={}).json()
    finish(queued)
    assert client.get(f"/api/jobs/{started['job_id']}").json()["state"] == "error"
    assert not seen[0].exists() and not web.store().list()


def test_ui_newer_selection_wins_and_polling_stops_after_leave():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node unavailable")
    module = Path(__file__).resolve().parents[1] / "src/academic_crawler/web/static/js/media.js"
    script = r'''
const fs = require("fs"), vm = require("vm");
const source = fs.readFileSync(process.argv[1], "utf8").replace(/^import .*$/m, "").replace(/export /g, "");
const elements = new Map(), waiting = new Map(), requests = [];
const element = (key) => { if (!elements.has(key)) elements.set(key, { dataset: {}, value: key === "[data-count]" ? "10" : "", innerHTML: "", textContent: "", disabled: false }); return elements.get(key); };
const record = (id, name) => ({ id, name, state: "ready", probe: { has_audio: true, has_video: true, duration_ms: 2000 }, runs: [] });
const main = { isConnected: true, innerHTML: "" };
const context = { console, setTimeout, Set, Promise, $: element, esc: String, fmt: String,
 api: async (path, opts) => { requests.push({path, opts});
  if (path === "/api/models" || path === "/api/media") return [];
  if (path === "/api/media/runtime") return {tools: {}, install_hint: "hint"};
  if (path.endsWith("/transcribe")) return {job_id: "cccccccccccc", run_id: "dddddddddddd"};
  return new Promise((resolve) => waiting.set(path, resolve));
 }};
vm.createContext(context); vm.runInContext(source + ";globalThis.renderPage = render; globalThis.leavePage = leave;", context);
const flush = () => new Promise(setImmediate);
(async () => {
 await context.renderPage(main, {});
 element("[data-list]").onclick({target: {dataset: {media: "aaaaaaaaaaaa"}}}); await flush();
 element("[data-list]").onclick({target: {dataset: {media: "bbbbbbbbbbbb"}}}); await flush();
 waiting.get("/api/media/bbbbbbbbbbbb")(record("bbbbbbbbbbbb", "new-selection")); await flush();
 waiting.get("/api/media/aaaaaaaaaaaa")(record("aaaaaaaaaaaa", "old-selection")); await flush();
 if (!element("[data-detail]").innerHTML.includes("new-selection") || element("[data-detail]").innerHTML.includes("old-selection")) throw new Error("old response clobbered newer selection");
 const running = element("[data-transcribe]").onclick(); await flush();
 const jobPath = "/api/jobs/cccccccccccc";
 if (!waiting.has(jobPath)) throw new Error("explicit action did not poll job");
 context.leavePage(); waiting.get(jobPath)({state: "running", message: "late-progress"}); await running; await flush();
 if (requests.filter((r) => r.path === jobPath).length !== 1) throw new Error("polling continued after leave");
 if (element("[data-process-status]").textContent.includes("late-progress")) throw new Error("late job response rendered after leave");
})().catch((e) => { console.error(e); process.exitCode = 1; });
'''
    completed = subprocess.run([node, "-e", script, str(module)], capture_output=True, text=True, timeout=10, check=False)
    assert completed.returncode == 0, completed.stderr
