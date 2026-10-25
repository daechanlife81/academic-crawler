from datetime import date
import json

import httpx
import pandas as pd
import pytest
import respx

from academic_crawler.local import comments, pipeline
from academic_crawler.local.metadata import extra_fields
from academic_crawler.web.store import Store


def test_legacy_import_and_export_shapes_stay_unchanged(tmp_path):
    path = tmp_path / "old.csv"
    path.write_text("제목,본문,날짜\n제목,본문,잘못된 날짜\n", encoding="utf-8")
    docs = pipeline.read_table(path)
    assert docs == [{"source": "upload", "title": "제목", "content": "본문", "url": "", "date": ""}]
    store = Store(tmp_path / "store")
    ds = store.create("old", "upload", docs)["id"]
    assert store.docs(ds) == [{"no": 1, **docs[0]}]
    rows = [{"no": 1, **docs[0], "kind": "review", "rating": 4, "text": "본문", "tokens": ["본문"]}]
    assert list(pipeline.documents_table(rows).columns) == ["no", "source", "title", "content", "url", "date", "tokens"]


def test_store_keeps_metadata_and_original_provenance_through_merges(tmp_path):
    store = Store(tmp_path)
    extras = {"kind": "review", "platform_id": "0007", "parent_id": "001", "parent_url": "https://example.org/p",
              "parent_title": "상품", "published_at": "2026-10-01T01:00:00Z", "rating": 4.5, "rating_scale": 5,
              "engagement": {"likes": 3}, "journal": "학술지", "doi": "10.1/x", "authors": ["홍길동"], "institutions": ["대학"]}
    first = store.create("one", "upload", [{"content": "원문", "secret": "discard", **extras}])["id"]
    raw_before = (tmp_path / first / "raw.jsonl").read_bytes()
    assert extra_fields(store.docs(first)[0]) == extras
    second = store.create("two", "merge", store.docs(first, with_provenance=True))["id"]
    third = store.create("three", "merge", store.docs(second, with_provenance=True))["id"]
    assert store.docs(third)[0]["provenance"] == [{"dataset": first, "no": 1}]
    assert "secret" not in store.docs(first)[0] and "provenance" not in store.docs(first)[0]
    assert (tmp_path / first / "raw.jsonl").read_bytes() == raw_before


@pytest.mark.parametrize("bad", [{"rating": float("nan")}, {"rating": float("inf")}, {"rating_scale": 0},
                                 {"rating": 7, "rating_scale": 5}, {"engagement": {"x": {"nested": True}}},
                                 {"authors": [{"name": "nested"}]}, {"provenance": [{"dataset": "x", "no": 0}]}])
def test_metadata_rejects_invalid_structures(bad):
    with pytest.raises(ValueError):
        extra_fields(bad)


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_mapped_import_preserves_ids_and_does_not_infer_scale(tmp_path, extension):
    path = tmp_path / f"reviews.{extension}"
    frame = pd.DataFrame({"후기": ["좋아요"], "식별자": ["00007"], "별점": ["4.5"], "시각": ["2026-10-01T01:02:03Z"]})
    if extension == "csv":
        frame.to_csv(path, index=False)
    else:
        frame.to_excel(path, index=False)
    mapping = {"content": "후기", "platform_id": "식별자", "rating": "별점", "published_at": "시각"}
    doc, = pipeline.read_table(path, preset="review", mapping=mapping)
    assert doc["platform_id"] == "00007" and doc["kind"] == "review" and doc["source"] == "upload:review"
    assert doc["rating"] == 4.5 and "rating_scale" not in doc
    assert doc["date"] == "2026-10-01" and doc["published_at"] == "2026-10-01T01:02:03Z"


def test_preview_validates_every_row_and_import_never_silently_drops_errors(tmp_path):
    path = tmp_path / "community.csv"
    frame = pd.DataFrame({"body": ["ok"] * 22 + [""], "id": [f"{i:03}" for i in range(23)],
                          "day": ["2026-10-01"] * 23, "rating": ["4"] * 23, "scale": ["5"] * 23})
    frame.loc[21, ["id", "day", "rating"]] = ["000", "2026-02-30", "6"]
    frame.to_csv(path, index=False)
    mapping = {"content": "body", "platform_id": "id", "date": "day", "rating": "rating", "rating_scale": "scale"}
    preview = pipeline.preview_table(path, preset="community", mapping=mapping)
    assert preview["total"] == 23 and len(preview["rows"]) == 20
    assert {e["row"] for e in preview["errors"]} == {23, 24}
    assert len(preview["errors"]) == 4
    with pytest.raises(ValueError, match="23행"):
        pipeline.read_table(path, preset="community", mapping=mapping)
    assert pipeline.preview_table(path)["rows"][0]["id"] == "000"
    assert pipeline.preview_table(path, preset="review", mapping={})["errors"][0]["row"] == 0
    with pytest.raises(ValueError, match="지원하지 않는 매핑"):
        pipeline.read_table(path, mapping={"content": "body", "password": "id"})


V1, V2 = "abc123xyz01", "def456xyz02"


def videos():
    return [{"no": 7, "source": "youtube", "title": "동영상 제목", "url": f"https://www.youtube.com/watch?v={V1}"},
            {"no": 8, "source": "youtube", "title": "둘째 영상", "url": f"https://youtu.be/{V2}"}]


def comment(identity, when="2026-10-02T00:00:00Z", text="같은 내용"):
    return {"id": identity, "snippet": {"textOriginal": text, "publishedAt": when, "likeCount": 2}}


def thread(identity, replies=0, when="2026-10-02T00:00:00Z"):
    return {"id": f"thread-{identity}", "snippet": {"topLevelComment": comment(identity, when), "totalReplyCount": replies},
            "replies": {"comments": [comment("embedded-partial-result")]}}


def test_video_candidates_use_only_saved_allowlisted_youtube_urls():
    docs = videos() + [{**videos()[0], "url": f"https://youtube.com/shorts/{V1}"},
                       {**videos()[0], "url": f"https://youtube.com.evil.org/watch?v={V1}"},
                       {**videos()[0], "url": f"https://youtube.com@evil.org/watch?v={V1}"},
                       {**videos()[0], "url": f"https://youtube.com/watch?v={V1}", "source": "upload"},
                       {**videos()[0], "kind": "comment"}]
    assert comments.video_candidates(docs) == [{"id": V1, "title": "동영상 제목", "url": videos()[0]["url"], "no": 7},
                                              {"id": V2, "title": "둘째 영상", "url": f"https://www.youtube.com/watch?v={V2}", "no": 8}]
    estimate = comments.estimate(docs, video_ids=[V2], per_video=17, request_budget=9)
    assert [v["id"] for v in estimate["videos"]] == [V2]
    assert (estimate["max_documents"], estimate["max_requests"], estimate["quota_units"]) == (17, 9, 9)


@pytest.mark.parametrize("options", [{"max_videos": 51}, {"per_video": 501}, {"request_budget": 501},
                                      {"request_budget": 0}, {"per_video": True}, {"video_ids": ["unknown"]},
                                      {"start": "2026-11-01", "end": "2026-10-01"}])
def test_comment_bounds_are_checked_before_any_request(options):
    with pytest.raises(ValueError):
        comments.estimate(videos(), **options)
    with pytest.raises(ValueError):
        comments.collect(videos(), **options)


@respx.mock
def test_comments_fully_page_replies_and_keep_same_text_with_distinct_parents(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-secret")
    threads = respx.get(f"{comments.BASE}/commentThreads").respond(200, json={"items": [thread("top1", 3), thread("top2")]})
    replies = respx.get(f"{comments.BASE}/comments").mock(side_effect=[
        httpx.Response(200, json={"items": [comment("reply1")], "nextPageToken": "next-reply"}),
        httpx.Response(200, json={"items": [comment("reply1"), comment("reply2")]})])
    result = comments.collect(videos()[:1], include_replies=True)
    assert result["complete"] and result["requests"] == 3
    assert [d["platform_id"] for d in result["docs"]] == ["top1", "reply1", "reply2", "top2"]
    assert [d["parent_id"] for d in result["docs"]] == [V1, "top1", "top1", V1]
    assert all(d["title"] == "" and d["parent_title"] == "동영상 제목" and d["kind"] == "comment" for d in result["docs"])
    assert result["docs"][1]["parent_url"].endswith("lc=top1")
    assert result["docs"][1]["engagement"] == {"likes": 2}
    assert replies.calls.last.request.url.params["pageToken"] == "next-reply"
    params = threads.calls.last.request.url.params
    assert params["maxResults"] == "100" and params["order"] == "time" and params["textFormat"] == "plainText"
    assert "test-secret" not in str(threads.calls.last.request.url)


@respx.mock
def test_comment_date_filter_uses_utc_and_scans_replies_of_old_parent(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    respx.get(f"{comments.BASE}/commentThreads").respond(200, json={"items": [thread("old", 1, "2020-01-01T00:00:00Z")]})
    respx.get(f"{comments.BASE}/comments").respond(200, json={"items": [
        comment("inside", "2026-10-02T01:00:00+09:00"), comment("outside", "2026-10-01T01:00:00+09:00")]})
    result = comments.collect(videos()[:1], include_replies=True, start=date(2026, 10, 1), end="2026-10-01")
    assert result["complete"] and [d["platform_id"] for d in result["docs"]] == ["inside"]
    assert result["docs"][0]["date"] == "2026-10-01"
    assert result["docs"][0]["published_at"] == "2026-10-02T01:00:00+09:00"


@respx.mock
def test_comment_budget_stops_reply_pages_and_preserves_saved_documents(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    route = respx.get(f"{comments.BASE}/commentThreads").respond(200, json={"items": [thread("top", 4)]})
    result = comments.collect(videos(), include_replies=True, request_budget=1)
    assert route.call_count == 1 and result["requests"] == 1 and not result["complete"]
    assert [d["platform_id"] for d in result["docs"]] == ["top"]
    assert [(v["state"], v["reason"]) for v in result["videos"]] == [("partial", "request_budget"), ("skipped", "request_budget")]


@respx.mock
def test_comments_disabled_does_not_prevent_other_videos(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    route = respx.get(f"{comments.BASE}/commentThreads").mock(side_effect=[
        httpx.Response(403, json={"error": {"errors": [{"reason": "commentsDisabled"}]}}),
        httpx.Response(200, json={"items": [thread("other")]})])
    result = comments.collect(videos())
    assert route.call_count == 2 and len(result["docs"]) == 1 and not result["complete"]
    assert result["videos"][0]["state"] == "skipped" and result["videos"][1]["complete"]


@respx.mock
def test_quota_errors_and_caps_are_explicit_and_never_include_key(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "never-expose-this")
    route = respx.get(f"{comments.BASE}/commentThreads").mock(side_effect=[
        httpx.Response(200, json={"items": [thread("saved")], "nextPageToken": "page2"}),
        httpx.Response(403, json={"error": {"message": "never-expose-this", "errors": [{"reason": "quotaExceeded"}]}})])
    result = comments.collect(videos())
    assert result["requests"] == 2 and route.call_count == 2 and len(result["docs"]) == 1
    assert result["videos"][0]["state"] == "partial" and result["videos"][1]["state"] == "skipped"
    assert "never-expose-this" not in str(result)
    route.respond(200, json={"items": [thread("cap"), thread("extra")]})
    result = comments.collect(videos()[:1], per_video=1)
    assert len(result["docs"]) == 1 and result["videos"][0]["reason"] == "per_video_cap" and not result["complete"]


@respx.mock
def test_missing_key_and_network_errors_are_sanitized(monkeypatch):
    progress = []
    result = comments.collect(videos(), progress=progress.append)
    assert result["requests"] == 0 and not result["complete"]
    assert all(v["reason"] == "missing_key" for v in result["videos"])
    assert len(progress) == 2 and all(isinstance(message, str) for message in progress)
    monkeypatch.setenv("YOUTUBE_API_KEY", "never-expose-this")
    respx.get(f"{comments.BASE}/commentThreads").mock(side_effect=httpx.ConnectError("never-expose-this"))
    result = comments.collect(videos(), request_budget=1)
    assert result["requests"] == 1 and "never-expose-this" not in str(result)
    assert result["videos"][0]["reason"] == "network_error"


@respx.mock
def test_malformed_api_row_returns_saved_docs_and_partial_status(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    respx.get(f"{comments.BASE}/commentThreads").respond(200, json={"items": [
        thread("saved"), {"snippet": {"topLevelComment": None}}]})
    result = comments.collect(videos()[:1])
    assert result["requests"] == 1 and [d["platform_id"] for d in result["docs"]] == ["saved"]
    assert result["videos"][0]["reason"] == "invalid_response" and result["videos"][0]["state"] == "partial"


@pytest.mark.parametrize("error", [{"errors": {"x": 1}}, {"errors": [{"reason": {}}]},
                                  {"errors": [None]}, {"errors": None}, "malformed error"])
@respx.mock
def test_malformed_error_response_preserves_first_page(monkeypatch, error):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    route = respx.get(f"{comments.BASE}/commentThreads").mock(side_effect=[
        httpx.Response(200, json={"items": [thread("saved")], "nextPageToken": "page2"}),
        httpx.Response(403, json={"error": error})])
    result = comments.collect(videos()[:1])
    assert route.call_count == 2 and result["requests"] == 2
    assert [d["platform_id"] for d in result["docs"]] == ["saved"]
    assert result["videos"][0]["reason"] == "invalid_response" and result["videos"][0]["state"] == "partial"
    assert not result["complete"]


@pytest.mark.parametrize("field,value", [("likeCount", "1e1000"), ("likeCount", "-1e1000"),
                                        ("publishedAt", '"9999-12-31T23:00:00-09:00"')])
@respx.mock
def test_overflow_in_comment_metadata_preserves_first_page(monkeypatch, field, value):
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-key")
    invalid = thread("invalid")
    invalid["snippet"]["topLevelComment"]["snippet"][field] = "replace-with-raw-json"
    body = json.dumps({"items": [invalid]}).replace('"replace-with-raw-json"', value)
    respx.get(f"{comments.BASE}/commentThreads").mock(side_effect=[
        httpx.Response(200, json={"items": [thread("saved")], "nextPageToken": "page2"}),
        httpx.Response(200, content=body.encode())])
    result = comments.collect(videos()[:1])
    assert result["requests"] == 2 and [d["platform_id"] for d in result["docs"]] == ["saved"]
    assert result["videos"][0]["reason"] == "invalid_response" and result["videos"][0]["state"] == "partial"
    assert not result["complete"]
