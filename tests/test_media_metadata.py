import html

import pytest

from academic_crawler.local.metadata import extra_fields
from academic_crawler.local.refine import refine
from academic_crawler.web.store import Store


def frame():
    return {"kind": "visual_text", "media_id": "a" * 12, "run_id": "b" * 12, "media_sha256": "c" * 64,
            "frame_sha256": "d" * 64, "frame_index": 1, "time_ms": 0}


def test_media_metadata_survives_store_refine_and_merge_with_literal_text(tmp_path):
    store = Store(tmp_path)
    literal = '<친구> & "자료"'
    document = {**frame(), "source": "media:ocr", "content": html.escape(literal)}
    dataset = store.create("frames", "media", [document])["id"]
    saved, = store.docs(dataset, with_provenance=True)
    assert saved["content"] == literal
    assert extra_fields(saved) == {**frame(), "provenance": [{"dataset": dataset, "no": 1}]}
    version = store.add_version(dataset, refine([saved], morph=False, dedup=False), {})["v"]
    assert extra_fields(store.rows(dataset, version)[0]) == extra_fields(saved)
    merged = store.create("merged", "merge", [saved])["id"]
    assert extra_fields(store.docs(merged)[0]) == extra_fields(saved)
    assert extra_fields({"kind": "document", "unknown": 1}) == {"kind": "document"}


@pytest.mark.parametrize("field,value", [("media_id", "a" * 11), ("run_id", "../anything"),
                                        ("media_sha256", "A" * 64), ("frame_sha256", 1),
                                        ("frame_index", 0), ("frame_index", True), ("frame_index", 1.0),
                                        ("time_ms", -1), ("time_ms", False), ("time_ms", float("inf"))])
def test_media_fields_are_type_strict(field, value):
    with pytest.raises(ValueError):
        extra_fields({**frame(), field: value})


@pytest.mark.parametrize("missing", ["frame_index", "time_ms", "frame_sha256"])
def test_incomplete_frame_provenance_is_rejected(missing):
    document = frame()
    document.pop(missing)
    with pytest.raises(ValueError, match="함께"):
        extra_fields(document)


@pytest.mark.parametrize("field", ["media_id", "run_id", "media_sha256", "frame_sha256", "frame_index", "time_ms"])
@pytest.mark.parametrize("value", [None, ""])
def test_explicit_empty_media_provenance_is_rejected(field, value):
    with pytest.raises(ValueError):
        extra_fields({**frame(), field: value})
