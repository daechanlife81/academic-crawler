"""정제 + 형태소 분석. TEXTOM 전처리(컬럼 선택, 형태소 품사 선택, 완전일치 중복 제거, 사용자 사전)를 따라 한다."""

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
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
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


def refine(docs: list[dict], columns=("title", "content"), pos=("noun",), dedup=True,
           stopwords: set[str] | None = None, synonyms: dict[str, str] | None = None,
           user_words: set[str] | None = None, min_len: int = 2) -> list[dict]:
    stopwords, synonyms = stopwords or set(), synonyms or {}
    for w in user_words or ():
        _kiwi().add_user_word(w, "NNP")
    seen, out = set(), []
    for doc in docs:
        text = " ".join(clean_text(doc.get(c, "")) for c in columns)
        if dedup:
            if text in seen:
                continue
            seen.add(text)
        tokens = [synonyms.get(t, t) for t in tokenize(text, pos, min_len)]
        out.append({**doc, "text": text, "tokens": [t for t in tokens if t not in stopwords]})
    return out
