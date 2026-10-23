"""토픽 분석 (TEXTOM 토픽 분석): LDA 토픽모델링 · 최적 토픽 성능(Perplexity·Coherence)."""

import math

import numpy as np
import pandas as pd
from sklearn.decomposition import LatentDirichletAllocation
from sklearn.feature_extraction.text import CountVectorizer
from sklearn.manifold import MDS

# TEXTOM 기본값
DEFAULTS = {"k": 10, "alpha": 0.5, "beta": 0.01, "iterations": 50, "n_words": 30}


def _fit(tokens: list[list[str]], k: int, alpha: float, beta: float, iterations: int, random: bool):
    docs = [t for t in tokens if t]
    if len(docs) < 2:
        raise ValueError("토픽 분석에는 단어가 있는 문서가 2건 이상 필요합니다.")
    vec = CountVectorizer(analyzer=lambda d: d)
    x = vec.fit_transform(docs)
    if not 2 <= k <= min(100, x.shape[1]):
        raise ValueError(f"토픽 수는 2 ~ {min(100, x.shape[1])} 사이여야 합니다.")
    model = LatentDirichletAllocation(n_components=k, doc_topic_prior=alpha, topic_word_prior=beta, max_iter=iterations,
                                      learning_method="batch", random_state=None if random else 0)
    theta = model.fit_transform(x)
    return model, vec, x, theta


def umass(topic_words: list[list[str]], x, vocab: dict[str, int]) -> float:
    """UMass coherence: 토픽 상위 단어 쌍마다 log((함께 나온 문서 수 + 1) / 앞 단어 문서 수) 의 평균.
    # ponytail: gensim c_v 대신 직접 계산한 UMass. 값은 0 에 가까울수록(덜 음수일수록) 일관성이 높다
    """
    b = (x > 0).astype(np.int32).tocsc()
    scores = []
    for words in topic_words:
        idx = [vocab[w] for w in words if w in vocab]
        cols = b[:, idx]
        co = (cols.T @ cols).toarray()
        s = [math.log((co[i, j] + 1) / co[j, j]) for i in range(1, len(idx)) for j in range(i) if co[j, j]]
        scores.append(np.mean(s) if s else 0.0)
    return float(np.mean(scores))


def _js(p: np.ndarray, q: np.ndarray) -> float:
    m = (p + q) / 2
    kl = lambda a, b: float(np.sum(np.where(a > 0, a * np.log(a / b), 0)))  # noqa: E731
    return math.sqrt(max((kl(p, m) + kl(q, m)) / 2, 0))


def lda(token_docs: list[dict], k: int = 10, alpha: float = 0.5, beta: float = 0.01, iterations: int = 50,
        n_words: int = 30, random: bool = False) -> dict[str, pd.DataFrame]:
    """토픽 단어 · 토픽 문서 · 토픽 지도(LDAvis 처럼 토픽-단어 분포의 Jensen-Shannon 거리를 MDS 로 2차원에 놓음)."""
    keep = [d for d in token_docs if d["tokens"]]
    model, vec, x, theta = _fit([d["tokens"] for d in keep], k, alpha, beta, iterations, random)
    vocab = vec.get_feature_names_out()
    phi = model.components_ / model.components_.sum(axis=1, keepdims=True)
    words = pd.DataFrame([(t + 1, r + 1, vocab[i], round(float(phi[t, i]), 5))
                          for t in range(k) for r, i in enumerate(np.argsort(-phi[t])[:n_words])],
                         columns=["topic", "rank", "word", "weight"])
    top = theta.argmax(axis=1)
    docs = pd.DataFrame({"no": [d.get("no", i + 1) for i, d in enumerate(keep)], "topic": top + 1,
                         "weight": theta.max(axis=1).round(4), "title": [d.get("title", "") for d in keep],
                         "tokens": [" ".join(d["tokens"][:40]) for d in keep]})
    dist = np.array([[_js(phi[a], phi[b]) for b in range(k)] for a in range(k)])
    xy = MDS(n_components=2, metric="precomputed", init="classical_mds", random_state=0).fit_transform(dist)
    share = theta.sum(axis=0) / theta.sum()
    topmap = pd.DataFrame({"topic": range(1, k + 1), "x": xy[:, 0].round(4), "y": xy[:, 1].round(4),
                           "share": (share * 100).round(2), "docs": np.bincount(top, minlength=k),
                           "top_words": [", ".join(words[words.topic == t + 1].word.head(5)) for t in range(k)]})
    info = pd.DataFrame([("토픽 수", k), ("Alpha", alpha), ("Beta", beta), ("Iterations", iterations),
                         ("문서 수", len(keep)), ("단어 수", len(vocab)), ("Perplexity", round(float(model.perplexity(x)), 3)),
                         ("Coherence (UMass)", round(umass([words[words.topic == t + 1].word.head(10).tolist() for t in range(k)], x,
                                                          vec.vocabulary_), 4))], columns=["metric", "value"], dtype=object)
    return {"topic_words": words, "topic_docs": docs, "topic_map": topmap, "topic_info": info}


def performance(token_docs: list[dict], k_min: int = 2, k_max: int = 10, alpha: float = 0.5, beta: float = 0.01,
                iterations: int = 50, n_words: int = 10, random: bool = False, progress=None) -> dict[str, pd.DataFrame]:
    """토픽 수 k_min~k_max 마다 Perplexity(낮을수록 좋음)·Coherence(높을수록 좋음)를 계산한다."""
    if not 2 <= k_min <= k_max <= 50:
        raise ValueError("토픽 수 범위는 2 ~ 50 사이로 주세요.")
    tokens = [d["tokens"] for d in token_docs]
    rows = []
    for k in range(k_min, k_max + 1):
        if progress:
            progress(f"토픽 수 {k} 계산 중 ({k - k_min + 1}/{k_max - k_min + 1})")
        model, vec, x, _ = _fit(tokens, k, alpha, beta, iterations, random)
        vocab = vec.get_feature_names_out()
        tw = [[vocab[i] for i in np.argsort(-model.components_[t])[:n_words]] for t in range(k)]
        rows.append((k, round(float(model.perplexity(x)), 3), round(umass(tw, x, vec.vocabulary_), 4)))
    return {"topic_perf": pd.DataFrame(rows, columns=["topics", "perplexity", "coherence"])}
