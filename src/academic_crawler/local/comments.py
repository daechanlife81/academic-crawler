"""저장된 YouTube 동영상의 댓글을 공식 API로 수집한다. URL 본문은 요청하지 않는다."""

import re
from datetime import date, datetime, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from . import collect as search

BASE = "https://www.googleapis.com/youtube/v3"
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}


def video_candidates(docs: list[dict]) -> list[dict]:
    out, seen = [], set()
    for doc in docs:
        if doc.get("source") != "youtube" or doc.get("kind", "document") != "document":
            continue
        try:
            url = urlsplit(doc.get("url", ""))
            if url.scheme not in ("http", "https") or url.hostname not in HOSTS or url.username or url.password:
                continue
            if url.port not in (None, 80, 443):
                continue
            parts = url.path.strip("/").split("/")
            if url.hostname in ("youtu.be", "www.youtu.be"):
                identity = parts[0] if len(parts) == 1 else ""
            elif url.path == "/watch":
                identity = parse_qs(url.query).get("v", [""])[0]
            elif len(parts) == 2 and parts[0] in ("shorts", "embed", "live"):
                identity = parts[1]
            else:
                identity = ""
        except (ValueError, TypeError):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", identity) or identity in seen:
            continue
        seen.add(identity)
        out.append({"id": identity, "title": doc.get("title", ""),
                    "url": f"https://www.youtube.com/watch?v={identity}", "no": doc.get("no")})
    return out


def _day(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return (value.astimezone(timezone.utc) if value.tzinfo else value).date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _selection(docs, video_ids, max_videos, per_video, include_replies, request_budget, start, end):
    for label, value, upper in (("max_videos", max_videos, 50), ("per_video", per_video, 500),
                                ("request_budget", request_budget, 500)):
        if type(value) is not int or not 1 <= value <= upper:
            raise ValueError(f"{label}: 1~{upper} 정수가 필요합니다.")
    if type(include_replies) is not bool:
        raise ValueError("include_replies: 참/거짓이 필요합니다.")
    start, end = _day(start), _day(end)
    if start and end and start > end:
        raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
    videos = video_candidates(docs)
    if video_ids is not None:
        if not isinstance(video_ids, list) or not all(isinstance(v, str) for v in video_ids):
            raise ValueError("video_ids: 동영상 ID 목록이 필요합니다.")
        if set(video_ids) - {v["id"] for v in videos}:
            raise ValueError("저장된 YouTube 동영상만 선택할 수 있습니다.")
        selected = set(video_ids)
        videos = [v for v in videos if v["id"] in selected]
    return videos[:max_videos], start, end


def estimate(docs: list[dict], video_ids=None, max_videos=10, per_video=100, include_replies=False,
             request_budget=100, start=None, end=None) -> dict:
    videos, _, _ = _selection(docs, video_ids, max_videos, per_video, include_replies, request_budget, start, end)
    # 날짜 밖 댓글/답글을 넘겨야 할 수 있어 저장 건수로 요청 수를 추정하지 않는다.
    requests = request_budget if videos else 0
    return {"videos": videos, "max_documents": len(videos) * per_video, "max_requests": requests,
            "quota_units": requests}


class _Stop(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def _published(value: str) -> date:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("publishedAt 에 시간대가 없습니다.")
    return parsed.astimezone(timezone.utc).date()


def _permalink(video_id: str, comment_id: str) -> str:
    return "https://www.youtube.com/watch?" + urlencode({"v": video_id, "lc": comment_id})


def collect(docs: list[dict], video_ids=None, max_videos=10, per_video=100, include_replies=False,
            request_budget=100, start=None, end=None, progress=None) -> dict:
    videos, start, end = _selection(docs, video_ids, max_videos, per_video, include_replies, request_budget, start, end)
    saved, statuses, seen = [], [], set()
    requests, halted = 0, ""
    try:
        (key,) = search._env(*search.KEYS["youtube"])
    except search.MissingKey:
        key, halted = "", "missing_key"

    with httpx.Client(timeout=30, follow_redirects=False, headers={"X-Goog-Api-Key": key}) as http:
        def fetch(endpoint, params):
            nonlocal requests
            if requests >= request_budget:
                raise _Stop("request_budget")
            requests += 1
            try:
                response = http.get(f"{BASE}/{endpoint}", params={"part": "snippet", "maxResults": 100,
                                                                     "textFormat": "plainText", **params})
                body = response.json()
            except httpx.HTTPError:
                raise _Stop("network_error") from None
            except ValueError:
                raise _Stop("invalid_response") from None
            if not isinstance(body, dict):
                raise _Stop("invalid_response")
            if not response.is_success or "error" in body:
                error = body.get("error", {})
                if not isinstance(error, dict):
                    raise _Stop("invalid_response")
                entries = error.get("errors", [])
                if not isinstance(entries, list) or (entries and not isinstance(entries[0], dict)):
                    raise _Stop("invalid_response")
                reason = entries[0].get("reason", "") if entries else ""
                if not isinstance(reason, str):
                    raise _Stop("invalid_response")
                # API의 자유 서술 메시지에는 요청 정보가 있을 수 있어 고정 코드만 남긴다.
                allowed = {"commentsDisabled", "quotaExceeded", "dailyLimitExceeded", "forbidden", "videoNotFound",
                           "processingFailure", "keyInvalid", "accessNotConfigured", "insufficientPermissions"}
                raise _Stop(reason if reason in allowed else f"http_{response.status_code}")
            if not isinstance(body.get("items", []), list):
                raise _Stop("invalid_response")
            return body

        for video in videos:
            status = {"id": video["id"], "state": "done", "reason": "", "count": 0, "complete": True}
            statuses.append(status)
            if halted or requests >= request_budget:
                status.update(state="skipped", reason=halted or "request_budget", complete=False)
                if progress:
                    progress(f"YouTube {video['id']}: {status['state']} ({status['reason']})")
                continue

            def append(item, parent_id, parent_url):
                if not isinstance(item, dict):
                    raise _Stop("invalid_response")
                snippet, identity = item.get("snippet", {}), item.get("id", "")
                if not isinstance(snippet, dict) or not isinstance(identity, str) or not identity:
                    raise _Stop("invalid_response")
                if identity in seen:
                    return
                try:
                    published_at = snippet["publishedAt"]
                    day = _published(published_at)
                    likes = int(snippet.get("likeCount", 0))
                    content = snippet.get("textOriginal", snippet.get("textDisplay", ""))
                    if not isinstance(content, str) or likes < 0:
                        raise ValueError
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    raise _Stop("invalid_response") from None
                seen.add(identity)
                if (start and day < start) or (end and day > end):
                    return
                saved.append({"source": "youtube:comment", "kind": "comment", "title": "", "content": content,
                              "url": _permalink(video["id"], identity), "date": day.isoformat(),
                              "platform_id": identity, "parent_id": parent_id, "parent_url": parent_url,
                              "parent_title": video["title"], "published_at": published_at, "engagement": {"likes": likes}})
                status["count"] += 1
                if status["count"] >= per_video:
                    raise _Stop("per_video_cap")

            try:
                token, pages = "", set()
                while True:
                    body = fetch("commentThreads", {"videoId": video["id"], "order": "time",
                                                    **({"pageToken": token} if token else {})})
                    for thread in body.get("items", []):
                        if not isinstance(thread, dict) or not isinstance(thread.get("snippet"), dict):
                            raise _Stop("invalid_response")
                        snippet = thread["snippet"]
                        top = snippet.get("topLevelComment", {})
                        append(top, video["id"], video["url"])
                        # 포함된 replies는 일부뿐이다. 부모가 기간 밖이어도 새 답글을 확인한다.
                        if include_replies and snippet.get("totalReplyCount", 0):
                            reply_token, reply_pages = "", set()
                            while True:
                                replies = fetch("comments", {"parentId": top["id"],
                                                              **({"pageToken": reply_token} if reply_token else {})})
                                for reply in replies.get("items", []):
                                    append(reply, top["id"], _permalink(video["id"], top["id"]))
                                reply_token = replies.get("nextPageToken", "")
                                if not reply_token:
                                    break
                                if not isinstance(reply_token, str) or reply_token in reply_pages:
                                    raise _Stop("invalid_response")
                                reply_pages.add(reply_token)
                    token = body.get("nextPageToken", "")
                    if not token:
                        break
                    if not isinstance(token, str) or token in pages:
                        raise _Stop("invalid_response")
                    pages.add(token)
            except _Stop as exc:
                reason = exc.reason
                status.update(reason=reason, complete=False,
                              state="partial" if status["count"] else "skipped" if reason in
                              ("commentsDisabled", "request_budget", "per_video_cap") else "error")
                if reason in ("quotaExceeded", "dailyLimitExceeded", "keyInvalid", "accessNotConfigured"):
                    halted = reason
            if progress:
                progress(f"YouTube {video['id']}: {status['count']}건 ({status['state']})")
    return {"docs": saved, "videos": statuses, "requests": requests,
            "complete": all(v["complete"] for v in statuses)}
