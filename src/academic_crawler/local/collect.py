"""공식 검색 API 수집기: 네이버 검색 API(NAVER API HUB), 카카오(다음) 검색 API, YouTube Data API v3, Google News RSS.

키가 없는 소스는 경고 후 건너뛴다. 날짜 범위를 지원하지 않는 API(네이버·카카오)는 결과를 받아서 날짜로 거른다.
기간을 주면 최신순, 안 주면 정확도순으로 받는다 (정확도순 결과는 날짜가 흩어져 기간 필터에 대부분 버려지므로).

TEXTOM 연산자("" 정확히 일치, +포함, -제외, | 하나 이상)는 TEXTOM 처럼 네이버·구글에만 적용한다.
NAVER API HUB 는 | 만 알아듣고 "" · + · - 는 무시하므로(2026-10 실측) -단어와 "구절"은 받은 문서(제목 + 요약)에서 거른다.
+ 는 거르지 않는다 (요약이 짧아 맞는 문서까지 빠진다).
수집단위(일·주·월·년)는 날짜를 지정할 수 있는 YouTube·구글 뉴스에서만 요청을 기간별로 나눈다.
"""

import html
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

NAVER = {"blog": "blog", "news": "news", "cafe": "cafearticle", "kin": "kin", "web": "webkr"}
DAUM = {"blog": "blog", "cafe": "cafe", "web": "web", "video": "vclip"}
SOURCES = [*(f"naver:{k}" for k in NAVER), *(f"daum:{k}" for k in DAUM), "google:news", "youtube"]
# TEXTOM 채널 중 공식 경로가 없어 수집할 수 없는 것 (화면에는 비활성으로 보인다)
UNAVAILABLE = {
    "daum:news": "카카오(다음) 검색 API 에 뉴스 검색이 없습니다.",
    "google:web": "Google Custom Search API 가 신규 가입을 받지 않고 2027-01-01 에 종료됩니다.",
    "google:facebook": "Google Custom Search API 가 신규 가입을 받지 않고 2027-01-01 에 종료됩니다.",
}
UNITS = ("D", "W", "M", "Y")

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/154 Safari/537.36"}


class MissingKey(RuntimeError):
    pass


def _env(*names: str) -> list[str]:
    values = [os.environ.get(n, "") for n in names]
    if not all(values):
        raise MissingKey(", ".join(n for n, v in zip(names, values) if not v))
    return values


def _in_range(d: date | None, start: date | None, end: date | None) -> bool:
    return d is None or ((start is None or d >= start) and (end is None or d <= end))


def parse_query(q: str) -> dict:
    """TEXTOM 연산자 해석. naver: 네이버에 보낼 질의(| 유지, -단어·+ 제거), plain: 연산자를 뺀 질의,
    exclude: -단어, phrases: "정확히 일치" 구절."""
    exclude = [t.strip('"') for t in re.findall(r'(?:^|\s)-("[^"]+"|\S+)', q)]
    base = re.sub(r'(?:^|\s)-("[^"]+"|\S+)', " ", q)
    naver = re.sub(r"\s+", " ", re.sub(r"(?:^|\s)\+", " ", base)).strip()
    plain = re.sub(r"\s+", " ", re.sub(r'["+|]', " ", base)).strip()
    return {"raw": q.strip(), "naver": naver, "plain": plain, "exclude": exclude, "phrases": re.findall(r'"([^"]+)"', base)}


def _matches(doc: dict, q: dict) -> bool:
    text = html.unescape(re.sub(r"<[^>]+>", "", f"{doc['title']} {doc['content']}"))
    return all(p in text for p in q["phrases"]) and not any(x in text for x in q["exclude"])


def periods(start: date | None, end: date | None, unit: str | None) -> list[tuple[date | None, date | None]]:
    """수집단위로 기간을 나눈다 (일·주·월·년). 단위가 없으면 통째로."""
    if not unit or not start or not end:
        return [(start, end)]
    out, cur = [], start
    while cur <= end:
        if unit == "D":
            nxt = cur
        elif unit == "W":
            nxt = cur + timedelta(days=6)
        elif unit == "M":
            nxt = (cur.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        else:
            nxt = date(cur.year, 12, 31)
        nxt = min(nxt, end)
        out.append((cur, nxt))
        cur = nxt + timedelta(days=1)
    return out


def _naver_date(item: dict) -> date | None:
    if item.get("postdate"):
        return datetime.strptime(item["postdate"], "%Y%m%d").date()
    if item.get("pubDate"):
        return parsedate_to_datetime(item["pubDate"]).date()
    return None


def _naver(http: httpx.Client, kind: str, keyword: str, limit: int, start, end) -> list[dict]:
    cid, secret = _env("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET")
    headers = {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret}
    out = []
    for offset in range(1, min(limit, 1000) + 1, 100):  # API 한계: start <= 1000, display <= 100
        # 2026-07 부터 개발자센터(openapi.naver.com) 신규 신청 중단 → 네이버 클라우드 NAVER API HUB 키 사용
        r = http.get(f"https://naverapihub.apigw.ntruss.com/search/v1/{NAVER[kind]}", headers=headers,
                     params={"query": keyword, "display": 100, "start": offset, "sort": "date" if start or end else "sim"})
        r.raise_for_status()
        items = r.json().get("items", [])
        for it in items:
            d = _naver_date(it)
            if _in_range(d, start, end):
                out.append({"source": f"naver:{kind}", "title": it.get("title", ""), "content": it.get("description", ""),
                            "url": it.get("originallink") or it.get("link", ""), "date": d.isoformat() if d else ""})
        if len(items) < 100 or len(out) >= limit:
            break
    return out[:limit]


def _daum(http: httpx.Client, kind: str, keyword: str, limit: int, start, end) -> list[dict]:
    (key,) = _env("KAKAO_REST_KEY")
    size, pages = (30, 15) if kind == "video" else (50, 50)  # API 한계: vclip page <= 15, 나머지 page <= 50
    out = []
    for page in range(1, pages + 1):
        r = http.get(f"https://dapi.kakao.com/v2/search/{DAUM[kind]}", headers={"Authorization": f"KakaoAK {key}"},
                     params={"query": keyword, "size": size, "page": page, "sort": "recency" if start or end else "accuracy"})
        r.raise_for_status()
        body = r.json()
        for it in body.get("documents", []):
            d = datetime.fromisoformat(it["datetime"]).date() if it.get("datetime") else None
            if _in_range(d, start, end):
                out.append({"source": f"daum:{kind}", "title": it.get("title", ""), "content": it.get("contents", ""),
                            "url": it.get("url", ""), "date": d.isoformat() if d else ""})
        if body.get("meta", {}).get("is_end", True) or len(out) >= limit:
            break
    return out[:limit]


def _youtube(http: httpx.Client, keyword: str, limit: int, start, end) -> list[dict]:
    (key,) = _env("YOUTUBE_API_KEY")
    params = {"part": "snippet", "q": keyword, "type": "video", "maxResults": 50, "key": key, "regionCode": "KR",
              "relevanceLanguage": "ko"}
    if start:
        params["publishedAfter"] = f"{start.isoformat()}T00:00:00Z"
    if end:
        params["publishedBefore"] = f"{end.isoformat()}T23:59:59Z"
    out = []
    while len(out) < limit:
        r = http.get("https://www.googleapis.com/youtube/v3/search", params=params)
        r.raise_for_status()
        body = r.json()
        for it in body.get("items", []):
            sn = it["snippet"]
            out.append({"source": "youtube", "title": sn["title"], "content": sn.get("description", ""),
                        "url": f"https://www.youtube.com/watch?v={it['id']['videoId']}", "date": sn["publishedAt"][:10]})
        if not body.get("nextPageToken"):
            break
        params["pageToken"] = body["nextPageToken"]
    return out[:limit]


def _google_news(http: httpx.Client, query: str, limit: int, start, end) -> list[dict]:
    """Google News RSS 검색 (키 없음, 질의당 약 100건). 본문 요약이 없어 제목을 본문으로 쓴다."""
    q = query
    if start:
        q += f" after:{start.isoformat()}"
    if end:
        q += f" before:{(end + timedelta(days=1)).isoformat()}"
    r = http.get("https://news.google.com/rss/search", params={"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}, headers=UA)
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        title, press = it.findtext("title", ""), it.findtext("source", "")
        if press and title.endswith(f" - {press}"):
            title = title[: -len(press) - 3]
        pub = it.findtext("pubDate")
        d = parsedate_to_datetime(pub).date() if pub else None
        if _in_range(d, start, end):
            out.append({"source": "google:news", "title": title, "content": title, "url": it.findtext("link", ""),
                        "date": d.isoformat() if d else ""})
    return out[:limit]


def fetch_full_text(http: httpx.Client, url: str) -> str:
    """원문 페이지 본문 추출. 네이버 블로그는 iframe 대신 모바일 페이지를 읽는다."""
    if "blog.naver.com" in url:
        url = url.replace("://blog.naver.com", "://m.blog.naver.com")
    r = http.get(url, headers=UA, follow_redirects=True)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    node = (soup.select_one(".se-main-container, #postViewArea, #dic_area, #articleBodyContents, article, main")
            or soup.body or soup)
    return node.get_text(" ", strip=True)


def collect(keyword: str | list[str], sources: list[str], limit: int | None = None, start: date | None = None,
            end: date | None = None, full_text: bool = False, delay: float = 0.5, unit: str | None = None) -> list[dict]:
    """keyword 여러 개면 한 번에 모아 문서마다 keyword 를 남긴다. limit 이 없으면 소스별 API 최대치까지 받는다."""
    keywords = [keyword] if isinstance(keyword, str) else [k for k in keyword if k.strip()]
    if unit and unit not in UNITS:
        raise ValueError(f"수집단위는 {', '.join(UNITS)} 중 하나")
    docs = []
    with httpx.Client(timeout=30) as http:
        for kw in keywords:
            q = parse_query(kw)
            got_kw = []
            for src in sources:
                portal, _, kind = src.partition(":")
                try:
                    if src in UNAVAILABLE:
                        log.warning("%s 건너뜀: %s", src, UNAVAILABLE[src])
                        continue
                    if portal == "naver" and kind in NAVER:
                        got = [d for d in _naver(http, kind, q["naver"], limit or 1000, start, end) if _matches(d, q)]
                    elif portal == "daum" and kind in DAUM:
                        got = _daum(http, kind, q["plain"], limit or 2500, start, end)
                    elif portal == "youtube":  # 수집단위를 쓰면 기간마다 검색 1회(50건, 할당량 100)
                        got = [d for s, e in periods(start, end, unit)
                               for d in _youtube(http, q["plain"], limit or (50 if unit else 500), s, e)]
                    elif src == "google:news":  # 기간 경계에서 겹칠 수 있어 링크로 중복을 없앤다
                        got = list({d["url"]: d for s, e in periods(start, end, unit)
                                    for d in _google_news(http, q["raw"], limit or 1000, s, e)}.values())
                    else:
                        raise ValueError(f"알 수 없는 소스: {src} (가능: {', '.join(SOURCES)})")
                except MissingKey as e:
                    log.warning("%s 건너뜀: .env 에 %s 가 없습니다", src, e)
                    continue
                log.info("%s %s: %d건", kw, src, len(got))
                got_kw += got
            for doc in got_kw:
                doc["keyword"] = kw
            docs += got_kw
        if full_text:
            for doc in docs:
                if doc["source"] in ("youtube", "google:news"):
                    continue
                time.sleep(delay)
                try:
                    doc["content"] = fetch_full_text(http, doc["url"]) or doc["content"]
                except httpx.HTTPError as e:
                    log.warning("본문 수집 실패 %s: %s", doc["url"], e)
    return docs


def counts(keyword: str) -> list[dict]:
    """채널별 검색 결과 수 (TEXTOM '단어 검색량' 자리). 키가 없는 포털은 total 이 None."""
    q, out = parse_query(keyword), []
    with httpx.Client(timeout=20) as http:
        for kind, path in NAVER.items():
            try:
                cid, secret = _env("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET")
                r = http.get(f"https://naverapihub.apigw.ntruss.com/search/v1/{path}", params={"query": q["naver"], "display": 1},
                             headers={"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret})
                r.raise_for_status()
                total = r.json().get("total")
            except MissingKey:
                total = None
            out.append({"source": f"naver:{kind}", "total": total})
        for kind, path in DAUM.items():
            try:
                (key,) = _env("KAKAO_REST_KEY")
                r = http.get(f"https://dapi.kakao.com/v2/search/{path}", params={"query": q["plain"], "size": 1},
                             headers={"Authorization": f"KakaoAK {key}"})
                r.raise_for_status()
                total = r.json().get("meta", {}).get("total_count")
            except MissingKey:
                total = None
            out.append({"source": f"daum:{kind}", "total": total})
    return out
