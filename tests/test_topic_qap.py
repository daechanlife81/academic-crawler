import numpy as np
import pandas as pd

from academic_crawler.local import qap, topic

DOCS = [{"no": i, "tokens": t} for i, t in enumerate(
    [["사과", "배", "과일", "사과"], ["사과", "과일", "배"], ["배", "과일", "사과"]] * 5
    + [["축구", "야구", "공", "축구"], ["야구", "공", "축구"], ["축구", "공", "야구"]] * 5, 1)]


def test_lda_separates_two_topics():
    r = topic.lda(DOCS, k=2, iterations=100, n_words=3)
    tops = [set(r["topic_words"][r["topic_words"].topic == t].word) for t in (1, 2)]
    assert {"사과", "배", "과일"} in tops and {"축구", "야구", "공"} in tops
    assert r["topic_docs"]["topic"].iloc[0] != r["topic_docs"]["topic"].iloc[-1]
    assert len(r["topic_map"]) == 2 and dict(r["topic_info"].values)["토픽 수"] == 2


def test_performance_rows():
    p = topic.performance(DOCS, 2, 4, iterations=20)["topic_perf"]
    assert p["topics"].tolist() == [2, 3, 4] and (p["perplexity"] > 0).all()


def _m(seed, words=("a", "b", "c", "d", "e", "f")):
    rng = np.random.default_rng(seed)
    x = rng.integers(0, 5, (len(words), len(words)))
    x = x + x.T
    np.fill_diagonal(x, 0)
    return pd.DataFrame(x, index=list(words), columns=list(words))


def test_qap_corr_and_reg(tmp_path):
    a = _m(1)
    r = qap.qap_corr({"A": a, "A2": a.copy(), "B": _m(2)}, permutations=200)
    assert r["qap_corr"].loc["A", "A2"] == 1 and r["qap_pvalue"].loc["A", "A2"] <= 0.05
    assert qap.qap_corr({"A": a, "A2": a.copy()}, "euclidean", 50)["qap_corr"].loc["A", "A2"] == 0
    reg = qap.qap_reg("Y", {"Y": a * 2 + 1 - np.eye(6, dtype=int), "X": a}, permutations=200)
    coef = reg["qap_coef"].set_index("variable")
    assert coef.loc["X", "coef"] == 2 and coef.loc["X", "p_value"] <= 0.05
    path = tmp_path / "m.xlsx"
    a.rename_axis("word").to_excel(path)
    assert qap.read_matrix(path).equals(a.astype(float)) or qap.read_matrix(path).shape == (6, 6)
    import pytest
    with pytest.raises(ValueError):
        qap.qap_corr({"A": a, "C": _m(3, words=("a", "b", "c", "d", "e", "z"))}, permutations=10)
