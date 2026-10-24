import math

import numpy as np
import pandas as pd
import pytest

from academic_crawler.local import qap, topic

DOCS = [{"no": i, "tokens": t} for i, t in enumerate(
    [["사과", "배", "과일", "사과"], ["사과", "과일", "배"], ["배", "과일", "사과"]] * 5
    + [["축구", "야구", "공", "축구"], ["야구", "공", "축구"], ["축구", "공", "야구"]] * 5, 1)]


def test_lda_separates_two_topics_textom_tables():
    r = topic.lda(DOCS, k=2, iterations=100, n_words=3)
    w, d = r["topic_words"], r["topic_docs"]
    assert list(w.columns) == ["토픽 구분", "토픽 포함단어", "토픽 포함확률"] and len(w) == 2 * 3  # 토픽마다 n_words 행
    tops = [set(w[w["토픽 구분"] == t]["토픽 포함단어"]) for t in (1, 2)]
    assert {"사과", "배", "과일"} in tops and {"축구", "야구", "공"} in tops
    assert (w["토픽 포함확률"] == w["토픽 포함확률"].round(3)).all()
    assert list(d.columns) == ["원문", "토픽 구분", "토픽 포함확률"] and len(d) == len(DOCS)
    assert d["원문"].iloc[0] == "사과 배 과일 사과"  # 정제 단어 전체
    assert d["토픽 구분"].iloc[0] != d["토픽 구분"].iloc[-1]
    assert dict(r["topic_info"].values)["토픽 수"] == 2


def test_ldavis_payload_for_ldavis_js():
    vis = topic.lda(DOCS, k=3, iterations=50, n_words=3)["ldavis"]
    assert set(vis) == {"mdsDat", "tinfo", "token.table", "R", "lambda.step", "plot.opts", "topic.order"}
    assert set(vis["mdsDat"]) == {"x", "y", "topics", "cluster", "Freq"} and vis["mdsDat"]["topics"] == [1, 2, 3]
    assert sum(vis["mdsDat"]["Freq"]) == pytest.approx(100)
    assert vis["mdsDat"]["Freq"] == sorted(vis["mdsDat"]["Freq"], reverse=True)  # 토픽 1 이 가장 크다 (표 번호와 같음)
    assert set(vis["tinfo"]) == {"Term", "Freq", "Total", "Category", "logprob", "loglift"}
    assert {"Default", "Topic1", "Topic2", "Topic3"} == set(vis["tinfo"]["Category"])
    assert set(vis["token.table"]) == {"TermID", "Topic", "Freq", "Term"}
    assert vis["R"] == 6 and vis["lambda.step"] == 0.01 and vis["plot.opts"] == {"xlab": "PC1", "ylab": "PC2"}
    assert sorted(vis["topic.order"]) == [1, 2, 3]
    html = topic.ldavis_html(vis)
    assert "d3@5.16.0/dist/d3.min.js" in html and "pyLDAvis@3.4.1/pyLDAvis/js/ldavis.v3.0.0.js" in html
    assert 'new LDAvis("#ldavis", {' in html


def test_performance_rows_textom_scale():
    p = topic.performance(DOCS, 4, iterations=20, n_words=3)["topic_perf"]  # 토픽 수 4 → 2, 3, 4
    assert list(p.columns) == ["토픽 수", "Perplexity Score", "Coherence Score"]
    assert p["토픽 수"].tolist() == [2, 3, 4] and (p["Perplexity Score"] < 0).all()
    model, vec, x, _ = topic._fit([d["tokens"] for d in DOCS], 3, 0.5, 0.01, 20, False)
    assert p["Perplexity Score"].iloc[1] == -math.log(model.perplexity(x))  # -log(perplexity), 반올림 없음
    assert topic.performance(DOCS, 3, k_min=3, iterations=20)["topic_perf"]["토픽 수"].tolist() == [3]  # CLI --perf 3-3


def _m(seed, words=("a", "b", "c", "d", "e", "f")):
    rng = np.random.default_rng(seed)
    x = rng.integers(0, 5, (len(words), len(words)))
    x = x + x.T
    np.fill_diagonal(x, 0)
    return pd.DataFrame(x, index=list(words), columns=list(words))


def test_qap_corr_textom_tables():
    a = _m(1)
    r = qap.qap_corr({"A": a, "A2": a.copy(), "B": _m(2)}, permutations=200)
    c, p = r["qap_corr"], r["qap_pvalue"]
    assert list(c.columns) == ["", "A", "A2", "B"] and c[""].tolist() == ["A", "A2", "B"]  # 빈 모서리 칸 + 파일 이름
    c, p = c.set_index(""), p.set_index("")
    assert all(c.loc[n, n] == 1 for n in c.index) and all(p.loc[n, n] == "-" for n in p.index)
    assert c.loc["A", "A2"] == pytest.approx(1) and p.loc["A", "A2"] <= 0.05
    assert c.loc["A", "B"] == c.loc["B", "A"] and c.loc["A", "B"] != round(c.loc["A", "B"], 4)  # 반올림하지 않는다
    e = qap.qap_corr({"A": a, "A2": a.copy()}, "euclidean", 50)["qap_corr"].set_index("")
    assert e.loc["A", "A2"] == 0 and e.loc["A", "A"] == 1  # 유클리디안도 대각은 1 (TEXTOM)
    assert "순열" in dict(r["qap_info"].values)["P-Value"]


def test_qap_reg_textom_tables(tmp_path):
    a = _m(1)
    reg = qap.qap_reg("Y", {"Y": a * 2 + 1 - np.eye(6, dtype=int), "X": a}, permutations=200)
    params = dict(reg["qap_params"].values)
    assert list(params) == ["단어 개수(N)", "R-Square", "P-Value"] and params["단어 개수(N)"] == 6  # 단어 수 (셀 수 아님)
    assert params["R-Square"] == 1 and params["P-Value"] <= 0.05
    coef = reg["qap_coef"]
    assert list(coef.columns) == ["변수", "비표준화 계수", "표준화 계수", "P-Value", "표준오차"]
    assert coef["변수"].tolist() == ["X"]  # 절편 행 없음
    assert coef.iloc[0]["비표준화 계수"] == 2 and coef.iloc[0]["P-Value"] <= 0.05

    rng = np.random.default_rng(7)
    w = [f"w{i}" for i in range(10)]
    x = rng.integers(0, 9, (10, 10)).astype(float)
    x = x + x.T
    y = 0.7 * x + rng.normal(0, 2, (10, 10))
    y = y + y.T
    np.fill_diagonal(x, 0)
    noisy = qap.qap_reg("y", {"y": pd.DataFrame(y, index=w, columns=w), "x": pd.DataFrame(x, index=w, columns=w)}, 100)
    off = ~np.eye(10, dtype=bool)
    from scipy.stats import linregress
    lr = linregress(x[off], y[off])
    row = noisy["qap_coef"].iloc[0]
    assert row["비표준화 계수"] == round(lr.slope, 6) and row["표준오차"] == round(lr.stderr, 6)  # OLS 표준오차, 6자리
    assert dict(noisy["qap_params"].values)["R-Square"] == round(lr.rvalue ** 2, 6)


def test_qap_matrix_files_and_textom_messages(tmp_path):
    a = _m(1)
    path = tmp_path / "m.xlsx"
    a.rename_axis("word").to_excel(path)
    assert qap.read_matrix(path).shape == (6, 6)
    pd.DataFrame({"x": [1, 2]}, index=["a", "b"]).to_excel(tmp_path / "bad.xlsx")
    with pytest.raises(ValueError, match="^매트릭스 형식이 아닙니다.\n파일을 확인 해 주세요.$"):
        qap.read_matrix(tmp_path / "bad.xlsx")
    with pytest.raises(ValueError, match="^매트릭스 파일들의 컬럼이 동일하지 않습니다.\n파일을 확인 해 주세요.$"):
        qap.qap_corr({"A": a, "C": _m(3, words=("a", "b", "c", "d", "e", "z"))}, permutations=10)
    with pytest.raises(ValueError, match="^매트릭스 파일을 두개 이상 선택 해 주세요.$"):
        qap.qap_corr({"A": a}, permutations=10)
    with pytest.raises(ValueError, match="^종속변수 매트릭스는 1개, 독립변수 매트릭스는 1개 이상 선택 해 주세요.$"):
        qap.qap_reg("A", {"A": a}, permutations=10)


def test_qap_cli_keeps_same_named_files_apart(tmp_path):
    from typer.testing import CliRunner

    from academic_crawler.cli import app
    files = [tmp_path / "before" / "matrix.xlsx", tmp_path / "after" / "matrix.xlsx", tmp_path / "control.xlsx"]
    for seed, f in enumerate(files):
        f.parent.mkdir(exist_ok=True)
        _m(seed).rename_axis("word").to_excel(f)
    r = CliRunner().invoke(app, ["local", "qap", "reg", *map(str, files), "--permutations", "20", "-o", str(tmp_path / "qap.xlsx")])
    assert r.exit_code == 0, r.output
    out = pd.read_excel(tmp_path / "qap.xlsx", sheet_name=None)
    # 첫 파일(before/matrix)이 종속, 이름이 같은 둘째 파일은 덮어쓰이지 않고 독립변수로 남는다 (웹과 같은 이름 규칙)
    assert dict(out["qap_info"].values)["종속변수"] == "matrix" and out["qap_coef"]["변수"].tolist() == ["matrix_2", "control"]
