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
    assert len(out) == 2
    assert "사과" in out[0]["tokens"]
    assert all(t not in ("를", "가") for d in out for t in d["tokens"])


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
