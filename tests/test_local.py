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


def test_matrix2_similarity_edgelist_series():
    from academic_crawler.local import analyze
    docs = [["a", "b"], ["a", "b", "c"], ["c"], ["a"]]
    m2 = analyze.matrix2(docs, ["a", "c"], ["b", "c"])
    assert m2.loc["a", "b"] == 2 and m2.loc["c", "c"] == 2 and m2.loc["a", "c"] == 1
    j = analyze.similarity(docs, ["a", "b", "c"], "jaccard")
    assert j.loc["a", "b"] == round(2 / 3, 4) and j.loc["a", "a"] == 1
    assert analyze.similarity(docs, ["a", "b"], "cosine").loc["a", "b"] == round(2 / (3 ** 0.5 * 2 ** 0.5), 4)
    assert analyze.similarity(docs, ["a", "c"], "euclidean").loc["a", "c"] == round(3 ** 0.5, 4)
    assert analyze.similarity(docs, ["a", "b"], "pearson").loc["a", "b"] > 0
    e = analyze.edgelist(analyze.matrix(docs, words=["a", "b", "c"]))
    assert e.iloc[0].tolist() == ["a", "b", 2]
    tdocs = [{"date": "2026-01-03", "tokens": ["a"]}, {"date": "2026-03-01", "tokens": ["a", "a"]}, {"date": "", "tokens": ["a"]}]
    s = analyze.series(tdocs, "M")
    assert s["period"].tolist() == ["2026-01", "2026-02", "2026-03"] and s["count"].tolist() == [1, 0, 1]
    w = analyze.series(tdocs, "M", ["a"], trend=True)
    assert w["a"].tolist() == [1, 0, 2] and w["a_추세"].tolist() == [0.5, 1.0, 1.5]


def test_clean_text_removes_highlight_tags_without_space():
    from academic_crawler.local.refine import clean_text
    assert clean_text("<b>웰빙</b>러가 &amp; <p>끝</p>") == "웰빙러가 & 끝"
