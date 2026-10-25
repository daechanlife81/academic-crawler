import hashlib

import pytest

from academic_crawler.local import transcripts
from academic_crawler.local.metadata import extra_fields
from academic_crawler.local.refine import refine
from academic_crawler.web.store import Store


def srt(text="같은 자막", start="00:00:00,000", end="00:00:01,500", identifier="001"):
    return f"{identifier}\n{start} --> {end}\n{text}\n"


def test_srt_preserves_bom_unicode_original_ids_order_overlap_and_repetitions():
    text = srt("<b>같은</b> 자막 &amp; 노래 🎵") + "\n" + srt("같은 자막", "00:00:00,500", "00:00:02,001")
    data = ("\ufeff" + text.replace("\n", "\r\n")).encode()
    result = transcripts.parse(data, "/not/opened/노래.SRT", name=" 음악 ", media_url=" https://example.org/video?q=1 ")
    rows = result["documents"]
    assert [r["cue_id"] for r in rows] == ["001", "001"]
    assert [(r["start_ms"], r["end_ms"]) for r in rows] == [(0, 1500), (500, 2001)]
    assert rows[0]["content"] == "같은 자막 & 노래 🎵"
    assert all(r["title"] == r["date"] == "" and r["kind"] == "transcript" and
               r["source"] == "media:subtitle" and r["parent_title"] == "음악" and
               r["url"] == r["parent_url"] == "https://example.org/video?q=1" for r in rows)
    digest = hashlib.sha256(data).hexdigest()
    assert [r["platform_id"] for r in rows] == [f"{digest}:1", f"{digest}:2"]
    assert result["info"] == {"kind": "transcript", "filename": "노래.SRT", "file_sha256": digest,
                              "format": "srt", "cue_count": 2, "media_url": "https://example.org/video?q=1",
                              "media_title": "음악"}
    assert result == transcripts.parse(data, "/not/opened/노래.SRT", name="음악", media_url="https://example.org/video?q=1")


def test_srt_repeated_text_stays_separate_and_missing_id_uses_ordinal():
    data = (srt() + "\n00:00:00,000 --> 00:00:00,001\n같은 자막").encode()
    result = transcripts.parse(data, r"C:\fake\captions.srt")
    assert [r["content"] for r in result["documents"]] == ["같은 자막"] * 2
    assert [r["cue_id"] for r in result["documents"]] == ["001", "2"]
    assert result["info"]["media_title"] == "captions"
    assert "parent_url" not in result["documents"][0]


def test_vtt_headers_ids_settings_blocks_hours_and_markup():
    data = ("\ufeffWEBVTT captions\nKind: captions\nLanguage: ko\n\n"
            "NOTE private note\nignore this\n\nSTYLE\n::cue { color: red; }\n\n"
            "REGION\nid:side\nwidth:40%\n\n"
            "chapter one\n00:00.000 --> 00:01.250 align:start position:10%\n"
            "<v A><i>안녕</i></v> &lt;친구&gt;\n둘째 줄\n\n"
            "01:02:03.004 --> 01:02:05.006\n<00:00:00.500>hello &amp; bye").encode()
    result = transcripts.parse(data, "captions.vtt")
    assert [r["cue_id"] for r in result["documents"]] == ["chapter one", "2"]
    assert [(r["start_ms"], r["end_ms"]) for r in result["documents"]] == [(0, 1250), (3723004, 3725006)]
    assert [r["content"] for r in result["documents"]] == ["안녕 <친구> 둘째 줄", "hello & bye"]
    assert result["info"]["format"] == "vtt" and result["info"]["cue_count"] == 2
    assert result["notice"] and "STYLE" in result["notice"][0]


def test_script_markup_becomes_plain_text_and_metadata_survives_store_refine_merge(tmp_path):
    parsed = transcripts.parse(srt('<script>alert("x")</script> <b>단어</b>').encode(), "safe.srt")
    row = parsed["documents"][0]
    assert row["content"] == 'alert("x") 단어'
    store = Store(tmp_path)
    ds = store.create("safe", "transcript", parsed["documents"], parsed["info"])["id"]
    saved, = store.docs(ds, with_provenance=True)
    assert extra_fields(saved) == {**extra_fields(row), "provenance": [{"dataset": ds, "no": 1}]}
    refined = refine([saved], morph=False, dedup=False)
    version = store.add_version(ds, refined, {})["v"]
    assert extra_fields(store.rows(ds, version)[0]) == extra_fields(saved)
    merged = store.create("merge", "merge", store.docs(ds, with_provenance=True))["id"]
    assert extra_fields(store.docs(merged)[0]) == extra_fields(saved)
    assert store.get(ds)["info"] == parsed["info"]


@pytest.mark.parametrize("data,filename", [(b"", "a.srt"), (b"WEBVTT\n\nNOTE nothing", "a.vtt"),
                                          (b"a", "a.txt"), (b"\xff", "a.srt"),
                                          ("a".encode("utf-16"), "a.srt"), ("text", "a.srt")])
def test_unsupported_empty_or_wrong_encoding_files(data, filename):
    with pytest.raises(ValueError):
        transcripts.parse(data, filename)


@pytest.mark.parametrize("text,filename", [
    (srt(start="00:60:00,000"), "a.srt"), (srt(end="00:00:60,000"), "a.srt"),
    (srt(start="00:00:00.000"), "a.srt"), (srt(start="0:00:00,000"), "a.srt"),
    (srt(start="00:00:00,00"), "a.srt"), (srt(end="00:00:00,000"), "a.srt"),
    (srt(start="00:00:02,000"), "a.srt"), (srt(text="<i></i>"), "a.srt"),
    ("1\n00:00:00,000 --> 00:00:01,000", "a.srt"), ("1\nmissing time\ntext", "a.srt"),
    (srt(identifier="private cue text"), "a.srt"),
    (srt(end="00:00:01,000 align:start"), "a.srt"),
    (srt() + srt(), "a.srt"),
    ("00:00.000 --> 00:01.000\ntext", "a.vtt"),
    ("WEBVTT\n00:00.000 --> 00:01.000\ntext", "a.vtt"),
    ("WEBVTT\n\n00:00,000 --> 00:01.000\ntext", "a.vtt"),
    ("WEBVTT\n\n00:00.000 --> 00:01.000\ntext\n\nsecret cue\nmissing time", "a.vtt"),
])
def test_malformed_cues_are_rejected_without_silently_dropping(text, filename):
    with pytest.raises(ValueError, match=r"자막 \d+번, \d+행") as exc:
        transcripts.parse(text.encode(), filename)
    assert "private cue text" not in str(exc.value) and "secret cue" not in str(exc.value)


def test_later_cue_error_reports_original_safe_line_number():
    with pytest.raises(ValueError, match="자막 2번, 6행") as exc:
        transcripts.parse((srt() + "\n2\nBAD PRIVATE TIMING\nPRIVATE PAYLOAD").encode(), "safe.srt")
    assert "PRIVATE" not in str(exc.value)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///tmp/a", "ftp://example.com/a", "/relative", "https://",
                                 "https://example.org/\nsecret", "https://example.org:wrong/a", None])
def test_reference_is_http_or_https_only(url):
    with pytest.raises(ValueError, match="HTTP"):
        transcripts.parse(srt().encode(), "a.srt", media_url=url)


def test_http_url_is_a_reference_not_a_fetch():
    result = transcripts.parse(srt().encode(), "a.srt", media_url="http://127.0.0.1:9/not-fetched")
    assert result["info"]["media_url"] == "http://127.0.0.1:9/not-fetched"


def test_byte_and_cue_limits_are_inclusive():
    assert transcripts.MAX_BYTES == 2 * 1024 * 1024 and transcripts.MAX_CUES == 5000
    base = srt("").encode()
    exact = srt("a" * (transcripts.MAX_BYTES - len(base))).encode()
    assert len(exact) == transcripts.MAX_BYTES
    assert transcripts.parse(exact, "a.srt")["info"]["cue_count"] == 1
    with pytest.raises(ValueError, match="2MiB"):
        transcripts.parse(exact + b"a", "a.srt")
    cues = (srt() + "\n").encode() * 5000
    assert transcripts.parse(cues, "a.srt")["info"]["cue_count"] == 5000
    with pytest.raises(ValueError, match="5,000개"):
        transcripts.parse(cues + srt().encode(), "a.srt")


@pytest.mark.parametrize("times", [{"start_ms": 0}, {"end_ms": 1}, {"start_ms": -1, "end_ms": 1},
                                  {"start_ms": True, "end_ms": 1}, {"start_ms": 0, "end_ms": 0},
                                  {"start_ms": 2, "end_ms": 1}, {"start_ms": 0.0, "end_ms": 1},
                                  {"start_ms": 0, "end_ms": float("inf")}, {"cue_id": 1}])
def test_optional_transcript_metadata_rejects_unpaired_or_invalid_times(times):
    with pytest.raises(ValueError):
        extra_fields({"kind": "transcript", **times})


def test_zero_time_and_original_cue_id_are_kept():
    assert extra_fields({"kind": "transcript", "cue_id": "0001", "start_ms": 0, "end_ms": 1, "secret": "discard"}) == {
        "kind": "transcript", "cue_id": "0001", "start_ms": 0, "end_ms": 1}
