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
