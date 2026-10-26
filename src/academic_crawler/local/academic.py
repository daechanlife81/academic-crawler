"""학술 논문 수집: KCI(한국학술지인용색인) Open API 논문 검색 (articleSearch).

TEXTOM 의 학술(RISS) 자리다. RISS 검색 API 는 대학 등 비영리 기관만 신청할 수 있어 개인이 받을 수 있는 KCI 를 쓴다.
키(KCI_API_KEY)는 KCI 포털(www.kci.go.kr) 의 KCI 데이터 제공 > OPEN API > OPEN API 키신청에서 받는다 (API 서버는 open.kci.go.kr). 수집 단어를 논문명·키워드·초록에서 각각 찾아 합치고,
TEXTOM 처럼 단어마다 최대 1,000건까지 받는다.
"""

import logging
import math
import xml.etree.ElementTree as ET

import httpx

from . import limits
from .collect import KEYS, _env

log = logging.getLogger(__name__)

URL = "https://open.kci.go.kr/po/openapi/openApiSearch.kci"
FIELDS = ("title", "keyword", "abstract")  # 논문명 · 키워드 · 초록


class KciError(RuntimeError):
    pass


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


def parse(xml: bytes) -> tuple[int, list[dict]]:
    """articleSearch 응답 → (전체 건수, 논문 목록). 오류 응답이면 KciError."""
    root = ET.fromstring(xml)
    result = root.find("outputData/result")
    if result is not None and result.find("total") is None and result.findtext("resultMsg"):
        raise KciError(result.findtext("resultMsg"))
    docs = []
    for rec in root.iter("record"):
        art, journal = rec.find("articleInfo"), rec.find("journalInfo")
        if art is None:
            continue
        titles = {t.get("lang", "original"): _text(t) for t in art.iter("article-title")}
        abstracts = {a.get("lang", "original"): _text(a) for a in art.iter("abstract")}
        year, mon = (journal.findtext("pub-year", "") if journal is not None else "").strip(), \
            (journal.findtext("pub-mon", "") if journal is not None else "").strip()
        docs.append({
            "id": art.get("article-id", ""),
            "source": "kci:article",
            "title": titles.get("original") or next(iter(titles.values()), ""),
            "content": abstracts.get("original", ""),
            "abstract_en": " ".join(v for k, v in abstracts.items() if k != "original"),
            "url": _text(art.find("url")),
            "date": f"{year}-{mon.zfill(2)}-01" if year.isdigit() and mon.isdigit() else (f"{year}-01-01" if year.isdigit() else ""),
            "journal": _text(journal.find("journal-name")) if journal is not None else "",
            **({"doi": _text(art.find("doi"))} if _text(art.find("doi")) else {}),
            **({"authors": list(dict.fromkeys(_text(a) for a in art.iter("author") if _text(a)))}
               if any(_text(a) for a in art.iter("author")) else {}),
        })
    total = int(result.findtext("total", "0") or 0) if result is not None else len(docs)
    return total, docs


def collect(keywords: list[str], start_year: int, end_year: int, limit: int = limits.KCI["max"]) -> list[dict]:
    (key,) = _env(*KEYS["kci"])
    page_size, out = limits.KCI["page"], []
    with httpx.Client(timeout=30) as http:
        for kw in keywords:
            seen: dict[str, dict] = {}
            for field in FIELDS:
                for page in range(1, math.ceil(limit / page_size) + 1):
                    # 활용가이드: title 은 필수 파라미터다. 키워드·초록 검색도 빈 title 을 함께 보낸다
                    # (title 만 비고 다른 조건이 없을 때가 '검색 조건이 없습니다' 오류)
                    r = http.get(URL, params={"apiCode": "articleSearch", "key": key, "title": "", field: kw, "page": page,
                                              "displayCount": page_size, "dateFrom": f"{start_year}01", "dateTo": f"{end_year}12"})
                    if not r.is_success:  # raise_for_status 의 메시지에는 key 가 든 URL 이 들어간다
                        raise KciError(f"KCI 응답 오류 (HTTP {r.status_code})")
                    total, docs = parse(r.content)
                    for d in docs:
                        seen.setdefault(d["id"] or d["url"], d)
                    if page * page_size >= total or len(seen) >= limit:
                        break
                if len(seen) >= limit:
                    break
            got = list(seen.values())[:limit]
            log.info("KCI %s: %d건", kw, len(got))
            out += [{**d, "keyword": kw} for d in got]
    return out
