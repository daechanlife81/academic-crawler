import json
import os
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from academic_crawler import answers_cli, discovery_cli
from academic_crawler.local import answers as core
from academic_crawler.local import llm_backend
from academic_crawler.web import answers
from academic_crawler.web import app as web
from academic_crawler.web.answer_store import AnswerStore
from academic_crawler.web.media_store import read, write


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    monkeypatch.setattr(core, "jev_ready", lambda: False)

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected provider")
    monkeypatch.setattr(llm_backend, "generate_json", forbidden)
    monkeypatch.setattr(core, "_jev", forbidden)
    return TestClient(web.app)


def prepared(client, *, content="사과 과수원 person@example.invalid", query="사과", **kwargs):
    ds = web.store().create("합성", "local", [{"content": content, "url": "https://example.invalid/source"}])["id"]
    saved = client.post("/api/discovery/search", json={"selections": [{"dataset": ds}], "query": query, "mode": "tfidf"}).json()
    response = client.post("/api/answers/prepare", json={"search_id": saved["id"], "question": "사과의 근거?", **kwargs})
    assert response.status_code == 200, response.text
    return response.json(), ds


def approval(record, stage="generate", **fields):
    p = record["prepared" if stage == "generate" else "verification"]
    body = {"approved": True, "input_hash": p["input_hash"], "request_budget": 1}
    if stage == "verify":
        body["max_usd"] = p["estimate"]["usd"]
    return {**body, **fields}


def execute(client, record, stage="generate", **fields):
    response = client.post(f"/api/answers/{record['id']}/{stage}", json=approval(record, stage, **fields))
    assert response.status_code == 200, response.text
    job_id = response.json()["job_id"]
    for _ in range(300):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["state"] != "running":
            return client.get(f"/api/answers/{record['id']}").json(), job
        time.sleep(0.01)
    raise AssertionError("job timeout")


def fake_generation(monkeypatch, calls):
    def generate(prompt, schema, **kwargs):
        calls.append({"prompt": prompt, "schema": schema, **kwargs})
        value = {"claims": [{"text": "사과가 언급된다", "citations": [{"source_id": "S1", "quote": "사과"}]}],
                 "insufficient_evidence": False}
        kwargs["validator"](value)
        return {"value": value, "backend": "copilot", "model": "fake", "attempts": 1, "errors": []}
    monkeypatch.setattr(llm_backend, "generate_json", generate)


def test_prepare_is_free_exact_masked_and_all_frozen_reads_survive_deletion(client, monkeypatch):
    record, ds = prepared(client, mask_terms=["사과"])
    p = record["prepared"]
    assert record["state"] == "prepared" and record["snapshot"]["documents"]
    assert "person@example.invalid" not in p["generation"]["instruction"]
    assert "사과" not in p["generation"]["instruction"]
    assert p["sources"][0]["text"] == "사과 과수원 person@example.invalid"
    assert p["evidence"][0]["document"]["url"] == "https://example.invalid/source"
    shutil.rmtree(web.OUT / "datasets" / ds)
    shutil.rmtree(web.OUT / "searches")
    monkeypatch.setattr(core, "prepare", lambda *a, **k: pytest.fail("read recomputed"))
    store = AnswerStore(web.OUT / "answers")
    assert store.get(record["id"]) == record
    exported = client.get(record["export"])
    assert exported.json() == record
    assert client.get("/api/answers").json()[0]["id"] == record["id"]
    assert "snapshot" not in client.get("/api/answers").text


@pytest.mark.parametrize("patch", [{"approved": False}, {"approved": "true"}, {"input_hash": "0" * 64},
                                    {"request_budget": 0}, {"request_budget": True}, {"request_budget": "1"},
                                    {"request_budget": 3}, {"extra": "hidden"}])
def test_invalid_generation_approval_has_no_call(client, patch):
    record, _ = prepared(client)
    response = client.post(f"/api/answers/{record['id']}/generate", json=approval(record, **patch))
    assert response.status_code in (400, 422), response.text
    assert answers.store().get(record["id"])["state"] == "prepared"
    assert client.get("/api/jobs", params={"kind": "answer"}).json() == []


def test_atomic_racing_claims_allow_exactly_one(client):
    record, _ = prepared(client)
    barrier = threading.Barrier(2)
    def claim():
        barrier.wait()
        try:
            answers.store().claim(record["id"], "generate", approval(record))
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: claim(), range(2))) == [False, True]
    assert answers.store().get(record["id"])["state"] == "generating"


def test_generation_never_jev_second_hash_bound_and_verify_exact_usage(client, monkeypatch):
    calls = []
    fake_generation(monkeypatch, calls)
    monkeypatch.setattr(core, "jev_ready", lambda: pytest.fail("generation must not access Jev"))
    record, _ = prepared(client)
    draft, job = execute(client, record)
    assert job["state"] == "done" and draft["state"] == "draft"
    assert calls[0]["prompt"] == record["prepared"]["generation"]["prompt"]
    assert calls[0]["schema"] == record["prepared"]["generation"]["schema"] and calls[0]["request_budget"] == 1
    assert draft["draft"]["claims"][0]["needs_review"]
    v = draft["verification"]
    assert v == draft["draft"]["verification_prepared"] and v["input_hash"] != record["prepared"]["input_hash"]
    assert client.post(f"/api/answers/{record['id']}/generate", json=approval(record)).status_code == 400
    for patch in ({"input_hash": record["prepared"]["input_hash"]}, {"approved": False}, {"request_budget": 0},
                  {"max_usd": 0}, {"max_usd": "1"}, {"max_usd": True}, {"request_budget": 4}):
        assert client.post(f"/api/answers/{record['id']}/verify", json=approval(draft, "verify", **patch)).status_code in (400, 422)
    assert len(calls) == 1
    sent = []
    monkeypatch.setattr(core, "jev_ready", lambda: True)
    def jev(payload):
        sent.append(payload)
        return SimpleNamespace(model="jev-fake", usage=SimpleNamespace(input_tokens=0), answers={
            qid: SimpleNamespace(choice="unsupported", probabilities={"supports": 0.01, "contradicts": 0.01, "unsupported": 0.98}, confidence=0.99)
            for qid in payload["questions"]})
    monkeypatch.setattr(core, "_jev", jev)
    done, job = execute(client, draft, "verify")
    assert sent == [v["payload"]] and done["state"] == "complete" and job["state"] == "done"
    assert done["result"]["claims"][0]["needs_review"]
    assert done["result"]["claims"][0]["citations"][0]["status"] == "unsupported"
    assert done["result"]["usage"] == {"requests": 1, "tokens": 0, "usd": 0}
    assert client.post(f"/api/answers/{record['id']}/verify", json=approval(draft, "verify")).status_code == 400
    assert client.get(done["export"]).json() == done


@pytest.mark.parametrize("outcome", ["returned_error", "raised", "missing", "partial"])
def test_failures_and_partial_are_terminal_sanitized_and_retained(client, monkeypatch, caplog, outcome):
    record, _ = prepared(client)
    if outcome in ("missing", "partial"):
        fake_generation(monkeypatch, [])
        record, _ = execute(client, record)
        stage = "verify"
        output = {"status": outcome, "complete": False, "partial": outcome == "partial", "claims": [],
                  "missing": ["C1_Q1"], "usage": {"requests": 1, "usd": 0.00001}, "errors": [{"code": "jev_failed"}]}
        monkeypatch.setattr(core, "verify", lambda *a, **k: output)
    else:
        stage = "generate"
        def generate(*a, **k):
            if outcome == "raised":
                raise RuntimeError("SECRET-SERVER-PATH-TOKEN")
            return {"status": "error", "complete": False, "errors": [{"code": "generation_failed"}], "usage": {"requests": 1}}
        monkeypatch.setattr(core, "generate", generate)
    result, job = execute(client, record, stage)
    assert result["state"] == ("partial" if outcome == "partial" else "error")
    assert job["state"] == ("done" if outcome == "partial" else "error")
    artifact = result["result" if stage == "verify" else "draft"]
    if outcome in ("missing", "partial"):
        assert artifact == output
    assert "SECRET-SERVER-PATH-TOKEN" not in json.dumps(result) + json.dumps(job) + caplog.text
    assert client.post(f"/api/answers/{record['id']}/{stage}", json=approval(record, stage)).status_code == 400


def test_empty_search_is_local_insufficient_and_mask_overrides_bound(client):
    record, _ = prepared(client, query="🦄")
    assert record["state"] == "insufficient" and record["prepared"]["estimate"]["requests"] == 0
    assert client.post(f"/api/answers/{record['id']}/generate", json=approval(record, request_budget=0)).status_code == 400
    good, _ = prepared(client)
    for patch in ({"ranks": [1, 1]}, {"ranks": [2]}, {"ranks": [True]}, {"masked_overrides": {"question": "x"}},
                  {"masked_overrides": {"S1": good["prepared"]["sources"][0]["text"]}}):
        response = client.post("/api/answers/prepare", json={"search_id": good["search_id"], "question": "사과의 근거?", **patch})
        assert response.status_code in (400, 422)


def test_history_reads_only_bounded_summaries_corruption_and_symlink_boundaries(client, tmp_path, caplog, monkeypatch):
    good, _ = prepared(client)
    root = web.OUT / "answers"
    for n in range(55):
        sid = f"{n:012x}"
        path = root / sid
        path.mkdir()
        write(path / "state.json", {"id": sid, "search_id": "a" * 12, "question": "synthetic", "created": f"2030-01-01T00:00:00.{n:06}+00:00", "state": "prepared"})
    broken = root / ("f" * 12)
    broken.mkdir()
    (broken / "state.json").write_text("PRIVATE-BROKEN-CONTENT")
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ("e" * 12)).symlink_to(outside, target_is_directory=True)
    rows = client.get("/api/answers").json()
    assert len(rows) == 50 and "snapshot" not in json.dumps(rows)
    assert "PRIVATE-BROKEN-CONTENT" not in caplog.text and "f" * 12 in caplog.text
    assert client.get("/api/answers/not-an-id").status_code == 404
    assert client.get("/api/answers/" + "e" * 12).status_code == 400
    p = root / good["id"] / ".lock"
    p.unlink(); p.symlink_to(tmp_path / "outside-lock")
    assert client.get(good["export"]).status_code == 400
    assert not (tmp_path / "outside-lock").exists()
    monkeypatch.setattr(AnswerStore, "get", lambda *a: pytest.fail("history read full snapshot"))
    assert len(answers.history()) == 50


def test_foreign_live_owner_unknown_dead_owner_interrupted_without_job_lookup(client, monkeypatch):
    record, _ = prepared(client)
    answers.store().claim(record["id"], "generate", approval(record))
    path = web.OUT / "answers" / record["id"] / "state.json"
    state = read(path); state["owner_runtime"] = "another"; state["owner_pid"] = os.getpid(); write(path, state)
    assert answers.detail(record["id"])["state"] == "unknown"
    monkeypatch.setattr(os, "kill", lambda *a: (_ for _ in ()).throw(ProcessLookupError()))
    assert answers.detail(record["id"])["state"] == "interrupted"
    assert read(path)["state"] == "generating"


def test_cli_persistent_server_approval_required_and_timeout_retains_job(client, monkeypatch, tmp_path):
    record, _ = prepared(client)
    requests = []
    def api(method, path, *, server, **kwargs):
        requests.append((method, path, server, kwargs))
        return client.request(method, path, **kwargs)
    monkeypatch.setattr(answers_cli, "_job_api", api)
    runner = CliRunner()
    for command in (["list"], ["show", record["id"]], ["export", record["id"], str(tmp_path / "answer.json")],
                    ["prepare", record["search_id"], "--question", "사과"]):
        result = runner.invoke(answers_cli.app, [*command, "--server", "http://example.invalid:3001"])
        assert result.exit_code == 0, result.exception
    base = ["generate", record["id"], "--input-hash", record["prepared"]["input_hash"], "--request-budget", "1"]
    assert runner.invoke(answers_cli.app, base, input="n\n").exit_code == 1
    assert not any(method == "POST" and path.endswith("/generate") for method, path, _, _ in requests)
    assert runner.invoke(answers_cli.app, ["generate", record["id"], "--yes"]).exit_code == 2
    fake_generation(monkeypatch, [])
    monkeypatch.setattr(answers_cli, "_wait_job", lambda job_id, server: None)
    result = runner.invoke(answers_cli.app, base, input="y\n")
    assert result.exit_code == 0, result.exception
    assert '"instruction"' in result.stdout and "Copilot" in result.stdout
    assert requests[-2][3]["json"]["approved"] is True
    monkeypatch.setattr(discovery_cli, "MAX_WAIT_SECONDS", 0)
    with pytest.raises(Exception) as error:
        discovery_cli._wait_job("b" * 12, "http://127.0.0.1:3001")
    assert error.type.__name__ == "Exit"


def test_ui_only_reads_on_open_independent_history_prefill_older_than_50_and_leave_guard():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    path = Path(__file__).parents[1] / "src/academic_crawler/web/static/js/answers.js"
    script = r'''
const assert = require('node:assert/strict'), fs = require('node:fs');
const source = fs.readFileSync(process.argv[1], 'utf8').replace(/^import .*;\n/gm, '')
 .replace('export const leave', 'const leave').replace('export async function render', 'async function render');
const elements = new Map(), $ = (s) => {
 if (!elements.has(s)) elements.set(s, {value:'', textContent:'', innerHTML:'', disabled:false, querySelectorAll:()=>[]});
 return elements.get(s);
};
let historyDone, searchDone;
const history = new Promise(r=>historyDone=r), searches = new Promise(r=>searchDone=r), calls=[];
const old = {id:'aaaaaaaaaaaa',query:'old prefill',method:'tfidf',results:[]};
const api = (url, opts) => {
 calls.push([url,opts]); assert.equal(opts,undefined,'opening must never POST');
 if (url === '/api/answers') return history;
 if (url === '/api/discovery/searches') return searches;
 if (url === '/api/discovery/searches/'+old.id) return Promise.resolve(old);
 throw Error(url);
};
const {render,leave} = new Function('$','api','esc',source+'\nreturn {render,leave};')($,api,String);
const flush = ()=>new Promise(r=>setImmediate(r));
(async()=>{
 const pending=render({isConnected:true},{search:old.id}); await flush();
 assert.equal($('[data-search]').value,old.id,'prefill independent of delayed history');
 searchDone(Array.from({length:50},(_,i)=>({id:String(i).padStart(12,'0'),query:'recent',method:'lsa'})));
 await flush(); assert.match($('[data-search]').innerHTML,/aaaaaaaaaaaa/);
 historyDone([]); await pending; assert.equal(calls.length,3);
 elements.clear();
 const departed=render({isConnected:true},{search:old.id}); leave(); await departed;
 assert.equal($('[data-search]').innerHTML,'','departed response must not render');
 assert.match(source,/data-stage="\$\{stage\}"/); assert.match(source,/data-usd/);
 assert.match(source,/data-approved/); assert.match(source,/data-hash/);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([node, "-e", script, str(path)], capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr


def test_ui_late_preparation_preserves_explicit_selection_and_refreshes_history_both_orders():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    path = Path(__file__).parents[1] / "src/academic_crawler/web/static/js/answers.js"
    script = r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const source=fs.readFileSync(process.argv[1],'utf8').replace(/^import .*;\n/gm,'')
 .replace('export const leave','const leave').replace('export async function render','async function render');
const flush=()=>new Promise(r=>setImmediate(r));
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
async function scenario(detailFirst,historyFirst,depart=false){
 const elements=new Map(),$=(s)=>{
  if(!elements.has(s)) elements.set(s,{value:'',checked:false,textContent:'',innerHTML:'',disabled:false,
   querySelectorAll:()=>[]});
  return elements.get(s);
 };
 const p={question:'question',masked_question:'masked',sources:[],evidence:[],generation:{},
  estimate:{requests:2,usd:0,note:'subscription'},input_hash:'a'.repeat(64)};
 const made={id:'a'.repeat(12),search_id:'c'.repeat(12),state:'prepared',prepared:p};
 const chosen={...made,id:'b'.repeat(12)};
 const prep=deferred(),detail=deferred(),older=deferred(),newer=deferred(),calls=[];
 let histories=0;
 const api=(url,opts)=>{
  calls.push([url,opts]);
  if(url==='/api/discovery/searches') return Promise.resolve([]);
  if(url==='/api/answers') return ++histories===1 ? Promise.resolve([]) : histories===2 ? older.promise : newer.promise;
  if(url==='/api/answers/prepare') return prep.promise;
  if(url==='/api/answers/'+chosen.id) return detail.promise;
  throw Error('Unexpected provider/action request: '+url);
 };
 const {render,leave}=new Function('$','api','esc',source+'\nreturn {render,leave};')($,api,String);
 await render({isConnected:true},{});
 const oldRefresh=$('[data-refresh]').onclick();
 const preparing=$('[data-prepare]').onsubmit({preventDefault(){}});
 $('[data-history]').onclick({target:{closest:()=>({dataset:{answer:chosen.id}})}});
 const select=async()=>{
  detail.resolve(chosen);await flush();
  assert.match($('[data-detail]').innerHTML,/bbbbbbbbbbbb/);
  $('[data-detail]').innerHTML+=' USER APPROVAL FORM EDIT';
  $('[data-hash]').value='typed hash';$('[data-approved]').checked=true;
 };
 if(detailFirst) await select();
 if(depart) leave();
 prep.resolve(made);await preparing;await flush();
 if(depart){assert.equal(histories,2);older.resolve([]);await oldRefresh;return;}
 if(!detailFirst) await select();
 assert.equal(histories,3,'new preparation must still refresh history');
 if(historyFirst){older.resolve([]);await oldRefresh;newer.resolve([made]);}
 else {newer.resolve([made]);await flush();older.resolve([]);await oldRefresh;}
 await flush();
 assert.match($('[data-history]').innerHTML,/aaaaaaaaaaaa/,'new history must survive old response');
 assert.match($('[data-detail]').innerHTML,/bbbbbbbbbbbb/);
 assert.match($('[data-detail]').innerHTML,/USER APPROVAL FORM EDIT/,'preparation must not redraw selected form');
 assert.equal($('[data-hash]').value,'typed hash');assert.equal($('[data-approved]').checked,true);
 assert.equal(calls.filter(([,opts])=>opts).length,1,'only explicit preparation may post');
}
(async()=>{
 for(const detailFirst of [true,false]) for(const historyFirst of [true,false]) await scenario(detailFirst,historyFirst);
 await scenario(true,true,true);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([node, "-e", script, str(path)], capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("stage", ["generate", "verify"])
def test_tampered_stored_estimate_resealed_still_fails_before_enqueue(client, monkeypatch, stage):
    record, _ = prepared(client)
    if stage == "verify":
        fake_generation(monkeypatch, [])
        record, _ = execute(client, record)
    name = "prepared" if stage == "generate" else "verification"
    path = web.OUT / "answers" / record["id"] / f"{name}.json"
    payload = read(path)
    payload["estimate"]["tokens"] = 0
    payload.pop("input_hash")
    core._seal(payload)
    write(path, payload)
    record[name] = payload
    response = client.post(f"/api/answers/{record['id']}/{stage}", json=approval(record, stage))
    assert response.status_code == 400
    assert answers.detail(record["id"])["state"] == ("prepared" if stage == "generate" else "draft")


def test_failed_enqueue_is_terminal_and_does_not_expose_exception(client, monkeypatch, caplog):
    record, _ = prepared(client)
    def broken(*a, **k):
        raise RuntimeError("SECRET-EXECUTOR")
    monkeypatch.setattr(web, "submit", broken)
    response = client.post(f"/api/answers/{record['id']}/generate", json=approval(record))
    assert response.status_code == 400
    result = answers.detail(record["id"])
    assert result["state"] == "error" and result["draft"]["errors"] == [{"code": "enqueue_failed"}]
    assert "SECRET-EXECUTOR" not in response.text + caplog.text + json.dumps(result)


def test_cli_timeout_and_server_error_are_nonzero_without_reexecution(monkeypatch):
    import httpx
    record = {"id": "a" * 12, "state": "prepared", "prepared": {"input_hash": "b" * 64,
              "generation": {"instruction": "synthetic exact payload"}, "estimate": {"requests": 2, "usd": 0}}}
    calls = []
    def api(method, path, *, server, **kwargs):
        calls.append((method, path))
        return httpx.Response(200, json=record if method == "GET" else {"answer_id": record["id"], "job_id": "c" * 12})
    monkeypatch.setattr(answers_cli, "_job_api", api)
    monkeypatch.setattr(discovery_cli, "MAX_WAIT_SECONDS", 0)
    runner = CliRunner()
    args = ["generate", record["id"], "--input-hash", "b" * 64, "--request-budget", "1"]
    result = runner.invoke(answers_cli.app, args, input="y\n")
    assert result.exit_code == 1
    assert "c" * 12 in result.output and "서버에서 계속 실행" in result.output
    assert sum(method == "POST" for method, _ in calls) == 1
    def failed_wait(*a):
        raise typer.Exit(1)
    import typer
    monkeypatch.setattr(answers_cli, "_wait_job", failed_wait)
    error = runner.invoke(answers_cli.app, args, input="y\n")
    assert error.exit_code == 1


def test_ui_generation_does_not_verify_and_departed_verification_stops_polling():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required")
    path = Path(__file__).parents[1] / "src/academic_crawler/web/static/js/answers.js"
    script = r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const source=fs.readFileSync(process.argv[1],'utf8').replace(/^import .*;\n/gm,'')
 .replace('export const leave','const leave').replace('export async function render','async function render');
const elements=new Map(),forms={};
const $=(s)=>{
 if(!elements.has(s)) elements.set(s,{value:'',checked:false,innerHTML:'',textContent:'',disabled:false,
  dataset:{},querySelector:()=>({disabled:false}),querySelectorAll:(query)=>{
   if(query==='[data-stage]') return [elements.get('[data-detail]').innerHTML.includes('data-stage="verify"') ? forms.verify : forms.generate];
   return [];
  }});
 return elements.get(s);
};
for(const stage of ['generate','verify']) forms[stage]={dataset:{stage},querySelector:()=>({disabled:false})};
const estimate={requests:2,usd:0,note:'subscription'},p={input_hash:'b'.repeat(64),question:'question',masked_question:'question',
 sources:[],evidence:[],generation:{prompt:'exact',schema:{},instruction:'wrapped'},estimate};
const v={input_hash:'d'.repeat(64),payload:{model:'jev-fake',questions:{Q1:{type:'choice'}},state:{}},fallback:{prompt:'fallback',schema:{}},
 review_threshold:0.8,estimate:{requests:3,usd:0.001,note:'paid'}};
const prepared={id:'a'.repeat(12),search_id:'f'.repeat(12),state:'prepared',prepared:p};
const draft={...prepared,state:'draft',draft:{status:'draft',claims:[],complete:true},verification:v};
const calls=[];let pendingPoll,pollDone,detailCalls=0;
const api=(url,opts)=>{
 calls.push([url,opts]);
 if(url==='/api/discovery/searches'||url==='/api/answers') return Promise.resolve([]);
 if(url==='/api/answers/prepare') return Promise.resolve(prepared);
 if(url.endsWith('/generate')) return Promise.resolve({job_id:'1'.repeat(12)});
 if(url.endsWith('/verify')) return Promise.resolve({job_id:'2'.repeat(12)});
 if(url==='/api/jobs/'+'1'.repeat(12)) return Promise.resolve({state:'done'});
 if(url==='/api/jobs/'+'2'.repeat(12)) {pendingPoll=new Promise(r=>pollDone=r);return pendingPoll;}
 if(url==='/api/answers/'+prepared.id) {detailCalls++;return Promise.resolve(draft);}
 throw Error(url);
};
const {render,leave}=new Function('$','api','esc',source+'\nreturn {render,leave};')($,api,String);
const flush=()=>new Promise(r=>setImmediate(r));
(async()=>{
 await render({isConnected:true},{});
 $('[data-search]').value=prepared.search_id;$('[data-question]').value='question';
 await $('[data-prepare]').onsubmit({preventDefault(){}});
 assert.equal(calls.filter(c=>c[1]).length,1,'prepare only on explicit submit');
 $('[data-hash]').value=p.input_hash;$('[data-budget]').value='1';$('[data-approved]').checked=true;
 await forms.generate.onsubmit({preventDefault(){}});await flush();
 assert.equal(calls.filter(c=>c[0].endsWith('/generate')).length,1);
 assert.equal(calls.filter(c=>c[0].endsWith('/verify')).length,0,'generation cannot automatically verify');
 assert.match($('[data-detail]').innerHTML,/jev-fake/);assert.match($('[data-detail]').innerHTML,/fallback/);
 $('[data-hash]').value=v.input_hash;$('[data-budget]').value='1';$('[data-usd]').value='0.001';
 const verifying=forms.verify.onsubmit({preventDefault(){}});await flush();
 const sent=calls.find(c=>c[0].endsWith('/verify'))[1].json;
 assert.deepEqual(sent,{approved:true,input_hash:v.input_hash,request_budget:1,max_usd:0.001});
 leave();pollDone({state:'done'});await verifying;await flush();
 assert.equal(calls.filter(c=>c[0]==='/api/jobs/'+'2'.repeat(12)).length,1);
 assert.equal(detailCalls,1,'departed verification must not load or redraw its result');
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
    result = subprocess.run([node, "-e", script, str(path)], capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("stage,failed_artifact", [
    ("generate", "verification.json"), ("generate", "state.json"), ("verify", "state.json"),
])
def test_partial_finalization_marks_terminal_error_without_replacing_output_or_retrying(
    client, monkeypatch, caplog, stage, failed_artifact,
):
    from academic_crawler.web import answer_store

    calls = []
    fake_generation(monkeypatch, calls)
    record, _ = prepared(client)
    if stage == "verify":
        record, _ = execute(client, record)
        monkeypatch.setattr(core, "jev_ready", lambda: True)
        def jev(payload):
            calls.append(payload)
            return SimpleNamespace(model="jev-fake", usage=SimpleNamespace(input_tokens=37), answers={
                qid: SimpleNamespace(choice="supports", probabilities={"supports": 0.98, "contradicts": 0.01,
                                                                      "unsupported": 0.01}, confidence=0.99)
                for qid in payload["questions"]})
        monkeypatch.setattr(core, "_jev", jev)
    provider = core.generate if stage == "generate" else core.verify
    returned = []
    def capture(*args, **kwargs):
        result = provider(*args, **kwargs)
        returned.append(result)
        return result
    monkeypatch.setattr(core, stage, capture)
    directory = web.OUT / "answers" / record["id"]
    output_path = directory / ("draft.json" if stage == "generate" else "result.json")
    original_write = answer_store.write
    saved_bytes = []
    def fail_once(path, value):
        if path == directory / failed_artifact and output_path.exists() and not saved_bytes:
            saved_bytes.append(output_path.read_bytes())
            raise OSError("SECRET-ONE-TIME-FINALIZATION-FAILURE")
        original_write(path, value)
    monkeypatch.setattr(answer_store, "write", fail_once)
    prior_calls = len(calls)
    result, job = execute(client, record, stage)
    assert job["state"] == "error" and result["state"] == "error"
    assert len(calls) == prior_calls + 1 and len(returned) == 1
    assert len(saved_bytes) == 1 and output_path.read_bytes() == saved_bytes[0]
    artifact = "draft" if stage == "generate" else "result"
    assert result[artifact] == returned[0]
    assert result[artifact]["usage"] == returned[0]["usage"]
    assert result[artifact]["usage"]["requests"] == 1
    if stage == "verify":
        assert result[artifact]["usage"]["tokens"] == 37 and result[artifact]["usage"]["usd"] > 0
    assert read(directory / "state.json")["state"] == "error"
    assert AnswerStore(web.OUT / "answers").get(record["id"])["state"] == "error"
    exported = client.get(result["export"])
    assert exported.json()[artifact] == returned[0]
    assert client.post(f"/api/answers/{record['id']}/{stage}", json=approval(record, stage)).status_code == 400
    assert len(calls) == prior_calls + 1
    assert "SECRET-ONE-TIME-FINALIZATION-FAILURE" not in exported.text + json.dumps(job) + caplog.text
