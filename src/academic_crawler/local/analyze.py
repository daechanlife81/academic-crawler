"""TEXTOM 단어분석(빈도, TF-IDF, N-gram)과 1-mode 매트릭스(문서 단위 동시출현)."""

from collections import Counter
from itertools import combinations

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer


def freq(token_docs: list[list[str]]) -> pd.DataFrame:
    counts = Counter(t for doc in token_docs for t in doc)
    df = pd.DataFrame(counts.most_common(), columns=["word", "freq"])
    df["percent"] = df["freq"] / df["freq"].sum() * 100
    df["cum_percent"] = df["percent"].cumsum()
    return df


def tfidf(token_docs: list[list[str]]) -> pd.DataFrame:
    vec = TfidfVectorizer(analyzer=lambda doc: doc, norm=None)
    x = vec.fit_transform(token_docs)
    return pd.DataFrame({
        "word": vec.get_feature_names_out(),
        "tfidf": np.asarray(x.sum(axis=0)).ravel(),
        "df": np.asarray((x > 0).sum(axis=0)).ravel(),
        "idf": vec.idf_,
    }).sort_values("tfidf", ascending=False, ignore_index=True)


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
    return pd.DataFrame(np.nan_to_num(m).round(4), index=pd.Index(words, name="word"), columns=words)


def edgelist(m: pd.DataFrame) -> pd.DataFrame:
    """대칭 매트릭스 → 엣지리스트 (위 삼각, 0 제외, 가중치 내림차순)."""
    words = list(m.index)
    rows = [(words[i], words[j], m.iat[i, j]) for i in range(len(words)) for j in range(i + 1, len(words)) if m.iat[i, j]]
    return pd.DataFrame(rows, columns=["source", "target", "weight"]).sort_values("weight", ascending=False, ignore_index=True)


UNITS = {"D": "일", "W": "주", "M": "월", "Y": "년"}


def series(docs: list[dict], unit: str = "M", words: list[str] | None = None, trend: bool = False) -> pd.DataFrame:
    """시계열: 기간(일/주/월/년)별 수집량, 또는 words 의 단어빈도. 날짜가 없는 문서는 뺀다.
    trend=True 면 열마다 선형 추세선(최소제곱) 값을 '<열>_추세' 로 붙인다."""
    if unit not in UNITS:
        raise ValueError(f"기간단위는 {', '.join(UNITS)} 중 하나")
    dates = pd.to_datetime(pd.Series([d.get("date") or None for d in docs], dtype="object"), errors="coerce")
    keep = dates.notna().to_numpy()
    if not keep.any():
        raise ValueError("날짜가 있는 문서가 없습니다. 시계열은 날짜가 있는 데이터(포털/채널 수집)에서만 됩니다.")
    periods = dates[keep].dt.to_period(unit)
    if words:
        counts = [Counter(t for t in d["tokens"] if t in words) for d, k in zip(docs, keep) if k]
        df = pd.DataFrame([[c.get(w, 0) for w in words] for c in counts], columns=words)
    else:
        df = pd.DataFrame({"count": np.ones(int(keep.sum()), dtype=int)})
    df = df.groupby(periods.to_numpy()).sum()
    df = df.reindex(pd.period_range(df.index.min(), df.index.max(), freq=unit), fill_value=0)
    out = df.reset_index(names="period")
    out["period"] = out["period"].astype(str)
    if trend:
        x = np.arange(len(out))
        for c in df.columns:
            fit = np.polyfit(x, out[c], 1) if len(out) > 1 else (0, out[c].iloc[0])
            out[f"{c}_추세"] = np.round(np.polyval(fit, x), 3)
    return out
