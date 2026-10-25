import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from academic_crawler import discovery_cli
from academic_crawler.local import embeddings, models, semantic
from academic_crawler.web import app as web
from academic_crawler.web import discovery


def model_state(key, *, ready=True):
    spec = models.MODEL_SPECS[key]
    return {"key": key, "title": spec["title"], "repo": spec["repo"], "revision": spec["revision"],
            "download_bytes": spec["download_bytes"], "model_ready": ready, "runtime_ready": ready,
            "ready": ready, "runtime_versions": {"synthetic": "1"}, "install_hint": models.INSTALL_HINT,
            "notice": ["명시적으로 준비하는 로컬 모델"]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setattr(web, "JOBS", {})
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    monkeypatch.setattr(models, "status", lambda key=None: model_state(key) if key else [model_state(k) for k in models.MODEL_SPECS])
    return TestClient(web.app)


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(web.executor, "submit", lambda fn, *args: calls.append((fn, args)))
    return calls


@pytest.fixture
def fake_search(monkeypatch):
    calls = []

    def search(documents, query, *, limit, cache_dir):
        calls.append({"documents": deepcopy(documents), "query": query, "limit": limit, "cache_dir": cache_dir})
        included = [(doc, semantic._text(doc)) for doc in documents if semantic._text(doc)]
        return {"query": query, "mode": "embedding", "method": "embedding",
                "parameters": {"model": {"repo": "synthetic/e5", "revision": "fixed"},
                               "window_tokens": 384, "runtime_versions": {"synthetic": "1"}},
                "coverage": {"included": len(included), "excluded": len(documents) - len(included),
                             "characters": sum(len(text) for _, text in included), "documents": len(included),
                             "passages": len(included), "covered_tokens": len(included)},
                "notice": ["synthetic"], "results": [
                    {"rank": rank, "score": 0.9, "document": deepcopy(doc),
                     "passage": {"text": text, "start": 0, "end": len(text), "representation": "searchable_text"}}
                    for rank, (doc, text) in enumerate(included[:limit], 1)]}

    monkeypatch.setattr(embeddings, "search", search)
    return calls


def dataset():
    return web.store().create("제출 당시 자료", "local", [{"title": "사과", "content": "과수원 원문",
                                                        "provenance": [{"dataset": "origin", "no": 7}]}])["id"]


def start(client, ds, **patch):
    return client.post("/api/discovery/embedding-search", json={
        "selections": [{"dataset": ds}], "query": "  apple  ", **patch})


def finish(queued):
    fn, args = queued.pop(0)
    fn(*args)


def test_model_status_only_reads_and_setup_is_an_explicit_sanitized_job(client, queued, monkeypatch):
    calls = []
    monkeypatch.setattr(models, "status", lambda key=None: calls.append(("status", key)) or (
        model_state(key) if key else [model_state(k) for k in models.MODEL_SPECS]))
    monkeypatch.setattr(models, "setup", lambda key: calls.append(("setup", key)) or model_state(key))
    assert client.get("/api/models").json() == [model_state(k) for k in models.MODEL_SPECS]
    assert client.get("/api/models", params={"key": "e5"}).json() == model_state("e5")
    assert client.get("/api/models", params={"key": "unknown"}).status_code == 422
    assert calls == [("status", None), ("status", "e5")] and not queued
    assert client.post("/api/models/unknown/setup").status_code == 400 and not queued
    started = client.post("/api/models/whisper/setup").json()
    job_id = started["job_id"]
    assert set(started) == {"job_id"} and len(queued) == 1
    pending = client.get(f"/api/jobs/{job_id}").json()
    assert pending["state"] == "running" and pending["kind"] == "model"
    assert not any(kind == "setup" for kind, _ in calls)
    finish(queued)
    done = client.get(f"/api/jobs/{job_id}").json()
    assert done["state"] == "done" and done["result"] == model_state("whisper")
    assert calls[-1] == ("setup", "whisper")
    assert client.get("/api/jobs", params={"kind": "model"}).json()[0]["id"] == job_id

    def failed(key):
        raise RuntimeError("/server/private/token=secret credential")

    monkeypatch.setattr(models, "setup", failed)
    bad_id = client.post("/api/models/e5/setup").json()["job_id"]
    finish(queued)
    error = client.get(f"/api/jobs/{bad_id}")
    assert error.json()["state"] == "error" and "모델 준비에 실패" in error.json()["message"]
    assert not any(value in error.text for value in ("/server", "secret", "credential"))


def test_embedding_captures_before_queue_and_persists_full_evidence(client, queued, fake_search, monkeypatch):
    ds = dataset()
    st = web.store()
    rows = [{**st.docs(ds)[0], "tokens": ["저장", "토큰"]}, {"no": 2, "content": "제외", "tokens": []}]
    st.add_version(ds, rows, {"memo": "제출 버전", "options": {"dedup": False}})
    started = start(client, ds, selections=[{"dataset": ds, "version": 1}], limit=3)
    assert started.status_code == 200 and fake_search == []
    job_id = started.json()["job_id"]
    pending = client.get(f"/api/jobs/{job_id}").json()
    assert pending["state"] == "running" and pending["kind"] == "embedding"
    st.rename(ds, "변경된 이름")
    st.update_version(ds, 1, [{**rows[0], "content": "변경", "tokens": ["변경"]}])
    finish(queued)
    done = client.get(f"/api/jobs/{job_id}").json()
    assert done["state"] == "done"
    result = done["result"]
    assert "documents" not in result and result["method"] == result["mode"] == "embedding"
    assert result["query"] == "apple" and result["parameters"]["limit"] == 3
    assert result["coverage"] == {"included": 1, "excluded": 1, "characters": 5, "documents": 1,
                                  "passages": 1, "covered_tokens": 1}
    hit = result["results"][0]
    assert hit["document"]["content"] == "과수원 원문" and hit["document"]["dataset_name"] == "제출 당시 자료"
    assert hit["document"]["provenance"] == [{"dataset": "origin", "no": 7}]
    assert hit["passage"] == {"text": "저장 토큰", "start": 0, "end": 5, "representation": "searchable_text"}
    assert result["selections"][0]["version_metadata"]["memo"] == "제출 버전"
    assert fake_search[0]["query"] == "apple" and fake_search[0]["limit"] == 3
    assert fake_search[0]["cache_dir"] == web.OUT / "cache" / "embeddings"
    sid = result["id"]
    exported = client.get(f"/api/discovery/searches/{sid}/export")
    saved = exported.json()
    snapshot = {key: saved[key] for key in ("selections", "documents")}
    assert len(saved["documents"]) == 2
    assert saved["corpus_hash"] == discovery.digest(snapshot)
    assert saved["input_hash"] == discovery.digest({**snapshot, "query": "apple", "mode": "embedding",
                                                   "parameters": saved["parameters"]})
    assert client.get(f"/api/discovery/searches/{sid}").json()["stale"]
    st.delete(ds)
    restarted = TestClient(web.app)
    assert restarted.get(f"/api/discovery/searches/{sid}").json()["results"] == result["results"]
    assert restarted.get(f"/api/discovery/searches/{sid}").json()["stale"]
    assert restarted.get(f"/api/discovery/searches/{sid}/export").content == exported.content

    def forbidden(*args):
        raise AssertionError("warm history must reuse the summary sidecar")

    monkeypatch.setattr(discovery, "_read", forbidden)
    history = restarted.get("/api/discovery/searches").json()
    assert history[0]["id"] == sid and history[0]["method"] == "embedding" and history[0]["result_count"] == 1
    assert len(fake_search) == 1 and not queued


def test_readiness_is_checked_before_enqueue_but_empty_corpus_needs_no_model(client, queued, fake_search, monkeypatch):
    monkeypatch.setattr(models, "status", lambda key=None: model_state(key, ready=False))
    ds = dataset()
    error = start(client, ds)
    assert error.status_code == 400 and "모델 관리" in error.json()["detail"]
    assert not queued and not fake_search
    assert client.post("/api/discovery/search", json={"selections": [{"dataset": ds}], "query": "사과"}).status_code == 200
    st = web.store()
    st.add_version(ds, [{**st.docs(ds)[0], "tokens": []}], {})
    started = start(client, ds, selections=[{"dataset": ds, "version": 1}]).json()
    finish(queued)
    assert client.get(f"/api/jobs/{started['job_id']}").json()["result"]["results"] == []


@pytest.mark.parametrize("patch", [
    {"selections": []}, {"selections": [{"dataset": f"{n:012x}"} for n in range(6)]},
    {"selections": [{"dataset": "../path"}]}, {"query": " "}, {"query": "x" * 501}, {"query": None},
    {"mode": "embedding"}, {"mode": "tfidf"}, {"cache_dir": "/private"}, {"path": "/private"},
    {"limit": 0}, {"limit": 101}, {"limit": True}, {"limit": "2"}, {"limit": 1.5},
    {"selections": [{"dataset": "a" * 12, "version": True}]},
    {"selections": [{"dataset": "a" * 12}, {"dataset": "a" * 12}]},
])
def test_invalid_embedding_requests_never_enqueue(client, queued, fake_search, patch):
    assert start(client, dataset(), **patch).status_code == 422
    assert not queued and not fake_search and not (web.OUT / "searches").exists()


def test_missing_and_oversized_sources_fail_before_enqueue(client, queued, fake_search):
    assert start(client, "a" * 12).status_code == 404
    ds = dataset()
    assert start(client, ds, selections=[{"dataset": ds, "version": 1}]).status_code == 404
    for rows in ([{"content": "가"}] * 5001, [{"content": "가" * 5000001}]):
        too_big = web.store().create("상한", "local", rows)["id"]
        assert start(client, too_big).status_code == 400
    assert not queued and not fake_search


def response(value, content=b""):
    return SimpleNamespace(json=lambda: value, content=content)


def test_cli_embedding_waits_for_full_result_then_exports_and_model_commands(tmp_path, monkeypatch):
    calls, sleeps = [], []
    result = {"id": "b" * 12, "results": [{"document": {"content": "원문"}}] * 75}
    full = json.dumps({**result, "documents": ["entire frozen evidence"]}).encode()
    polls = iter([{"state": "running", "message": "대기"}, {"state": "done", "result": result}])

    def api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path == "/api/discovery/embedding-search":
            return response({"job_id": "job"})
        if path == "/api/jobs/job":
            return response(next(polls))
        if path.endswith("/export"):
            return response(None, full)
        if path == "/api/models":
            return response(model_state("e5") if kwargs["params"] else [model_state("e5")])
        if path == "/api/models/e5/setup":
            return response({"job_id": "setup"})
        if path == "/api/jobs/setup":
            return response({"state": "done", "result": model_state("e5")})
        raise AssertionError(path)

    monkeypatch.setattr(discovery_cli, "_api", api)
    monkeypatch.setattr(discovery_cli.time, "sleep", sleeps.append)
    runner, output = CliRunner(), tmp_path / "full.json"
    invoked = runner.invoke(discovery_cli.app, ["search", "a" * 12, "--query", "사과", "--mode", "embedding", "-o", str(output)])
    assert invoked.exit_code == 0, invoked.exception
    assert json.loads(invoked.stdout) == result and output.read_bytes() == full and sleeps == [0.3]
    assert calls[0] == ("POST", "/api/discovery/embedding-search", {"json": {
        "selections": [{"dataset": "a" * 12, "version": None}], "query": "사과", "limit": 20}})
    for args, expected in ((["models"], [model_state("e5")]), (["models", "e5"], model_state("e5")),
                           (["setup-model", "e5"], model_state("e5"))):
        checked = runner.invoke(discovery_cli.app, args)
        assert checked.exit_code == 0, checked.exception
        assert json.loads(checked.stdout) == expected
    before = len(calls)
    for args in (["models", "unknown"], ["setup-model", "unknown"],
                 ["search", "a" * 12, "--query", "사과", "--mode", "unknown"]):
        assert runner.invoke(discovery_cli.app, args).exit_code == 2
    assert len(calls) == before


@pytest.mark.parametrize("timeout", [False, True])
def test_cli_job_failure_and_timeout_do_not_write_incomplete_export(tmp_path, monkeypatch, timeout):
    calls = []

    def api(method, path, **kwargs):
        calls.append(path)
        return response({"job_id": "ongoing-job"} if method == "POST" else {
            "state": "error", "message": "모델 준비 필요"})

    monkeypatch.setattr(discovery_cli, "_api", api)
    if timeout:
        monkeypatch.setattr(discovery_cli, "MAX_WAIT_SECONDS", 0)
    output = tmp_path / "existing.json"
    output.write_bytes(b"keep existing export")
    result = CliRunner().invoke(discovery_cli.app, ["search", "a" * 12, "--query", "사과",
                                                   "--mode", "embedding", "-o", str(output)])
    assert result.exit_code == 1 and "ongoing-job" in result.output
    assert ("취소되지 않았습니다" if timeout else "모델 준비 필요") in result.output
    assert output.read_bytes() == b"keep existing export" and not any(path.endswith("/export") for path in calls)


def test_frontend_embedding_and_setup_polling_stop_on_departure_and_keep_escaped_evidence():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is needed for the frontend promise regression")
    path = Path(__file__).parents[1] / "src/academic_crawler/web/static/js/discovery.js"
    script = r"""
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(process.argv[1], 'utf8')
  .replace(/^import .*;\n/m, '').replace('export const leave', 'const leave')
  .replace('export async function render', 'async function render');
const flush = () => new Promise((resolve) => setImmediate(resolve));
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);
const state = {key:'e5', title:'<unsafe model>', repo:'fixed/repo', revision:'fixed', download_bytes:500000000,
  model_ready:false, runtime_ready:false, ready:false, install_hint:'uv sync --extra research-ai', notice:[]};
const result = {id:'bbbbbbbbbbbb', created:'2026-10-25T00:00:00+00:00', query:'apple', method:'embedding', mode:'embedding',
  selections:[{dataset:'aaaaaaaaaaaa', metadata:{name:'frozen'}}], parameters:{model:{repo:'fixed/repo', revision:'fixed'}},
  coverage:{included:1, excluded:0, characters:10, passages:2, covered_tokens:7}, notice:[],
  results:[{rank:1,score:0.9,document:{dataset:'aaaaaaaaaaaa',no:1,content:'full original'},
    passage:{text:'<script>unsafe</script>',start:2,end:25,representation:'searchable_text'}}]};
function harness() {
  const elements = new Map(), timers = [], calls = [];
  const $ = (selector) => {
    if (!elements.has(selector)) elements.set(selector, {disabled:true,value:'',innerHTML:'',textContent:''});
    return elements.get(selector);
  };
  let searchResolve, setupResolve, pollResolve, pending = false, modelsResolve;
  const api = (url, options) => {
    calls.push(url);
    if (url === '/api/datasets') return Promise.resolve([{id:'aaaaaaaaaaaa',name:'test',count:1}]);
    if (url === '/api/discovery/searches') return Promise.resolve([]);
    if (url === '/api/models') return new Promise((resolve) => { modelsResolve = resolve; });
    if (url === '/api/discovery/embedding-search') {
      assert.deepEqual(options.json,{selections:[{dataset:'aaaaaaaaaaaa',version:null}],query:'apple',limit:20});
      return new Promise((resolve) => { searchResolve = resolve; });
    }
    if (url === '/api/models/e5/setup') return new Promise((resolve) => { setupResolve = resolve; });
    if (url.startsWith('/api/jobs/')) {
      if (pending) return new Promise((resolve) => { pollResolve = resolve; });
      return Promise.resolve({state:'running',message:'calculating'});
    }
    throw Error(url);
  };
  const controller = new Function('$','api','esc','fmt','sourceLabel','setTimeout',source+'\nreturn {render,leave};')
    ($,api,esc,esc,esc,(fn) => timers.push(fn));
  const main = {isConnected:true};
  const rendering = controller.render(main,{ds:'aaaaaaaaaaaa'});
  const submit = () => {
    $('[data-query]').value='apple'; $('[data-limit]').value='20'; $('[data-mode]').value='embedding';
    $('[data-search-form]').onsubmit({preventDefault(){}});
  };
  return { $,main,calls,timers,rendering,submit,...controller,
    models: () => modelsResolve([state]), startSearch: () => searchResolve({job_id:'search'}),
    startSetup: () => setupResolve({job_id:'setup'}), pending: () => {pending=true;},
    complete: (value) => pollResolve(value) };
}
(async () => {
  const h = harness();
  await flush();
  assert.equal(h.$('[data-search-controls]').disabled,false,'dataset readiness is independent of model status');
  h.models(); await h.rendering;
  assert.equal(h.calls.filter((url) => url.includes('/setup') || url.includes('embedding-search')).length,0,'viewing and selecting never starts work');
  assert.match(h.$('[data-models]').innerHTML,/500 MB/);
  assert.match(h.$('[data-models]').innerHTML,/&lt;unsafe model&gt;/);
  assert.match(h.$('[data-models]').innerHTML,/uv sync --extra research-ai/);
  h.submit(); h.startSearch(); await flush();
  assert.equal(h.$('[data-search-status]').textContent,'calculating');
  h.pending(); h.timers.shift()(); await flush();
  h.complete({state:'done',result}); await flush();
  assert.match(h.$('[data-results]').innerHTML,/E5 임베딩/);
  assert.match(h.$('[data-results]').innerHTML,/&lt;script&gt;unsafe&lt;\/script&gt;/);
  assert.doesNotMatch(h.$('[data-results]').innerHTML,/<script>/);
  assert.match(h.$('[data-results]').innerHTML,/searchable_text \[2, 25\)/);
  assert.match(h.$('[data-results]').innerHTML,/full original/);
  assert.equal(h.$('[data-history]').value,result.id);

  const waiting = harness(); await flush(); waiting.models(); await waiting.rendering;
  waiting.submit(); waiting.leave(); const before = waiting.$('[data-search-status]').textContent;
  waiting.startSearch(); await flush();
  assert.equal(waiting.calls.filter((url) => url.startsWith('/api/jobs/')).length,0,'departure before submit response prevents polling');
  assert.equal(waiting.$('[data-search-status]').textContent,before);

  const departed = harness(); await flush(); departed.models(); await departed.rendering;
  departed.submit(); departed.startSearch(); await flush();
  const painted = departed.$('[data-search-status]').textContent;
  departed.leave(); departed.timers.shift()(); await flush();
  assert.equal(departed.calls.filter((url) => url.startsWith('/api/jobs/')).length,1,'departure between polls stops the next request');
  assert.equal(departed.$('[data-search-status]').textContent,painted);

  const setup = harness(); await flush(); setup.models(); await setup.rendering;
  setup.$('[data-models]').onclick({target:{dataset:{setup:'e5'}}});
  assert.equal(setup.$('[data-search-controls]').disabled,false,'setup does not disable legacy search');
  setup.startSetup(); await flush();
  setup.pending(); setup.timers.shift()(); await flush();
  setup.leave(); const status = setup.$('[data-model-status]').textContent;
  const markup = setup.$('[data-models]').innerHTML;
  setup.complete({state:'done',result:{...state,ready:true,model_ready:true,runtime_ready:true}}); await flush();
  assert.equal(setup.$('[data-model-status]').textContent,status,'late setup status does not paint a departed page');
  assert.equal(setup.$('[data-models]').innerHTML,markup);
})().catch((error) => {console.error(error);process.exitCode=1;});
"""
    result = subprocess.run([node, "-e", script, str(path)], capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr
