"""CLI 와 웹이 같이 쓰는 로컬 분석 단계: 표 파일 읽기, 분석 표 만들기."""

from pathlib import Path

import pandas as pd

from . import analyze

KINDS = ("freq", "tfidf", "ngram", "matrix")

# TEXTOM '정제 데이터 다운로드' xlsx 컬럼
TEXTOM_COLUMNS = {"title": "제목", "content": "본문", "url": "url", "date": "시작 날짜"}


def read_table(path: Path, title_col: str | None = None, content_col: str | None = None) -> list[dict]:
    """xlsx/csv → docs. 컬럼을 안 주면 TEXTOM 형식(제목/본문)이나 title/content 를 찾는다."""
    path = Path(path)
    df = pd.read_csv(path, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path)
    df = df.fillna("")
    cols = set(df.columns)
    if content_col is None:
        if {"제목", "본문"} <= cols:
            title_col, content_col = "제목", "본문"
        elif "content" in cols:
            title_col, content_col = ("title" if "title" in cols else None), "content"
        else:
            raise ValueError(f"본문 컬럼을 지정하세요. 컬럼: {', '.join(map(str, df.columns))}")
    for c in (title_col, content_col):
        if c and c not in cols:
            raise ValueError(f"컬럼 '{c}' 이 없습니다. 컬럼: {', '.join(map(str, df.columns))}")
    source = (df["채널"].astype(str) + ":" + df["세부채널"].astype(str)) if {"채널", "세부채널"} <= cols else "upload"
    # TEXTOM xlsx 의 '시작 날짜'는 수집 기간 시작일이라 문서 날짜로 쓰지 않는다
    date_col = next((c for c in ("date", "날짜", "작성일") if c in cols), None)
    out = pd.DataFrame({
        "source": source,
        "title": df[title_col].astype(str) if title_col else "",
        "content": df[content_col].astype(str),
        "url": df["url"].astype(str) if "url" in cols else "",
        "date": pd.to_datetime(df[date_col], errors="coerce").dt.strftime("%Y-%m-%d").fillna("") if date_col else "",
    })
    if "정제데이터" in cols:  # TEXTOM 정제 결과(공백으로 나눈 단어)
        out["refined"] = df["정제데이터"].astype(str)
    return out.to_dict("records")


def columns_of(path: Path) -> list[str]:
    path = Path(path)
    df = pd.read_csv(path, nrows=0, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path, nrows=0)
    return [str(c) for c in df.columns]


def analyze_tables(token_docs: list[dict], kinds=KINDS, top: int = 50, n: int = 2,
                   words: list[str] | None = None) -> dict[str, pd.DataFrame]:
    tokens = [d["tokens"] for d in token_docs]
    fns = {"freq": lambda: analyze.freq(tokens), "tfidf": lambda: analyze.tfidf(tokens),
           "ngram": lambda: analyze.ngram(tokens, n), "matrix": lambda: analyze.matrix(tokens, top, words)}
    return {k: fns[k]() for k in kinds}


def documents_table(token_docs: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(token_docs).assign(tokens=lambda d: d["tokens"].str.join(" ")).drop(columns="text")
