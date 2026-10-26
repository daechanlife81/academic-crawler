"""API 한도 수치. 수집기가 지키는 값(page·max·pages)과 안내용 벤더 한도(바뀔 수 있음)를 한 곳에 둔다.
화면(GET /api/limits), CLI 도움말, README 표가 이 값을 쓴다."""

NAVER = {"page": 100, "max": 1000, "month": 775_000, "rps": 50}  # 수집기가 쓰는 값: page, max (start <= 1000)
DAUM = {"page": 50, "pages": 50, "video_page": 30, "video_pages": 15,  # 수집기가 쓰는 값: page, pages, video_*
        "typical_max": 1000, "day": 30_000, "day_total": 50_000}
YOUTUBE = {"page": 50, "pages": 10, "day_searches": 100}  # 수집기가 쓰는 값: page, pages (수집단위가 없으면 500건)
GOOGLE_NEWS = {"per_request": 100}
SERPER = {"page": 10, "pages": 10, "free": 2_500}  # 수집기가 쓰는 값: page, pages (기간마다 100건 = 크레딧 10개)
KCI = {"page": 100, "max": 1000}  # 수집기가 쓰는 값
OPENALEX = {"page": 100, "max": 1000, "search_usd": 0.001, "basic_max": 10000, "checked": "2026-10-25"}


def payload() -> dict:
    return {"naver": NAVER, "daum": DAUM, "youtube": YOUTUBE, "google_news": GOOGLE_NEWS, "serper": SERPER, "kci": KCI,
            "openalex": OPENALEX}
