"""정제 + 형태소 분석. TEXTOM 데이터 전처리를 따라 한다.

형태소 분석(사용/선택안함, 한국어/ENG, 품사, 사용자 사전) + 데이터 정제(완전일치 중복제거, 스팸 필터링).
결과 기준도 TEXTOM 과 같다: 한 글자 단어 포함, 명사에 의존명사·수사·대명사 포함, 동사·형용사는 어간('좋', '작').
중복 문서와 스팸 필터링에 걸린 문서는 번호를 지키려고 지우지 않고 비운다 (분석에서는 빠진다).
"""

import html
import re
from collections import Counter
from functools import cache
from pathlib import Path

POS_TAGS = {
    "noun": ("NNG", "NNP", "NNB", "NR", "NP"),
    "verb": ("VV",),
    "adjective": ("VA",),
    "foreign": ("SL",),
    "number": ("SN",),
}
TAG_POS = {t: p for p, tags in POS_TAGS.items() for t in tags}
POS_CATS = ("noun", "adjective", "verb", "foreign", "number", "etc")  # 분석 정보의 품사별 단어 수 순서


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


def tokenize(text: str, pos=("noun",), min_len: int = 1, cats: dict | None = None, kiwi=None) -> list[str]:
    """cats 를 주면 단어마다 품사(noun·verb·…)를 적는다 (분석 정보의 품사별 단어 수). kiwi 를 주면 공유 분석기 대신 그것으로 나눈다."""
    tags = {t for p in pos for t in POS_TAGS[p]}
    out = []
    for tok in (_kiwi() if kiwi is None else kiwi).tokenize(text):
        tag = tok.tag.split("-")[0]  # 불규칙 활용(VV-I, VA-I …)도 같은 품사로 센다
        if tag in tags and len(tok.form) >= min_len:
            out.append(tok.form)
            if cats is not None:
                cats.setdefault(tok.form, TAG_POS[tag])
    return out


def tokenize_plain(text: str, min_len: int = 1) -> list[str]:
    """형태소 분석 '선택안함': 원문을 공백·기호로만 나눈다."""
    return [w for w in re.findall(r"\w+", text) if len(w) >= min_len]


def tokenize_en(text: str, min_len: int = 1) -> list[str]:
    # ponytail: TEXTOM 은 CoreNLP. 여기선 영문 단어 + sklearn 영어 불용어만. 표제어 추출이 필요하면 spaCy 로 교체
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
    words = re.findall(r"[a-z][a-z'-]*[a-z]|[a-z]", text.lower())
    return [w for w in words if len(w) >= min_len and w not in ENGLISH_STOP_WORDS]


def spam_rules(spam: dict) -> list[dict]:
    """스팸 필터링 규칙 [{word, type: include|exclude, op: and|or}] (첫 규칙의 op 는 쓰지 않는다).
    예전 형식 {include, exclude, mode} 도 받는다."""
    if spam.get("rules") is not None:
        return [r for r in spam["rules"] if r.get("word")]
    mode = spam.get("mode", "and")
    return ([{"word": w, "type": "include", "op": mode} for w in spam.get("include", ()) if w]
            + [{"word": w, "type": "exclude", "op": mode} for w in spam.get("exclude", ()) if w])


def spam_keep(text: str, rules: list[dict]) -> bool:
    """TEXTOM 스팸 필터링: 포함 = 그 단어가 있는 문서만, 제외 = 그 단어가 있는 문서는 빼고. 규칙은 왼쪽부터 AND/OR 로 잇는다."""
    keep = None
    for r in rules:
        ok = (r["word"] in text) == (r.get("type", "include") == "include")
        keep = ok if keep is None else (keep and ok) if r.get("op", "and") == "and" else (keep or ok)
    return True if keep is None else keep


def spam_filter(docs: list[dict], columns=("title", "content"), include=(), exclude=(), mode: str = "and") -> list[dict]:
    rules = spam_rules({"include": include, "exclude": exclude, "mode": mode})
    return [d for d in docs if spam_keep(" ".join(str(d.get(c, "")) for c in columns), rules)]


def refine(docs: list[dict], columns=("title", "content"), pos=("noun",), dedup=True,
           stopwords: set[str] | None = None, synonyms: dict[str, str] | None = None,
           user_words: set[str] | None = None, min_len: int = 1, morph: bool = True, language: str = "ko",
           dictionary: list[tuple[str, str]] | None = None, dedup_columns=None, spam: dict | None = None,
           stats: dict | None = None) -> list[dict]:
    """dictionary 는 사용자 사전 (변경할단어, 수정단어). 수정단어가 비면 제거.
    띄어쓰기가 있는 변경할단어('디지털 웰빙')는 원문에서 바꾸고, 수정단어는 한 단어로 등록한다.
    stats 를 주면 stats['pos_counts'] 에 품사별 고유 단어 수를 넣는다."""
    stopwords, synonyms = stopwords or set(), synonyms or {}
    phrases = [(b, a) for b, a in dictionary or () if " " in b]
    words = {b: a for b, a in dictionary or () if " " not in b}
    kiwi = None
    if morph and language == "ko" and (new_words := {*(user_words or ()), *(a for _, a in dictionary or () if a and " " not in a)}):
        from kiwipiepy import Kiwi
        kiwi = Kiwi()  # 공유 분석기(_kiwi)에 등록하면 되돌릴 수 없어 사전 없는 다음 정제까지 바뀐다 → 이 호출만 쓰는 분석기에 등록한다
        for w in new_words:
            kiwi.add_user_word(w, "NNP")
    rules = spam_rules(spam) if spam else []
    spam_columns = (spam or {}).get("columns") or columns
    dedup_columns = tuple(dedup_columns or columns)
    seen, out, cats, final = {c: set() for c in dedup_columns}, [], {}, {}
    for doc in docs:
        excluded = bool(rules) and not spam_keep(" ".join(str(doc.get(c, "")) for c in spam_columns), rules)
        text = " ".join(clean_text(doc.get(c, "")) for c in columns)
        if dedup and not excluded:
            # 고른 컬럼마다 따로 본다: 어느 컬럼이든 앞 문서와 값이 같으면 중복 (빈 값은 비교하지 않음)
            values = {c: clean_text(doc.get(c, "")) for c in dedup_columns}
            if any(val and val in seen[c] for c, val in values.items()):
                excluded = True
            else:
                for c, val in values.items():
                    seen[c].add(val)
        # 빠진 문서도 품사별 단어 수에는 센다 (TEXTOM: 품사 기준 단어 개수는 원문을 기준으로 계산)
        if excluded and stats is None:
            out.append({**doc, "text": "", "tokens": []})
            continue
        for before, after in phrases:
            text = text.replace(before, after)
        if not morph:
            tokens = tokenize_plain(text, min_len)
        elif language == "en":
            tokens = tokenize_en(text, min_len)
        else:
            tokens = tokenize(text, pos, min_len, cats, kiwi)
        kept = []
        for t in tokens:
            m = words.get(t, t)
            m = synonyms.get(m, m)
            if m and m not in stopwords:
                kept.append(m)
                final.setdefault(m, cats.get(t, "etc"))
        out.append({**doc, "text": "", "tokens": []} if excluded else {**doc, "text": text, "tokens": kept})
    if stats is not None:
        counts = Counter(final.values())
        stats["pos_counts"] = {c: counts.get(c, 0) for c in POS_CATS}
    return out
