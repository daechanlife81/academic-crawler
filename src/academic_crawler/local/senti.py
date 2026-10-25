"""감성분석 (TEXTOM 감성분석): 문서분류(Jev · 베이지안 · ELECTRA) · 감성어휘(10감성).

- Jev(TypeSafe System One): TEXTOM 'GPT-4o-mini' 자리. 문서·단어를 TypeSafe API 로 보내 감성을 고른다 (소액 과금).
- 베이지안: 사용자가 라벨을 단 100~1,000건으로 나이브 베이즈를 학습한다 (80% 학습 / 20% 평가).
- ELECTRA: 라벨 20~1,000건으로 KoELECTRA 를 미세조정한다. `uv sync --extra electra` 가 필요하다.
- 감성어휘: TEXTOM 자체 감성사전 대신, 빈도 상위 단어마다 Jev 로 10감성·강도를 판정한다 (결과는 캐시).
"""

import asyncio
import json
import os
import random
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pandas as pd

from ..fileio import locked, write_text_atomic

LABELS = ("긍정", "중립", "부정")
POLARITY = {"긍정": "대상에 대해 좋다·만족·추천·기대 등 호의적인 태도",
            "중립": "사실 전달·정보·설명 위주로 뚜렷한 호오가 없음",
            "부정": "대상에 대해 나쁘다·불만·걱정·비판 등 비호의적인 태도"}
# TEXTOM 감성어휘의 10감성 (+ 감성 아님)
EMOTIONS = {"호감": "좋아함, 끌림, 사랑스러움", "흥미": "재미, 호기심, 관심", "기쁨": "즐거움, 행복, 만족",
            "거부감": "싫음, 혐오, 불쾌", "두려움": "걱정, 불안, 공포", "슬픔": "우울, 상실, 외로움",
            "놀람": "의외, 충격, 신기함", "분노": "화남, 짜증, 억울함", "통증": "아픔, 피로, 고통",
            "감성 아님": "감정을 나타내지 않는 일반적·사실적 단어"}
EMO_POLARITY = {"호감": "긍정", "흥미": "긍정", "기쁨": "긍정", "거부감": "부정", "두려움": "부정", "슬픔": "부정",
                "놀람": "부정", "분노": "부정", "통증": "부정"}  # TEXTOM 표 순서·극성 (놀람도 부정, 매뉴얼 p.73)
EMO_EN = {"호감": "good feeling", "흥미": "interest", "기쁨": "joy", "거부감": "disgust", "두려움": "fear", "슬픔": "sadness",
          "놀람": "fright", "분노": "anger", "통증": "pain"}
# TEXTOM 감성강도 1~5 (Jev 점수 0~4 에 1 을 더한다)
INTENSITY = ["감성이 아주 약함", "약한 감성", "보통 감성", "강한 감성", "아주 강한 감성"]
DOC_Q = "이 문서에서 글쓴이가 다루는 대상(주제)에 대해 드러내는 전반적인 감성은?"
WORD_Q = "이 한국어 단어가 그 자체로 주로 나타내는 감성은? 감정을 나타내지 않는 일반 단어면 '감성 아님'."
MAX_CHARS = 2000            # 문서 앞부분만 보낸다
PRICE = 0.042 / 1_000_000   # Jev 입력 토큰당 달러 (출력 무료)
ELECTRA_MODEL = "monologg/koelectra-small-v3-discriminator"
LIMITS = {"bayes": (100, 1000), "electra": (20, 1000)}  # TEXTOM 과 같은 라벨 수 범위


def _load_key() -> None:
    if not os.environ.get("TYPESAFE_API_KEY"):
        from dotenv import load_dotenv
        load_dotenv(Path.home() / ".config/jev/typesafe.env")


def jev_ready() -> bool:
    _load_key()
    return bool(os.environ.get("TYPESAFE_API_KEY"))


def electra_ready() -> bool:
    return find_spec("torch") is not None and find_spec("transformers") is not None


def doc_text(d: dict) -> str:
    return (d.get("text") or f"{d.get('title', '')} {d.get('content', '')}").strip()


def estimate(texts: list[str]) -> dict:
    """Jev 예상 요청 수·입력 토큰·비용 (실측: 짧은 문서 1건 ≈ 450 토큰)."""
    tokens = int(sum(min(len(t), MAX_CHARS) / 1.3 + 420 for t in texts))
    return {"requests": len(texts), "tokens": tokens, "usd": round(tokens * PRICE, 4)}


# ── Jev ─────────────────────────────────────────────────────────────────

async def _jev_all(jobs: list[tuple[dict, dict]], progress=None, concurrency: int = 8) -> list:
    from typesafe_sdk import AsyncTypeSafeClient, TypeSafeAuthenticationError
    if not jev_ready():
        raise ValueError("Jev 키가 없습니다. ~/.config/jev/typesafe.env 의 TYPESAFE_API_KEY 를 확인하세요.")
    sem, done = asyncio.Semaphore(concurrency), 0
    try:
        async with AsyncTypeSafeClient() as client:
            async def one(state, questions):
                nonlocal done
                async with sem:
                    r = await client.system_one(state=state, questions=questions)
                done += 1
                if progress and (done % 20 == 0 or done == len(jobs)):
                    progress(f"Jev 판정 중 {done:,}/{len(jobs):,}")
                return r
            return await asyncio.gather(*(one(s, q) for s, q in jobs))
    except TypeSafeAuthenticationError as e:
        raise ValueError("Jev 키가 잘못되었습니다 (TypeSafe 인증 실패).") from e


def _doc_tables(docs: list[dict], labels: list[str], probs: list[dict]) -> dict[str, pd.DataFrame]:
    """TEXTOM 문서 감성 종합: 요약(구분 | 빈도(건) | 비율(%), 첫 행 '전체(Overall Accuracy)' 는 TEXTOM 표기 그대로)과
    문서표(원문 = 제목 + 본문 | 감성분류, 뒤에 번호·확률)."""
    n = len(labels)
    summary = pd.DataFrame([("전체(Overall Accuracy)", n, 100.0)]
                           + [(lab, labels.count(lab), round(labels.count(lab) / n * 100, 2) if n else 0.0) for lab in LABELS],
                           columns=["구분", "빈도(건)", "비율(%)"])
    out = pd.DataFrame({"원문": [f"{d.get('title', '')} {d.get('content', '')}".strip() or doc_text(d) for d in docs],
                        "감성분류": labels, "번호": [d.get("no", i + 1) for i, d in enumerate(docs)],
                        "확률": [round(max(p.values()), 4) for p in probs],
                        **{f"{lab} 확률": [round(p.get(lab, 0.0), 4) for p in probs] for lab in LABELS}})
    return {"senti_summary": summary, "senti_docs": out}


def jev_docs(docs: list[dict], progress=None) -> dict[str, pd.DataFrame]:
    """Jev 문서분류. TEXTOM 의 GPT 모델처럼 분류 성능 표는 없고, 실제 입력 토큰·비용을 senti_usage 로 준다."""
    from typesafe_sdk import Choice
    q = {"sentiment": Choice(instructions=DOC_Q, criteria=POLARITY)}
    rs = asyncio.run(_jev_all([({"document": doc_text(d)[:MAX_CHARS]}, q) for d in docs], progress))
    probs = [dict(r.answers["sentiment"].probabilities) for r in rs]
    tables = _doc_tables(docs, [r.answers["sentiment"].choice for r in rs], probs)
    used = sum(r.usage.input_tokens for r in rs)
    tables["senti_usage"] = pd.DataFrame([("모델", "Jev (TypeSafe)"), ("문서 수", len(docs)), ("입력 토큰", used),
                                          ("비용(USD)", round(used * PRICE, 5))], columns=["구분", "값"], dtype=object)
    return tables


def _cache_path() -> Path:
    # v2: 감성강도 1~5. 예전 0~3 값(jev_words.json)과 섞이지 않게 파일을 나눈다
    return Path(os.environ.get("ACRAWL_CACHE", "out/cache")) / "jev_words_v2.json"


def estimate_words(token_docs: list[dict], top: int = 300) -> dict:
    """감성어휘 예상 비용: 캐시에 없는 단어만 새로 판정한다 (단어 1개 ≈ 430 토큰)."""
    from collections import Counter
    path = _cache_path()
    cache = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    todo = [w for w, _ in Counter(t for d in token_docs for t in d["tokens"]).most_common(top) if w not in cache]
    tokens = 430 * len(todo)
    return {"requests": len(todo), "tokens": tokens, "usd": round(tokens * PRICE, 4)}


def emotion_label(e: str) -> str:
    """TEXTOM 세부감성 표기: 호감(good feeling)."""
    return f"{e}({EMO_EN[e]})"


def jev_words(token_docs: list[dict], top: int = 300, progress=None) -> dict[str, pd.DataFrame]:
    """빈도 상위 top 단어의 감성(10종)·강도(1~5)를 Jev 로 판정하고 빈도와 합친다. 판정 결과는 단어별로 캐시한다.
    TEXTOM 표: 종합(세부감성 구분 | 감정분류 | 빈도(건) | 비율(%), 첫 행 '전체' 는 앞 두 칸을 합친 자리라 감정분류가 빈 값)과
    어휘(세부감성 구분 | 감성어휘 | 감성강도 | 빈도(건) | 비율(%), 빈도 순)."""
    from collections import Counter

    from typesafe_sdk import Choice, Score
    freq = Counter(t for d in token_docs for t in d["tokens"]).most_common(top)
    path = _cache_path()
    cache = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    todo = [w for w, _ in freq if w not in cache]
    if todo:
        q = {"emotion": Choice(instructions=WORD_Q, criteria=EMOTIONS),
             "intensity": Score(instructions="이 단어가 나타내는 감성의 강도", criteria=INTENSITY)}
        rs = asyncio.run(_jev_all([({"단어": w}, q) for w in todo], progress))
        for w, r in zip(todo, rs):
            e = r.answers["emotion"]
            cache[w] = {"emotion": e.choice, "probability": round(float(e.confidence), 4),
                        "intensity": round(float(r.answers["intensity"].score) + 1, 4)}
        with locked(path.with_suffix(".lock")):  # 같이 도는 다른 감성어휘 작업이 보탠 단어를 덮어쓰지 않게 다시 읽어 합친다
            if path.is_file():
                cache = {**json.loads(path.read_text(encoding="utf-8")), **cache}
            write_text_atomic(path, json.dumps(cache, ensure_ascii=False))
    hits = [(w, n, cache[w]["emotion"]) for w, n in freq if cache[w]["emotion"] in EMO_POLARITY]
    total = sum(n for _, n, _ in hits)
    pct = lambda n: round(n / total * 100, 2) if total else 0.0  # noqa: E731
    words = pd.DataFrame([(emotion_label(e), w, cache[w]["intensity"], n, pct(n)) for w, n, e in hits],
                         columns=["세부감성 구분", "감성어휘", "감성강도", "빈도(건)", "비율(%)"])
    by = {e: sum(n for _, n, x in hits if x == e) for e in EMO_POLARITY}
    summary = pd.DataFrame([("전체", "", total, 100.0)] + [(emotion_label(e), EMO_POLARITY[e], by[e], pct(by[e])) for e in EMO_POLARITY],
                           columns=["세부감성 구분", "감정분류", "빈도(건)", "비율(%)"])
    info = pd.DataFrame([("판정한 단어", len(freq)), ("감성어휘", len(words)), ("새로 판정", len(todo)),
                         ("캐시 사용", len(freq) - len(todo))], columns=["metric", "value"], dtype=object)
    return {"senti_word_summary": summary, "senti_words": words, "senti_word_info": info}


# ── 라벨 학습 (베이지안 · ELECTRA) ──────────────────────────────────────

LABEL_ALIASES = {"긍정": "긍정", "중립": "중립", "부정": "부정", "positive": "긍정", "neutral": "중립", "negative": "부정",
                 "pos": "긍정", "neu": "중립", "neg": "부정", "1": "긍정", "0": "중립", "-1": "부정"}


def read_labels(path: Path) -> pd.DataFrame:
    """학습데이터: TEXTOM 예시파일처럼 머리글 없이 A열 문장·B열 감성(긍정/중립/부정), 또는 '원문'·'감성' 머리글이 있는 표.
    감성이 빈 행은 건너뛴다."""
    path = Path(path)

    def read(header):
        return (pd.read_csv(path, dtype=str, encoding="utf-8-sig", header=header) if path.suffix.lower() == ".csv"
                else pd.read_excel(path, dtype=str, header=header)).fillna("")
    df = read(0)
    tcol = next((c for c in ("원문", "본문", "text", "content", "문서") if c in df.columns), None)
    lcol = next((c for c in ("감성", "감성분류", "label", "sentiment") if c in df.columns), None)
    if not tcol or not lcol:  # 머리글 없는 TEXTOM 형식: 첫 행부터 데이터
        df = read(None)
        if df.shape[1] < 2:
            raise ValueError("학습데이터는 A열에 문장, B열에 감성(긍정/중립/부정)을 넣어 주세요. 예시파일을 참고하세요.")
        tcol, lcol = 0, 1
    out = pd.DataFrame({"text": df[tcol].str.strip(), "label": df[lcol].str.strip().str.lower().map(LABEL_ALIASES)})
    bad = df[lcol].str.strip().ne("") & out["label"].isna()
    if bad.any():
        raise ValueError(f"감성은 긍정·중립·부정 중 하나여야 합니다 (예: {df.loc[bad, lcol].iloc[0]!r}).")
    return out[out["label"].notna() & out["text"].ne("")].reset_index(drop=True)


def _check(labels: pd.DataFrame, method: str) -> None:
    lo, hi = LIMITS[method]
    if not lo <= len(labels) <= hi:
        raise ValueError(f"학습 데이터는 {lo:,}건 ~ {hi:,}건이어야 합니다 (지금 {len(labels):,}건).")
    if labels["label"].nunique() < 2:
        raise ValueError("감성이 두 종류 이상 있어야 학습할 수 있습니다.")


def _split(labels: pd.DataFrame):
    from sklearn.model_selection import train_test_split
    counts = labels["label"].value_counts()
    strat = labels["label"] if counts.min() >= 2 and len(counts) * 2 <= len(labels) * 0.2 else None
    return train_test_split(labels, test_size=0.2, random_state=0, stratify=strat)


def _metrics(y_true, y_pred) -> pd.DataFrame:
    """TEXTOM 분류 성능: 평가 데이터의 전체 정확도와 감성별 정확도(재현율) %. 평가 데이터에 없는 감성은 빈 값(JSON null)."""
    from sklearn.metrics import accuracy_score, recall_score
    y_true, y_pred = list(y_true), list(y_pred)
    rec = recall_score(y_true, y_pred, labels=list(LABELS), average=None, zero_division=0)
    rows = [("전체(Overall Accuracy)", round(accuracy_score(y_true, y_pred) * 100, 2))]
    rows += [(lab, round(float(r) * 100, 2) if lab in y_true else None) for lab, r in zip(LABELS, rec)]
    return pd.DataFrame(rows, columns=["구분", "정확도(%)"])


def bayes_docs(docs: list[dict], labels: pd.DataFrame, progress=None) -> dict[str, pd.DataFrame]:
    """나이브 베이즈: 80% 로 학습해 20% 로 성능을 재고, 전체 라벨로 다시 학습해 모든 문서를 분류한다."""
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.naive_bayes import MultinomialNB

    from .refine import tokenize
    _check(labels, "bayes")
    toks = lambda texts: [tokenize(t, pos=("noun", "verb", "adjective"), min_len=1) for t in texts]  # noqa: E731
    if progress:
        progress("형태소 분석 중")
    train, test = _split(labels)

    def fit(df):
        vec = CountVectorizer(analyzer=lambda d: d)
        return vec, MultinomialNB().fit(vec.fit_transform(toks(df["text"])), df["label"])
    vec, model = fit(train)
    metrics = _metrics(test["label"], model.predict(vec.transform(toks(test["text"]))))
    if progress:
        progress("전체 라벨로 다시 학습해 문서 분류 중")
    vec, model = fit(labels)
    p = model.predict_proba(vec.transform(toks([doc_text(d) for d in docs])))
    probs = [{c: float(v) for c, v in zip(model.classes_, row)} for row in p]
    tables = _doc_tables(docs, [max(x, key=x.get) for x in probs], probs)
    tables["senti_metrics"] = metrics
    return tables


def electra_docs(docs: list[dict], labels: pd.DataFrame, progress=None, epochs: int = 3) -> dict[str, pd.DataFrame]:
    """KoELECTRA 미세조정. 30건 이상이면 80% 로 학습하고 20% 로 성능을 잰다 (30건 미만은 분류 성능 표 없음).
    처음엔 모델(약 55MB)을 내려받는다."""
    if not electra_ready():
        raise ValueError("ELECTRA 를 쓰려면 torch·transformers 가 필요합니다: uv sync --extra electra")
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    _check(labels, "electra")
    random.seed(0)
    torch.manual_seed(0)
    device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    if progress:
        progress("ELECTRA 모델 불러오는 중")
    tok = AutoTokenizer.from_pretrained(ELECTRA_MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(ELECTRA_MODEL, num_labels=len(LABELS)).to(device)
    train, test = _split(labels) if len(labels) >= 30 else (labels, labels.iloc[0:0])
    enc = lambda texts: tok(list(texts), truncation=True, max_length=128, padding=True, return_tensors="pt").to(device)  # noqa: E731
    opt = torch.optim.AdamW(model.parameters(), lr=5e-5)
    x, y = train["text"].tolist(), [LABELS.index(lab) for lab in train["label"]]
    model.train()
    for ep in range(epochs):
        order = list(range(len(x)))
        random.shuffle(order)
        for b in range(0, len(order), 16):
            idx = order[b:b + 16]
            out = model(**enc(x[i] for i in idx), labels=torch.tensor([y[i] for i in idx], device=device))
            out.loss.backward()
            opt.step()
            opt.zero_grad()
        if progress:
            progress(f"ELECTRA 학습 {ep + 1}/{epochs}")

    @torch.no_grad()
    def predict(texts: list[str]) -> np.ndarray:
        model.eval()
        parts = [torch.softmax(model(**enc(texts[b:b + 64])).logits, -1).cpu().numpy() for b in range(0, len(texts), 64)]
        return np.vstack(parts) if parts else np.zeros((0, len(LABELS)))
    metrics = None
    if len(test):
        pred = predict(test["text"].tolist()).argmax(1)
        metrics = _metrics(test["label"], [LABELS[i] for i in pred])
    if progress:
        progress(f"문서 {len(docs):,}건 분류 중")
    p = predict([doc_text(d)[:MAX_CHARS] for d in docs])
    probs = [{lab: float(v) for lab, v in zip(LABELS, row)} for row in p]
    tables = _doc_tables(docs, [max(q, key=q.get) for q in probs], probs)
    if metrics is not None:
        tables["senti_metrics"] = metrics
    return tables


# 원문파일·예시파일은 TEXTOM 처럼 머리글 없는 A열(문장)·B열(감성) 두 칸이다 (엑셀로 쓸 때 header=False)
def label_template(docs: list[dict]) -> pd.DataFrame:
    """원문파일: 라벨을 달 문서 목록. B열(감성)을 채워 학습데이터로 올린다."""
    return pd.DataFrame({"원문": [doc_text(d) for d in docs], "감성": ""})


def label_example() -> pd.DataFrame:
    return pd.DataFrame({"원문": ["디지털 웰빙 기능 덕분에 스마트폰 사용 시간이 줄어서 정말 만족해요.",
                                 "설정 > 디지털 웰빙 및 자녀 보호 기능 메뉴에서 사용 시간을 확인할 수 있습니다.",
                                 "아이가 하루 종일 휴대폰만 봐서 너무 걱정이에요."], "감성": ["긍정", "중립", "부정"]})
