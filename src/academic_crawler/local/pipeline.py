"""CLI 와 웹이 같이 쓰는 로컬 분석 단계: 표 파일 읽기, 분석 표 만들기."""

from pathlib import Path

import pandas as pd

from . import analyze

KINDS = ("freq", "tfidf", "ngram", "matrix")  # 기본 분석
EXTRA_KINDS = ("edgelist", "similarity", "matrix2", "series")  # 단어를 고르거나 날짜가 있어야 하는 분석
ALL_KINDS = KINDS + EXTRA_KINDS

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


def analyze_tables(token_docs: list[dict], kinds=KINDS, top: int = 50, n: int = 2, words: list[str] | None = None,
                   rows: list[str] | None = None, cols: list[str] | None = None, coef: str = "cosine",
                   unit: str = "M", trend: bool = False) -> dict[str, pd.DataFrame]:
    """words: 매트릭스·계수·시계열 단어, rows/cols: 2-mode 행·열 단어, coef: 계수 종류, unit: 시계열 기간단위."""
    tokens = [d["tokens"] for d in token_docs]
    selected = lambda: words or analyze.freq(tokens)["word"].head(top).tolist()  # noqa: E731
    fns = {"freq": lambda: analyze.freq(tokens), "tfidf": lambda: analyze.tfidf(tokens),
           "ngram": lambda: analyze.ngram(tokens, n), "matrix": lambda: analyze.matrix(tokens, top, words),
           "edgelist": lambda: analyze.edgelist(analyze.matrix(tokens, top, words)),
           "similarity": lambda: analyze.similarity(tokens, selected(), coef),
           "matrix2": lambda: analyze.matrix2(tokens, rows or selected(), cols or selected()),
           "series": lambda: analyze.series(token_docs, unit, words, trend)}
    return {k: fns[k]() for k in kinds}


def documents_table(token_docs: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(token_docs).assign(tokens=lambda d: d["tokens"].str.join(" ")).drop(columns="text")


NETWORK_KINDS = ("attr", "centrality", "ego", "shortest", "concor", "cluster")


def network_tables(token_docs: list[dict], kinds=NETWORK_KINDS, top: int = 30, words: list[str] | None = None,
                   ego: str | None = None, source: str | None = None, target: str | None = None, blocks: int = 4,
                   method: str = "louvain") -> dict[str, pd.DataFrame]:
    """[매트릭스] 1-mode 선택 단어(없으면 빈도 상위 top)로 네트워크 분석 표를 만든다. 매트릭스도 함께 돌려준다."""
    from . import network
    if bad := set(kinds) - set(NETWORK_KINDS):
        raise ValueError(f"알 수 없는 네트워크 분석: {', '.join(bad)} (가능: {', '.join(NETWORK_KINDS)})")
    m = analyze.matrix([d["tokens"] for d in token_docs], top, words)
    out = {"matrix": m}
    if "attr" in kinds:
        out["attr"] = network.attributes(m)
    if "centrality" in kinds:
        out["centrality"] = network.centrality(m)
    if "ego" in kinds:
        out.update(network.ego(m, ego or str(m.index[0])))
    if "shortest" in kinds:
        if not (source and target):
            raise ValueError("최단경로는 시작단어와 도착단어가 필요합니다.")
        out.update(network.shortest(m, source, target))
    if "concor" in kinds:
        out["concor"] = network.concor(m, blocks)
    if "cluster" in kinds:
        df, q = network.cluster(m, method)
        out["cluster"] = df
        out["cluster_info"] = pd.DataFrame([("분석모델", network.METHODS[method]), ("군집 수", int(df["cluster"].max())),
                                            ("모듈성", q)], columns=["metric", "value"], dtype=object)
    return out
