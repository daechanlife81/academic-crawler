"""공식 검색 API 수집기: 네이버 검색 API(NAVER API HUB), 카카오(다음) 검색 API, YouTube Data API v3, Google News RSS,
Serper 검색 API(구글 웹문서·구글페이스북, 유료 크레딧).

키가 없는 소스는 경고 후 건너뛴다. 날짜 범위를 지원하지 않는 API(네이버·카카오)는 결과를 받아서 날짜로 거른다.
기간을 주면 최신순, 안 주면 정확도순으로 받는다 (정확도순 결과는 날짜가 흩어져 기간 필터에 대부분 버려지므로).

TEXTOM 연산자("" 정확히 일치, +포함, -제외, | 하나 이상)는 TEXTOM 처럼 네이버·구글에만 적용한다.
NAVER API HUB 는 | 만 알아듣고 "" · + · - 는 무시하므로(2026-10 실측) -단어와 "구절"은 받은 문서(제목 + 요약)에서 거른다.
+ 는 거르지 않는다 (요약이 짧아 맞는 문서까지 빠진다).
수집단위(일·주·월·년)는 날짜를 지정할 수 있는 YouTube·구글(뉴스·웹문서·페이스북)에서만 요청을 기간별로 나눈다.
"""

import html
import ipaddress
import logging
import math
import os
import re
import socket
import time
import xml.etree.ElementTree as ET
from contextlib import suppress
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
from bs4 import BeautifulSoup

from . import limits

log = logging.getLogger(__name__)

NAVER = {"blog": "blog", "news": "news", "cafe": "cafearticle", "kin": "kin", "web": "webkr"}
DAUM = {"blog": "blog", "cafe": "cafe", "web": "web", "video": "vclip"}
# Serper 로 받는 구글 채널 → 검색어 뒤에 붙일 조건 (구글페이스북 = 구글에서 찾은 페이스북 문서)
SERPER = {"google:web": "", "google:facebook": " site:facebook.com"}
SERPER_URL = "https://google.serper.dev"
SOURCES = [*(f"naver:{k}" for k in NAVER), *(f"daum:{k}" for k in DAUM), "google:web", "google:news", "google:facebook", "youtube"]
# TEXTOM 채널 중 공식 경로가 없어 수집할 수 없는 것 (화면에는 비활성으로 보인다)
UNAVAILABLE = {"daum:news": "카카오(다음) 검색 API 에 뉴스 검색이 없습니다. 빅카인즈 뉴스 엑셀을 보유데이터로 올리거나 네이버·구글 뉴스 채널을 쓰세요."}
UNITS = ("D", "W", "M", "Y")
# 채널(없으면 포털)마다 .env 키 이름. 화면에는 있는지 없는지만 알린다
KEYS = {"naver": ("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET"), "daum": ("KAKAO_REST_KEY",), "youtube": ("YOUTUBE_API_KEY",),
        "google:news": (), "google:web": ("SERPER_API_KEY",), "google:facebook": ("SERPER_API_KEY",), "kci": ("KCI_API_KEY",)}

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/154 Safari/537.36"}
REDIRECTS = 5  # 본문 요청이 따라가는 최대 이동 횟수


class MissingKey(RuntimeError):
    pass


class SerperError(RuntimeError):
    pass


def _env(*names: str) -> list[str]:
    values = [os.environ.get(n, "") for n in names]
    if not all(values):
        raise MissingKey(", ".join(n for n, v in zip(names, values) if not v))
    return values


def has_key(channel: str) -> bool:
    names = KEYS[channel] if channel in KEYS else KEYS[channel.partition(":")[0]]
    return all(os.environ.get(n) for n in names)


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
    cid, secret = _env(*KEYS["naver"])
    headers = {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret}
    page, out = limits.NAVER["page"], []
    # API 한계: start <= 1000, display <= 100. 최신순 앞쪽이 모두 기간보다 새 글일 수 있어 limit 과 무관하게 끝까지 넘긴다
    for offset in range(1, limits.NAVER["max"] + 1, page):
        # 2026-07 부터 개발자센터(openapi.naver.com) 신규 신청 중단 → 네이버 클라우드 NAVER API HUB 키 사용
        r = http.get(f"https://naverapihub.apigw.ntruss.com/search/v1/{NAVER[kind]}", headers=headers,
                     params={"query": keyword, "display": page, "start": offset, "sort": "date" if start or end else "sim"})
        r.raise_for_status()
        items = r.json().get("items", [])
        for it in items:
            d = _naver_date(it)
            if _in_range(d, start, end):
                out.append({"source": f"naver:{kind}", "title": it.get("title", ""), "content": it.get("description", ""),
                            "url": it.get("originallink") or it.get("link", ""), "date": d.isoformat() if d else ""})
        if len(items) < page or len(out) >= limit:
            break
    return out[:limit]


def _daum(http: httpx.Client, kind: str, keyword: str, limit: int, start, end) -> list[dict]:
    (key,) = _env(*KEYS["daum"])
    lim = limits.DAUM  # API 한계: vclip page <= 15, 나머지 page <= 50
    size, pages = (lim["video_page"], lim["video_pages"]) if kind == "video" else (lim["page"], lim["pages"])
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


def _youtube_limit(limit: int | None, unit: str | None) -> int:
    """기간마다 받을 YouTube 건수. 수집단위가 있으면 검색 1회(50건), 없으면 10회(500건)."""
    return limit or (limits.YOUTUBE["page"] if unit else limits.YOUTUBE["page"] * limits.YOUTUBE["pages"])


def _youtube_quota(r: httpx.Response) -> bool:
    """하루 검색 한도를 넘어 YouTube 가 거절했는지 (403 quotaExceeded·dailyLimitExceeded)."""
    if r.status_code != 403:
        return False
    try:
        errors = r.json().get("error", {}).get("errors", [])
    except ValueError:
        return False
    return any(e.get("reason") in ("quotaExceeded", "dailyLimitExceeded") for e in errors)


def _youtube(http: httpx.Client, keyword: str, limit: int, start, end, unit) -> list[dict]:
    """YouTube 검색. 수집단위를 쓰면 기간마다 limit 건까지 받는다.
    하루 검색 한도를 넘으면 경고하고 그때까지 받은 문서를 돌려준다 (다른 채널 수집은 이어진다)."""
    (key,) = _env(*KEYS["youtube"])
    out = []
    for s, e in periods(start, end, unit):
        params = {"part": "snippet", "q": keyword, "type": "video", "maxResults": limits.YOUTUBE["page"], "key": key,
                  "regionCode": "KR", "relevanceLanguage": "ko"}
        if s:
            params["publishedAfter"] = f"{s.isoformat()}T00:00:00Z"
        if e:
            params["publishedBefore"] = f"{e.isoformat()}T23:59:59Z"
        got = []
        for _ in range(math.ceil(limit / limits.YOUTUBE["page"])):  # estimate() 가 알린 검색 횟수 안에서 (쪽이 짧게 와도 더 묻지 않는다)
            r = http.get("https://www.googleapis.com/youtube/v3/search", params=params)
            if _youtube_quota(r):
                log.warning("YouTube 하루 검색 한도(%d회)를 넘어 수집을 멈춥니다 (%d건까지 받음)",
                            limits.YOUTUBE["day_searches"], len(out) + len(got[:limit]))
                return out + got[:limit]
            if not r.is_success:  # raise_for_status 의 메시지에는 key 가 든 URL 이 들어간다
                raise httpx.HTTPStatusError(f"YouTube 응답 오류 (HTTP {r.status_code})", request=r.request, response=r)
            body = r.json()
            for it in body.get("items", []):
                sn = it["snippet"]
                got.append({"source": "youtube", "title": sn["title"], "content": sn.get("description", ""),
                            "url": f"https://www.youtube.com/watch?v={it['id']['videoId']}", "date": sn["publishedAt"][:10]})
            if len(got) >= limit or not body.get("nextPageToken"):
                break
            params["pageToken"] = body["nextPageToken"]
        out += got[:limit]
    return out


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


def _serper_tbs(start: date | None, end: date | None) -> str | None:
    """구글 기간 지정 tbs (cdr:1,cd_min:M/D/YYYY,cd_max:M/D/YYYY). 기간이 없으면 None."""
    bounds = [f"{k}:{d.month}/{d.day}/{d.year}" for k, d in (("cd_min", start), ("cd_max", end)) if d]
    return ",".join(["cdr:1", *bounds]) if bounds else None


_AGO = {"분": 0, "시간": 0, "일": 1, "주": 7, "개월": 30, "년": 365, "minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}


def _serper_date(text: str, today: date) -> date | None:
    """구글 결과 날짜: '2024. 10. 1.', '2024-10-01', '2024년 10월 1일', 'Oct 1, 2024', '1 Oct 2024' 또는
    '3일 전', '어제', '2 days ago' 같은 상대 날짜 (주 7일, 달 30일, 년 365일로 어림). 모르면 None."""
    t = (text or "").strip().lower()
    if t in ("어제", "yesterday"):
        return today - timedelta(days=1)
    if m := re.fullmatch(r"(\d+)\s*(분|시간|일|주|개월|년)\s*전", t) or re.fullmatch(r"(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago", t):
        return today - timedelta(days=int(m[1]) * _AGO[m[2]])
    if m := re.fullmatch(r"(\d{4})\s*[.\-년]\s*(\d{1,2})\s*[.\-월]\s*(\d{1,2})\s*[.일]?", t):
        with suppress(ValueError):  # 13월 같은 없는 날짜
            return date(int(m[1]), int(m[2]), int(m[3]))
        return None
    for fmt in ("%b %d, %Y", "%d %b %Y"):
        with suppress(ValueError):
            return datetime.strptime(t, fmt).date()
    return None


def serper_pages(limit: int | None) -> int:
    """기간마다 요청할 Serper 쪽 수 (1쪽 = 10건 = 크레딧 1개). limit 이 없으면 최대 10쪽."""
    if not limit:
        return limits.SERPER["pages"]
    return min(limits.SERPER["pages"], max(1, math.ceil(limit / limits.SERPER["page"])))


def _serper_refused(r: httpx.Response) -> str | None:
    """크레딧이 떨어졌거나 키가 틀려 Serper 가 거절한 이유 (한국어). 거절이 아니면 None."""
    if r.is_success:
        return None
    try:
        msg = str(r.json().get("message", "")).lower()
    except ValueError:
        msg = ""
    if "credit" in msg:
        return "Serper 크레딧이 모자랍니다."
    if r.status_code in (401, 403) or "unauthorized" in msg or "api key" in msg:
        return "Serper API 키가 맞지 않습니다."
    return None


def _serper(http: httpx.Client, src: str, query: str, limit: int | None, start, end, unit) -> list[dict]:
    """구글 웹문서·구글페이스북 (Serper 검색 API, 요청 1회 = 크레딧 1개 = 10건). 수집단위를 쓰면 기간마다 받는다.
    날짜는 구글이 tbs 로 이미 걸렀고 상대 날짜는 어림값이라 기간으로 다시 거르지 않는다.
    크레딧이 떨어지거나 키가 틀리면 경고하고 그때까지 받은 문서를 돌려준다."""
    (key,) = _env(*KEYS[src])
    size, pages, today = limits.SERPER["page"], serper_pages(limit), date.today()
    out: dict[str, dict] = {}
    for s, e in periods(start, end, unit):
        body = {"q": query + SERPER[src], "gl": "kr", "hl": "ko", "num": size}
        if tbs := _serper_tbs(s, e):
            body["tbs"] = tbs
        got = []
        for page in range(1, pages + 1):
            r = http.post(f"{SERPER_URL}/search", headers={"X-API-KEY": key}, json={**body, "page": page})
            if refused := _serper_refused(r):
                break
            r.raise_for_status()
            items = r.json().get("organic", [])
            for it in items:
                d = _serper_date(it.get("date", ""), today)
                got.append({"source": src, "title": it.get("title", ""), "content": it.get("snippet", ""),
                            "url": it.get("link", ""), "date": d.isoformat() if d else ""})
            if len(items) < size:
                break
        for doc in got[:limit or None]:  # 기간 경계에서 겹칠 수 있어 링크로 중복을 없앤다
            out.setdefault(doc["url"], doc)
        if refused:
            log.warning("%s 수집을 멈춥니다 (%d건까지 받음): %s", src, len(out), refused)
            break
    return list(out.values())


def serper_balance() -> int:
    """Serper 남은 크레딧 (GET /account 는 크레딧이 들지 않는다). 키가 없으면 MissingKey, 실패하면 SerperError (키는 메시지에 없다)."""
    (key,) = _env(*KEYS["google:web"])
    try:
        r = httpx.get(f"{SERPER_URL}/account", headers={"X-API-KEY": key}, timeout=5)
        if not r.is_success:
            raise SerperError(_serper_refused(r) or f"Serper 응답 오류입니다 (HTTP {r.status_code}).")
        return int(r.json()["balance"])
    except httpx.HTTPError as e:
        raise SerperError("Serper 에 연결하지 못했습니다.") from e
    except (KeyError, TypeError, ValueError) as e:
        raise SerperError("Serper 응답을 읽지 못했습니다.") from e


def estimate(n_keywords: int, sources: list[str], start: date | None, end: date | None, unit: str | None,
             limit: int | None = None) -> dict:
    """수집 전에 알리는 최대 사용량 (요청하지 않고 계산). 짧은 쪽에서 멈추므로 실제로는 더 적게 든다."""
    n, chosen = len(periods(start, end, unit)), set(sources)
    youtube = math.ceil(_youtube_limit(limit, unit) / limits.YOUTUBE["page"]) if "youtube" in chosen else 0
    return {"serper_credits": n_keywords * len(chosen & SERPER.keys()) * n * serper_pages(limit),
            "youtube_searches": n_keywords * n * youtube}


def _addresses(host: str) -> list[str]:
    """호스트가 풀리는 주소들 (테스트는 DNS 를 막으므로 이 함수를 바꿔 끼운다)."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _public(host: str | None) -> bool:
    """공인 주소로만 풀리는 호스트인가. 검색 결과(나 그 이동)가 이 컴퓨터·내부망을 가리키면 그 응답이 문서 본문으로 저장된다."""
    try:
        addrs = _addresses(host or "")
    except OSError:
        return False
    return bool(addrs) and all(ipaddress.ip_address(a).is_global for a in addrs)


def fetch_full_text(http: httpx.Client, url: str) -> str:
    """원문 페이지 본문 추출. 네이버 블로그는 iframe 대신 모바일 페이지를 읽는다.
    이동(redirect)은 REDIRECTS 번까지 직접 따라가며 hop 마다 http(s)·공인 주소인지 본다. 아니면 다른 실패처럼 httpx.HTTPError."""
    if "blog.naver.com" in url:
        url = url.replace("://blog.naver.com", "://m.blog.naver.com")
    for _ in range(REDIRECTS + 1):
        target = httpx.URL(url)
        if target.scheme not in ("http", "https") or not _public(target.host):
            raise httpx.HTTPError(f"공개 주소가 아니라 읽지 않습니다: {url}")
        r = http.get(url, headers=UA, follow_redirects=False)
        if r.next_request is None:
            break
        url = str(r.next_request.url)
    else:
        raise httpx.TooManyRedirects(f"이동이 {REDIRECTS}번을 넘었습니다: {url}", request=r.request)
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
                        got = [d for d in _naver(http, kind, q["naver"], limit or limits.NAVER["max"], start, end) if _matches(d, q)]
                    elif portal == "daum" and kind in DAUM:
                        got = _daum(http, kind, q["plain"], limit or limits.DAUM["page"] * limits.DAUM["pages"], start, end)
                    elif portal == "youtube":  # 수집단위를 쓰면 기간마다 검색 1회(50건)
                        got = _youtube(http, q["plain"], _youtube_limit(limit, unit), start, end, unit)
                    elif src == "google:news":  # 기간 경계에서 겹칠 수 있어 링크로 중복을 없앤다
                        got = list({d["url"]: d for s, e in periods(start, end, unit)
                                    for d in _google_news(http, q["raw"], limit or 1000, s, e)}.values())
                    elif src in SERPER:
                        got = _serper(http, src, q["raw"], limit, start, end, unit)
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
                if doc["source"] in ("youtube", "google:news", "google:facebook"):  # 페이스북은 로그인 화면이 나온다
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
                cid, secret = _env(*KEYS["naver"])
                r = http.get(f"https://naverapihub.apigw.ntruss.com/search/v1/{path}", params={"query": q["naver"], "display": 1},
                             headers={"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret})
                r.raise_for_status()
                total = r.json().get("total")
            except MissingKey:
                total = None
            out.append({"source": f"naver:{kind}", "total": total})
        for kind, path in DAUM.items():
            try:
                (key,) = _env(*KEYS["daum"])
                r = http.get(f"https://dapi.kakao.com/v2/search/{path}", params={"query": q["plain"], "size": 1},
                             headers={"Authorization": f"KakaoAK {key}"})
                r.raise_for_status()
                total = r.json().get("meta", {}).get("total_count")
            except MissingKey:
                total = None
            out.append({"source": f"daum:{kind}", "total": total})
    return out
