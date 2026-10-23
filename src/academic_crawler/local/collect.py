"""공식 검색 API 수집기: 네이버 검색 API(NAVER API HUB), 카카오(다음) 검색 API, YouTube Data API v3.

키가 없는 소스는 경고 후 건너뛴다. 날짜 범위를 지원하지 않는 API(네이버·카카오)는 결과를 받아서 날짜로 거른다.
기간을 주면 최신순, 안 주면 정확도순으로 받는다 (정확도순 결과는 날짜가 흩어져 기간 필터에 대부분 버려지므로).
"""

import logging
import os
import time
from datetime import date, datetime
from email.utils import parsedate_to_datetime

import httpx
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

NAVER = {"blog": "blog", "news": "news", "cafe": "cafearticle", "kin": "kin", "web": "webkr"}
DAUM = {"blog": "blog", "cafe": "cafe", "web": "web", "video": "vclip"}
SOURCES = [*(f"naver:{k}" for k in NAVER), *(f"daum:{k}" for k in DAUM), "youtube"]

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


def collect(keyword: str, sources: list[str], limit: int = 100, start: date | None = None, end: date | None = None,
            full_text: bool = False, delay: float = 0.5) -> list[dict]:
    docs = []
    with httpx.Client(timeout=30) as http:
        for src in sources:
            portal, _, kind = src.partition(":")
            try:
                if portal == "naver" and kind in NAVER:
                    got = _naver(http, kind, keyword, limit, start, end)
                elif portal == "daum" and kind in DAUM:
                    got = _daum(http, kind, keyword, limit, start, end)
                elif portal == "youtube":
                    got = _youtube(http, keyword, limit, start, end)
                else:
                    raise ValueError(f"알 수 없는 소스: {src} (가능: {', '.join(SOURCES)})")
            except MissingKey as e:
                log.warning("%s 건너뜀: .env 에 %s 가 없습니다", src, e)
                continue
            log.info("%s: %d건", src, len(got))
            docs += got
        if full_text:
            for doc in docs:
                if doc["source"] == "youtube":
                    continue
                time.sleep(delay)
                try:
                    doc["content"] = fetch_full_text(http, doc["url"]) or doc["content"]
                except httpx.HTTPError as e:
                    log.warning("본문 수집 실패 %s: %s", doc["url"], e)
    for doc in docs:
        doc["keyword"] = keyword
    return docs
