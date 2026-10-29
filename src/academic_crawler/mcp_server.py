"""acrawl MCP 서버. Claude Code·Codex 가 acrawl 을 도구로 쓴다. stdio(`acrawl mcp`)와 웹 서버의 /mcp/(Streamable HTTP)로 연다.

도구는 웹 API(web/app.py)를 같은 프로세스 안에서 부른다. 검사·작업·데이터셋 만들기는 웹 화면과 같은 코드이고,
데이터는 웹 화면과 같은 저장소에 쌓여 수집리스트·정제리스트에 바로 보인다.
TEXTOM 계정에 쓰는 일(수집·전처리·매트릭스 등록)과 Jev 감성분석(유료)은 없다. 사용자 확인을 받고 CLI 로 한다.
"""

import functools
import json
import os
import re
from email.message import Message
from pathlib import Path
from typing import Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import textom

REPO = Path(__file__).resolve().parents[2]
WEB_UI = "http://127.0.0.1:3001"

Unit = Literal["D", "W", "M", "Y"]

server = MCPServer("acrawl", instructions=(
    "acrawl: TEXTOM 을 재현한 한국어 텍스트마이닝 도구. 흐름: acrawl_status → acrawl_estimate → acrawl_collect → acrawl_jobs → "
    "acrawl_datasets → acrawl_refine → acrawl_tables·acrawl_network·acrawl_topic → acrawl_export. "
    "google:web·google:facebook 은 유료 Serper 크레딧을 쓰니 acrawl_estimate 결과를 사용자에게 먼저 알린다. "
    "TEXTOM 계정에 쓰는 일과 Jev 감성분석은 이 서버에 없다 (사용자 확인 후 CLI)."))

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
READ_REMOTE = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
WRITE_REMOTE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)


def _tool(annotations: ToolAnnotations):
    """도구로 등록한다. 결과는 들여쓰기 없는 JSON 글자 (표 행마다 줄을 바꾸면 토큰이 몇 배가 된다)."""
    def register(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            return json.dumps(fn(*args, **kwargs), ensure_ascii=False, separators=(",", ":"))
        server.add_tool(run, annotations=annotations, structured_output=False)
        return fn
    return register


@functools.cache
def _client():
    # 웹 앱 import 는 몇 초 걸려 첫 도구 호출 때 한다 (Codex 의 MCP 서버 시작 제한은 10초).
    # MCP 클라이언트마다 작업 폴더가 달라도 저장소 루트에서 켠 acrawl web 과 같은 데이터·사용자사전을 쓴다
    os.environ.setdefault("ACRAWL_WEB_OUT", str(REPO / "out" / "web"))
    os.environ.setdefault("ACRAWL_DICT_DIR", str(REPO / "data" / "dict"))
    from fastapi.testclient import TestClient

    from .web.app import app
    return TestClient(app)


def _api(method: str, path: str, **kw):
    """웹 API 요청. 4xx 는 API 의 detail 문구를 그대로 도구 오류로 돌려준다."""
    res = _client().request(method, path, **kw)
    if res.is_error:
        detail = res.json()["detail"] if res.headers.get("content-type") == "application/json" else res.text
        if isinstance(detail, list):  # 요청 모델 검사(422): 어느 값이 왜 틀렸는지
            detail = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in detail)
        raise ToolError(detail)
    return res


def _http_base(ctx: Context) -> str | None:
    """웹 서버의 /mcp/ 로 부른 요청이면 그 요청이 찾아온 서버 주소 (예 http://192.168.1.28:3001), stdio 면 None."""
    return f"http://{ctx.headers['host']}" if ctx.headers is not None else None


def _top(tables: dict, top: int) -> dict:
    """표({columns, rows, total})는 앞 top 행만 남긴다. total 은 전체 행 수 그대로."""
    return {k: {**t, "rows": t["rows"][:top]} if isinstance(t, dict) and "rows" in t else t for k, t in tables.items()}


@_tool(READ_REMOTE)
def acrawl_status(ctx: Context) -> dict:
    """acrawl 상태. 수집 전에 먼저 부른다. web_ui: 웹 화면 주소 (수집리스트·정제리스트에서 결과를 본다. HTTP 연결이면 그 서버 주소).
    sources: 채널마다 id(acrawl_collect 의 sources 값)·label·has_key(.env 키 유무, 키 값은 내보내지 않음)·
    serper(Serper 크레딧을 쓰는 유료 채널)·unavailable(공식 API 가 없어 수집할 수 없는 이유)·requested(KCI 키 신청일).
    limits: 채널별 요청당 건수(page)·최대 건수(max)와 벤더 한도 (naver.month 월 호출, youtube.day_searches 하루 검색 등).
    serper: Serper 남은 크레딧 {state: ok|no_key|error, balance}."""
    from .local.analyze import channel_label
    sources = [{**s, "label": channel_label(s["id"])} for s in _api("GET", "/api/sources").json()]
    return {"web_ui": _http_base(ctx) or WEB_UI, "sources": sources, "limits": _api("GET", "/api/limits").json(),
            "serper": _api("GET", "/api/serper/balance").json()}


@_tool(READ_REMOTE)
def acrawl_estimate(keywords: list[str], sources: list[str], start: str, end: str, unit: Unit | None = None) -> dict:
    """acrawl_collect 를 같은 값으로 부르기 전의 예상 사용량. serper_credits: Serper 크레딧 최대 사용량,
    youtube_searches: YouTube 최대 검색 횟수, serper_balance: 남은 크레딧 (Serper 채널을 골랐고 키가 있을 때, 아니면 null).
    수집 조건 검사는 acrawl_collect 와 같다."""
    body = {"keywords": keywords, "sources": sources, "start": start, "end": end, "unit": unit}
    return _api("POST", "/api/collect/estimate", json=body).json()


@_tool(WRITE_REMOTE)
def acrawl_collect(keywords: list[str], sources: list[str], start: str, end: str, unit: Unit | None = None,
                   full_text: bool = False) -> dict:
    """공식 검색 API 로 문서를 수집해 수집리스트를 만든다. 단어마다 데이터셋 하나. 작업 id 들(jobs)을 바로 돌려주고
    수집은 뒤에서 돈다 → acrawl_jobs(job_id) 가 done 이 되면 result.dataset 이 데이터셋 id.
    keywords: 1~5개, 중복 불가. sources: acrawl_status 의 sources id (예 naver:blog, naver:news, daum:cafe, google:news, youtube).
    start·end: YYYY-MM-DD, 수집단위 없이 최대 3년. unit: 수집단위 D(60일까지)·W(6개월)·M(36개월)·Y(10년), 기간을 나눠 요청한다.
    full_text: 원문 페이지 본문까지 받는다 (느리다).
    비용: google:web·google:facebook 은 Serper 크레딧을 쓴다 (유료). 반드시 먼저 acrawl_estimate 로
    크레딧 사용량과 남은 크레딧을 확인해 사용자에게 알린다. YouTube 는 하루 검색 한도, 네이버는 월 호출 한도가 있다
    (acrawl_status 의 limits). 크레딧이 떨어지거나 한도를 넘으면 그 채널만 멈추고 나머지는 저장한다."""
    body = {"keywords": keywords, "sources": sources, "start": start, "end": end, "unit": unit, "full_text": full_text}
    return _api("POST", "/api/collect", json=body).json()


@_tool(WRITE_REMOTE)
def acrawl_collect_academic(keywords: list[str], start_year: int, end_year: int,
                            provider: Literal["kci", "openalex"] = "kci", limit: int = 1000,
                            use_api_key: bool = False, approved_usage: bool = False) -> dict:
    """학술 수집 → jobs. 기본 KCI는 기존 인증키 필요. OpenAlex는 익명 기본, 제목·초록·전문색인·키워드 검색이나
    저장은 제목·제공 초록·메타데이터만. 단어마다 최대 limit건; 중단/상한은 result.complete/reason으로 확인.
    OpenAlex 계정 키를 쓰려면 먼저 acrawl_academic_estimate 결과를 사용자에게 알려 승인받은 뒤
    use_api_key=true, approved_usage=true를 함께 준다. 무료 예산 소진 시 선불 잔액까지 차감될 수 있다."""
    if provider == "kci":
        kci = next(s for s in _api("GET", "/api/sources").json() if s["id"] == "kci:article")
        if not kci["has_key"]:
            raise ToolError("KCI Open API 인증키가 아직 발급되지 않아 학술 데이터를 수집할 수 없습니다." if kci["requested"]
                            else "KCI Open API 키(KCI_API_KEY)가 없어 학술 데이터를 수집할 수 없습니다.")
    body = {"keywords": keywords, "start_year": start_year, "end_year": end_year, "provider": provider,
            "limit": limit, "use_api_key": use_api_key, "approved_usage": approved_usage}
    return _api("POST", "/api/collect/academic", json=body).json()


@_tool(READ)
def acrawl_academic_estimate(keywords: list[str], start_year: int, end_year: int,
                             provider: Literal["kci", "openalex"] = "openalex", limit: int = 1000,
                             use_api_key: bool = False) -> dict:
    """학술 수집 요청·USD 상한. 외부 호출 없음. 계정 키 사용 시 선불 잔액 차감 가능성을 먼저 사용자에게 알린다."""
    return _api("POST", "/api/collect/academic/estimate", json={"keywords": keywords, "start_year": start_year,
                "end_year": end_year, "provider": provider, "limit": limit, "use_api_key": use_api_key}).json()


@_tool(READ)
def acrawl_academic_analysis(dataset_ids: list[str]) -> dict:
    """저장 원문 1~5개에서 DOI 중복, 내부 인용·공저자·기관 관계와 출처별 비교를 읽는다. 외부 호출·원본 변경 없음.
    OpenAlex는 해외 전용이 아니며, 메타데이터 미제공은 0이 아니다. 다운로드는 /api/academic/export 경로를 쓴다."""
    return _api("POST", "/api/academic/analyze", json={"dataset_ids": dataset_ids}).json()


@_tool(READ)
def acrawl_monitors(monitor_id: str | None = None, run_id: str | None = None, page: int = 1, size: int = 50) -> dict:
    """로컬 모니터링 조건·실행 이력·새 발견/변경 문서를 읽는다. 외부 수집 없음.
    ID 없으면 목록, monitor_id만 주면 조건과 이력, run_id도 주면 해당 실행의 변화 원문(페이지별).
    검색에 안 보인 문서는 삭제로 판단하지 않는다. 전체 스냅샷은 실행 export 경로로 내려받는다."""
    if not monitor_id:
        if run_id:
            raise ToolError("run_id를 조회하려면 monitor_id도 필요합니다.")
        return _api("GET", "/api/monitors").json()
    if run_id:
        return _api("GET", f"/api/monitors/{monitor_id}/runs/{run_id}", params={"page": page, "size": size}).json()
    return {"monitor": _api("GET", f"/api/monitors/{monitor_id}").json(),
            **_api("GET", f"/api/monitors/{monitor_id}/runs").json()}


@_tool(READ)
def acrawl_monitor_estimate(config: dict) -> dict:
    """모니터링 조건의 현재 검색 기간과 1회 요청·USD·일일 실행 상한을 계산한다. 외부 호출 없음.
    무료 채널·익명 OpenAlex만 지원한다. name,keyword 필수; kind,sources,provider,interval_hours 등 선택."""
    return _api("POST", "/api/monitors/estimate", json=config).json()


@_tool(WRITE)
def acrawl_monitor_create(config: dict, baseline_dataset: str | None = None) -> dict:
    """모니터링 조건을 일시정지 상태로 저장한다. 수집·활성화는 하지 않는다.
    활성화·실행은 웹 화면 또는 CLI에서 사용자가 조건·사용량을 승인해야 한다. MCP에 실행 도구는 없다."""
    body = {**config, **({"baseline_dataset": baseline_dataset} if baseline_dataset else {})}
    return _api("POST", "/api/monitors", json=body).json()


@_tool(WRITE)
def acrawl_import_file(ctx: Context, path: str, name: str | None = None) -> dict:
    """내 컴퓨터의 파일을 수집리스트(데이터셋)로 가져온다 (웹 화면 보유데이터와 같다). txt 는 한 줄이 문서 하나,
    xlsx·csv 는 제목/본문 머리글이 있으면 그 열, 없으면 A 제목·B 본문·C 채널·D 날짜. TEXTOM 정제데이터 xlsx 는 정제 버전 1 까지
    만들고, 빅카인즈 뉴스 엑셀은 bigkinds:news 채널로 읽는다. path: 절대 경로. name: 데이터명 (기본: 파일 이름).
    만든 데이터셋 정보(id·count·channels·period)를 돌려준다. HTTP 연결에서는 쓸 수 없다 (웹 화면 보유데이터 탭에서 올린다)."""
    if base := _http_base(ctx):
        raise ToolError("HTTP 로 연결한 MCP 에서는 경로가 내 컴퓨터가 아니라 서버 컴퓨터의 파일을 가리켜 가져올 수 없습니다. "
                        f"웹 화면 데이터 수집의 보유데이터 탭에서 파일을 올리세요: {base}/#/collect")
    file = Path(path).expanduser()
    if not file.is_file():
        raise ToolError(f"파일을 찾을 수 없습니다: {file}")
    up = _api("POST", "/api/upload", files={"file": (file.name, file.read_bytes())}).json()
    return _api("POST", "/api/upload/import", json={"upload_id": up["upload_id"], "name": name or file.stem}).json()


@_tool(WRITE)
def acrawl_search(selections: list[dict], query: str, mode: Literal["lsa", "tfidf"] = "lsa", limit: int = 20) -> dict:
    """로컬 데이터셋 1~5개의 상대 유사도를 검색하고 원문·설정·결과를 불변 JSON으로 보존한다. 외부 호출 없음.
    selections: [{dataset: 12자리 ID, version: 정제 버전 또는 null}]. 중복 데이터셋 불가. query 1~500자, limit 1~100.
    LSA는 선택 자료 내부의 연관성이고 사전학습 언어모델이 아니다. 점수는 신뢰도가 아니다.
    응답은 평면 검색 결과·검색 ID·coverage·notice·results[].document. 전체 원문은 검색 export API에 있다."""
    return _api("POST", "/api/discovery/search", json={
        "selections": selections, "query": query, "mode": mode, "limit": limit}).json()


@_tool(READ)
def acrawl_models() -> list[dict]:
    """고정 E5·Whisper·OCR 모델의 파일·실행 환경 준비 상태와 대략적인 다운로드 크기를 읽는다. 외부 호출 없음.
    파일이 없으면 acrawl_setup_model로 알려진 무료 모델을 한 번 다운로드하며 추론은 로컬에서 실행한다."""
    return _api("GET", "/api/models").json()


@_tool(WRITE_REMOTE)
def acrawl_setup_model(key: Literal["e5", "whisper", "ocr"]) -> dict:
    """명시적 요청으로 알려진 무료 모델의 고정 파일을 한 번 다운로드한다. 임의 저장소·경로는 받지 않는다.
    acrawl_models의 대략적인 크기·설치 안내를 먼저 알린다. job_id를 acrawl_jobs로 조회한다. 이후 추론은 로컬이다."""
    return _api("POST", f"/api/models/{key}/setup").json()


@_tool(WRITE)
def acrawl_embedding_search(selections: list[dict], query: str, limit: int = 20) -> dict:
    """준비된 다국어 E5로 로컬 구간을 검색하고 제출 당시 원문·설정·최선 구간을 고정 보존한다. 다운로드 없음.
    selections: [{dataset: 12자리 ID, version: 정제 버전 또는 null}], 자료 1~5개. query 1~500자, limit 1~100.
    최대 5,000문서·5,000,000자·20,000구간. 상대 코사인 점수는 신뢰도가 아니다. 모델은 acrawl_models로 확인한다.
    job_id를 acrawl_jobs로 조회하면 완료 result에 저장된 검색이 있다. 전체 고정 근거는 검색 export API에 있다."""
    return _api("POST", "/api/discovery/embedding-search", json={
        "selections": selections, "query": query, "limit": limit}).json()


@_tool(READ)
def acrawl_searches(search_id: str | None = None) -> dict | list[dict]:
    """저장된 검색 이력 최신 50개 또는 검색 하나의 고정 결과를 읽는다. 원본 변경·삭제 시 stale=true.
    원본을 바꿔도 저장 당시의 순위·원문은 그대로다. 외부 호출이나 재검색은 하지 않는다."""
    if search_id is not None and not re.fullmatch(r"[0-9a-f]{12}", search_id):
        raise ToolError("검색 ID는 12자리 소문자 16진수여야 합니다.")
    path = f"/api/discovery/searches/{search_id}" if search_id else "/api/discovery/searches"
    return _api("GET", path).json()


@_tool(WRITE)
def acrawl_import_subtitles(ctx: Context, path: str, name: str | None = None, media_url: str | None = None,
                            preview_only: bool = False) -> dict:
    """내 컴퓨터의 UTF-8 .srt/.vtt(최대 2MiB·5,000cue)를 시간 정보가 있는 별도 데이터셋으로 가져온다.
    preview_only=true면 첫 20cue 미리보기만 반환한다. media_url은 HTTP(S) 참고 주소이며 가져오지 않는다.
    HTTP MCP에서는 서버의 로컬 파일을 읽을 수 없어 차단한다. 웹 문서·자막 탐색에서 올린다."""
    if base := _http_base(ctx):
        raise ToolError("HTTP 로 연결한 MCP 에서는 경로가 서버 컴퓨터의 파일을 가리켜 가져올 수 없습니다. "
                        f"웹 문서·자막 탐색에서 자막을 올리세요: {base}/#/discovery")
    file = Path(path).expanduser()
    if file.suffix.lower() not in (".srt", ".vtt"):
        raise ToolError("SRT 또는 WebVTT(.srt/.vtt) 파일만 지원합니다.")
    if not file.is_file():
        raise ToolError(f"파일을 찾을 수 없습니다: {file}")
    with file.open("rb") as source:
        data = source.read(2 * 1024 * 1024 + 1)
    preview = _api("POST", "/api/discovery/subtitles/preview", files={"file": (file.name, data)}).json()
    if preview_only:
        return preview
    return _api("POST", "/api/discovery/subtitles/import", json={
        "upload_id": preview["upload_id"], "name": name or "", "media_url": media_url or ""}).json()


def _media_id(value):
    if not re.fullmatch(r"[0-9a-f]{12}", value):
        raise ToolError("미디어·실행 ID는 12자리 소문자 16진수여야 합니다.")
    return value


@_tool(READ)
def acrawl_answers(answer_id: str | None = None) -> dict | list[dict]:
    """최근 50개 답변 또는 고정 원문·전송 payload·단계·사용량을 읽는다. 외부 호출·재계산 없음.
    초안은 검증 전이며 판정 완료도 사실 보장이 아니다. 생성·유료 검증은 웹/CLI에서 각각 정확한 해시와 예산을 승인한다."""
    path = f"/{_media_id(answer_id)}" if answer_id else ""
    return _api("GET", "/api/answers" + path).json()


@_tool(WRITE)
def acrawl_prepare_answer(search_id: str, question: str, ranks: list[int] | None = None,
                          mask_terms: list[str] | None = None, masked_overrides: dict[str, str] | None = None) -> dict:
    """저장된 검색 원문을 고정하고 추가 마스킹 가능한 정확한 전송 미리보기·해시·예상량만 로컬 준비한다.
    원본 변경·삭제 후에도 근거는 보존된다. 모델 호출 없음. 실제 생성/유료 Jev 검증은 MCP에 없으며 웹/CLI의 별도 승인만 사용한다."""
    return _api("POST", "/api/answers/prepare", json={"search_id": _media_id(search_id), "question": question,
                "ranks": ranks, "mask_terms": mask_terms or [], "masked_overrides": masked_overrides}).json()


@_tool(READ)
def acrawl_media(media_id: str | None = None, run_id: str | None = None) -> dict | list[dict]:
    """최신 50개 미디어 또는 보관 원본·실행 이력·불변 결과를 읽는다. 재계산·다운로드 없음.
    run_id는 media_id와 함께 준다. 완료 실행의 export 링크로 전체 전사·OCR 원문을 읽는다."""
    if run_id and not media_id:
        raise ToolError("run_id 조회에는 media_id가 필요합니다.")
    path = f"/{_media_id(media_id)}" if media_id else ""
    if run_id:
        path += f"/runs/{_media_id(run_id)}"
    return _api("GET", "/api/media" + path).json()


@_tool(WRITE)
def acrawl_import_media(ctx: Context, path: str, name: str | None = None) -> dict:
    """stdio에서 로컬 미디어 파일(250MiB·30분 이하)을 스트리밍 업로드한다. HTTP MCP 경로 접근은 차단한다.
    지원 형식은 MP4/MOV/MKV/WebM/WAV/FLAC/MP3/OGG/AAC 계열. job_id를 acrawl_jobs로 조회한다.
    FFmpeg 검증만 실행하며 모델 다운로드·전사·OCR은 명시적 별도 요청이다. 서버 원본은 자동 삭제되지 않는다."""
    if base := _http_base(ctx):
        raise ToolError("HTTP MCP에서는 서버 파일 경로를 읽을 수 없습니다. 웹 미디어 화면에서 올리세요: " + base + "/#/media")
    from .local.media import MAX_BYTES
    file = Path(path).expanduser()
    if not file.is_file() or not 0 < file.stat().st_size <= MAX_BYTES:
        raise ToolError("비어 있지 않은 250MiB 이하 로컬 파일이 필요합니다.")
    with file.open("rb") as source:
        return _api("POST", "/api/media/upload", files={"file": (file.name, source)}, data={"name": name or ""}).json()


@_tool(WRITE_REMOTE)
def acrawl_download_media(url: str, name: str | None = None) -> dict:
    """공개 HTTP(S) 직접 미디어 파일을 최대 250MiB·120초 전송 한도로 내려받고 최대 30분 길이를 검증한다.
    사설 IP·로그인·쿠키·사이트 추출은 지원하지 않는다. 전사·OCR·모델 준비는 별도 명시 요청이다.
    원본은 자동 삭제되지 않으며 job_id를 acrawl_jobs로 조회한다."""
    return _api("POST", "/api/media/download", json={"url": url, "name": name or ""}).json()


@_tool(WRITE)
def acrawl_transcribe_media(media_id: str, language: Literal["auto", "ko", "en"] = "auto", name: str | None = None) -> dict:
    """보관·검증한 미디어의 최대 30분 음성을 로컬 Whisper로 전사한다. 자동 모델 다운로드 없음.
    acrawl_models로 Whisper와 FFmpeg 준비를 확인하고 필요하면 acrawl_setup_model을 명시 요청한다.
    인식 오류·무음이 가능하고 화자를 판별하지 않는다. job_id를 acrawl_jobs로 조회한다. 빈 전사는 데이터셋을 만들지 않는다."""
    return _api("POST", f"/api/media/{_media_id(media_id)}/transcribe", json={"language": language, "name": name or ""}).json()


@_tool(WRITE)
def acrawl_media_frames(media_id: str, max_frames: int = 10, name: str | None = None) -> dict:
    """보관 영상의 균등 프레임 1~30개를 로컬 Tesseract 한국어·영어 OCR로 읽는다. 자동 준비 없음.
    acrawl_models의 OCR 모델·Tesseract·FFmpeg가 필요하다. 샘플 사이 장면은 포함되지 않으며 객체·사람을 판별하지 않는다.
    점수는 OCR 엔진 점수이고 확률이 아니다. 빈 OCR도 프레임은 보존한다. job_id를 acrawl_jobs로 조회한다."""
    return _api("POST", f"/api/media/{_media_id(media_id)}/frames", json={"max_frames": max_frames, "name": name or ""}).json()


@_tool(READ)
def acrawl_jobs(ctx: Context, job_id: str | None = None, kind: str = "", top: int = 50) -> dict:
    """작업 상태. job_id 가 없으면 이 서버에서 시작한 최근 작업 50개 (kind 로 거르기: collect·academic·refine·topic).
    job_id 를 주면 state(running·done·error)·message(진행 문구 또는 오류 이유)·result.
    수집 result 는 dataset(데이터셋 id), 정제 result 는 dataset·version(정제 버전), 토픽 result 는 표들
    (표마다 앞 top 행, total = 전체 행)과 ldavis(웹 화면에서 여는 LDAvis 주소).
    stdio 면 작업은 이 MCP 서버 프로세스 안에서, HTTP 연결이면 웹 서버 안에서 돌아 웹 화면에 수집중 행으로 보인다.
    running 이면 몇 초 뒤 다시 부른다."""
    if not job_id:
        return {"jobs": _api("GET", "/api/jobs", params={"kind": kind}).json()}
    job = _api("GET", f"/api/jobs/{job_id}").json()
    if job.get("result"):
        job["result"] = _top(job["result"], top)
        if "ldavis" in job["result"]:
            job["result"]["ldavis"] = f"{_http_base(ctx) or WEB_UI}/api/jobs/{job_id}/ldavis"
    return job


@_tool(READ)
def acrawl_datasets(ds_id: str | None = None) -> dict:
    """수집리스트. ds_id 가 없으면 데이터셋 목록 (최신 순. id·name·origin(local·academic·upload·merge·textom)·created·
    count(문서 수)·period(문서 날짜 범위)·channels(채널별 문서 수)·versions(정제 버전 번호)).
    ds_id 를 주면 그 데이터셋 정보와 정제 버전들 (v·count(전체 행)·docs(분석 대상 문서 수)·options(전처리 옵션)·memo 등)."""
    if ds_id:
        return _api("GET", f"/api/datasets/{ds_id}").json()
    keep = ("id", "name", "origin", "created", "count", "period", "channels")
    return {"datasets": [{**{k: m[k] for k in keep}, "versions": [v["v"] for v in m["versions"]]}
                         for m in _api("GET", "/api/datasets").json()]}


@_tool(READ)
def acrawl_docs(ds_id: str, version: int | None = None, page: int = 1, size: int = 20, q: str = "", src: str = "") -> dict:
    """데이터셋 문서를 쪽으로 나눠 본다 (size 는 1~200). version 을 주면 그 정제 버전의 행 (tokens = 정제 단어를 띄어 쓴 것,
    빈 칸은 중복·스팸으로 빠진 문서). q: 제목·본문 검색어, src: 채널 (예 naver:blog). total = 조건에 맞는 전체 문서 수."""
    params = {"page": page, "size": size, "q": q, "src": src, **({"v": version} if version else {})}
    return _api("GET", f"/api/datasets/{ds_id}/docs", params=params).json()


@_tool(WRITE)
def acrawl_refine(ds_ids: list[str], merge: bool = True, options: dict | None = None) -> dict:
    """데이터 전처리 (형태소 분석 + 데이터 정제) → 정제 버전. 작업 id 들(jobs)을 돌려준다 → acrawl_jobs 의 result.dataset·
    result.version. ds_ids 가 여럿이면 merge=True 는 하나로 합친 새 데이터셋('첫 데이터 외 N개의 데이터')을 정제하고,
    False 는 데이터마다 정제한다. options 는 모두 생략 가능: columns 분석 컬럼 [title, content, abstract_en] (기본 title·content),
    morph 형태소 분석 (기본 true), language ko|en, pos 품사 [noun, verb, adjective, foreign, number] (기본 [noun]),
    dictionary 사용자사전 그룹 이름 (acrawl dict list), clean 데이터 정제 (기본 true), dedup 중복제거 (기본 true)·dedup_columns,
    spam 스팸 필터링 (기본 false)·spam_columns·spam_rules [{word, type: include|exclude, op: and|or}] 최대 5개."""
    return _api("POST", "/api/refine", json={"ids": ds_ids, "merge": merge, "options": options or {}}).json()


@_tool(READ)
def acrawl_tables(ds_id: str, version: int, kinds: str = "freq", top: int = 50, n: int = 2, words: str = "", rows: str = "",
                  cols: str = "", coef: Literal["pearson", "euclidean", "cosine", "jaccard"] = "cosine", unit: Unit = "M",
                  trend: bool = False) -> dict:
    """정제 버전의 단어 분석 표. kinds (쉼표로 여럿): freq 빈도, tfidf, ngram (n 단어 연속, 2~4),
    matrix 동시출현 1-mode (빈도 상위 top 단어 또는 words), edgelist, similarity·similarity2 (계수 coef),
    matrix2 2-mode (rows × cols), series 시계열 (기간 unit, words 단어별 또는 채널별, trend 선형 추세선).
    top: 2~200. 표마다 앞 top 행만 돌려준다 (total = 전체 행). words·rows·cols: 쉼표로 구분한 단어."""
    params = {"kinds": kinds, "top": top, "n": n, "words": words, "rows": rows, "cols": cols, "coef": coef, "unit": unit,
              "trend": trend}
    return _top(_api("GET", f"/api/datasets/{ds_id}/versions/{version}/tables", params=params).json(), top)


@_tool(READ)
def acrawl_network(ds_id: str, version: int, kinds: str = "attr", top: int = 30, words: str = "", ego: str = "", source: str = "",
                   target: str = "", blocks: int = 4,
                   method: Literal["louvain", "leiden", "girvan_newman", "cnm"] = "louvain") -> dict:
    """정제 버전의 네트워크 분석 (빈도 상위 top 단어 또는 words 의 동시출현 네트워크). kinds (쉼표로 여럿): attr 전체 속성,
    centrality 중심성, ego 에고 네트워크 (ego 단어), shortest 최단경로 (source → target), concor (blocks 2|4|8|16 군집),
    cluster 클러스터링 (method). top: 2~200. 표마다 앞 top 행 (total = 전체 행)."""
    params = {"kinds": kinds, "top": top, "words": words, "ego": ego, "source": source, "target": target, "blocks": blocks,
              "method": method}
    return _top(_api("GET", f"/api/datasets/{ds_id}/versions/{version}/network", params=params).json(), top)


@_tool(WRITE)
def acrawl_topic(ds_id: str, version: int, k: int = 10, mode: Literal["lda", "perf"] = "lda", alpha: float = 0.5,
                 beta: float = 0.01, iterations: int = 50, n_words: int = 30, random: bool = False) -> dict:
    """토픽 분석 작업 → 작업 id (job_id). 결과는 acrawl_jobs 로 본다. mode=lda: LDA 토픽모델링 (토픽 k개, topic_words·
    topic_docs·topic_info 표와 LDAvis), mode=perf: 토픽 수 2~k 마다 Perplexity·Coherence (토픽 수 고르기).
    범위는 TEXTOM 과 같다: k 2~30, alpha 0.01~1, beta 0.01~1, iterations 50~2000, n_words(토픽 단어 수) 1~100.
    random=false 면 같은 값으로 늘 같은 결과."""
    body = {"mode": mode, "k": k, "alpha": alpha, "beta": beta, "iterations": iterations, "n_words": n_words, "random": random}
    return _api("POST", f"/api/datasets/{ds_id}/versions/{version}/topic", json=body).json()


@_tool(WRITE)
def acrawl_export(ctx: Context, ds_id: str, version: int, kinds: str = "freq,tfidf,ngram", path: str | None = None) -> dict:
    """정제 버전의 분석 표를 xlsx 로 저장하고 절대 경로를 돌려준다 (표마다 시트 하나, 전체 행). kinds 는 acrawl_tables 와 같다.
    path: 저장할 xlsx 파일의 절대 경로 (기본: 저장소의 out/exports/<데이터명>_v<버전>_<분석>.xlsx).
    HTTP 연결이면 파일을 쓰지 않고 내려받는 주소(url)를 돌려준다 (path 는 쓸 수 없다)."""
    if base := _http_base(ctx):
        if path:
            raise ToolError("HTTP 로 연결한 MCP 에서는 서버 컴퓨터에 파일을 쓰지 않으니 path 를 줄 수 없습니다. 돌려주는 url 로 내려받으세요.")
        _api("GET", f"/api/datasets/{ds_id}")
        return {"url": f"{base}/api/datasets/{ds_id}/versions/{version}/download?kinds={kinds}"}
    res = _api("GET", f"/api/datasets/{ds_id}/versions/{version}/download", params={"kinds": kinds})
    disposition = Message()
    disposition["content-disposition"] = res.headers["content-disposition"]
    out = Path(path).expanduser() if path else REPO / "out" / "exports" / Path(disposition.get_filename()).name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(res.content)
    return {"path": str(out.resolve())}


def acrawl_textom_list(what: Literal["collects", "cleans"] = "collects", keyword: str = "", page: int = 1) -> dict:
    """내 TEXTOM 계정의 수집리스트(collects) 또는 정제리스트(cleans) 한 쪽. Chrome 에 TEXTOM 이 로그인돼 있어야 한다
    (DevTools 포트, .env 의 TEXTOM_CDP). 읽기만 하고 TEXTOM 용량은 쓰지 않는다. 정제리스트의 no 가 sv_no 다."""
    return {"rows": _api("GET", f"/api/textom/{what}", params={"keyword": keyword, "page": page}).json()}


def acrawl_textom_results(sv_no: int, kinds: str = "freq,tfidf,ngram", top: int = 50) -> dict:
    """TEXTOM 정제 버전(sv_no: acrawl_textom_list cleans 의 no)의 분석 결과 표. kinds: freq·tfidf·ngram (쉼표).
    표마다 앞 top 행 (total = 전체 행). 읽기만 한다."""
    return _top(_api("GET", f"/api/textom/results/{sv_no}", params={"kinds": kinds}).json(), top)


def acrawl_textom_import(sv_no: int, name: str) -> dict:
    """TEXTOM 정제 데이터(sv_no)를 내려받아 로컬 수집리스트에 넣는다 (정제 버전 1 포함). TEXTOM 에서 받기만 하고 용량은
    쓰지 않는다. 만든 데이터셋 정보를 돌려준다."""
    return _api("POST", f"/api/textom/import/{sv_no}", json={"name": name}).json()


def register_textom():
    """TEXTOM 계정 도구 3개를 등록한다. 기본으로 숨기고 ACRAWL_TEXTOM=1 일 때만 import 때 부른다."""
    for fn, annotations in ((acrawl_textom_list, READ_REMOTE), (acrawl_textom_results, READ_REMOTE),
                            (acrawl_textom_import, WRITE_REMOTE)):
        _tool(annotations)(fn)


if textom.enabled():
    register_textom()


@_tool(READ)
def acrawl_comment_estimate(ds_id: str, video_ids: list[str] | None = None, per_video: int = 100,
                            include_replies: bool = False, request_budget: int = 100) -> dict:
    """수집된 YouTube 영상의 댓글 수집 상한·API 쿼터 견적. 외부 호출 없음. 실행 전에 사용자에게 알린다."""
    return _api("POST", f"/api/datasets/{ds_id}/youtube-comments/estimate", json={
        "video_ids": video_ids, "per_video": per_video, "include_replies": include_replies,
        "request_budget": request_budget}).json()


@_tool(WRITE_REMOTE)
def acrawl_collect_comments(ds_id: str, video_ids: list[str] | None = None, per_video: int = 100,
                            include_replies: bool = False, request_budget: int = 100) -> dict:
    """기존 YouTube 영상에서 댓글을 별도 데이터셋으로 수집한다. 먼저 acrawl_comment_estimate 결과를 알린다.
    작업 id 반환; acrawl_jobs로 확인. 권한·할당량·댓글 비활성화는 부분 결과와 영상별 상태에 기록한다."""
    return _api("POST", f"/api/datasets/{ds_id}/youtube-comments", json={
        "video_ids": video_ids, "per_video": per_video, "include_replies": include_replies,
        "request_budget": request_budget}).json()


@_tool(READ)
def acrawl_research(ds_id: str, run_id: str | None = None) -> dict:
    """연구 실행 목록 또는 저장된 실행·원문 스냅샷·속성 기준·수정 이력. 외부 모델 호출 없음."""
    return _api("GET", f"/api/datasets/{ds_id}/research" + (f"/{run_id}" if run_id else "")).json()


@_tool(READ)
def acrawl_evidence(ds_id: str, run_id: str, word: str = "", topic: int | None = None, aspect: str = "",
                     source: str = "", page: int = 1, size: int = 50) -> dict:
    """저장된 연구 실행의 원문 근거. 단어·토픽·속성·채널 필터, 페이지 단위. 재분석·유료 호출 없음."""
    return _api("GET", f"/api/datasets/{ds_id}/research/{run_id}/evidence",
                params={"word": word, **({"topic": topic} if topic is not None else {}), "aspect": aspect,
                        "source": source, "page": page, "size": size}).json()


@_tool(READ)
def acrawl_research_export(ctx: Context, ds_id: str, run_id: str, fmt: Literal["json", "xlsx", "zip"] = "zip") -> dict:
    """연구 패키지 다운로드 URL (서버가 실행 중이어야 한다). 파일 쓰기·모델 호출 없음.
    원문·정제설정·기준·결과·수정기록·해시를 포함한다. CLI research export로 로컬 저장도 가능하다."""
    _api("GET", f"/api/datasets/{ds_id}/research/{run_id}")
    return {"url": f"{_http_base(ctx) or WEB_UI}/api/datasets/{ds_id}/research/{run_id}/export?fmt={fmt}"}
