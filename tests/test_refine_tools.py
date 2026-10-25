import threading
from contextlib import suppress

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
    assert plain[0]["tokens"] == ["디지털", "웰빙", "앱", "스마트폰", "사용", "시간"]  # 한 글자 단어도 남긴다
    en = refine([{"title": "The Digital Wellbeing apps", "content": "are useful"}], language="en")
    assert en[0]["tokens"] == ["digital", "wellbeing", "apps", "useful"]
    # 사용자 사전: 띄어쓴 변경할단어는 원문에서 묶고, 한 단어는 바꾸고, 빈 수정단어는 제거
    out = refine(DOCS[:1], dictionary=[("디지털 웰빙", "디지털웰빙"), ("스마트폰", "휴대폰"), ("시간", "")])
    assert out[0]["tokens"] == ["디지털웰빙", "앱", "휴대폰", "사용"]
    kept = lambda docs: sum(bool(d["tokens"]) for d in docs)  # noqa: E731
    assert kept(refine(DOCS, dedup_columns=("title",))) == 2  # 제목만 같아도 중복 (행은 남기고 비운다)
    assert kept(refine(DOCS, spam={"include": ["스마트폰"], "exclude": ["대출"]})) == 1


def test_dictionary_words_stay_in_their_own_refine():
    docs = [{"title": "디지털웰빙 확산", "content": "숏폼중독 청소년과 디지털디톡스 캠프"}]
    before = refine(docs)[0]["tokens"]
    joined = refine([{"title": "디지털 웰빙", "content": "숏폼 중독"}],
                    dictionary=[("디지털 웰빙", "디지털웰빙"), ("숏폼 중독", "숏폼중독")])[0]["tokens"]
    assert {"디지털웰빙", "숏폼중독"} <= set(joined)
    assert refine(docs)[0]["tokens"] == before  # 사전 단어가 형태소 분석기에 남아 사전 없는 다음 정제까지 바꾸지 않는다


def test_spam_rules_left_to_right():
    from academic_crawler.local.refine import spam_keep
    rules = [{"word": "스마트폰", "type": "include"}, {"word": "대출", "type": "exclude", "op": "and"},
             {"word": "광고", "type": "include", "op": "or"}]
    assert spam_keep("스마트폰 사용", rules)  # (포함 AND 제외) OR 광고
    assert not spam_keep("스마트폰 대출", rules)
    assert spam_keep("광고 대출", rules)
    assert spam_keep("아무 글", [])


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


def test_dedup_each_column_separately():
    docs = [{"title": "같은 제목", "content": "본문 하나"}, {"title": "같은 제목", "content": "본문 둘"},
            {"title": "다른 제목", "content": "본문 하나"}, {"title": "", "content": "본문 셋"}, {"title": "", "content": "본문 넷"}]
    out = refine(docs, dedup_columns=("title", "content"))
    # 제목이 같거나(2번) 본문이 같으면(3번) 중복. 빈 제목끼리는 비교하지 않는다
    assert [bool(d["tokens"]) for d in out] == [True, False, False, True, True]


def test_apply_edits_drop_documents():
    docs = [{"tokens": ["광고", "대출"]}, {"tokens": ["디지털", "웰빙"]}, {"tokens": ["무료", "광고"]}]
    out, changes = apply_edits(docs, [("웰빙", "참살이")], drop=["광고"])
    assert [d["tokens"] for d in out] == [[], ["디지털", "참살이"], []]  # 행은 남기고 비운다
    assert changes[-1] == {"before": "광고", "after": "", "count": 2, "drop": True}


def test_dictionary_move_and_rename(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path))
    dictionary.add("가", [("핸드폰", "스마트폰"), ("것", "")])
    dictionary.create("나")
    assert dictionary.move("가", ["것"], "나") == 1
    assert [r["before"] for r in dictionary.load("나")] == ["것"] and len(dictionary.load("가")) == 1
    dictionary.rename("가", "다")
    assert [g["name"] for g in dictionary.groups()] == ["나", "다"]
    with pytest.raises(ValueError):
        dictionary.rename("다", "나")


def test_dictionary_move_to_the_same_group_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path))
    dictionary.add("가", [("핸드폰", "스마트폰"), ("것", "")])
    assert dictionary.move("가", ["핸드폰", "것"], "가") == 0
    assert [r["before"] for r in dictionary.load("가")] == ["핸드폰", "것"]


def test_dictionary_collapses_whitespace_inside_imported_cells(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path))
    xlsx = tmp_path / "in.xlsx"  # 엑셀 셀 안의 줄바꿈(Alt+Enter)·탭
    pd.DataFrame({"변경할단어": ["alpha\nbeta", "x\n \ty", "tab\there", " "], "수정단어": ["AB", "XY", "T", "blank"]}).to_excel(xlsx, index=False)
    assert dictionary.import_table("H", xlsx) == 3
    assert [(r["before"], r["after"]) for r in dictionary.load("H")] == [("alpha beta", "AB"), ("x y", "XY"), ("tab here", "T")]
    # 예전에 저장된 빈 변경할단어 행(모든 띄어쓰기를 바꾸는 규칙)은 읽지 않는다
    (tmp_path / "old.tsv").write_text(" \ty\tY\t\n것\t\tY\t\n", encoding="utf-8")
    assert dictionary.pairs(["old"]) == [("것", "")]


def test_dictionary_concurrent_adds_keep_both_words(tmp_path, monkeypatch):
    monkeypatch.setenv("ACRAWL_DICT_DIR", str(tmp_path))
    dictionary.create("L")
    gate, load = threading.Barrier(2), dictionary.load

    def load_then_wait(name):  # 둘 다 읽은 뒤에 저장하게 한다. 잠금이 둘째 읽기를 막으면 첫째는 혼자 지나간다
        rows = load(name)
        with suppress(threading.BrokenBarrierError):
            gate.wait(timeout=0.5)
        return rows
    monkeypatch.setattr(dictionary, "load", load_then_wait)
    threads = [threading.Thread(target=dictionary.add, args=("L", [(w, w + "!")])) for w in ("one", "two")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(r["before"] for r in load("L")) == ["one", "two"]
