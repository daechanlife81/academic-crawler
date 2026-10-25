"""키워드 정제 (TEXTOM 정제리스트 [바로편집]): 정제된 단어를 바꾸거나 지우고, 붙여 쓸 연속어를 추천한다."""

import math
from collections import Counter

import pandas as pd


def _has(toks: list[str], word: str) -> bool:
    seq = word.split()
    return any(toks[i:i + len(seq)] == seq for i in range(len(toks) - len(seq) + 1))


def apply_edits(token_docs: list[dict], changes: list[tuple[str, str]],
                drop: list[str] = ()) -> tuple[list[dict], list[dict]]:
    """changes = [(정제 전, 정제 후)]. 정제 후가 비면 제거. 정제 전에 띄어쓰기가 있으면 이어진 단어들을 한 단어로 묶는다.
    drop = 이 단어를 포함한 문서를 데이터에서 제거한다 (번호를 지키려고 행은 비운다).
    대소문자 구분·정확한 일치. (새 docs, [{before, after, count, drop?}]) 를 돌려준다."""
    changes = [(b, a) for b, a in changes if b.split()]  # 단어가 없는(공백뿐인) 정제 전은 모든 자리에 맞아 끝나지 않는다
    drop = [w for w in drop if w.split()]  # 마찬가지로 모든 문서를 지운다
    single = {b: a for b, a in changes if " " not in b}
    seqs = sorted(((b.split(), a) for b, a in changes if " " in b), key=lambda x: -len(x[0]))
    counts, dropped = Counter(), Counter()
    out = []
    for doc in token_docs:
        hit = [w for w in drop if _has(doc["tokens"], w)]
        if hit:
            dropped.update(hit)
            out.append({**doc, "tokens": []})
            continue
        toks, new, i = doc["tokens"], [], 0
        while i < len(toks):
            for seq, after in seqs:
                if toks[i:i + len(seq)] == seq:
                    counts[" ".join(seq)] += 1
                    if after:
                        new.append(after)
                    i += len(seq)
                    break
            else:
                t = toks[i]
                if t in single:
                    counts[t] += 1
                    if single[t]:
                        new.append(single[t])
                else:
                    new.append(t)
                i += 1
        out.append({**doc, "tokens": new})
    return out, ([{"before": b, "after": a, "count": counts[b]} for b, a in changes]
                 + [{"before": w, "after": "", "count": dropped[w], "drop": True} for w in drop])


def suggest(token_docs: list[dict], n: int = 2, top: int = 100, min_count: int = 3) -> pd.DataFrame:
    """함께 붙어 나오는 N개 연속어를 추천한다 (TEXTOM 'AI 자동정제' 자리).
    # ponytail: 빈도 × PMI 점수. 언어모델 기반 추천이 필요하면 교체
    """
    uni = Counter(t for d in token_docs for t in d["tokens"])
    grams = Counter(tuple(d["tokens"][i:i + n]) for d in token_docs for i in range(len(d["tokens"]) - n + 1))
    total = sum(uni.values()) or 1
    rows = []
    for g, c in grams.items():
        if c < min_count or len(set(g)) < n:
            continue
        pmi = math.log(c * total ** (n - 1) / math.prod(uni[t] for t in g))
        rows.append({"ngram": " ".join(g), "freq": c, "score": round(c * pmi, 3), "suggest": "".join(g)})
    df = pd.DataFrame(rows, columns=["ngram", "freq", "score", "suggest"])
    return df[df["score"] > 0].sort_values("score", ascending=False, ignore_index=True).head(top)
