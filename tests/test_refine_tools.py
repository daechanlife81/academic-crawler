import pandas as pd
import pytest

from academic_crawler.local import dictionary
from academic_crawler.local.edit import apply_edits, suggest
from academic_crawler.local.refine import refine, spam_filter

DOCS = [{"title": "디지털 웰빙 앱", "content": "스마트폰 사용 시간"}, {"title": "광고", "content": "대출 상담 스마트폰"},
        {"title": "디지털 웰빙 앱", "content": "다른 본문"}]


def test_spam_filter_include_exclude_and_or():
    assert len(spam_filter(DOCS, include=["스마트폰"], exclude=["대출"], mode="and")) == 1
    assert len(spam_filter(DOCS, include=["스마트폰"], exclude=["대출"], mode="or")) == 3
    assert spam_filter(DOCS, columns=("title",), include=["광고"]) == [DOCS[1]]
    assert spam_filter(DOCS) == DOCS


def test_refine_options():
    plain = refine(DOCS[:1], morph=False)
    assert plain[0]["tokens"] == ["디지털", "웰빙", "스마트폰", "사용", "시간"]
    en = refine([{"title": "The Digital Wellbeing apps", "content": "are useful"}], language="en")
    assert en[0]["tokens"] == ["digital", "wellbeing", "apps", "useful"]
    # 사용자 사전: 띄어쓴 변경할단어는 원문에서 묶고, 한 단어는 바꾸고, 빈 수정단어는 제거
    out = refine(DOCS[:1], dictionary=[("디지털 웰빙", "디지털웰빙"), ("스마트폰", "휴대폰"), ("시간", "")])
    assert out[0]["tokens"] == ["디지털웰빙", "휴대폰", "사용"]
    assert len(refine(DOCS, dedup_columns=("title",))) == 2  # 제목만 같아도 중복
    assert len(refine(DOCS, spam={"include": ["스마트폰"], "exclude": ["대출"]})) == 1


def test_dictionary_groups(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path))
    assert dictionary.add("기본", [("핸드폰", "스마트폰"), ("휴대폰", "스마트폰"), ("것", "")]) == 3
    dictionary.add("기본", [("핸드폰", "폰")])  # 같은 변경할단어는 최근 것으로
    dictionary.set_use("기본", ["휴대폰"], False)
    assert dictionary.pairs(["기본"]) == [("것", ""), ("핸드폰", "폰")]
    dictionary.remove("기본", ["것"])
    assert [g["count"] for g in dictionary.groups()] == [2]
    xlsx = tmp_path / "in.xlsx"
    pd.DataFrame({"변경할단어": ["디지털 웰빙"], "수정단어": ["디지털웰빙"]}).to_excel(xlsx, index=False)
    assert dictionary.import_table("새", xlsx) == 1
    assert dictionary.load("새")[0]["after"] == "디지털웰빙"
    dictionary.export_table("새", tmp_path / "out.xlsx")
    dictionary.delete("새")
    with pytest.raises(KeyError):
        dictionary.load("새")
    with pytest.raises(ValueError):
        dictionary.create("../x")


def test_apply_edits_and_suggest():
    docs = [{"tokens": ["디지털", "웰빙", "앱", "것"]}, {"tokens": ["디지털", "웰빙", "사용"]}, {"tokens": ["디지털", "기기"]}]
    out, changes = apply_edits(docs, [("디지털 웰빙", "디지털웰빙"), ("것", ""), ("앱", "어플")])
    assert [d["tokens"] for d in out] == [["디지털웰빙", "어플"], ["디지털웰빙", "사용"], ["디지털", "기기"]]
    assert [c["count"] for c in changes] == [2, 1, 1]
    s = suggest(docs, min_count=2)
    assert s.iloc[0]["ngram"] == "디지털 웰빙" and s.iloc[0]["suggest"] == "디지털웰빙"
