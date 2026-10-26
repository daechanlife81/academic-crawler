import json
import math
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from academic_crawler import discovery_cli
from academic_crawler.local import transcripts
from academic_crawler.web import app as web
from academic_crawler.web import discovery
from academic_crawler.web.store import Store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    return TestClient(web.app)


def dataset(content="사과 과수원", **extra):
    return web.store().create("자료", "local", [{"title": "", "content": content, **extra}])["id"]


def search(client, ds, **params):
    return client.post("/api/discovery/search", json={
        "selections": [{"dataset": ds}], "query": "사과", "mode": "tfidf", **params})


def export(client, search_id):
    response = client.get(f"/api/discovery/searches/{search_id}/export")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    return response


def test_frozen_evidence_stale_and_export_survive_edits_deletion_restart(client):
    st = web.store()
    raw = dataset(provenance=[{"dataset": "inherited", "no": 7}])
    refined = dataset("사과 원문")
    rows = [{**st.docs(refined)[0], "tokens": ["사과", "과수원"]},
            {"no": 2, "title": "사과 제외", "content": "사과", "tokens": []}]
    st.add_version(refined, rows, {"options": {"dedup": False}, "memo": "선택 버전"})
    response = search(client, raw, selections=[{"dataset": raw}, {"dataset": refined, "version": 1}])
    assert response.status_code == 200, response.text
    result = response.json()
    sid = result["id"]
    assert "documents" not in result and not result["stale"]
    assert result["coverage"]["included"] == 2 and result["coverage"]["excluded"] == 1
    assert result["parameters"]["limit"] == 20
    assert len(result["input_hash"]) == len(result["corpus_hash"]) == 64
    assert datetime.fromisoformat(result["created"]).utcoffset().total_seconds() == 0
    assert {row["document"]["dataset"] for row in result["results"]} == {raw, refined}
    assert all(row["document"]["no"] == 1 for row in result["results"])
    assert next(row["document"] for row in result["results"] if row["document"]["dataset"] == raw)["provenance"] == [
        {"dataset": "inherited", "no": 7}]
    assert result["selections"][1]["version_metadata"]["memo"] == "선택 버전"
    assert all("versions" not in row["metadata"] and "size" not in row["metadata"] for row in result["selections"])
    frozen = export(client, sid)
    saved = frozen.json()
    assert len(saved["documents"]) == 3 and "stale" not in saved
    assert saved["corpus_hash"] == discovery.digest({k: saved[k] for k in ("selections", "documents")})

    st.add_version(refined, rows, {"memo": "다른 버전"})
    st.set_version_fields(refined, 2, memo="무관한 변경")
    assert not client.get(f"/api/discovery/searches/{sid}").json()["stale"]
    st.set_version_fields(refined, 1, memo="선택 버전 변경")
    assert client.get(f"/api/discovery/searches/{sid}").json()["stale"]
    st.update_version(refined, 1, [{**rows[0], "content": "새 원문", "tokens": ["새말"]}, rows[1]])
    assert export(client, sid).content == frozen.content
    st.delete_version(refined, 1)
    assert client.get(f"/api/discovery/searches/{sid}").json()["stale"]
    st.delete(raw)
    st.delete(refined)
    restarted = TestClient(web.app)
    detail = restarted.get(f"/api/discovery/searches/{sid}").json()
    assert detail == {**result, "stale": True}
    assert export(restarted, sid).content == frozen.content
    assert restarted.get("/api/discovery/searches").json()[0] == {
        **{k: result[k] for k in ("id", "created", "query", "method", "selections")}, "result_count": 2}


def test_raw_metadata_changes_mark_stale_without_replacing_evidence(client):
    ds = dataset()
    result = search(client, ds).json()
    web.store().rename(ds, "새 이름")
    detail = client.get(f"/api/discovery/searches/{result['id']}").json()
    assert detail["stale"] and detail["results"] == result["results"]
    assert detail["selections"][0]["metadata"]["name"] == "자료"


def test_search_uses_all_rows_and_does_not_sample_at_the_web_row_limit(client):
    ds = web.store().create("전체", "local", [{"content": f"사과 자료 {n}"} for n in range(501)])["id"]
    result = search(client, ds, limit=100).json()
    assert result["coverage"]["included"] == 501 and len(result["results"]) == 100
    assert len(export(client, result["id"]).json()["documents"]) == 501


def test_history_is_newest_fifty_within_one_second_despite_reversed_ids(client, monkeypatch):
    ds = dataset()
    moments = iter(datetime(2026, 10, 25, tzinfo=UTC).replace(microsecond=n) for n in range(55))
    ids = iter(f"{55 - n:012x}" + "0" * 20 for n in range(55))
    monkeypatch.setattr(discovery, "datetime", SimpleNamespace(
        now=lambda tz: next(moments), fromisoformat=datetime.fromisoformat))
    monkeypatch.setattr(discovery, "uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex=next(ids))))
    saved = [search(client, ds).json() for _ in range(55)]
    assert len({row["created"] for row in saved}) == 55
    assert len({datetime.fromisoformat(row["created"]).replace(microsecond=0) for row in saved}) == 1
    assert [row["id"] for row in saved] == sorted((row["id"] for row in saved), reverse=True)
    history = client.get("/api/discovery/searches").json()
    assert len(history) == 50
    assert [row["id"] for row in history] == [row["id"] for row in reversed(saved)][:50]
    assert all(set(row) == {"id", "created", "query", "method", "selections", "result_count"} for row in history)


def test_history_sidecar_and_legacy_rebuild_never_change_export(client, monkeypatch):
    result = search(client, dataset()).json()
    sid = result["id"]
    frozen = export(client, sid).content
    path = web.OUT / "searches" / f"{sid}.json"
    sidecar = path.parent / "summaries" / path.name
    record = json.loads(sidecar.read_text())
    assert record["schema_version"] == 1
    assert record["source"] == {"size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}
    assert "documents" not in record["summary"] and "results" not in record["summary"]
    read, bodies = Path.read_text, []

    def counted(path, *args, **kwargs):
        if path.parent == web.OUT / "searches":
            bodies.append(path.name)
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    warm = client.get("/api/discovery/searches").json()
    assert bodies == []
    sidecar.unlink()
    assert client.get("/api/discovery/searches").json() == warm
    assert bodies == [path.name] and sidecar.is_file()
    bodies.clear()
    assert client.get("/api/discovery/searches").json() == warm and bodies == []
    assert export(client, sid).content == frozen


@pytest.mark.parametrize("damage", ["json", "schema", "shape", "identity", "source", "symlink"])
def test_invalid_sidecars_rebuild_from_original(client, tmp_path, damage):
    result = search(client, dataset()).json()
    sid = result["id"]
    path = web.OUT / "searches" / f"{sid}.json"
    sidecar = path.parent / "summaries" / path.name
    frozen = path.read_bytes()
    record = json.loads(sidecar.read_text())
    expected = json.loads(json.dumps(record["summary"]))
    if damage == "json":
        sidecar.write_text("private broken content")
    elif damage == "symlink":
        outside = tmp_path / "outside-summary.json"
        outside.write_text(json.dumps(record))
        sidecar.unlink()
        sidecar.symlink_to(outside)
    else:
        if damage == "schema":
            record["schema_version"] = 99
        elif damage == "shape":
            record["summary"] = {"query": "private"}
        elif damage == "identity":
            record["summary"]["id"] = "a" * 12
        else:
            record["source"]["mtime_ns"] -= 1
        sidecar.write_text(json.dumps(record))
    assert client.get("/api/discovery/searches").json() == [expected]
    assert not sidecar.is_symlink()
    assert json.loads(sidecar.read_text())["summary"] == expected
    assert path.read_bytes() == frozen


def test_changed_snapshot_invalidates_sidecar_and_cached_search_hashes_are_stable(client):
    ds = dataset()
    first, second = search(client, ds).json(), search(client, ds).json()
    assert first["input_hash"] == second["input_hash"]
    assert first["parameters"] == second["parameters"] and first["results"] == second["results"]
    path = web.OUT / "searches" / f"{first['id']}.json"
    saved = json.loads(path.read_text())
    saved["query"] = "수정된 저장 질의"
    saved["created"] = "2030-01-01T00:00:00.000001+00:00"
    path.write_text(json.dumps(saved, ensure_ascii=False))
    changed = path.read_bytes()
    history = client.get("/api/discovery/searches").json()
    assert [row["id"] for row in history] == [first["id"], second["id"]]
    assert history[0]["query"] == saved["query"]
    assert json.loads((path.parent / "summaries" / path.name).read_text())["source"] == {
        "size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}
    assert export(client, first["id"]).content == changed


def test_corrupt_history_and_symlinks_do_not_hide_healthy_records_or_log_content(client, tmp_path, caplog):
    healthy = search(client, dataset()).json()
    root = web.OUT / "searches"
    secret = "PRIVATE-CONTENT-DO-NOT-LOG"
    (root / "aabbccddeeff.json").write_text(secret)
    (root / "111111111111.json").write_text(json.dumps({"results": [], "query": secret}))
    (root / "not-an-id.json").write_text(secret)
    outside = tmp_path / "outside.json"
    outside.write_text(secret)
    (root / "222222222222.json").symlink_to(outside)
    history = client.get("/api/discovery/searches")
    assert history.status_code == 200
    assert [row["id"] for row in history.json()] == [healthy["id"]]
    assert secret not in history.text and secret not in caplog.text
    assert "aabbccddeeff" in caplog.text and "111111111111" in caplog.text


def test_summary_failure_is_recoverable_and_symlink_directory_is_not_used(client, monkeypatch, tmp_path, caplog):
    save = discovery._save_summary

    def failed(*args):
        raise OSError("PRIVATE-STORAGE-ERROR")

    monkeypatch.setattr(discovery, "_save_summary", failed)
    response = search(client, dataset())
    assert response.status_code == 200
    sid = response.json()["id"]
    frozen = export(client, sid).content
    assert "PRIVATE-STORAGE-ERROR" not in caplog.text
    monkeypatch.setattr(discovery, "_save_summary", save)
    assert client.get("/api/discovery/searches").json()[0]["id"] == sid
    summaries = web.OUT / "searches" / "summaries"
    (summaries / f"{sid}.json").unlink()
    summaries.rmdir()
    outside = tmp_path / "outside-summaries"
    outside.mkdir()
    summaries.symlink_to(outside, target_is_directory=True)
    assert client.get("/api/discovery/searches").json()[0]["id"] == sid
    assert list(outside.iterdir()) == [] and export(client, sid).content == frozen


def test_discovery_initial_load_is_independent_and_delayed_history_keeps_new_search():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed for the frontend promise regression")
    path = Path(__file__).parents[1] / "src/academic_crawler/web/static/js/discovery.js"
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8')
  .replace(/^import .*;\n/m, '').replace('export const leave', 'const leave')
  .replace('export async function render', 'async function render');
const elements = new Map();
const $ = (selector) => {
  if (!elements.has(selector)) elements.set(selector, {disabled: true, value: '', innerHTML: '', textContent: ''});
  return elements.get(selector);
};
let datasetsDone, historyDone, searchCalls = 0;
const datasets = new Promise((resolve) => { datasetsDone = resolve; });
const history = new Promise((resolve) => { historyDone = resolve; });
const fresh = {id: 'bbbbbbbbbbbb', created: '2026-10-25T02:00:00+00:00', query: 'apple', mode: 'tfidf',
  method: 'tfidf', results: [], selections: [{dataset: 'aaaaaaaaaaaa', version: null, metadata: {name: 'test'}}],
  coverage: {included: 1, excluded: 0, characters: 5}, parameters: {}, notice: []};
const api = (url) => {
  if (url === '/api/models') return Promise.resolve([]);
  if (url === '/api/datasets') return datasets;
  if (url === '/api/discovery/searches') return history;
  if (url === '/api/discovery/search') { searchCalls++; return Promise.resolve(fresh); }
  throw Error(url);
};
const {render, leave} = new Function('$', 'api', 'esc', 'fmt', 'sourceLabel', source + '\nreturn {render, leave};')
  ($, api, String, String, String);
const flush = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  const pending = render({isConnected: true}, {ds: 'aaaaaaaaaaaa'});
  datasetsDone([{id: 'aaaaaaaaaaaa', name: 'test', count: 1}]);
  await flush();
  assert.equal($('[data-search-controls]').disabled, false, 'datasets must enable search before history');
  assert.equal(searchCalls, 0, 'prefill must not search');
  $('[data-query]').value = 'apple'; $('[data-limit]').value = '20'; $('[data-mode]').value = 'tfidf';
  $('[data-search-form]').onsubmit({preventDefault() {}});
  await flush();
  assert.equal(searchCalls, 1);
  assert.equal($('[data-history]').value, fresh.id);
  historyDone([{id: 'cccccccccccc', created: '2026-10-25T01:00:00+00:00', query: 'old', method: 'tfidf', result_count: 0}]);
  await pending;
  assert.equal($('[data-history]').value, fresh.id, 'delayed initial history must keep new selection');
  assert.match($('[data-history]').innerHTML, /bbbbbbbbbbbb/);
  assert.match($('[data-history]').innerHTML, /cccccccccccc/);
  assert.equal(searchCalls, 1, 'history load must not search');
  elements.clear();
  let datasetsLater;
  const waitingDatasets = new Promise((resolve) => { datasetsLater = resolve; });
  const historyFirstAPI = (url) => {
    if (url === '/api/models') return Promise.resolve([]);
    if (url === '/api/datasets') return waitingDatasets;
    if (url === '/api/discovery/searches') return Promise.resolve([fresh]);
    if (url === '/api/discovery/searches/' + fresh.id) return Promise.resolve(fresh);
    throw Error(url);
  };
  const historyFirst = new Function('$', 'api', 'esc', 'fmt', 'sourceLabel', source + '\nreturn {render};')
    ($, historyFirstAPI, String, String, String);
  const historyFirstPending = historyFirst.render({isConnected: true}, {});
  await flush();
  $('[data-history]').value = fresh.id;
  $('[data-history]').onchange();
  await flush();
  assert.equal($('[data-search-controls]').disabled, true, 'reading history must not enable pending datasets');
  datasetsLater([{id: 'aaaaaaaaaaaa', name: 'test', count: 1}]);
  await historyFirstPending;
  assert.equal($('[data-search-controls]').disabled, false);
  elements.clear();
  const departed = render({isConnected: true}, {});
  leave();
  await departed;
  assert.equal($('[data-search-controls]').disabled, true, 'departed page must not receive stale data');
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run([node, "-e", script, str(path)], capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("params", [
    {"selections": []}, {"selections": [{"dataset": f"{n:012x}"} for n in range(6)]},
    {"selections": [{"dataset": "../secrets"}]}, {"query": "  "}, {"query": "x" * 501}, {"query": None},
    {"mode": "embedding"}, {"limit": 0}, {"limit": 101}, {"limit": True}, {"limit": 2.5}, {"limit": "2"},
])
def test_invalid_search_input_is_rejected_without_a_snapshot(client, params):
    response = search(client, dataset(), **params)
    assert response.status_code == 422, response.text
    assert not (web.OUT / "searches").exists()


@pytest.mark.parametrize("version", [0, -1, True, "1", 1.5])
def test_invalid_versions_are_rejected(client, version):
    ds = dataset()
    assert search(client, ds, selections=[{"dataset": ds, "version": version}]).status_code == 422


def test_duplicate_missing_dataset_and_version_and_absent_vocabulary(client):
    ds = dataset()
    assert search(client, ds, selections=[{"dataset": ds}, {"dataset": ds, "version": 1}]).status_code == 422
    assert search(client, "a" * 12).status_code == 404
    assert search(client, ds, selections=[{"dataset": ds, "version": 1}]).status_code == 404
    unknown = search(client, ds, query="🦄").json()
    assert unknown["results"] == [] and unknown["coverage"]["included"] == 1
    assert search(client, ds, query=" " + "과" * 500 + " ").status_code == 200
    for tail in ("bad", "b" * 12):
        assert client.get(f"/api/discovery/searches/{tail}").status_code == 404
        assert client.get(f"/api/discovery/searches/{tail}/export").status_code == 404


@pytest.mark.parametrize("count,content", [(5001, "사과"), (1, "가" * 5000001)])
def test_oversized_corpora_fail_before_saving(client, count, content):
    ds = web.store().create("상한", "local", [{"content": content} for _ in range(count)])["id"]
    response = search(client, ds)
    assert response.status_code == 400 and "이하여야" in response.json()["detail"]
    assert not (web.OUT / "searches").exists()


SRT = "1\n00:00:00,000 --> 00:00:01,000\n&lt;친구&gt; &amp; <b>사과</b>\n\n2\n00:00:00,500 --> 00:00:02,000\n사과"


def preview(client, text=SRT, filename="원본.srt"):
    return client.post("/api/discovery/subtitles/preview", files={"file": (filename, text.encode())})


def test_subtitle_preview_import_retains_original_info_plain_angles_and_times(client):
    response = preview(client, filename=r"C:\private\원본.srt")
    assert response.status_code == 200
    up = response.json()
    assert web.store().list() == []
    assert up["info"]["filename"] == "원본.srt" and up["info"]["media_title"] == "원본"
    assert up["documents"][0]["content"] == "<친구> & 사과"
    body = {"upload_id": up["upload_id"], "name": "인터뷰 <제목>", "media_url": "https://example.invalid/watch?v=1"}
    imported = client.post("/api/discovery/subtitles/import", json=body)
    assert imported.status_code == 200, imported.text
    meta = imported.json()
    assert meta["origin"] == "local" and meta["count"] == 2 and meta["period"] is None
    assert meta["info"] == {**up["info"], "media_title": body["name"], "media_url": body["media_url"]}
    parsed = transcripts.parse(SRT.encode(), "원본.srt", name=body["name"], media_url=body["media_url"])
    rows = web.store().docs(meta["id"])
    assert [{k: row.get(k) for k in doc} for row, doc in zip(rows, parsed["documents"])] == parsed["documents"]
    assert rows[0]["start_ms"] == 0 and rows[1]["start_ms"] < rows[0]["end_ms"]
    default = client.post("/api/discovery/subtitles/import", json={"upload_id": up["upload_id"]}).json()
    assert default["name"] == "원본" and default["info"]["filename"] == "원본.srt"
    ranked = search(client, meta["id"], query="친구").json()["results"][0]["document"]
    assert ranked["content"] == "<친구> & 사과" and ranked["parent_url"] == body["media_url"]


def test_subtitle_preview_first_twenty_and_identical_cue_lsa_is_finite(client):
    text = "\n\n".join(f"{n}\n00:00:00,000 --> 00:00:01,000\n사과 과수원" for n in range(1, 24))
    up = preview(client, text).json()
    assert up["info"]["cue_count"] == 23 and len(up["documents"]) == 20
    three = preview(client, "\n\n".join(text.split("\n\n")[:3])).json()
    ds = client.post("/api/discovery/subtitles/import", json={"upload_id": three["upload_id"]}).json()["id"]
    result = search(client, ds, mode="lsa").json()
    assert result["method"] == "lsa" and result["coverage"]["included"] == 3
    assert [row["document"]["cue_id"] for row in result["results"]] == ["1", "2", "3"]
    assert all(math.isfinite(row["score"]) and row["score"] > 0 for row in result["results"])


def test_subtitle_bound_encoding_validation_and_reparse(client):
    assert client.post("/api/discovery/subtitles/preview", files={"file": ("a.srt", b"x" * (transcripts.MAX_BYTES + 1))}).status_code == 400
    assert preview(client, filename="a.txt").status_code == 400
    assert client.post("/api/discovery/subtitles/preview", files={"file": ("a.srt", b"\xff")}).status_code == 400
    assert preview(client, "1\ninvalid\n본문").status_code == 400
    assert not (web.OUT / "uploads").exists()
    up = preview(client).json()
    (web.OUT / "uploads" / f"{up['upload_id']}.srt").write_bytes(b"malformed")
    assert client.post("/api/discovery/subtitles/import", json={"upload_id": up["upload_id"]}).status_code == 400
    assert web.store().list() == []


@pytest.mark.parametrize("patch", [{"upload_id": "../private"}, {"name": "n" * 201}, {"media_url": "x" * 2001}])
def test_subtitle_import_schema_bounds(client, patch):
    up = preview(client).json()
    assert client.post("/api/discovery/subtitles/import", json={"upload_id": up["upload_id"], **patch}).status_code == 422


def test_saved_paths_are_ids_and_allowed_suffixes_only(client, tmp_path):
    assert client.post("/api/discovery/subtitles/import", json={"upload_id": "a" * 12}).status_code == 404
    up = preview(client).json()
    body = {"upload_id": up["upload_id"], "media_url": "file:///private"}
    assert client.post("/api/discovery/subtitles/import", json=body).status_code == 400
    info = web.OUT / "uploads" / f"{up['upload_id']}.json"
    info.write_text(json.dumps({"format": "../../private", "filename": "a.srt"}))
    assert client.post("/api/discovery/subtitles/import", json={"upload_id": up["upload_id"]}).status_code == 400
    info.write_text(json.dumps({"format": "srt", "filename": "a.srt"}))
    path = info.with_suffix(".srt")
    path.unlink()
    outside = tmp_path / "outside.srt"
    outside.write_text(SRT)
    path.symlink_to(outside)
    assert client.post("/api/discovery/subtitles/import", json={"upload_id": up["upload_id"]}).status_code == 404
    result = search(client, dataset()).json()
    snapshot = web.OUT / "searches" / f"{result['id']}.json"
    snapshot.unlink()
    snapshot.symlink_to(outside)
    assert client.get(f"/api/discovery/searches/{result['id']}/export").status_code == 404
    assert web.store().list()[0]["count"] == 1


def test_preview_reads_at_most_the_bound_plus_one(client):
    class Upload:
        filename = "a.srt"

        async def read(self, size):
            assert size == transcripts.MAX_BYTES + 1
            return b"x" * size

    import anyio
    with pytest.raises(ValueError, match="2MiB"):
        anyio.run(discovery.subtitles_preview, Upload())


def test_cli_validates_output_before_api_and_version_is_single_dataset(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("validation must precede API")
    monkeypatch.setattr(discovery_cli, "_api", forbidden)
    runner = CliRunner()
    for args in (["search", "a" * 12, "--query", "사과", "-o", str(tmp_path / "x.csv")],
                 ["export", "a" * 12, str(tmp_path / "x.xlsx")],
                 ["show", "../../datasets"],
                 ["export", "../../datasets", str(tmp_path / "x.json")],
                 ["search", "a" * 12, "b" * 12, "--query", "사과", "--version", "1"]):
        result = runner.invoke(discovery_cli.app, args)
        assert result.exit_code == 2, result.exception
    assert not list(tmp_path.iterdir())


def test_cli_uses_shared_bootstrap_from_another_directory(tmp_path):
    repo = tmp_path / "synthetic-repo"
    st = Store(repo / "out" / "web" / "datasets")
    ds = st.create("공유", "local", [{"content": "사과 과수원"}])["id"]
    output = tmp_path / "result.json"
    script = """import json, dotenv
from pathlib import Path
dotenv.load_dotenv = lambda *args, **kwargs: False
from academic_crawler import mcp_server
mcp_server.REPO = Path(__import__('sys').argv[1])
from academic_crawler.cli import app
from typer.testing import CliRunner
runner = CliRunner()
result = runner.invoke(app, ['discovery','search',__import__('sys').argv[2],'--query','사과','-o',__import__('sys').argv[3]])
assert result.exit_code == 0, (result.stdout, repr(result.exception))
saved = json.loads(result.stdout)
for command in (['history'], ['show', saved['id']], ['export', saved['id'], __import__('sys').argv[3]]):
    checked = runner.invoke(app, ['discovery', *command])
    assert checked.exit_code == 0, (checked.stdout, repr(checked.exception))
    json.loads(checked.stdout)
from academic_crawler.web import app as web
print(json.dumps([saved['id'], str(web.OUT.resolve())]))
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACRAWL_")}
    result = subprocess.run([sys.executable, "-c", script, str(repo), ds, str(output)], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0, result.stderr
    sid, actual = json.loads(result.stdout.splitlines()[-1])
    assert actual == str(repo / "out" / "web")
    assert json.loads(output.read_text())["documents"][0]["dataset"] == ds
    assert (repo / "out" / "web" / "searches" / f"{sid}.json").read_bytes() == output.read_bytes()


def test_cli_subtitles_prints_preview_and_creates_separate_dataset(client, tmp_path):
    file = tmp_path / "captions.srt"
    file.write_text(SRT, encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(discovery_cli.app, ["subtitles", str(file), "--preview-only"])
    assert result.exit_code == 0, result.exception
    assert json.loads(result.stdout)["info"]["cue_count"] == 2 and web.store().list() == []
    imported = runner.invoke(discovery_cli.app, ["subtitles", str(file), "--name", "인터뷰"])
    assert imported.exit_code == 0, imported.exception
    decoder = json.JSONDecoder()
    first, end = decoder.raw_decode(imported.stdout)
    second = json.loads(imported.stdout[end:])
    assert first["info"]["cue_count"] == 2 and second["name"] == "인터뷰"
    assert len(web.store().list()) == 1
