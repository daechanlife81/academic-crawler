"""TEXTOM 단어분석(빈도, TF-IDF, N-gram)과 1-mode 매트릭스(문서 단위 동시출현)."""

from collections import Counter
from itertools import combinations

import numpy as np
import pandas as pd


def freq(token_docs: list[list[str]]) -> pd.DataFrame:
    counts = Counter(t for doc in token_docs for t in doc)
    df = pd.DataFrame(counts.most_common(), columns=["word", "freq"])
    df["percent"] = df["freq"] / df["freq"].sum() * 100
    df["cum_percent"] = df["percent"].cumsum()
    return df


def tfidf(token_docs: list[list[str]]) -> pd.DataFrame:
    """TEXTOM TF-IDF: IDF = ln(N / DF) (N = 단어가 있는 문서 수), TF-IDF = 전체 빈도 × IDF. 평활하지 않는다."""
    docs = [d for d in token_docs if d]
    tf, df = Counter(t for d in docs for t in d), Counter(t for d in docs for t in set(d))
    out = pd.DataFrame({"word": list(tf), "tf": list(tf.values()), "df": [df[w] for w in tf]})
    out["idf"] = np.log(len(docs) / out["df"])
    out["tfidf"] = out["tf"] * out["idf"]
    return out[["word", "tfidf", "df", "idf"]].sort_values("tfidf", ascending=False, kind="stable", ignore_index=True)


def ngram(token_docs: list[list[str]], n: int = 2) -> pd.DataFrame:
    counts = Counter(" ".join(doc[i:i + n]) for doc in token_docs for i in range(len(doc) - n + 1))
    return pd.DataFrame(counts.most_common(), columns=["ngram", "freq"])


def matrix(token_docs: list[list[str]], top: int = 50, words: list[str] | None = None) -> pd.DataFrame:
    """words 를 주면 그 단어(TEXTOM '단어 선택하기')로, 아니면 빈도 상위 top 단어로 만든다."""
    words = list(dict.fromkeys(words)) if words else freq(token_docs)["word"].head(top).tolist()
    index = {w: i for i, w in enumerate(words)}
    m = np.zeros((len(words), len(words)), dtype=int)
    for doc in token_docs:
        for a, b in combinations(sorted({index[t] for t in doc if t in index}), 2):
            m[a, b] += 1
            m[b, a] += 1
    return pd.DataFrame(m, index=pd.Index(words, name="word"), columns=words)


def _binary(token_docs: list[list[str]], words: list[str]) -> np.ndarray:
    """문서 × 단어 0/1 행렬."""
    index = {w: i for i, w in enumerate(words)}
    x = np.zeros((len(token_docs), len(words)))
    for r, doc in enumerate(token_docs):
        for t in set(doc):
            if t in index:
                x[r, index[t]] = 1
    return x


def matrix2(token_docs: list[list[str]], rows: list[str], cols: list[str]) -> pd.DataFrame:
    """2-mode 매트릭스: 행 단어 × 열 단어, 둘 다 나온 문서 수 (TEXTOM 매트릭스 2-Mode)."""
    rows, cols = list(dict.fromkeys(rows)), list(dict.fromkeys(cols))
    m = (_binary(token_docs, rows).T @ _binary(token_docs, cols)).astype(int)
    return pd.DataFrame(m, index=pd.Index(rows, name="word"), columns=cols)


COEFS = ("pearson", "euclidean", "cosine", "jaccard")


def similarity(token_docs: list[list[str]], words: list[str], kind: str = "cosine") -> pd.DataFrame:
    """선택 단어 사이 계수 (TEXTOM 매트릭스 결과의 상관·유클리디언·코사인·자카드). 문서 출현(0/1) 기준."""
    if kind not in COEFS:
        raise ValueError(f"계수는 {', '.join(COEFS)} 중 하나")
    words = list(dict.fromkeys(words))
    x = _binary(token_docs, words)
    co, df = x.T @ x, x.sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        if kind == "pearson":
            m = np.corrcoef(x.T) if len(x) > 1 else np.eye(len(words))
        elif kind == "cosine":
            m = co / np.sqrt(np.outer(df, df))
        elif kind == "jaccard":
            m = co / (df[:, None] + df[None, :] - co)
        else:
            m = np.sqrt(np.maximum(df[:, None] + df[None, :] - 2 * co, 0))
    m = np.nan_to_num(m).round(4)
    np.fill_diagonal(m, 0)  # TEXTOM 계수 표는 대각선을 0 으로 둔다
    return pd.DataFrame(m, index=pd.Index(words, name="word"), columns=words)


def similarity2(token_docs: list[list[str]], rows: list[str], cols: list[str], kind: str = "cosine") -> pd.DataFrame:
    """2-mode 계수: 행단어 × 열단어 (TEXTOM 2-Mode 결과의 계수 표)."""
    rows, cols = list(dict.fromkeys(rows)), list(dict.fromkeys(cols))
    return similarity(token_docs, [*rows, *cols], kind).loc[rows, cols]


def edgelist(m: pd.DataFrame) -> pd.DataFrame:
    """대칭 매트릭스 → 엣지리스트 (위 삼각, 0 제외, 가중치 내림차순)."""
    words = list(m.index)
    rows = [(words[i], words[j], m.iat[i, j]) for i in range(len(words)) for j in range(i + 1, len(words)) if m.iat[i, j]]
    return pd.DataFrame(rows, columns=["source", "target", "weight"]).sort_values("weight", ascending=False, ignore_index=True)


UNITS = {"D": "일", "W": "주", "M": "월", "Y": "년"}
# TEXTOM 채널 표기: 포털(세부채널)
PORTALS = {"naver": "네이버", "daum": "다음", "google": "구글", "kci": "KCI", "bigkinds": "빅카인즈", "openalex": "OpenAlex"}
SECTIONS = {"blog": "블로그", "news": "뉴스", "cafe": "카페", "kin": "지식IN", "web": "웹문서", "video": "동영상",
            "facebook": "페이스북", "article": "논문", "work": "학술자료"}


def channel_label(source: str) -> str:
    """naver:blog → 네이버(블로그), youtube → YouTube. 모르는 채널(업로드 데이터 등)은 값 그대로."""
    if source == "youtube":
        return "YouTube"
    portal, _, section = source.partition(":")
    return f"{PORTALS[portal]}({SECTIONS.get(section, section)})" if portal in PORTALS and section else source


def linear_trend(y: np.ndarray) -> dict:
    """선형 추세선 y = ax + b (x = 1, 2, …, 최소제곱)의 수식·R²·값. 값이 하나뿐이거나 모두 같으면 R² 은 None."""
    y = np.asarray(y, dtype=float)
    x = np.arange(1, len(y) + 1)
    a, b = np.polyfit(x, y, 1) if len(y) > 1 else (0.0, y[0])
    fit = a * x + b
    ss = ((y - y.mean()) ** 2).sum()
    a4, b4 = round(float(a), 4) + 0.0, round(float(b), 4) + 0.0  # + 0.0: -0.0 이 '- 0.0000' 으로 찍히지 않게
    return {"equation": f"y = {a4:.4f}x {'-' if b4 < 0 else '+'} {abs(b4):.4f}",
            "r2": round(float(1 - ((y - fit) ** 2).sum() / ss), 4) if ss else None,
            "values": [round(float(v), 4) for v in fit]}


def series(docs: list[dict], unit: str = "M", words: list[str] | None = None, trend: bool = False) -> pd.DataFrame:
    """시계열 (TEXTOM): '날짜'(기간) + 채널별 수집량, 또는 words 의 단어빈도. 날짜가 없는 문서는 뺀다.
    첫 기간부터 마지막 기간까지 문서가 없는 기간도 0 으로 채운다.
    trend=True 면 계열마다 선형 추세선을 attrs['trend'] = {계열: {equation, r2, values}} 에 둔다 (표 열은 그대로)."""
    if unit not in UNITS:
        raise ValueError(f"기간단위는 {', '.join(UNITS)} 중 하나")
    dates = pd.to_datetime(pd.Series([d.get("date") or None for d in docs], dtype="object"), errors="coerce")
    keep = dates.notna().to_numpy()
    if not keep.any():
        raise ValueError("날짜가 있는 문서가 없습니다. 시계열은 날짜가 있는 데이터(포털/채널 수집)에서만 됩니다.")
    kept = [d for d, k in zip(docs, keep) if k]
    if words:
        words = list(dict.fromkeys(words))
        df = pd.DataFrame([[c.get(w, 0) for w in words] for c in (Counter(d["tokens"]) for d in kept)], columns=words)
    else:  # 채널마다 한 열, 문서가 많은 채널부터
        labels = [channel_label(d.get("source", "")) for d in kept]
        df = pd.get_dummies(pd.Series(labels), dtype=int)[[c for c, _ in Counter(labels).most_common()]]
    df = df.groupby(dates[keep].dt.to_period(unit).to_numpy()).sum()
    df = df.reindex(pd.period_range(df.index.min(), df.index.max(), freq=unit), fill_value=0)
    out = df.reset_index(names="날짜")
    out["날짜"] = out["날짜"].astype(str)
    if trend:
        out.attrs["trend"] = {c: linear_trend(out[c]) for c in df.columns}
    return out
