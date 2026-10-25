import json
import random
import threading
from types import SimpleNamespace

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


def test_read_labels_headerless_textom_format(tmp_path):
    # TEXTOM 예시파일: 머리글 없이 A열 문장, B열 감성 (첫 행부터 데이터)
    p = tmp_path / "textom.xlsx"
    pd.DataFrame([["비싸서 아무도 안하려고 해요", "부정"], ["차량 구성이 좋아요", "긍정"], ["공급 차종 안내", "중립"]]).to_excel(
        p, index=False, header=False)
    got = senti.read_labels(p)
    assert got["text"].tolist()[0] == "비싸서 아무도 안하려고 해요" and got["label"].tolist() == ["부정", "긍정", "중립"]
    pd.DataFrame([["문장 하나만"]]).to_excel(p, index=False, header=False)
    with pytest.raises(ValueError, match="A열"):
        senti.read_labels(p)


def test_example_and_template_round_trip_headerless(tmp_path):
    p = tmp_path / "ex.xlsx"
    senti.label_example().to_excel(p, index=False, header=False)  # 웹 예시파일과 같은 방식
    raw = pd.read_excel(p, header=None)
    assert raw.shape == (3, 2) and raw.iloc[0, 1] == "긍정"  # 머리글 없는 A·B 2열
    assert senti.read_labels(p)["label"].tolist() == ["긍정", "중립", "부정"]
    t = senti.label_template([{"no": 3, "title": "a", "content": "b"}, {"no": 4, "title": "c", "content": "d"}])
    assert t.shape == (2, 2) and t.iloc[:, 1].eq("").all()  # 원문파일: B열(감성)은 비어 있다
    t.iloc[0, 1] = "긍정"
    t.to_excel(p, index=False, header=False)
    assert senti.read_labels(p)["label"].tolist() == ["긍정"]


def test_bayes_classifies_textom_tables():
    random.seed(2)
    docs = [{"no": 1, "text": "정말 만족 추천 좋아요", "title": "제목", "content": "정말 만족 추천 좋아요"},
            {"no": 2, "text": "최악 불만 화나요"}, {"no": 3, "text": "설정 메뉴 확인"}]
    t = senti.bayes_docs(docs, labels(), None)
    d = t["senti_docs"]
    assert list(d.columns)[:2] == ["원문", "감성분류"] and d["감성분류"].tolist() == ["긍정", "부정", "중립"]
    assert d["원문"].iloc[0] == "제목 정말 만족 추천 좋아요"  # 원문 = 제목 + 본문
    assert {"번호", "확률", "긍정 확률", "중립 확률", "부정 확률"} <= set(d.columns)  # 예전 열도 xlsx 에 남긴다
    m = t["senti_metrics"]
    assert list(m.columns) == ["구분", "정확도(%)"] and m["구분"].tolist() == ["전체(Overall Accuracy)", "긍정", "중립", "부정"]
    assert m.iloc[0, 1] >= 90 and all(v == round(v, 2) for v in m["정확도(%)"])
    s = t["senti_summary"]
    assert list(s.columns) == ["구분", "빈도(건)", "비율(%)"]
    assert s.values.tolist() == [["전체(Overall Accuracy)", 3, 100.0], ["긍정", 1, 33.33], ["중립", 1, 33.33], ["부정", 1, 33.33]]


def test_textom_metrics_recall_and_missing_class():
    m = senti._metrics(["긍정", "긍정", "부정", "부정"], ["긍정", "부정", "부정", "부정"])
    assert m["구분"].tolist() == ["전체(Overall Accuracy)", "긍정", "중립", "부정"]
    v = m["정확도(%)"].tolist()  # 감성별 정확도 = 재현율 × 100. 평가 데이터에 없는 중립은 빈 값
    assert v[0] == 75.0 and v[1] == 50.0 and pd.isna(v[2]) and v[3] == 100.0


def _fake_jev(answer):
    async def fake(jobs, progress=None, concurrency=8):
        return [answer(state) for state, _ in jobs]
    return fake


def test_jev_docs_has_no_performance_table(monkeypatch):
    probs = {"긍정": 0.7, "중립": 0.2, "부정": 0.1}
    monkeypatch.setattr(senti, "_jev_all", _fake_jev(lambda s: SimpleNamespace(
        answers={"sentiment": SimpleNamespace(choice="긍정", probabilities=probs)}, usage=SimpleNamespace(input_tokens=500))))
    t = senti.jev_docs([{"no": 1, "title": "t", "content": "좋아요"}])
    assert "senti_metrics" not in t  # TEXTOM 도 GPT 모델은 분류 성능 탭이 없다
    assert dict(t["senti_usage"].values)["입력 토큰"] == 500 and t["senti_docs"]["감성분류"].tolist() == ["긍정"]


def test_emotion_polarity_and_word_tables(monkeypatch, tmp_path):
    assert senti.EMO_POLARITY["놀람"] == "부정"  # TEXTOM p.73
    assert list(senti.EMO_POLARITY) == ["호감", "흥미", "기쁨", "거부감", "두려움", "슬픔", "놀람", "분노", "통증"]
    monkeypatch.setenv("ACRAWL_CACHE", str(tmp_path))
    (tmp_path / "jev_words.json").write_text(json.dumps({"좋": {"emotion": "호감", "probability": 1, "intensity": 0.5}}))
    emo = {"좋": "호감", "놀라": "놀람", "책상": "감성 아님", "슬프": "슬픔"}
    monkeypatch.setattr(senti, "_jev_all", _fake_jev(lambda s: SimpleNamespace(answers={
        "emotion": SimpleNamespace(choice=emo[s["단어"]], confidence=0.9), "intensity": SimpleNamespace(score=3.5)})))
    docs = [{"tokens": ["좋", "좋", "좋", "놀라", "책상", "책상", "슬프", "슬프"]}]
    t = senti.jev_words(docs, top=10)
    s, w = t["senti_word_summary"], t["senti_words"]
    assert list(s.columns) == ["세부감성 구분", "감정분류", "빈도(건)", "비율(%)"]
    assert s.iloc[0].tolist() == ["전체", "", 6, 100.0]  # 전체 행은 앞 두 칸을 합친 자리
    assert s["세부감성 구분"].tolist()[1:] == ["호감(good feeling)", "흥미(interest)", "기쁨(joy)", "거부감(disgust)",
                                          "두려움(fear)", "슬픔(sadness)", "놀람(fright)", "분노(anger)", "통증(pain)"]
    assert s.set_index("세부감성 구분").loc["놀람(fright)"].tolist() == ["부정", 1, 16.67]
    assert list(w.columns) == ["세부감성 구분", "감성어휘", "감성강도", "빈도(건)", "비율(%)"]
    assert w.values.tolist() == [["호감(good feeling)", "좋", 4.5, 3, 50.0], ["슬픔(sadness)", "슬프", 4.5, 2, 33.33],
                                 ["놀람(fright)", "놀라", 4.5, 1, 16.67]]  # 빈도 순, 감성강도 1~5 (예전 0~3 캐시는 안 씀)
    assert json.loads((tmp_path / "jev_words_v2.json").read_text())["좋"]["intensity"] == 4.5


def test_concurrent_word_jobs_keep_each_others_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("ACRAWL_CACHE", str(tmp_path))
    gate = threading.Barrier(2)

    async def fake(jobs, progress=None, concurrency=8):
        gate.wait(timeout=5)  # 두 작업 모두 캐시를 읽은 뒤에 쓰게 한다 (웹은 작업 2개를 같이 돌린다)
        return [SimpleNamespace(answers={"emotion": SimpleNamespace(choice="기쁨", confidence=0.9),
                                         "intensity": SimpleNamespace(score=2.0)}) for _ in jobs]
    monkeypatch.setattr(senti, "_jev_all", fake)
    words = (["a1", "a2"], ["b1", "b2"])
    threads = [threading.Thread(target=senti.jev_words, args=([{"tokens": w}], 10)) for w in words]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(json.loads((tmp_path / "jev_words_v2.json").read_text(encoding="utf-8"))) == ["a1", "a2", "b1", "b2"]
    assert [senti.estimate_words([{"tokens": w}], 10)["requests"] for w in words] == [0, 0]  # 같은 단어에 다시 돈을 내지 않는다


def test_estimate_and_templates():
    e = senti.estimate(["가" * 130, "나" * 5000])
    assert e["requests"] == 2 and e["tokens"] == int(100 + 420 + 2000 / 1.3 + 420)
    assert list(senti.label_template([{"no": 3, "title": "a", "content": "b"}]).columns) == ["원문", "감성"]
