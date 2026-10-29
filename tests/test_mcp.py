import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import anyio
import httpx
import pandas as pd
import pytest
import uvicorn
from conftest import PAID_KEYS
from mcp import Client

import academic_crawler.mcp_server as mcp_server
from academic_crawler.textom.client import TextomError
from academic_crawler.web import app as web

REPO = Path(__file__).resolve().parents[1]
V1_TOOLS = {"acrawl_status", "acrawl_estimate", "acrawl_collect", "acrawl_collect_academic", "acrawl_import_file", "acrawl_jobs",
            "acrawl_datasets", "acrawl_docs", "acrawl_refine", "acrawl_tables", "acrawl_network", "acrawl_topic", "acrawl_export"}
TEXTOM_TOOLS = {"acrawl_textom_list", "acrawl_textom_results", "acrawl_textom_import"}
RESEARCH_TOOLS = {"acrawl_comment_estimate", "acrawl_collect_comments", "acrawl_research", "acrawl_evidence", "acrawl_research_export"}
ACADEMIC_TOOLS = {"acrawl_academic_estimate", "acrawl_academic_analysis"}
MONITOR_TOOLS = {"acrawl_monitors", "acrawl_monitor_estimate", "acrawl_monitor_create"}
DISCOVERY_TOOLS = {"acrawl_search", "acrawl_searches", "acrawl_import_subtitles", "acrawl_models",
                   "acrawl_setup_model", "acrawl_embedding_search"}
ANSWER_TOOLS = {"acrawl_answers", "acrawl_prepare_answer"}
MEDIA_TOOLS = {"acrawl_media", "acrawl_import_media", "acrawl_download_media", "acrawl_transcribe_media", "acrawl_media_frames"}
COLLECT = {"keywords": ["사과"], "sources": ["naver:news"], "start": "2026-01-01", "end": "2026-03-31"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def acrawl(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    web.app.dependency_overrides.clear()
    async with Client(mcp_server.server) as client:
        yield client
    web.app.dependency_overrides.clear()


async def call(client, tool, /, **args):
    res = await client.call_tool(tool, args)
    assert not res.is_error, res.content[0].text
    return json.loads(res.content[0].text)


async def tool_error(client, tool, /, **args) -> str:
    res = await client.call_tool(tool, args)
    assert res.is_error
    return res.content[0].text.removeprefix(f"Error executing tool {tool}: ")


async def wait(client, job_id, **args):
    for _ in range(300):
        job = await call(client, "acrawl_jobs", job_id=job_id, **args)
        if job["state"] != "running":
            return job
        await anyio.sleep(0.2)
    raise AssertionError("job timeout")


def textom_xlsx(path):
    pd.DataFrame({"번호": [1, 2], "제목": ["사과 가격", "사과 농장"], "본문": ["사과 가격이 올랐다", "사과 농장 체험"],
                  "채널": ["naver", "daum"], "세부채널": ["news", "blog"], "url": ["u1", "u2"],
                  "정제데이터": ["사과 가격 사과 가격", "사과 농장 사과 농장 체험"]}).to_excel(path, index=False)
    return path


def child_env(**extra) -> dict:
    """하위 프로세스 환경. 유료 키를 빈 값으로 두면 load_dotenv 가 진짜 .env 의 키를 넣지 않는다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACRAWL_")}
    return {**env, **dict.fromkeys(PAID_KEYS, ""), **extra}


@pytest.mark.anyio
async def test_tool_list_is_the_v1_table_with_annotations(acrawl):
    tools = {t.name: t.annotations for t in (await acrawl.list_tools()).tools}
    assert set(tools) == V1_TOOLS | RESEARCH_TOOLS | ACADEMIC_TOOLS | MONITOR_TOOLS | DISCOVERY_TOOLS | MEDIA_TOOLS | ANSWER_TOOLS
    assert {n for n, a in tools.items() if a.read_only_hint} == {
        "acrawl_status", "acrawl_estimate", "acrawl_jobs", "acrawl_datasets", "acrawl_docs", "acrawl_tables", "acrawl_network",
        "acrawl_comment_estimate", "acrawl_research", "acrawl_evidence", "acrawl_research_export",
        "acrawl_academic_estimate", "acrawl_academic_analysis", "acrawl_monitors", "acrawl_monitor_estimate", "acrawl_searches",
        "acrawl_models", "acrawl_media", "acrawl_answers"}
    assert tools["acrawl_collect"].open_world_hint and tools["acrawl_collect_academic"].open_world_hint
    assert not tools["acrawl_refine"].open_world_hint and not any(a.destructive_hint for a in tools.values())
    assert tools["acrawl_setup_model"].open_world_hint and not tools["acrawl_setup_model"].read_only_hint
    assert not tools["acrawl_embedding_search"].open_world_hint and not tools["acrawl_embedding_search"].read_only_hint


@pytest.mark.anyio
async def test_model_and_embedding_tools_forward_closed_inputs_without_changing_legacy_schema(acrawl, monkeypatch):
    calls = []

    def api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return httpx.Response(200, json=[{"key": "e5"}] if method == "GET" else {"job_id": "a" * 12})

    monkeypatch.setattr(mcp_server, "_api", api)
    assert await call(acrawl, "acrawl_models") == [{"key": "e5"}]
    assert await call(acrawl, "acrawl_setup_model", key="e5") == {"job_id": "a" * 12}
    selections = [{"dataset": "b" * 12, "version": None}]
    assert await call(acrawl, "acrawl_embedding_search", selections=selections, query="apple", limit=75) == {"job_id": "a" * 12}
    assert calls == [("GET", "/api/models", {}), ("POST", "/api/models/e5/setup", {}),
                     ("POST", "/api/discovery/embedding-search", {"json": {
                         "selections": selections, "query": "apple", "limit": 75}})]
    tools = {tool.name: tool for tool in (await acrawl.list_tools()).tools}
    legacy = tools["acrawl_search"].input_schema["properties"]
    assert legacy["mode"]["enum"] == ["lsa", "tfidf"] and legacy["mode"]["default"] == "lsa"
    assert tools["acrawl_setup_model"].input_schema["properties"]["key"]["enum"] == ["e5", "whisper", "ocr"]
    assert "mode" not in tools["acrawl_embedding_search"].input_schema["properties"]
    assert await tool_error(acrawl, "acrawl_setup_model", key="arbitrary/repository")
    assert len(calls) == 3


@pytest.mark.anyio
async def test_status_reports_keys_and_limits_without_key_values(acrawl, monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", "kakao-secret")
    res = await acrawl.call_tool("acrawl_status", {})
    status = json.loads(res.content[0].text)
    sources = {s["id"]: s for s in status["sources"]}
    assert not sources["google:web"]["has_key"] and not sources["google:facebook"]["has_key"] and sources["google:web"]["serper"]
    assert sources["daum:blog"]["has_key"] and sources["naver:blog"]["label"] == "네이버(블로그)" and sources["daum:news"]["unavailable"]
    assert status["serper"] == {"state": "no_key"} and status["limits"]["youtube"]["day_searches"] == 100
    assert status["web_ui"] == "http://127.0.0.1:3001" and "kakao-secret" not in res.content[0].text


@pytest.mark.anyio
async def test_collect_returns_jobs_that_finish_as_datasets(acrawl, monkeypatch):
    import academic_crawler.local.collect as lc
    monkeypatch.setattr(lc, "collect", lambda keywords, sources, limit, start, end, full_text, unit=None: [
        {"source": "naver:news", "title": f"{k} 기사", "content": "본문", "url": f"u{k}", "date": "2026-02-01"} for k in keywords])
    assert await tool_error(acrawl, "acrawl_collect", **{**COLLECT, "keywords": list("가나다라마바")}) == "최대 5개까지 등록 가능"
    assert (await call(acrawl, "acrawl_estimate", **COLLECT, unit="M")) == {"serper_credits": 0, "youtube_searches": 0,
                                                                         "serper_balance": None}
    started = await call(acrawl, "acrawl_collect", **{**COLLECT, "keywords": ["사과", "배"]})
    jobs = [await wait(acrawl, j) for j in started["jobs"]]
    assert [j["state"] for j in jobs] == ["done", "done"]
    listed = {d["id"]: d for d in (await call(acrawl, "acrawl_datasets"))["datasets"]}
    assert {listed[j["result"]["dataset"]]["name"] for j in jobs} == {"사과", "배"}
    assert {j["title"] for j in (await call(acrawl, "acrawl_jobs", kind="collect"))["jobs"]} == {"사과", "배"}


@pytest.mark.anyio
async def test_academic_collect_stops_at_once_without_a_kci_key(acrawl, monkeypatch):
    monkeypatch.delenv("KCI_KEY_REQUESTED", raising=False)
    assert await tool_error(acrawl, "acrawl_collect_academic", keywords=["웰빙"], start_year=2020, end_year=2026) == (
        "KCI Open API 키(KCI_API_KEY)가 없어 학술 데이터를 수집할 수 없습니다.")
    monkeypatch.setenv("KCI_KEY_REQUESTED", "2026-10-24")
    assert "아직 발급되지 않아" in await tool_error(acrawl, "acrawl_collect_academic", keywords=["웰빙"], start_year=2020, end_year=2026)
    from academic_crawler.local import academic
    monkeypatch.setenv("KCI_API_KEY", "k")
    monkeypatch.setattr(academic, "collect", lambda kws, s, e: [{"source": "kci:article", "title": "논문", "content": "초록",
                                                                  "url": "k1", "date": "2024-06-01"}])
    job = await wait(acrawl, (await call(acrawl, "acrawl_collect_academic", keywords=["웰빙"], start_year=2020, end_year=2026))["jobs"][0])
    assert (await call(acrawl, "acrawl_datasets", ds_id=job["result"]["dataset"]))["origin"] == "academic"


@pytest.mark.anyio
async def test_import_file_reads_a_bigkinds_export(acrawl, tmp_path):
    path = tmp_path / "NewsResult_20240301-20240331.xlsx"
    pd.DataFrame({"뉴스 식별자": ["01100101.20240315093000001", "02100201.20240316120000002"], "일자": [20240315, 20240316],
                  "언론사": ["경향신문", "한겨레"], "제목": ["디지털 웰빙 확산", "청소년 디톡스"],
                  "본문": ["스마트폰 사용 시간을 줄인다.", "방학 프로그램을 연다."], "URL": ["https://www.khan.co.kr/1", ""]}).to_excel(path, index=False)
    meta = await call(acrawl, "acrawl_import_file", path=str(path))
    assert meta["name"] == path.stem and meta["channels"] == {"bigkinds:news": 2} and meta["period"] == ["2024-03-15", "2024-03-16"]
    assert [d["id"] for d in (await call(acrawl, "acrawl_datasets"))["datasets"]] == [meta["id"]]
    assert (await tool_error(acrawl, "acrawl_import_file", path=str(tmp_path / "없음.xlsx"))).startswith("파일을 찾을 수 없습니다")
    (tmp_path / "a.pdf").write_bytes(b"x")
    assert "txt" in await tool_error(acrawl, "acrawl_import_file", path=str(tmp_path / "a.pdf"))


@pytest.mark.anyio
async def test_refine_analyze_topic_and_export(acrawl, tmp_path, monkeypatch):
    ds = (await call(acrawl, "acrawl_import_file", path=str(textom_xlsx(tmp_path / "textom.xlsx")), name="사과"))["id"]
    assert (await call(acrawl, "acrawl_datasets"))["datasets"][0]["versions"] == [1]  # TEXTOM 정제데이터 → 버전 1

    job = await wait(acrawl, (await call(acrawl, "acrawl_refine", ds_ids=[ds], options={"pos": ["noun"]}))["jobs"][0])
    assert job["state"] == "done" and job["result"] == {"dataset": ds, "version": 2}, job
    docs = await call(acrawl, "acrawl_docs", ds_id=ds, version=2, size=1)
    assert docs["total"] == 2 and len(docs["rows"]) == 1 and docs["rows"][0]["tokens"]
    assert (await call(acrawl, "acrawl_docs", ds_id=ds, q="농장"))["total"] == 1

    tables = await call(acrawl, "acrawl_tables", ds_id=ds, version=1, kinds="freq,ngram", top=2)
    assert tables["freq"]["columns"] == ["word", "freq", "percent", "cum_percent"]
    assert tables["freq"]["rows"][0][:2] == ["사과", 4] and len(tables["freq"]["rows"]) == 2 and tables["freq"]["total"] == 4
    assert {"attr", "centrality"} <= set(await call(acrawl, "acrawl_network", ds_id=ds, version=1, kinds="attr,centrality"))
    assert "top" in await tool_error(acrawl, "acrawl_tables", ds_id=ds, version=1, top=500)  # 요청 모델 범위 2~200

    topic = await wait(acrawl, (await call(acrawl, "acrawl_topic", ds_id=ds, version=1, k=2, n_words=3))["job_id"], top=1)
    assert topic["state"] == "done", topic
    words = topic["result"]["topic_words"]
    assert words["columns"] == ["토픽 구분", "토픽 포함단어", "토픽 포함확률"] and len(words["rows"]) == 1 and words["total"] == 6
    assert topic["result"]["ldavis"] == f"http://127.0.0.1:3001/api/jobs/{topic['id']}/ldavis"

    out = await call(acrawl, "acrawl_export", ds_id=ds, version=1, kinds="freq", path=str(tmp_path / "x" / "freq.xlsx"))
    assert out == {"path": str((tmp_path / "x" / "freq.xlsx").resolve())}
    assert pd.read_excel(out["path"], sheet_name=None)["freq"]["word"].tolist()[0] == "사과"
    monkeypatch.setattr(mcp_server, "REPO", tmp_path)
    default = await call(acrawl, "acrawl_export", ds_id=ds, version=1, kinds="freq,tfidf")
    assert default["path"] == str((tmp_path / "out" / "exports" / "사과_v1_freq_tfidf.xlsx").resolve())


@pytest.fixture
def textom_on(monkeypatch):
    monkeypatch.setenv("ACRAWL_TEXTOM", "1")
    mcp_server.register_textom()
    yield
    for name in TEXTOM_TOOLS:
        mcp_server.server.remove_tool(name)


@pytest.mark.anyio
async def test_textom_tools_appear_only_when_switched_on(textom_on, acrawl):
    tools = {t.name: t.annotations for t in (await acrawl.list_tools()).tools}
    assert TEXTOM_TOOLS <= set(tools)
    assert tools["acrawl_textom_list"].read_only_hint and not tools["acrawl_textom_import"].read_only_hint


@pytest.mark.anyio
async def test_textom_tools_use_the_logged_in_session(textom_on, acrawl, tmp_path):
    def broken():
        raise TextomError("TEXTOM 세션이 만료되었습니다. 브라우저에서 다시 로그인하세요.")
    web.app.dependency_overrides[web.get_client] = broken
    assert "다시 로그인" in await tool_error(acrawl, "acrawl_textom_list", what="cleans")

    class Fake:
        def clean_list(self, keyword, page):
            return [{"no": "7", "data_name": "사과", "state": "finish"}]

        def freq(self, sv_no):
            return [{"word": w, "freq": "3"} for w in ("사과", "배", "감")]

        def download_content(self, sv_no, out_dir):
            out_dir.mkdir(parents=True, exist_ok=True)
            return textom_xlsx(out_dir / f"content_{sv_no}.xlsx")
    web.app.dependency_overrides[web.get_client] = Fake
    assert (await call(acrawl, "acrawl_textom_list", what="cleans"))["rows"][0]["no"] == "7"
    res = await call(acrawl, "acrawl_textom_results", sv_no=7, kinds="freq", top=2)
    assert res["freq"]["rows"] == [["사과", "3"], ["배", "3"]] and res["freq"]["total"] == 3
    meta = await call(acrawl, "acrawl_textom_import", sv_no=7, name="사과(TEXTOM)")
    assert meta["origin"] == "textom" and (await call(acrawl, "acrawl_datasets", ds_id=meta["id"]))["versions"][0]["count"] == 2


@contextmanager
def live_web():
    """웹 서버를 uvicorn 으로 진짜로 켠다 (127.0.0.1 의 빈 포트, lifespan 포함)."""
    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(web.app, lifespan="on", log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    deadline = time.time() + 30
    while not server.started and thread.is_alive() and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "웹 서버가 켜지지 않았다"
    try:
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(30)
        assert not thread.is_alive(), "웹 서버가 꺼지지 않았다"


@pytest.mark.anyio
async def test_web_server_serves_the_tools_over_http(tmp_path, monkeypatch):
    import academic_crawler.local.collect as lc
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path / "dict"))
    monkeypatch.setattr(mcp_server, "REPO", tmp_path)
    monkeypatch.setattr(lc, "collect", lambda keywords, sources, limit, start, end, full_text, unit=None: [
        {"source": "naver:news", "title": f"{k} 기사", "content": "본문", "url": f"u{k}", "date": "2026-02-01"} for k in keywords])
    src = textom_xlsx(tmp_path / "textom.xlsx")
    with live_web() as base:
        up = httpx.post(f"{base}/api/upload", files={"file": (src.name, src.read_bytes())}).json()
        ds = httpx.post(f"{base}/api/upload/import", json={"upload_id": up["upload_id"], "name": "사과"}).json()["id"]
        async with Client(f"{base}/mcp/") as client:
            assert {t.name for t in (await client.list_tools()).tools} == V1_TOOLS | RESEARCH_TOOLS | ACADEMIC_TOOLS | MONITOR_TOOLS | DISCOVERY_TOOLS | MEDIA_TOOLS | ANSWER_TOOLS
            assert (await call(client, "acrawl_status"))["web_ui"] == base
            refused = await tool_error(client, "acrawl_import_file", path=str(src))
            assert "보유데이터" in refused and f"{base}/#/collect" in refused
            refused_subtitles = await tool_error(client, "acrawl_import_subtitles", path=str(src))
            assert "서버 컴퓨터" in refused_subtitles and f"{base}/#/discovery" in refused_subtitles
            discovered = await call(client, "acrawl_search", selections=[{"dataset": ds}], query="사과", mode="tfidf")
            assert discovered["results"] and "documents" not in discovered
            assert (await call(client, "acrawl_searches", search_id=discovered["id"]))["id"] == discovered["id"]

            url = (await call(client, "acrawl_export", ds_id=ds, version=1, kinds="freq"))["url"]
            assert url.startswith(f"{base}/") and not (tmp_path / "out").exists()  # 서버 컴퓨터에 파일을 쓰지 않는다
            assert pd.read_excel(io.BytesIO(httpx.get(url).content), sheet_name=None)["freq"]["word"].tolist()[0] == "사과"
            assert "path" in await tool_error(client, "acrawl_export", ds_id=ds, version=1, path=str(tmp_path / "x.xlsx"))
            assert (await tool_error(client, "acrawl_export", ds_id="nope", version=1)).startswith("데이터를 찾을 수 없습니다")

            job = await wait(client, (await call(client, "acrawl_collect", **COLLECT))["jobs"][0])
            assert job["state"] == "done" and job["id"] in [j["id"] for j in httpx.get(f"{base}/api/jobs").json()]
    with live_web() as base:  # 같은 프로세스에서 다시 켜도 된다 (세션 매니저는 켤 때마다 새로)
        async with Client(f"{base}/mcp/") as client:
            assert (await call(client, "acrawl_status"))["web_ui"] == base



def test_mcp_http_has_no_session_to_expire(tmp_path, monkeypatch):
    """세션이 없어 30분 유휴로 지워지거나 서버를 다시 켜도 끊기지 않는다: 초기화 응답에 세션 id 가 없고, 예전 세션 id 를 보내도 답한다."""
    monkeypatch.setattr(web, "OUT", tmp_path / "web")
    headers = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
    with live_web() as base:
        res = httpx.post(f"{base}/mcp/", json=init, headers=headers)
        assert res.status_code == 200 and "mcp-session-id" not in res.headers
        listed = httpx.post(f"{base}/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                            headers={**headers, "mcp-session-id": "before-restart"})
        assert listed.status_code == 200 and "acrawl_status" in listed.text

def test_store_and_dictionary_default_to_the_repository_from_any_directory(tmp_path):
    """ACRAWL_WEB_OUT 없이 어느 폴더에서 켜도 저장소 루트에서 켠 acrawl web 과 같은 out/web·data/dict 를 쓴다."""
    probe = ("import anyio, json\nfrom mcp import Client\nfrom academic_crawler.mcp_server import server\n"
             "async def main():\n    async with Client(server) as c:\n"
             "        assert not (await c.call_tool('acrawl_datasets', {})).is_error\n"
             "anyio.run(main)\nfrom academic_crawler.local import dictionary\nfrom academic_crawler.web import app\n"
             "print(json.dumps([str(app.OUT.resolve()), str(dictionary.root().resolve())]))")
    out = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, env=child_env(), capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.splitlines()[-1]) == [str(REPO / "out" / "web"), str(REPO / "data" / "dict")]


def test_acrawl_mcp_answers_over_stdio_without_importing_the_web_app(tmp_path):
    err = tmp_path / "stderr.txt"
    with err.open("w") as errfile:
        proc = subprocess.Popen([Path(sys.executable).with_name("acrawl"), "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errfile, text=True, cwd=tmp_path, env=child_env(PYTHONPROFILEIMPORTTIME="1"))
        watchdog = threading.Timer(30, proc.kill)
        watchdog.start()

        def rpc(msg_id, method, params=None):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}) + "\n")
            proc.stdin.flush()
            while (reply := json.loads(proc.stdout.readline())).get("id") != msg_id:
                pass
            return reply["result"]

        init = rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}})
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        tools = rpc(2, "tools/list")
        proc.stdin.close()
        proc.wait(10)
        watchdog.cancel()
    assert init["serverInfo"]["name"] == "acrawl" and {t["name"] for t in tools["tools"]} == V1_TOOLS | RESEARCH_TOOLS | ACADEMIC_TOOLS | MONITOR_TOOLS | DISCOVERY_TOOLS | MEDIA_TOOLS | ANSWER_TOOLS
    imported = err.read_text()
    assert "mcp.server" in imported and "academic_crawler.web" not in imported


@pytest.mark.anyio
async def test_discovery_subtitle_tools_share_web_storage_and_frozen_results(acrawl, tmp_path):
    path = tmp_path / "자막.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:01,000\n&lt;친구&gt; 사과\n\n2\n00:00:01,000 --> 00:00:02,000\n사과", encoding="utf-8")
    preview = await call(acrawl, "acrawl_import_subtitles", path=str(path), preview_only=True)
    assert preview["documents"][0]["start_ms"] == 0
    assert (await call(acrawl, "acrawl_datasets"))["datasets"] == []
    meta = await call(acrawl, "acrawl_import_subtitles", path=str(path), name="인터뷰", media_url="https://example.invalid/video")
    assert meta["info"]["filename"] == "자막.srt" and meta["channels"] == {"media:subtitle": 2}
    result = await call(acrawl, "acrawl_search", selections=[{"dataset": meta["id"]}], query="친구", mode="tfidf")
    assert result["results"][0]["document"]["content"] == "<친구> 사과"
    assert result["results"][0]["document"]["parent_url"] == "https://example.invalid/video"
    assert (await call(acrawl, "acrawl_searches"))[0]["id"] == result["id"]
    web.store().delete(meta["id"])
    detail = await call(acrawl, "acrawl_searches", search_id=result["id"])
    assert detail["stale"] and detail["results"] == result["results"]
    assert "파일을 찾을 수 없습니다" in await tool_error(acrawl, "acrawl_import_subtitles", path=str(tmp_path / "missing.srt"))
    assert "SRT" in await tool_error(acrawl, "acrawl_import_subtitles", path=str(tmp_path / "bad.txt"))
    assert "selections" in await tool_error(acrawl, "acrawl_search", selections=[], query="사과")
    assert "검색 ID" in await tool_error(acrawl, "acrawl_searches", search_id="../../datasets")


@pytest.mark.anyio
async def test_mcp_subtitles_bound_local_path_read(acrawl, tmp_path):
    path = tmp_path / "large.srt"
    with path.open("wb") as file:
        file.truncate(20 * 1024 * 1024)
    assert "2MiB" in await tool_error(acrawl, "acrawl_import_subtitles", path=str(path))
    assert not (web.OUT / "uploads").exists()


@pytest.mark.anyio
async def test_media_tool_annotations_closed_ocr_and_forwarding(acrawl, monkeypatch):
    tools = {t.name: t for t in (await acrawl.list_tools()).tools}
    assert tools["acrawl_media"].annotations.read_only_hint
    assert tools["acrawl_download_media"].annotations.open_world_hint
    assert not tools["acrawl_download_media"].annotations.read_only_hint
    for key in MEDIA_TOOLS - {"acrawl_media", "acrawl_download_media"}:
        assert not tools[key].annotations.read_only_hint and not tools[key].annotations.open_world_hint
    assert tools["acrawl_setup_model"].input_schema["properties"]["key"]["enum"] == ["e5", "whisper", "ocr"]
    calls = []
    def api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return httpx.Response(200, json={"job_id": "c" * 12})
    monkeypatch.setattr(mcp_server, "_api", api)
    mid, rid = "a" * 12, "b" * 12
    await call(acrawl, "acrawl_media")
    await call(acrawl, "acrawl_media", media_id=mid, run_id=rid)
    await call(acrawl, "acrawl_download_media", url="https://example.org/file", name="미디어")
    await call(acrawl, "acrawl_transcribe_media", media_id=mid, language="ko")
    await call(acrawl, "acrawl_media_frames", media_id=mid, max_frames=3)
    assert calls == [("GET", "/api/media", {}), ("GET", f"/api/media/{mid}/runs/{rid}", {}),
                     ("POST", "/api/media/download", {"json": {"url": "https://example.org/file", "name": "미디어"}}),
                     ("POST", f"/api/media/{mid}/transcribe", {"json": {"language": "ko", "name": ""}}),
                     ("POST", f"/api/media/{mid}/frames", {"json": {"max_frames": 3, "name": ""}})]
    assert "media_id" in await tool_error(acrawl, "acrawl_media", run_id=rid)
    assert "12자리" in await tool_error(acrawl, "acrawl_media", media_id="../file")
    assert len(calls) == 5


def test_http_media_import_rejects_before_path_access(monkeypatch):
    from types import SimpleNamespace
    def forbidden(*args, **kwargs):
        raise AssertionError("HTTP request must not touch a local file")
    monkeypatch.setattr(Path, "expanduser", forbidden)
    with pytest.raises(Exception, match="HTTP MCP"):
        mcp_server.acrawl_import_media(SimpleNamespace(headers={"host": "localhost:3001"}), "/private/secret")


@pytest.mark.anyio
async def test_stdio_media_import_streams_file_and_returns_without_polling(acrawl, tmp_path, monkeypatch):
    file = tmp_path / "source.wav"
    file.write_bytes(b"media-source")
    calls = []
    def api(method, path, **kwargs):
        assert hasattr(kwargs["files"]["file"][1], "read")
        assert kwargs["files"]["file"][1].read() == b"media-source"
        calls.append((method, path, kwargs["data"]))
        return httpx.Response(200, json={"media_id": "a" * 12, "job_id": "b" * 12})
    monkeypatch.setattr(mcp_server, "_api", api)
    result = await call(acrawl, "acrawl_import_media", path=str(file), name="name")
    assert result == {"media_id": "a" * 12, "job_id": "b" * 12}
    assert calls == [("POST", "/api/media/upload", {"name": "name"})]


@pytest.mark.anyio
async def test_answer_tools_are_read_prepare_only_and_forward_exact_inputs(acrawl, monkeypatch):
    calls = []
    def api(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return httpx.Response(200, json={"prepared": True})
    monkeypatch.setattr(mcp_server, "_api", api)
    tools = {t.name: t.annotations for t in (await acrawl.list_tools()).tools}
    assert tools["acrawl_answers"].read_only_hint
    assert not tools["acrawl_prepare_answer"].read_only_hint and not tools["acrawl_prepare_answer"].open_world_hint
    assert not any("answer" in name and ("generate" in name or "verify" in name) for name in tools)
    await call(acrawl, "acrawl_answers")
    await call(acrawl, "acrawl_answers", answer_id="a" * 12)
    await call(acrawl, "acrawl_prepare_answer", search_id="b" * 12, question="합성 질문", ranks=[2],
               mask_terms=["비공개"], masked_overrides={"question": "██ 질문"})
    assert calls == [("GET", "/api/answers", {}), ("GET", "/api/answers/" + "a" * 12, {}),
                     ("POST", "/api/answers/prepare", {"json": {"search_id": "b" * 12, "question": "합성 질문",
                      "ranks": [2], "mask_terms": ["비공개"], "masked_overrides": {"question": "██ 질문"}}})]
    assert "12자리" in await tool_error(acrawl, "acrawl_answers", answer_id="../outside")
