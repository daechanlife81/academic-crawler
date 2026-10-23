"""정제 + 형태소 분석. TEXTOM 데이터 전처리를 따라 한다.

형태소 분석(사용/선택안함, 한국어/ENG, 품사, 사용자 사전) + 데이터 정제(완전일치 중복제거, 스팸 필터링).
"""

import html
import re
from functools import cache
from pathlib import Path

POS_TAGS = {
    "noun": ("NNG", "NNP"),
    "verb": ("VV",),
    "adjective": ("VA",),
    "foreign": ("SL",),
    "number": ("SN",),
}


@cache
def _kiwi():
    from kiwipiepy import Kiwi
    return Kiwi()


def clean_text(text: str) -> str:
    # 검색 API 강조 태그(<b>)는 단어 중간에 끼므로 공백 없이 지운다
    text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</?b>", "", text or "", flags=re.I)))
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def parse_wordlist(text: str) -> set[str]:
    return {w.strip() for w in (text or "").splitlines() if w.strip() and not w.startswith("#")}


def parse_synonyms(text: str) -> dict[str, str]:
    """한 줄에 '대표어,유의어1,유의어2' (또는 탭 구분)."""
    out = {}
    for line in (text or "").splitlines():
        words = [w.strip() for w in re.split(r"[,\t]", line) if w.strip()]
        for w in words[1:]:
            out[w] = words[0]
    return out


def load_wordlist(path: Path | None) -> set[str]:
    return parse_wordlist(Path(path).read_text(encoding="utf-8")) if path else set()


def load_synonyms(path: Path | None) -> dict[str, str]:
    return parse_synonyms(Path(path).read_text(encoding="utf-8")) if path else {}


def tokenize(text: str, pos=("noun",), min_len: int = 2) -> list[str]:
    tags = {t for p in pos for t in POS_TAGS[p]}
    out = []
    for tok in _kiwi().tokenize(text):
        if tok.tag not in tags:
            continue
        # 동사·형용사는 TEXTOM 처럼 기본형('-다')으로 센다
        word = tok.form + "다" if tok.tag in ("VV", "VA") else tok.form
        if len(word) >= min_len:
            out.append(word)
    return out


def tokenize_plain(text: str, min_len: int = 2) -> list[str]:
    """형태소 분석 '선택안함': 원문을 공백·기호로만 나눈다."""
    return [w for w in re.findall(r"\w+", text) if len(w) >= min_len]


def tokenize_en(text: str, min_len: int = 2) -> list[str]:
    # ponytail: TEXTOM 은 CoreNLP. 여기선 영문 단어 + sklearn 영어 불용어만. 표제어 추출이 필요하면 spaCy 로 교체
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    words = re.findall(r"[a-z][a-z'-]*[a-z]|[a-z]", text.lower())
    return [w for w in words if len(w) >= min_len and w not in ENGLISH_STOP_WORDS]


def spam_filter(docs: list[dict], columns=("title", "content"), include=(), exclude=(), mode: str = "and") -> list[dict]:
    """TEXTOM 스팸 필터링. 포함 = 그 단어가 있어야 함, 제외 = 없어야 함. AND 는 조건 모두, OR 는 하나라도."""
    include, exclude = [w for w in include if w], [w for w in exclude if w]
    if not include and not exclude:
        return docs
    combine = all if mode == "and" else any

    def keep(doc):
        text = " ".join(str(doc.get(c, "")) for c in columns)
        return combine([w in text for w in include] + [w not in text for w in exclude])
    return [d for d in docs if keep(d)]


def refine(docs: list[dict], columns=("title", "content"), pos=("noun",), dedup=True,
           stopwords: set[str] | None = None, synonyms: dict[str, str] | None = None,
           user_words: set[str] | None = None, min_len: int = 2, morph: bool = True, language: str = "ko",
           dictionary: list[tuple[str, str]] | None = None, dedup_columns=None, spam: dict | None = None) -> list[dict]:
    """dictionary 는 사용자 사전 (변경할단어, 수정단어). 수정단어가 비면 제거.
    띄어쓰기가 있는 변경할단어('디지털 웰빙')는 원문에서 바꾸고, 수정단어는 한 단어로 등록한다."""
    stopwords, synonyms = stopwords or set(), synonyms or {}
    phrases = [(b, a) for b, a in dictionary or () if " " in b]
    words = {b: a for b, a in dictionary or () if " " not in b}
    if morph and language == "ko":
        for w in {*(user_words or ()), *(a for _, a in dictionary or () if a and " " not in a)}:
            _kiwi().add_user_word(w, "NNP")
    if spam:
        docs = spam_filter(docs, spam.get("columns") or columns, spam.get("include", ()), spam.get("exclude", ()),
                           spam.get("mode", "and"))
    seen, out = set(), []
    for doc in docs:
        text = " ".join(clean_text(doc.get(c, "")) for c in columns)
        if dedup:
            key = " ".join(clean_text(doc.get(c, "")) for c in dedup_columns) if dedup_columns else text
            if key in seen:
                continue
            seen.add(key)
        for before, after in phrases:
            text = text.replace(before, after)
        if not morph:
            tokens = tokenize_plain(text, min_len)
        elif language == "en":
            tokens = tokenize_en(text, min_len)
        else:
            tokens = tokenize(text, pos, min_len)
        tokens = [synonyms.get(t, t) for t in (words.get(t, t) for t in tokens)]
        out.append({**doc, "text": text, "tokens": [t for t in tokens if t and t not in stopwords]})
    return out
