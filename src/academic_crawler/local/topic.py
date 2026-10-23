"""토픽 분석 (TEXTOM 토픽 분석): LDA 토픽모델링 · 최적 토픽 성능(Perplexity·Coherence) · LDAvis."""

import json
import math

import numpy as np
import pandas as pd
from sklearn.decomposition import LatentDirichletAllocation
from sklearn.feature_extraction.text import CountVectorizer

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


def _scores(model, vec, x, n_words: int) -> tuple[float, float]:
    """TEXTOM 척도: Perplexity Score = -log(perplexity) (단어당 로그 우도, 음수), Coherence Score = 토픽 상위 n_words 의 UMass."""
    vocab = vec.get_feature_names_out()
    tw = [[vocab[i] for i in np.argsort(-c, kind="stable")[:n_words]] for c in model.components_]
    return -math.log(model.perplexity(x)), umass(tw, x, vec.vocabulary_)


def _pcoa(phi: np.ndarray) -> np.ndarray:
    """토픽 사이 Jensen-Shannon divergence 를 고전 MDS(PCoA)로 2차원에 놓는다 (pyLDAvis js_PCoA)."""
    k = len(phi)
    d = np.zeros((k, k))
    for a in range(k):
        for b in range(a + 1, k):
            m = (phi[a] + phi[b]) / 2
            d[a, b] = d[b, a] = (np.sum(phi[a] * np.log(phi[a] / m)) + np.sum(phi[b] * np.log(phi[b] / m))) / 2
    h = np.eye(k) - 1 / k
    vals, vecs = np.linalg.eigh(-h @ d ** 2 @ h / 2)
    top = np.argsort(vals)[::-1][:2]
    vals = vals[top]
    vals[np.isclose(vals, 0) | (vals < 0)] = 0
    return vecs[:, top] * np.sqrt(vals)


def ldavis(phi: np.ndarray, theta: np.ndarray, doc_len: np.ndarray, vocab, topic_order: list[int], R: int = 30,
           lambda_step: float = 0.01) -> dict:
    """pyLDAvis 3.4 prepare() 와 같은 계산으로 LDAvis JS(ldavis.v3.0.0.js) 입력을 만든다.
    phi(토픽×단어)·theta(문서×토픽)는 토큰 비중이 큰 토픽부터 정렬해서 준다. topic_order 는 원래 토픽 번호(1부터)."""
    vocab = np.asarray(vocab, dtype=object)
    topic_freq = theta.T @ doc_len
    prop = topic_freq / topic_freq.sum()
    ttf = phi * topic_freq[:, None]  # 토픽 안 단어 빈도 (빨간 막대)
    tf = ttf.sum(axis=0)  # 전체 단어 빈도 (파란 막대)
    term_prop = tf / tf.sum()
    R = min(R, len(vocab))
    # 토픽을 고르지 않았을 때: saliency 상위 R 단어
    tgt = phi / phi.sum(axis=0)
    saliency = term_prop * (tgt * np.log(tgt / prop[:, None])).sum(axis=0)
    ix = list(np.argsort(-saliency, kind="stable")[:R])
    rows = [(vocab[i], float(np.floor(tf[i])), float(np.floor(tf[i])), "Default", float(R - r), float(R - r)) for r, i in enumerate(ix)]
    # 토픽마다 λ = 0, 0.01, …, 1 의 관련도(λ·log φ + (1-λ)·log lift) 상위 R 단어를 처음 나온 순서로 모은다
    log_ttd, log_lift = np.log(phi), np.log(phi / term_prop)
    tops = []
    for lam in np.arange(0, 1 + lambda_step, lambda_step):
        rel = lam * log_ttd + (1 - lam) * log_lift
        idx = np.argpartition(-rel, R - 1, axis=1)[:, :R]
        tops.append(np.take_along_axis(idx, np.argsort(-np.take_along_axis(rel, idx, axis=1), axis=1, kind="stable"), axis=1))
    tops = np.stack(tops, axis=1)
    for k in range(len(phi)):
        seq = tops[k].ravel()
        for i in seq[np.sort(np.unique(seq, return_index=True)[1])]:
            ix.append(i)
            rows.append((vocab[i], float(ttf[k, i]), float(tf[i]), f"Topic{k + 1}", round(float(log_ttd[k, i]), 4),
                         round(float(log_lift[k, i]), 4)))
    tinfo = dict(zip(("Term", "Freq", "Total", "Category", "logprob", "loglift"), map(list, zip(*rows))))
    # 단어에 마우스를 올리면 원 크기로 보여 줄 토픽별 비중 (토큰 0.5 이상만)
    tok = sorted(((int(i), k + 1, float(np.round(ttf[k, i]) / tf[i]), vocab[i]) for i in np.unique(ix)
                  for k in range(len(phi)) if ttf[k, i] >= 0.5), key=lambda r: (r[3], r[1]))
    xy = _pcoa(phi)
    return {"mdsDat": {"x": xy[:, 0].tolist(), "y": xy[:, 1].tolist(), "topics": list(range(1, len(phi) + 1)),
                       "cluster": [1] * len(phi), "Freq": (prop * 100).tolist()},
            "tinfo": tinfo,
            "token.table": dict(zip(("TermID", "Topic", "Freq", "Term"), map(list, zip(*tok)))),
            "R": R, "lambda.step": lambda_step, "plot.opts": {"xlab": "PC1", "ylab": "PC2"}, "topic.order": topic_order}


LDAVIS_HTML = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>LDAVis</title>
<script src="https://cdn.jsdelivr.net/npm/d3@5.16.0/dist/d3.min.js"></script>
<script src="https://cdn.jsdelivr.net/gh/bmabey/pyLDAvis@3.4.1/pyLDAvis/js/ldavis.v3.0.0.js"></script>
<style>body{margin:0;background:#fff}path{fill:none;stroke:none}.xaxis .tick.major{fill:black;stroke:black;stroke-width:0.1;opacity:0.7}
.slideraxis{fill:black;stroke:black;stroke-width:0.4;opacity:1}text{font-family:sans-serif;font-size:11px}</style></head>
<body><div id="ldavis"></div>
<script>new LDAvis("#ldavis", __DATA__);</script>
</body></html>
"""


def ldavis_html(data: dict) -> str:
    """LDAvis 단독 HTML. pyLDAvis 3.4 와 같은 d3@5 · ldavis.v3.0.0.js 를 jsDelivr 에서 받는다 (CSS 는 안에 넣음)."""
    return LDAVIS_HTML.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))


def lda(token_docs: list[dict], k: int = 10, alpha: float = 0.5, beta: float = 0.01, iterations: int = 50,
        n_words: int = 30, random: bool = False) -> dict:
    """TEXTOM 표: 토픽 단어(토픽마다 상위 n_words, 확률 3자리) · 토픽 문서(정제 단어 전체 · 가장 큰 토픽 · 확률)
    · 토픽 정보, 그리고 LDAvis 데이터('ldavis', 표 아님). 토픽 번호는 LDAvis 처럼 토큰 비중이 큰 토픽부터 1, 2, …"""
    keep = [d for d in token_docs if d["tokens"]]
    model, vec, x, theta = _fit([d["tokens"] for d in keep], k, alpha, beta, iterations, random)
    vocab = vec.get_feature_names_out()
    doc_len = np.asarray(x.sum(axis=1)).ravel()
    order = np.argsort(-(theta.T @ doc_len), kind="stable")
    phi = model.components_[order] / model.components_[order].sum(axis=1, keepdims=True)
    theta = theta[:, order]
    words = pd.DataFrame([(t + 1, vocab[i], round(float(phi[t, i]), 3))
                          for t in range(k) for i in np.argsort(-phi[t], kind="stable")[:n_words]],
                         columns=["토픽 구분", "토픽 포함단어", "토픽 포함확률"])
    docs = pd.DataFrame({"원문": [" ".join(d["tokens"]) for d in keep], "토픽 구분": theta.argmax(axis=1) + 1,
                         "토픽 포함확률": theta.max(axis=1).round(7)})
    perplexity, coherence = _scores(model, vec, x, n_words)
    info = pd.DataFrame([("토픽 수", k), ("Alpha", alpha), ("Beta", beta), ("Iterations", iterations), ("토픽 단어 수", n_words),
                         ("문서 수", len(keep)), ("단어 수", len(vocab)), ("Perplexity Score", perplexity),
                         ("Coherence Score", coherence)], columns=["구분", "값"], dtype=object)
    return {"topic_words": words, "topic_docs": docs, "topic_info": info,
            "ldavis": ldavis(phi, theta, doc_len, vocab, [int(t) + 1 for t in order])}


def performance(token_docs: list[dict], k: int = 10, alpha: float = 0.5, beta: float = 0.01, iterations: int = 50,
                n_words: int = 30, random: bool = False, progress=None, k_min: int = 2) -> dict[str, pd.DataFrame]:
    """최적 토픽 성능 (TEXTOM): 토픽 수 k_min(2) ~ k 마다 LDA 를 학습해 Perplexity Score·Coherence Score 를 구한다."""
    if not 2 <= k_min <= k <= 50:
        raise ValueError("토픽 수 범위는 2 ~ 50 사이로 주세요.")
    tokens = [d["tokens"] for d in token_docs]
    rows = []
    for n in range(k_min, k + 1):
        if progress:
            progress(f"토픽 수 {n} 계산 중 ({n - k_min + 1}/{k - k_min + 1})")
        model, vec, x, _ = _fit(tokens, n, alpha, beta, iterations, random)
        rows.append((n, *_scores(model, vec, x, n_words)))
    return {"topic_perf": pd.DataFrame(rows, columns=["토픽 수", "Perplexity Score", "Coherence Score"])}
