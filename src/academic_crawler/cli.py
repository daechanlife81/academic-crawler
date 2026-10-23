"""acrawl: TEXTOM 재현 CLI.

  acrawl textom ...  로그인된 TEXTOM 계정으로 수집·정제·분석·다운로드
  acrawl local  ...  TEXTOM 없이 공식 검색 API로 수집 → 형태소 분석 → 분석 → 내보내기
"""

import json
import logging
from datetime import date
from pathlib import Path

import pandas as pd
import typer
from dotenv import load_dotenv

from .export import write_tables

app = typer.Typer(no_args_is_help=True, help=__doc__)
textom = typer.Typer(no_args_is_help=True, help="TEXTOM 계정 자동화 (브라우저 로그인 세션 사용)")
local = typer.Typer(no_args_is_help=True, help="독립 수집·분석기 (공식 API)")
app.add_typer(textom, name="textom")
app.add_typer(local, name="local")



@app.callback()
def main(verbose: bool = typer.Option(False, "-v", help="진행 로그 출력")):
    load_dotenv()
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(message)s")


def _kinds(spec: str) -> list[str]:
    from .local.pipeline import KINDS
    kinds = [k.strip() for k in spec.split(",") if k.strip()]
    if bad := set(kinds) - set(KINDS):
        raise typer.BadParameter(f"{', '.join(bad)} (가능: {', '.join(KINDS)})")
    return kinds


def _print(df: pd.DataFrame, n: int = 20):
    typer.echo(df.head(n).to_string(index=False))


# ── textom ──────────────────────────────────────────────────────────────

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


def _local_collect(keyword, source, limit, start, end, full_text) -> list[dict]:
    from .local.collect import collect
    docs = collect(keyword, [s.strip() for s in source.split(",")], limit,
                   date.fromisoformat(start) if start else None, date.fromisoformat(end) if end else None, full_text)
    if not docs:
        typer.secho("수집된 문서가 없습니다. .env 의 API 키와 소스를 확인하세요.", fg="red", err=True)
        raise typer.Exit(1)
    return docs


def _local_refine(docs, pos, stopwords, synonyms, user_words, min_len, dedup) -> list[dict]:
    from .local.refine import load_synonyms, load_wordlist, refine
    return refine(docs, pos=tuple(pos.split(",")), dedup=dedup, stopwords=load_wordlist(stopwords),
                  synonyms=load_synonyms(synonyms), user_words=load_wordlist(user_words), min_len=min_len)


def _local_analyze(token_docs, kinds, top, n) -> dict[str, pd.DataFrame]:
    from .local.pipeline import analyze_tables
    return analyze_tables(token_docs, kinds, top, n)


KEYWORD = typer.Option(..., "--keyword", "-k")
SOURCE = typer.Option("naver:blog,naver:news", help="naver:{blog,news,cafe,kin,web} daum:{blog,cafe,web,video} youtube")
POS = typer.Option("noun", help="noun,verb,adjective,foreign,number")
STOP = typer.Option(None, help="불용어 파일 (한 줄에 하나)")
SYN = typer.Option(None, help="유의어 파일 (대표어,유의어,...)")
USER = typer.Option(None, help="사용자 사전 파일 (한 줄에 한 단어, 고유명사로 등록)")


@local.command("collect")
def local_collect(keyword: str = KEYWORD, source: str = SOURCE, limit: int = typer.Option(100, help="소스별 최대 문서 수"),
                  start: str = None, end: str = None, full_text: bool = typer.Option(False, help="원문 페이지 본문까지 수집"),
                  out: Path = typer.Option(Path("data/raw.jsonl"), "-o")):
    """공식 검색 API 로 문서 수집 → jsonl."""
    docs = _local_collect(keyword, source, limit, start, end, full_text)
    _write_jsonl(docs, out)
    typer.echo(f"{len(docs)}건 → {out}")


@local.command("refine")
def local_refine(raw: Path, pos: str = POS, stopwords: Path = STOP, synonyms: Path = SYN, user_words: Path = USER,
                 min_len: int = typer.Option(2, help="최소 단어 길이"), dedup: bool = True,
                 out: Path = typer.Option(Path("data/tokens.jsonl"), "-o")):
    """정제 + 형태소 분석 → jsonl (tokens 필드 추가)."""
    docs = _local_refine(_read_jsonl(raw), pos, stopwords, synonyms, user_words, min_len, dedup)
    _write_jsonl(docs, out)
    typer.echo(f"{len(docs)}건 → {out}")


@local.command("analyze")
def local_analyze(tokens: Path, kind: str = typer.Option("freq,tfidf,ngram,matrix"), top: int = 50, n: int = 2,
                  out: Path = typer.Option(Path("out/results.xlsx"), "-o")):
    """빈도 / TF-IDF / N-gram / 동시출현 매트릭스 → xlsx·csv."""
    tables = _local_analyze(_read_jsonl(tokens), _kinds(kind), top, n)
    typer.echo(f"저장: {write_tables(tables, out)}")


@local.command("run")
def local_run(keyword: str = KEYWORD, source: str = SOURCE, limit: int = 100, start: str = None, end: str = None,
              full_text: bool = False, pos: str = POS, stopwords: Path = STOP, synonyms: Path = SYN, user_words: Path = USER,
              min_len: int = 2, kind: str = "freq,tfidf,ngram,matrix", top: int = 50, n: int = 2,
              out: Path = typer.Option(None, "-o", help="기본: out/<키워드>.xlsx")):
    """수집 → 정제 → 분석 → 내보내기 한 번에."""
    docs = _local_collect(keyword, source, limit, start, end, full_text)
    token_docs = _local_refine(docs, pos, stopwords, synonyms, user_words, min_len, True)
    tables = _local_analyze(token_docs, _kinds(kind), top, n)
    from .local.pipeline import documents_table
    tables["documents"] = documents_table(token_docs)
    out = out or Path("out") / f"{keyword}.xlsx"
    typer.echo(f"{len(docs)}건 수집, {len(token_docs)}건 분석 → {write_tables(tables, out)}")
    if "freq" in tables:
        _print(tables["freq"], 15)


# ── web ─────────────────────────────────────────────────────────────────

@app.command()
def web(port: int = 8000, open_browser: bool = typer.Option(True, "--open/--no-open", help="브라우저 자동 열기")):
    """웹 화면 실행 (이 컴퓨터에서만 접속: 127.0.0.1)."""
    import threading
    import webbrowser

    import uvicorn
    url = f"http://127.0.0.1:{port}"
    if open_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    typer.echo(f"{url} (종료: Ctrl+C)")
    uvicorn.run("academic_crawler.web.app:app", host="127.0.0.1", port=port, log_level="warning")
