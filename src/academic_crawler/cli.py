"""acrawl: TEXTOM 재현 CLI.

  acrawl local  ...  TEXTOM 없이 공식 검색 API로 수집 → 형태소 분석 → 분석 → 내보내기
  acrawl dict   ...  사용자사전 (변경할단어 → 수정단어 그룹)
"""

import json
import logging
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
import typer
from dotenv import load_dotenv

from .export import write_tables
from .local import limits
from . import textom as textom_switch
from .research_cli import app as research_app
from .monitor_cli import app as monitor_app
from .discovery_cli import app as discovery_app
from .media_cli import app as media_app
from .answers_cli import app as answers_app

app = typer.Typer(no_args_is_help=True, help=__doc__)
textom = typer.Typer(no_args_is_help=True, help="TEXTOM 계정 자동화 (브라우저 로그인 세션 사용)")
local = typer.Typer(no_args_is_help=True, help="독립 수집·분석기 (공식 API)")
app.add_typer(textom, name="textom", hidden=not textom_switch.enabled())  # 기본으로 숨긴다 (ACRAWL_TEXTOM=1)
dict_app = typer.Typer(no_args_is_help=True, help="사용자사전: 그룹별 '변경할단어 → 수정단어' (수정단어를 비우면 제거)")
app.add_typer(local, name="local")
app.add_typer(dict_app, name="dict")
app.add_typer(research_app, name="research")
app.add_typer(monitor_app, name="monitor")
app.add_typer(discovery_app, name="discovery")
app.add_typer(media_app, name="media")
app.add_typer(answers_app, name="answers")



@app.callback()
def main(verbose: bool = typer.Option(False, "-v", help="진행 로그 출력")):
    load_dotenv()
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s")


def _kinds(spec: str) -> list[str]:
    from .local.pipeline import ALL_KINDS
    kinds = [k.strip() for k in spec.split(",") if k.strip()]
    if bad := set(kinds) - set(ALL_KINDS):
        raise typer.BadParameter(f"{', '.join(bad)} (가능: {', '.join(ALL_KINDS)})")
    return kinds


def _print(df: pd.DataFrame, n: int = 20):
    typer.echo(df.head(n).to_string(index=False))


# ── textom ──────────────────────────────────────────────────────────────

@textom.callback()
def _textom_gate():
    if not textom_switch.enabled():
        typer.secho("TEXTOM 계정 기능이 꺼져 있습니다. .env 에 ACRAWL_TEXTOM=1 을 넣으면 다시 켜집니다.", fg="red", err=True)
        raise typer.Exit(1)


def _client():
    from .textom.client import TextomClient, TextomError
    from .textom.session import SessionError, from_cdp
    try:
        return TextomClient(from_cdp())
    except (SessionError, TextomError) as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1)


def _confirm(msg: str, yes: bool):
    if not yes and not typer.confirm(msg):
        raise typer.Abort()


@textom.command("list")
def textom_list(what: str = typer.Argument("collect", help="collect | clean"), keyword: str = "", page: int = 1):
    """수집리스트 또는 정제리스트 보기."""
    c = _client()
    if what == "collect":
        rows = c.collect_list(keyword, page)
        cols = ["idx", "title", "collect_state", "date_start", "date_end", "channel_kind", "total_size", "regdate"]
    elif what == "clean":
        rows = c.clean_list(keyword, page)
        cols = ["no", "data_name", "state", "version_no", "raw_no", "created_at"]
    else:
        raise typer.BadParameter("collect 또는 clean")
    _print(pd.DataFrame(rows, columns=cols), n=len(rows))


@textom.command("collect")
def textom_collect(
    keyword: list[str] = typer.Option(..., "--keyword", "-k", help="여러 번 지정 가능"),
    start: str = typer.Option(..., help="YYYY-MM-DD"),
    end: str = typer.Option(..., help="YYYY-MM-DD"),
    channels: str = typer.Option("naver_blog,naver_news", help="naver_{blog,news,cafe,kin,web} daum_{blog,news,cafe,web} google_{web,news,facebook}"),
    yes: bool = typer.Option(False, "--yes", "-y", help="확인 없이 등록"),
):
    """수집 등록 (계정 수집 용량을 사용)."""
    from .textom.client import parse_channels
    ch = parse_channels(channels)
    _confirm(f"TEXTOM 에 수집을 등록합니다: {keyword} {start}~{end} {ch['category']}", yes)
    _client().collect(keyword, start, end, ch)
    typer.echo("등록됨. `acrawl textom list` 로 진행 상태를 확인하세요.")


@textom.command("status")
def textom_status(idx: int):
    """수집 1건의 채널별 수집량."""
    d = _client().collect_table(idx)
    typer.echo(json.dumps({"overview": d.get("overview"), "channels": d.get("data_list2")}, ensure_ascii=False, indent=1))


@textom.command("refine")
def textom_refine(
    idx: int = typer.Argument(..., help="수집 idx (acrawl textom list)"),
    pos: str = typer.Option("noun", help="noun,verb,adjective,foreign,number"),
    language: str = typer.Option("ko", help="ko | en"),
    dedup: bool = typer.Option(True, help="완전일치 중복 제거"),
    dictionary: int = typer.Option(None, help="TEXTOM 사용자 사전 idx"),
    yes: bool = typer.Option(False, "--yes", "-y"),
):
    """수집 데이터를 형태소 분석·정제 (TEXTOM 전처리)."""
    from .textom.client import preprocess_history
    c = _client()
    dic = None
    if dictionary is not None:
        dic = next((d for d in c.user_dicts() if str(d["idx"]) == str(dictionary)), None)
        if dic is None:
            raise typer.BadParameter(f"사용자 사전 {dictionary} 없음")
    history = preprocess_history(pos=tuple(pos.split(",")), language=language, dedup=dedup, dictionary=dic)
    _confirm(f"수집 {idx} 를 전처리합니다 (품사={pos}, 언어={language}, 중복제거={dedup}).", yes)
    c.refine(idx, history)
    typer.echo("전처리 등록됨. 몇 분 뒤 `acrawl textom list clean` 에 새 버전(no)이 state=finish 로 나타나면 분석 결과를 받을 수 있습니다.")


@textom.command("analyze")
def textom_analyze(
    sv_no: int = typer.Argument(..., help="정제 버전 no (acrawl textom list clean)"),
    kind: str = typer.Option("freq,tfidf", help="freq,tfidf,ngram,matrix"),
    top: int = typer.Option(50, help="매트릭스 단어 수 (2~200)"),
    out: Path = typer.Option(None, "-o", help=".xlsx 또는 .csv"),
    yes: bool = typer.Option(False, "--yes", "-y", help="매트릭스 등록 확인 생략"),
):
    """분석 결과를 표로 받기. ngram 은 TEXTOM xlsx(bigram) 를 읽어온다."""
    c = _client()
    tables = {}
    for k in _kinds(kind):
        if k == "freq":
            tables[k] = pd.DataFrame(c.freq(sv_no))
        elif k == "tfidf":
            tables[k] = pd.DataFrame(c.tfidf(sv_no))
        elif k == "ngram":
            tables[k] = pd.DataFrame(c.bigram(sv_no))
        elif k == "matrix":
            _confirm(f"TEXTOM 에 상위 {top} 단어 1-mode 매트릭스 분석을 등록합니다.", yes)
            tables[k] = pd.DataFrame(c.matrix(sv_no, top)).set_index("word")
    for name, df in tables.items():
        typer.secho(f"\n[{name}] {len(df)}행", bold=True)
        _print(df)
    if out:
        typer.echo(f"\n저장: {write_tables(tables, out)}")


@textom.command("download")
def textom_download(
    sv_no: int,
    what: str = typer.Option("content,word_freq,tfidf,bigram", help="content(정제 데이터),word_freq,tfidf,bigram,trigram"),
    out_dir: Path = typer.Option(Path("out/textom"), "-o"),
):
    """TEXTOM 원본 xlsx 다운로드."""
    c = _client()
    for w in what.split(","):
        path = c.download_content(sv_no, out_dir) if w == "content" else c.download_result(sv_no, w, out_dir)
        typer.echo(path)


# ── local ───────────────────────────────────────────────────────────────

def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(rows: list[dict], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _local_collect(keywords, source, limit, start, end, full_text, unit=None) -> list[dict]:
    from .local.collect import SERPER, UNITS, SerperError, collect, estimate, has_key, serper_balance
    if len(keywords) > 5 or len(set(keywords)) != len(keywords):
        raise typer.BadParameter("수집 단어는 중복 없이 최대 5개까지 줄 수 있습니다.")
    if unit and unit not in UNITS:
        raise typer.BadParameter(f"--unit 은 {', '.join(UNITS)} 중 하나 (일·주·월·년)")
    sources = [s.strip() for s in source.split(",")]
    start, end = (date.fromisoformat(start) if start else None), (date.fromisoformat(end) if end else None)
    # 묻지 않고 알리기만 한다 (스크립트·에이전트가 그대로 돌 수 있게)
    serper = any(s in SERPER and has_key(s) for s in sources)
    if serper:
        credits = estimate(len(keywords), sources, start, end, unit, limit)["serper_credits"]
        typer.echo(f"구글 웹문서·구글페이스북: Serper 크레딧 최대 {credits:,}개 사용 예정")
    docs = collect(keywords, sources, limit, start, end, full_text, unit=unit)
    if serper:
        try:
            typer.echo(f"Serper 남은 크레딧 {serper_balance():,}개 (방금 쓴 크레딧은 몇 초 뒤에 반영됩니다)")
        except SerperError as e:
            typer.secho(f"Serper 남은 크레딧을 확인하지 못했습니다. {e}", fg="yellow", err=True)
    if not docs:
        typer.secho("수집된 문서가 없습니다. .env 의 API 키와 소스를 확인하세요.", fg="red", err=True)
        raise typer.Exit(1)
    return docs


def _csv(spec: str | None) -> list[str]:
    return [w.strip() for w in (spec or "").split(",") if w.strip()]


def _local_refine(docs, pos, stopwords, synonyms, user_words, min_len, dedup, *, morph=True, lang="ko", dicts=(),
                  columns="title,content", dedup_col=None, spam_include=None, spam_exclude=None, spam_mode="and") -> list[dict]:
    from .local import dictionary
    from .local.refine import load_synonyms, load_wordlist, refine
    spam = ({"include": _csv(spam_include), "exclude": _csv(spam_exclude), "mode": spam_mode}
            if spam_include or spam_exclude else None)
    try:
        pairs = dictionary.pairs(list(dicts))
    except KeyError as e:
        raise typer.BadParameter(e.args[0]) from e
    return refine(docs, columns=tuple(_csv(columns)), pos=tuple(pos.split(",")), dedup=dedup,
                  stopwords=load_wordlist(stopwords), synonyms=load_synonyms(synonyms), user_words=load_wordlist(user_words),
                  min_len=min_len, morph=morph, language=lang, dictionary=pairs,
                  dedup_columns=tuple(_csv(dedup_col)) or None, spam=spam)


def _local_analyze(token_docs, kinds, top, n, **kw) -> dict[str, pd.DataFrame]:
    from .local.pipeline import analyze_tables
    try:
        return analyze_tables(token_docs, kinds, top, n, **kw)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e


KEYWORD = typer.Option(..., "--keyword", "-k", help="수집 단어. 여러 번 주면 한 수집리스트로 모은다 (최대 5개). "
                       'TEXTOM 연산자 "" + - | 는 네이버·구글에 적용')
SOURCE = typer.Option("naver:blog,naver:news",
                      help="naver:{blog,news,cafe,kin,web} daum:{blog,cafe,web,video} google:{news,web,facebook} youtube "
                           f"(google:web·google:facebook 은 Serper 크레딧: 요청 1회 {limits.SERPER['page']}건 = 1크레딧)")
LIMIT = typer.Option(None, help="소스별 최대 문서 수 (기본: API 최대치까지, TEXTOM 과 같음). 구글 웹문서·구글페이스북은 기간마다 최대 "
                     f"{limits.SERPER['page'] * limits.SERPER['pages']}건 (크레딧 {limits.SERPER['pages']}개)")
UNIT = typer.Option(None, help="수집단위 D|W|M|Y (일·주·월·년). 기간을 나눠 요청한다 (구글·YouTube)")
POS = typer.Option("noun", help="noun,verb,adjective,foreign,number")
STOP = typer.Option(None, help="불용어 파일 (한 줄에 하나)")
SYN = typer.Option(None, help="유의어 파일 (대표어,유의어,...)")
USER = typer.Option(None, help="사용자 단어 파일 (한 줄에 한 단어, 고유명사로 등록)")
DICT = typer.Option([], "--dict", help="사용자사전 그룹 (여러 번 줄 수 있음, acrawl dict list)")


@local.command("collect")
def local_collect(keyword: list[str] = KEYWORD, source: str = SOURCE, limit: int = LIMIT, start: str = None, end: str = None,
                  unit: str = UNIT, full_text: bool = typer.Option(False, help="원문 페이지 본문까지 수집"),
                  out: Path = typer.Option(Path("data/raw.jsonl"), "-o")):
    """공식 검색 API 로 문서 수집 → jsonl."""
    docs = _local_collect(keyword, source, limit, start, end, full_text, unit)
    _write_jsonl(docs, out)
    typer.echo(f"{len(docs)}건 → {out}")


@local.command("academic", help=f"KCI 또는 OpenAlex 학술 수집 (단어마다 최대 {limits.KCI['max']:,}건) → jsonl. "
               "기본 KCI는 KCI_API_KEY 필요. OpenAlex는 익명 기본.")
def local_academic(keyword: list[str] = typer.Option(..., "--keyword", "-k", help="수집 단어 (여러 번, 최대 5개)"),
                   start_year: int = typer.Option(..., help="시작 연도"), end_year: int = typer.Option(..., help="종료 연도"),
                   out: Path = typer.Option(Path("data/academic.jsonl"), "-o"),
                   provider: Literal["kci", "openalex"] = "kci",
                   limit: int = typer.Option(1000, min=1, max=1000),
                   use_api_key: bool = typer.Option(False, help="OpenAlex 계정 사용. 무료 예산 소진 시 선불 잔액 차감 가능"),
                   estimate_only: bool = typer.Option(False, "--estimate-only")):
    from .local import academic, openalex
    from .local.collect import MissingKey
    try:
        if not 1900 <= start_year <= end_year <= 2100:
            raise ValueError("수집 연도는 1900~2100 사이이며 시작 연도부터 순서대로 지정해 주세요.")
        if not 1 <= len(keyword) <= 5 or any(not k.strip() for k in keyword) or len(set(keyword)) != len(keyword):
            raise ValueError("중복 없는 수집 단어를 1~5개 지정해 주세요.")
        if provider == "kci" and use_api_key:
            raise ValueError("--use-api-key는 OpenAlex 옵션입니다. KCI는 기존 인증키를 사용합니다.")
        if provider == "openalex":
            estimate = openalex.estimate(len(keyword), limit, use_api_key=use_api_key)
            typer.echo(json.dumps(estimate, ensure_ascii=False))
            if estimate_only:
                return
            if use_api_key and not typer.confirm("위 요청·USD 상한으로 OpenAlex 계정을 사용합니까? 선불 잔액이 차감될 수 있습니다."):
                raise typer.Abort()
            result = openalex.collect(keyword, start_year, end_year, limit, use_api_key=use_api_key)
            docs = result.pop("docs")
            typer.echo(json.dumps(result, ensure_ascii=False))
            if not docs:
                raise typer.Exit(1)
        else:
            if estimate_only:
                typer.echo(json.dumps({"requests": len(keyword) * 3 * ((limit + limits.KCI["page"] - 1) // limits.KCI["page"]),
                                       "usd": 0, "limit": limit}))
                return
            docs = (academic.collect(keyword, start_year, end_year) if limit == limits.KCI["max"]
                    else academic.collect(keyword, start_year, end_year, limit))
    except (MissingKey, academic.KciError, openalex.OpenAlexError, ValueError) as e:
        typer.secho(f"학술 수집 실패: {e}", fg="red", err=True)
        raise typer.Exit(1) from e
    _write_jsonl(docs, out)
    if provider == "openalex":
        out.with_suffix(out.suffix + ".meta.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    typer.echo(f"{len(docs)}건 → {out}")


@local.command("refine")
def local_refine(raw: Path, pos: str = POS, stopwords: Path = STOP, synonyms: Path = SYN, user_words: Path = USER,
                 min_len: int = typer.Option(1, help="최소 단어 길이 (TEXTOM 과 같이 1)"), dedup: bool = True,
                 morph: bool = typer.Option(True, "--morph/--no-morph", help="형태소 분석 (끄면 공백으로만 나눔)"),
                 lang: str = typer.Option("ko", help="분석언어 ko | en"), dicts: list[str] = DICT,
                 columns: str = typer.Option("title,content", help="분석할 컬럼"),
                 dedup_col: str = typer.Option(None, help="중복제거 기준 컬럼 (기본: 분석 컬럼)"),
                 spam_include: str = typer.Option(None, help="스팸 필터링: 포함해야 할 단어 (쉼표)"),
                 spam_exclude: str = typer.Option(None, help="스팸 필터링: 제외할 단어 (쉼표)"),
                 spam_mode: str = typer.Option("and", help="and | or"),
                 out: Path = typer.Option(Path("data/tokens.jsonl"), "-o")):
    """데이터 전처리 (형태소 분석 + 데이터 정제) → jsonl (tokens 필드 추가)."""
    if lang not in ("ko", "en") or spam_mode not in ("and", "or"):
        raise typer.BadParameter("--lang 은 ko|en, --spam-mode 는 and|or")
    docs = _local_refine(_read_jsonl(raw), pos, stopwords, synonyms, user_words, min_len, dedup, morph=morph, lang=lang,
                         dicts=dicts, columns=columns, dedup_col=dedup_col, spam_include=spam_include,
                         spam_exclude=spam_exclude, spam_mode=spam_mode)
    _write_jsonl(docs, out)
    # 중복·스팸으로 비운 행은 번호를 지키려고 남기고 분석에서만 뺀다
    typer.echo(f"{len(docs)}건 (분석 대상 {sum(bool(d['tokens']) for d in docs)}건) → {out}")


@local.command("edit")
def local_edit(tokens: Path, change: list[str] = typer.Option([], help="'정제 전=정제 후' (여러 번). 띄어쓴 정제 전은 한 단어로 묶음"),
               remove: list[str] = typer.Option([], help="지울 단어 (여러 번)"), dicts: list[str] = DICT,
               out: Path = typer.Option(Path("data/tokens_edited.jsonl"), "-o")):
    """키워드 정제: 정제된 단어를 바꾸거나 지운다 (TEXTOM 정제리스트 바로편집)."""
    from .local import dictionary
    from .local.edit import apply_edits
    pairs = dictionary.pairs(list(dicts)) + [tuple(c.split("=", 1)) for c in change if "=" in c] + [(w, "") for w in remove]
    if not pairs:
        raise typer.BadParameter("--change, --remove, --dict 중 하나는 주세요")
    docs, changes = apply_edits(_read_jsonl(tokens), pairs)
    _write_jsonl(docs, out)
    _print(pd.DataFrame(changes), 50)
    typer.echo(f"{len(docs)}건 → {out}")


@local.command("suggest")
def local_suggest(tokens: Path, n: int = typer.Option(2, help="연속 단어 수 2~4"), top: int = 30):
    """붙여 쓸 연속어 추천 (빈도 × PMI). 'acrawl local edit --change "디지털 웰빙=디지털웰빙"' 으로 반영."""
    from .local.edit import suggest
    _print(suggest(_read_jsonl(tokens), n, top), top)


@local.command("analyze")
def local_analyze(tokens: Path, kind: str = typer.Option("freq,tfidf,ngram,matrix", help="freq,tfidf,ngram,matrix,edgelist,similarity,matrix2,series"),
                  top: int = typer.Option(50, help="단어를 안 고르면 빈도 상위 몇 개로 매트릭스를 만들지"),
                  n: int = typer.Option(2, min=2, max=4, help="N-gram N (2~4)"),
                  words: str = typer.Option(None, help="매트릭스·계수·시계열 단어 (쉼표)"),
                  rows: str = typer.Option(None, help="2-mode 행 단어 (쉼표)"), cols: str = typer.Option(None, help="2-mode 열 단어 (쉼표)"),
                  coef: str = typer.Option("cosine", help="similarity 계수: pearson|euclidean|cosine|jaccard"),
                  unit: str = typer.Option("M", help="series 기간단위: D(일)|W(주)|M(월)|Y(년)"),
                  trend: bool = typer.Option(False, help="series 선형 추세선 (계열별 수식·R² 을 series_trend 표로)"),
                  out: Path = typer.Option(Path("out/results.xlsx"), "-o")):
    """단어분석·매트릭스 → xlsx·csv. 빈도 / TF-IDF / N-gram / 1-mode·2-mode 매트릭스 / 엣지리스트 / 계수 / 시계열."""
    tables = _local_analyze(_read_jsonl(tokens), _kinds(kind), top, n, words=_csv(words) or None, rows=_csv(rows) or None,
                            cols=_csv(cols) or None, coef=coef, unit=unit, trend=trend)
    if trend and "series" in tables:  # 추세선은 표 밖 값(attrs)이라 따로 표로 쓴다 (x = 1, 2, … 기간 순번)
        tables["series_trend"] = pd.DataFrame([(name, t["equation"], t["r2"]) for name, t in tables["series"].attrs["trend"].items()],
                                              columns=["계열", "수식", "R²"])
        _print(tables["series_trend"])
    typer.echo(f"저장: {write_tables(tables, out)}")


@local.command("network")
def local_network(tokens: Path, kind: str = typer.Option("attr,centrality", help="attr,centrality,ego,shortest,concor,cluster"),
                  words: str = typer.Option(None, help="분석단어 (쉼표). 없으면 빈도 상위 --top 개"),
                  top: int = typer.Option(30, help="분석단어를 안 주면 빈도 상위 몇 개"),
                  ego: str = typer.Option(None, help="에고 단어"), source: str = typer.Option(None, help="최단경로 시작단어"),
                  target: str = typer.Option(None, help="최단경로 도착단어"), blocks: int = typer.Option(4, help="CONCOR 군집 수 2|4|8|16"),
                  method: str = typer.Option("louvain", help="클러스터링 louvain|leiden|girvan_newman|cnm"),
                  out: Path = typer.Option(Path("out/network.xlsx"), "-o")):
    """네트워크 분석 → xlsx: 전체 네트워크 속성 / 중심성 / 에고 / 최단경로 / CONCOR / 클러스터링."""
    from .local.pipeline import network_tables
    try:
        tables = network_tables(_read_jsonl(tokens), _csv(kind), top, _csv(words) or None, ego, source, target, blocks, method)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    for k in ("attr", "cluster_info", "ego_attr", "paths"):
        if k in tables:
            _print(tables[k], 20)
    typer.echo(f"저장: {write_tables(tables, out)}")


@local.command("topic")
def local_topic(tokens: Path, k: int = typer.Option(10, help="토픽 수"), alpha: float = 0.5, beta: float = 0.01,
                iterations: int = 50, words: int = typer.Option(30, "--words", help="토픽 단어 수"),
                random: bool = typer.Option(False, help="실행마다 다른 랜덤 값 (기본은 고정)"),
                perf: str = typer.Option(None, help="최적 토픽 성능: 토픽 수 범위 예) 2-15"),
                out: Path = typer.Option(Path("out/topic.xlsx"), "-o")):
    """토픽 분석: LDA 토픽모델링 (토픽 단어·토픽 문서 + LDAvis HTML) 또는 --perf 로 최적 토픽 성능."""
    from .local import topic
    docs = _read_jsonl(tokens)
    vis = None
    try:
        if perf:
            lo, _, hi = perf.partition("-")
            tables = topic.performance(docs, int(hi or lo), alpha, beta, iterations, words, random,
                                       lambda m: typer.echo(m, err=True), k_min=int(lo))
            _print(tables["topic_perf"], 50)
        else:
            tables = topic.lda(docs, k, alpha, beta, iterations, words, random)
            vis = tables.pop("ldavis")
            _print(tables["topic_info"])
            tw = tables["topic_words"]
            _print(tw.groupby("토픽 구분")["토픽 포함단어"].agg(lambda s: ", ".join(s.head(5))).reset_index(), k)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(f"저장: {write_tables(tables, out)}")
    if vis:
        html = out.with_name(f"{out.stem}_ldavis.html")
        html.write_text(topic.ldavis_html(vis), encoding="utf-8")
        typer.echo(f"LDAvis: {html}")


@local.command("qap")
def local_qap(mode: str = typer.Argument(..., help="corr | reg (reg 는 첫 파일이 종속 매트릭스)"),
              files: list[Path] = typer.Argument(..., help="1-Mode 매트릭스 xlsx·csv 2개 이상 (같은 단어)"),
              kind: str = typer.Option("pearson", help="corr 파라미터: pearson|jaccard|euclidean"),
              permutations: int = typer.Option(3000, help="순열 횟수"),
              out: Path = typer.Option(Path("out/qap.xlsx"), "-o")):
    """QAP 가설검정: 매트릭스 간 상관분석 / 회귀분석 (MRQAP)."""
    from .local import qap
    if mode not in ("corr", "reg"):
        raise typer.BadParameter("corr 또는 reg")
    try:
        mats = {}
        for f in files:  # 폴더만 다른 같은 이름(before/matrix.xlsx, after/matrix.xlsx)이 덮어쓰지 않게 웹과 같은 규칙으로 이름 붙인다
            mats[f.stem if f.stem not in mats else f"{f.stem}_{len(mats) + 1}"] = qap.read_matrix(f)
        tables = qap.qap_corr(mats, kind, permutations) if mode == "corr" else qap.qap_reg(next(iter(mats)), mats, permutations)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    for t in tables.values():
        typer.echo(t.to_string())
    typer.echo(f"저장: {write_tables(tables, out)}")


@local.command("senti")
def local_senti(mode: str = typer.Argument(..., help="doc (문서분류) | word (감성어휘)"), tokens: Path = typer.Argument(...),
                method: str = typer.Option("jev", help="doc 분류 방법: jev | bayes | electra"),
                train: Path = typer.Option(None, help="bayes·electra 학습데이터 (원문, 감성 열)"),
                top: int = typer.Option(300, help="word: 판정할 빈도 상위 단어 수"),
                yes: bool = typer.Option(False, "--yes", "-y", help="Jev 비용 확인 없이 실행"),
                out: Path = typer.Option(Path("out/senti.xlsx"), "-o")):
    """감성분석. Jev 는 문서·단어를 TypeSafe API 로 보낸다 (소액 과금, 실행 전 예상 비용 표시)."""
    from .local import senti
    docs = [d for d in _read_jsonl(tokens) if d["tokens"]]  # 빈 행(중복으로 비운 문서)은 분석하지 않는다
    if mode not in ("doc", "word") or method not in ("jev", "bayes", "electra"):
        raise typer.BadParameter("mode 는 doc|word, --method 는 jev|bayes|electra")
    progress = lambda m: typer.echo(m, err=True)  # noqa: E731
    try:
        if mode == "word" or method == "jev":
            est = senti.estimate_words(docs, top) if mode == "word" else senti.estimate([senti.doc_text(d) for d in docs])
            typer.echo(f"Jev(TypeSafe)로 {est['requests']:,}건 전송 · 입력 약 {est['tokens']:,} 토큰 · 예상 ${est['usd']}")
            if est["requests"] and not yes and not typer.confirm("진행할까요?"):
                raise typer.Exit(1)
            tables = senti.jev_words(docs, top, progress) if mode == "word" else senti.jev_docs(docs, progress)
        else:
            if not train:
                raise typer.BadParameter("--train 라벨 파일이 필요합니다 (원문, 감성 열)")
            fn = senti.bayes_docs if method == "bayes" else senti.electra_docs
            tables = fn(docs, senti.read_labels(train), progress)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    for k in ("senti_metrics", "senti_usage", "senti_summary", "senti_word_summary"):
        if k in tables:
            _print(tables[k], 20)
    typer.echo(f"저장: {write_tables(tables, out)}")


VIZ_HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link href="https://fonts.googleapis.com/css2?family=Nanum+Gothic:wght@400;700;800&display=swap" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/echarts-wordcloud@2.1.0/dist/echarts-wordcloud.min.js"></script>
<style>html,body{{margin:0;height:100%;background:#fff}}#c{{width:100vw;height:100vh}}</style></head>
<body><div id="c"></div>
<script type="module">
{charts}
const kind = {kind}, model = customModel(kind, {rows}, {net}, {ego});
const st = {{ ...CUSTOM_DEFAULTS[kind], ...{settings} }}, el = document.getElementById("c");
if (kind === "pie") customPie(el, model, st);
else {{ const chart = echarts.init(el); chart.setOption(customOption(kind, model, st)); addEventListener("resize", () => chart.resize()); }}
</script></body></html>
"""


@local.command("viz")
def local_viz(kind: str = typer.Argument(..., help="wordcloud|bar|ego|pie|line|ngramnet|wordtree|treemap|matrix|network"),
              file: Path = typer.Argument(..., help="시각화 파일 xlsx·csv (웹 커스터마이징 예시파일과 같은 형식)"),
              ego: str = typer.Option(None, help="ego 중심 단어 (없으면 첫 단어)"),
              settings: str = typer.Option("{}", help='시각화 설정 JSON (웹 화면과 같은 키, 예: \'{"dir": "horizontal"}\')'),
              out: Path = typer.Option(Path("out/chart.html"), "-o")):
    """커스터마이징 시각화를 단독 HTML 로 저장 (브라우저로 열고 우클릭 → 이미지 저장).
    파일 형식은 TEXTOM 예시파일과 같다: 단어·빈도 / 트리맵(단어·빈도·그룹) / 라인(계열·x·값)은 머리글 없음, 엣지리스트·N-gram 은 word1·word2·weight 머리글."""
    from .local import network
    from .local.pipeline import CUSTOM_TYPES, read_rows
    if kind not in CUSTOM_TYPES:
        raise typer.BadParameter(f"가능: {', '.join(CUSTOM_TYPES)}")
    try:
        rows = read_rows(file)
        net = network.edge_graph(rows[1:]) if kind in ("ego", "matrix", "network") else None
        opts = json.loads(settings)
    except (ValueError, json.JSONDecodeError) as e:
        raise typer.BadParameter(str(e)) from e
    charts = (Path(__file__).parent / "web" / "static" / "js" / "charts.js").read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    # JSON 이 <script type="module"> 안에 들어간다 → 라벨의 </script> 가 스크립트를 닫지 못하게 < 를 유니코드 이스케이프로 바꿔 쓴다
    dump = lambda v: json.dumps(v, ensure_ascii=False).replace("<", "\\u003c")  # noqa: E731
    out.write_text(VIZ_HTML.format(title=f"acrawl {kind}", charts=charts, kind=dump(kind), rows=dump(rows), net=dump(net), ego=dump(ego or ""),
                                   settings=dump(opts)), encoding="utf-8")
    typer.echo(f"저장: {out}")


@local.command("run")
def local_run(keyword: list[str] = KEYWORD, source: str = SOURCE, limit: int = LIMIT, start: str = None, end: str = None,
              unit: str = UNIT, full_text: bool = False, pos: str = POS, stopwords: Path = STOP, synonyms: Path = SYN, user_words: Path = USER,
              min_len: int = 1, kind: str = "freq,tfidf,ngram,matrix", top: int = 50, n: int = 2,
              out: Path = typer.Option(None, "-o", help="기본: out/<키워드>.xlsx")):
    """수집 → 정제 → 분석 → 내보내기 한 번에."""
    docs = _local_collect(keyword, source, limit, start, end, full_text, unit)
    token_docs = _local_refine(docs, pos, stopwords, synonyms, user_words, min_len, True)
    tables = _local_analyze(token_docs, _kinds(kind), top, n)
    from .local.pipeline import documents_table
    tables["documents"] = documents_table(token_docs)
    out = out or Path("out") / f"{'│'.join(keyword)}.xlsx"
    typer.echo(f"{len(docs)}건 수집, {sum(bool(d['tokens']) for d in token_docs)}건 분석 → {write_tables(tables, out)}")
    if "freq" in tables:
        _print(tables["freq"], 15)


# ── dict ────────────────────────────────────────────────────────────────

def _dict_call(fn, *args):
    try:
        return fn(*args)
    except (KeyError, ValueError) as e:
        typer.secho(e.args[0], fg="red", err=True)
        raise typer.Exit(1) from e


@dict_app.command("list")
def dict_list():
    """사전 그룹 목록."""
    from .local import dictionary
    rows = dictionary.groups()
    typer.echo(pd.DataFrame(rows).to_string(index=False) if rows else f"사전이 없습니다 ({dictionary.root()})")


@dict_app.command("show")
def dict_show(name: str):
    """그룹의 단어 목록."""
    from .local import dictionary
    rows = _dict_call(dictionary.load, name)
    typer.echo(pd.DataFrame(rows).to_string(index=False) if rows else "비어 있음")


@dict_app.command("add")
def dict_add(name: str, before: str, after: str = typer.Argument("", help="비우면 제거")):
    """단어 추가 (그룹이 없으면 만든다). 같은 변경할단어는 새 수정단어로 바뀐다."""
    from .local import dictionary
    _dict_call(dictionary.add, name, [(before, after)])
    typer.echo(f"{name}: {before} → {after or '(제거)'}")


@dict_app.command("rm")
def dict_rm(name: str, befores: list[str]):
    """단어 삭제."""
    from .local import dictionary
    _dict_call(dictionary.remove, name, befores)


@dict_app.command("use")
def dict_use(name: str, befores: list[str], off: bool = typer.Option(False, "--off", help="미사용으로")):
    """사용 / 미사용 전환."""
    from .local import dictionary
    _dict_call(dictionary.set_use, name, befores, not off)


@dict_app.command("import")
def dict_import(name: str, file: Path):
    """xlsx·csv 일괄적용 (A열 변경할단어, B열 수정단어)."""
    from .local import dictionary
    typer.echo(f"{_dict_call(dictionary.import_table, name, file)}개 적용")


@dict_app.command("export")
def dict_export(name: str, file: Path):
    """그룹을 xlsx 로 내보내기."""
    from .local import dictionary
    typer.echo(_dict_call(dictionary.export_table, name, file))


@dict_app.command("delete")
def dict_delete(name: str):
    """그룹 삭제."""
    from .local import dictionary
    _dict_call(dictionary.delete, name)


# ── web ─────────────────────────────────────────────────────────────────

@app.command()
def web(port: int = 3001, open_browser: bool = typer.Option(True, "--open/--no-open", help="브라우저 자동 열기"),
        allow: str = typer.Option("", envvar="ACRAWL_WEB_ALLOW", help="다른 컴퓨터를 받을 대역 (예: 192.168.1.0/24, 쉼표로 여러 개). "
                                  "로그인이 없으니 믿을 수 있는 네트워크만 적는다")):
    """웹 화면 실행. 기본은 이 컴퓨터(127.0.0.1)에서만 열리고, --allow(.env 의 ACRAWL_WEB_ALLOW)를 주면 그 대역의 컴퓨터도 접속한다."""
    import ipaddress
    import socket
    import threading
    import webbrowser
    from contextlib import suppress

    import uvicorn
    try:
        from .web import app as web_app  # 처음 불러올 때 .env 의 ACRAWL_WEB_ALLOW 를 읽는다
        web_app.ALLOW = web_app.parse_allow(allow)
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="--allow") from e
    url = f"http://127.0.0.1:{port}"
    if open_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    typer.echo(f"{url} (종료: Ctrl+C)\nMCP: {url}/mcp/")
    for net in web_app.ALLOW:  # 그 대역으로 나가는 이 컴퓨터의 주소 (UDP connect 는 패킷을 보내지 않는다)
        with suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((str(next(net.hosts(), net.network_address)), 9))
            if ipaddress.ip_address(s.getsockname()[0]) in net:
                lan = f"http://{s.getsockname()[0]}:{port}"
                typer.echo(f"다른 컴퓨터에서: {lan} (허용 대역 {net}, 로그인 없음)\nMCP: {lan}/mcp/")
    uvicorn.run(web_app.app, host="0.0.0.0" if web_app.ALLOW else "127.0.0.1", port=port, log_level="warning")


@app.command()
def mcp():
    """MCP 서버 (stdio): Claude Code·Codex 가 acrawl 도구로 수집·정제·분석한다. 데이터는 웹 화면과 같은 저장소에 쌓인다."""
    from .mcp_server import server
    server.run()
