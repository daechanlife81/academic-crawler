import random

import pandas as pd
import pytest

from academic_crawler.local import senti

POS = ["정말 만족 추천 좋아요", "최고 행복 감사 좋아요", "편리 만족 기쁨 추천"]
NEG = ["최악 불만 걱정 화나요", "실망 짜증 불편 화나요", "걱정 불안 최악 불만"]
NEU = ["설정 메뉴 화면 확인", "방법 안내 기능 설명", "시간 확인 메뉴 설정"]


def labels(n_each=40):
    rows = [(random.choice(POS), "긍정") for _ in range(n_each)] + [(random.choice(NEG), "부정") for _ in range(n_each)] \
        + [(random.choice(NEU), "중립") for _ in range(n_each)]
    return pd.DataFrame(rows, columns=["text", "label"])


def test_read_labels_and_limits(tmp_path):
    random.seed(1)
    p = tmp_path / "l.xlsx"
    pd.DataFrame({"원문": ["좋다", "싫다", "그냥"], "감성": ["positive", "부정", ""]}).to_excel(p, index=False)
    assert senti.read_labels(p)["label"].tolist() == ["긍정", "부정"]
    pd.DataFrame({"원문": ["좋다"], "감성": ["좋음"]}).to_excel(p, index=False)
    with pytest.raises(ValueError):
        senti.read_labels(p)
    with pytest.raises(ValueError):
        senti.bayes_docs([], labels(10), None)  # 30건 < 100


def test_bayes_classifies():
    random.seed(2)
    docs = [{"no": 1, "text": "정말 만족 추천 좋아요"}, {"no": 2, "text": "최악 불만 화나요"}, {"no": 3, "text": "설정 메뉴 확인"}]
    t = senti.bayes_docs(docs, labels(), None)
    assert t["senti_docs"]["sentiment"].tolist() == ["긍정", "부정", "중립"]
    assert dict(t["senti_metrics"].values)["정확도"] >= 0.9
    assert t["senti_summary"]["docs"].sum() == 3


def test_estimate_and_templates():
    e = senti.estimate(["가" * 130, "나" * 5000])
    assert e["requests"] == 2 and e["tokens"] == int(100 + 420 + 2000 / 1.3 + 420)
    assert list(senti.label_template([{"no": 3, "title": "a", "content": "b"}]).columns) == ["번호", "원문", "감성"]
