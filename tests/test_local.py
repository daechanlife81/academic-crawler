import numpy as np
import pandas as pd
import pytest

from academic_crawler.export import write_tables
from academic_crawler.local import analyze
from academic_crawler.local.refine import clean_text, refine

DOCS = [
    {"source": "naver:blog", "title": "<b>사과</b> 농장 체험", "content": "사과를 따고 사과 주스를 마셨다.", "url": "u1"},
    {"source": "naver:news", "title": "사과 가격 상승", "content": "사과 가격이 올라 소비자 부담이 커졌다.", "url": "u2"},
    {"source": "naver:news", "title": "사과 가격 상승", "content": "사과 가격이 올라 소비자 부담이 커졌다.", "url": "u3"},
]


def test_clean_text_strips_html_and_entities():
    assert clean_text("<b>사과</b> &amp; 배&nbsp;  주스") == "사과 & 배 주스"


def test_refine_dedups_and_tokenizes_nouns():
    out = refine(DOCS)
    assert len(out) == 3 and out[2]["tokens"] == [] and out[2]["text"] == ""  # 중복은 번호를 지키려고 빈 행으로 둔다
    assert "사과" in out[0]["tokens"]
    assert all(t not in ("를", "가") for d in out for t in d["tokens"])


def test_refine_textom_criteria_and_pos_counts():
    stats = {}
    out = refine([{"title": "날씨가 좋다", "content": "추운 겨울에 노래를 듣고 걸었다. 그것은 세 번째 일이다."}],
                 pos=("noun", "verb", "adjective"), stats=stats)
    # 동사·형용사는 어간만, 불규칙 활용(춥·듣·걷)도 포함, 의존명사(번)·대명사(그것)·한 글자(일)도 명사로 센다
    assert out[0]["tokens"] == ["날씨", "좋", "춥", "겨울", "노래", "듣", "걷", "그것", "번", "일"]
    assert stats["pos_counts"] == {"noun": 6, "adjective": 2, "verb": 2, "foreign": 0, "number": 0, "etc": 0}


def test_refine_applies_stopwords_and_synonyms():
    out = refine(DOCS, stopwords={"체험"}, synonyms={"주스": "음료"})
    tokens = out[0]["tokens"]
    assert "체험" not in tokens
    assert "음료" in tokens and "주스" not in tokens


TOKENS = [["사과", "가격", "사과"], ["사과", "농장"], ["가격", "소비자"]]


def test_freq_counts_and_percentages():
    df = analyze.freq(TOKENS)
    assert list(df.columns) == ["word", "freq", "percent", "cum_percent"]
    assert df.iloc[0].to_dict()["word"] == "사과"
    assert df.iloc[0]["freq"] == 3
    assert df["cum_percent"].iloc[-1] == pytest.approx(100.0)


def test_tfidf_columns_and_df():
    df = analyze.tfidf(TOKENS).set_index("word")
    assert set(df.columns) == {"tfidf", "df", "idf"}
    assert df.loc["사과", "df"] == 2
    assert df.loc["농장", "idf"] > df.loc["사과", "idf"]


def test_tfidf_textom_formula():
    # TEXTOM: IDF = ln(N/DF), N = 단어가 있는 문서 수 (빈 문서 제외), TF-IDF = 전체 빈도 × IDF
    df = analyze.tfidf([["a", "b", "b"], [], ["a", "c"], ["a", "b"]])
    assert list(df.columns) == ["word", "tfidf", "df", "idf"]
    t = df.set_index("word")
    assert t.loc["b", "idf"] == pytest.approx(np.log(3 / 2)) and t.loc["b", "tfidf"] == pytest.approx(3 * np.log(3 / 2))
    assert t.loc["c", "idf"] == pytest.approx(np.log(3)) and t.loc["c", "tfidf"] == pytest.approx(np.log(3))
    assert t.loc["a", "df"] == 3 and t.loc["a", "tfidf"] == 0  # 모든 문서에 나온 단어는 0
    assert df["word"].tolist() == ["b", "c", "a"]  # TF-IDF 내림차순


def test_ngram_bigrams():
    df = analyze.ngram(TOKENS, n=2)
    assert df.iloc[0]["ngram"] == "사과 가격" or "사과 가격" in set(df["ngram"])
    assert int(df.set_index("ngram").loc["사과 가격", "freq"]) == 1


def test_matrix_cooccurrence_is_symmetric_document_level():
    m = analyze.matrix(TOKENS, top=3)
    assert m.loc["사과", "가격"] == m.loc["가격", "사과"] == 1
    assert m.loc["사과", "사과"] == 0


def test_write_tables_xlsx_and_csv(tmp_path):
    tables = {"freq": pd.DataFrame({"word": ["사과"], "freq": [3]}), "tfidf": pd.DataFrame({"word": ["사과"], "tfidf": [1.0]})}
    xlsx = write_tables(tables, tmp_path / "r.xlsx")
    assert pd.read_excel(xlsx, sheet_name=None).keys() == {"freq", "tfidf"}
    paths = write_tables(tables, tmp_path / "r.csv")
    assert sorted(p.name for p in paths) == ["r_freq.csv", "r_tfidf.csv"]


def test_write_tables_csv_keeps_row_words(tmp_path):
    m2 = analyze.matrix2([["사과", "배"], ["사과", "포도"]], ["사과"], ["배", "포도"])
    (path,) = write_tables({"matrix2": m2}, tmp_path / "r.csv")
    assert pd.read_csv(path, encoding="utf-8-sig").iloc[0].tolist() == ["사과", 1, 1]  # xlsx 처럼 행 단어가 첫 열에 남는다


def test_matrix2_similarity_edgelist_series():
    from academic_crawler.local import analyze
    docs = [["a", "b"], ["a", "b", "c"], ["c"], ["a"]]
    m2 = analyze.matrix2(docs, ["a", "c"], ["b", "c"])
    assert m2.loc["a", "b"] == 2 and m2.loc["c", "c"] == 2 and m2.loc["a", "c"] == 1
    j = analyze.similarity(docs, ["a", "b", "c"], "jaccard")
    assert j.loc["a", "b"] == round(2 / 3, 4) and j.loc["a", "a"] == 0  # TEXTOM 처럼 대각선은 0
    s2 = analyze.similarity2(docs, ["a"], ["b", "c"], "jaccard")
    assert s2.shape == (1, 2) and s2.loc["a", "b"] == round(2 / 3, 4)
    assert analyze.similarity(docs, ["a", "b"], "cosine").loc["a", "b"] == round(2 / (3 ** 0.5 * 2 ** 0.5), 4)
    assert analyze.similarity(docs, ["a", "c"], "euclidean").loc["a", "c"] == round(3 ** 0.5, 4)
    assert analyze.similarity(docs, ["a", "b"], "pearson").loc["a", "b"] > 0
    e = analyze.edgelist(analyze.matrix(docs, words=["a", "b", "c"]))
    assert e.iloc[0].tolist() == ["a", "b", 2]



def test_series_textom_channels_zero_fill_and_trend():
    docs = [{"date": "2026-01-03", "source": "naver:blog", "tokens": ["a"]},
            {"date": "2026-03-01", "source": "naver:blog", "tokens": ["a", "a"]},
            {"date": "2026-03-09", "source": "naver:blog", "tokens": ["b"]},
            {"date": "2026-03-05", "source": "google:news", "tokens": ["a"]},
            {"date": "2026-03-07", "source": "google:news", "tokens": ["a"]},
            {"date": "2026-01-20", "source": "youtube", "tokens": ["b"]},
            {"date": "2026-01-21", "source": "내 채널", "tokens": ["b"]},  # 업로드 데이터의 채널은 값 그대로
            {"date": "", "source": "naver:blog", "tokens": ["a"]}]  # 날짜 없는 문서는 뺀다
    s = analyze.series(docs, "M")
    # TEXTOM: 날짜 + 채널별 열 (포털(세부채널) 표기, 문서가 많은 채널부터), 문서가 없는 2월도 0
    assert list(s.columns) == ["날짜", "네이버(블로그)", "구글(뉴스)", "YouTube", "내 채널"]
    assert s["날짜"].tolist() == ["2026-01", "2026-02", "2026-03"]
    assert s["네이버(블로그)"].tolist() == [1, 0, 2] and s["구글(뉴스)"].tolist() == [0, 0, 2]
    assert "trend" not in s.attrs
    assert [analyze.channel_label(c) for c in ("daum:cafe", "kci:article", "naver:kin", "bigkinds:news", "upload")] == [
        "다음(카페)", "KCI(논문)", "네이버(지식IN)", "빅카인즈(뉴스)", "upload"]
    assert analyze.series(docs, "D")["날짜"].iloc[:2].tolist() == ["2026-01-03", "2026-01-04"]  # 일 단위도 빈 날짜 채움

    w = analyze.series(docs, "M", ["a", "b"], trend=True)
    assert list(w.columns) == ["날짜", "a", "b"] and w["a"].tolist() == [1, 0, 4] and w["b"].tolist() == [2, 0, 1]
    t = analyze.series([{"date": d, "tokens": ["a"] * n} for d, n in (("2026-01-02", 1), ("2026-02-02", 2), ("2026-03-02", 4))],
                       "M", ["a"], trend=True).attrs["trend"]["a"]
    # y = [1, 2, 4], x = 1, 2, 3 → y = 1.5x - 0.6667, R² = 0.9643
    assert t == {"equation": "y = 1.5000x - 0.6667", "r2": 0.9643, "values": [0.8333, 2.3333, 3.8333]}
    one = analyze.linear_trend([5])
    assert one["equation"] == "y = 0.0000x + 5.0000" and one["r2"] is None  # 값이 하나면 R² 없음 (TEXTOM null)


def test_clean_text_removes_highlight_tags_without_space():
    from academic_crawler.local.refine import clean_text
    assert clean_text("<b>웰빙</b>러가 &amp; <p>끝</p>") == "웰빙러가 & 끝"


def test_local_viz_writes_textom_format_html(tmp_path):
    from typer.testing import CliRunner
    from academic_crawler.cli import app
    from academic_crawler.local.pipeline import custom_example
    for kind in ("wordcloud", "network"):
        df, header = custom_example(kind)
        src = tmp_path / f"{kind}.xlsx"
        df.to_excel(src, index=False, header=header)
        out = tmp_path / f"{kind}.html"
        r = CliRunner().invoke(app, ["local", "viz", kind, str(src), "-o", str(out), "--settings", '{"fontSize": 18}'])
        assert r.exit_code == 0, r.output
        html = out.read_text(encoding="utf-8")
        assert "customModel(kind" in html and '"fontSize": 18' in html
        assert ('"data_list"' in html) == (kind == "network")  # 네트워크류는 좌표·군집을 미리 계산해 넣는다


def test_local_viz_escapes_labels_that_close_the_script(tmp_path):
    import json
    import re
    from typer.testing import CliRunner
    from academic_crawler.cli import app
    label = "</script><script>alert(1)</script>"
    src = tmp_path / "viz.csv"
    src.write_text(f'"{label}",10\n정상,5\n', encoding="utf-8")
    out = tmp_path / "chart.html"
    r = CliRunner().invoke(app, ["local", "viz", "bar", str(src), "-o", str(out)])
    assert r.exit_code == 0, r.output
    html = out.read_text(encoding="utf-8")
    bodies = re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S)  # 브라우저처럼 첫 </script> 에서 스크립트가 끝난다
    assert len(bodies) == 3 and "alert(1)" not in [b.strip() for b in bodies]  # echarts 2개 + 모듈 1개
    rows = json.JSONDecoder().raw_decode(bodies[2], bodies[2].index("customModel(kind, ") + len("customModel(kind, "))[0]
    assert rows[0] == [label, 10]  # 라벨 자체는 그대로 그린다


def test_apply_edits_ignores_blank_sources():
    import signal
    from academic_crawler.local.edit import apply_edits

    def give_up(*_):
        raise TimeoutError("apply_edits 가 끝나지 않습니다")
    docs = [{"tokens": ["a", "b"]}]
    old = signal.signal(signal.SIGALRM, give_up)
    signal.alarm(5)  # 빈 정제 전은 모든 자리에 맞아 i 가 멈춘다 → 멈추면 5초 뒤 실패한다
    try:
        out, changes = apply_edits(docs, [(" ", "x"), ("a", "A")])
        kept, dropped = apply_edits(docs, [], drop=["  "])
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
    assert [d["tokens"] for d in out] == [["A", "b"]] and changes == [{"before": "a", "after": "A", "count": 1}]
    assert kept[0]["tokens"] == ["a", "b"] and dropped == []  # 빈 삭제어가 모든 문서를 지우면 안 된다
