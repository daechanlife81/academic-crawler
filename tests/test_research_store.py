import hashlib
import io
import json
import zipfile

import pandas as pd
import pytest

from academic_crawler.web.research_store import (
    ResearchStore,
    aspect_summary,
    digest,
    evidence,
    export_bytes,
)
from academic_crawler.web.store import Store


def example(tmp_path):
    st = Store(tmp_path)
    ds = st.create("연구", "upload", [{"content": "맛은 좋다. 가격은 비싸다.", "source": "upload:review"},
                                      {"content": "맛이 별로다.", "source": "upload:review"}])["id"]
    docs = st.docs(ds)
    st.add_version(ds, [{**d, "text": d["content"], "tokens": ["맛"]} for d in docs], {"options": {}})
    prepared = {"input_hash": "a" * 64, "taxonomy": [{"name": "맛", "description": "맛에 대한 의견"}],
                "sentences": [{"id": "s1", "doc_no": 1, "field": "content", "start": 0, "end": 6,
                               "text": "맛은 좋다.", "masked_text": "맛은 좋다."},
                              {"id": "s2", "doc_no": 2, "field": "content", "start": 0, "end": 7,
                               "text": "맛이 별로다.", "masked_text": "맛이 별로다."}]}
    rs = ResearchStore(st)
    run = rs.create(ds, 1, "aspect", prepared)
    return st, rs, ds, run


def test_history_survives_version_update_deletion_and_store_restart(tmp_path):
    st, rs, ds, run = example(tmp_path)
    rs.claim(ds, run["id"], "a" * 64, request_budget=2, max_usd=0.01)
    result = {"predictions": [{"sentence_id": "s1", "aspect": "맛", "label": "positive"}]}
    rs.finish(ds, run["id"], result)
    st.update_version(ds, 1, [{"no": 1, "tokens": ["가격"], "content": "수정"}])
    reloaded = ResearchStore(Store(tmp_path)).get(ds, run["id"])
    assert reloaded["stale"] and reloaded["result"] == result
    assert reloaded["snapshot"]["documents"][0]["content"] == "맛은 좋다. 가격은 비싸다."
    st.delete_version(ds, 1)
    assert rs.get(ds, run["id"])["stale"]
    assert len(rs.list(ds)) == 1
    st.delete(ds)
    with pytest.raises(KeyError):
        rs.get(ds, run["id"])


def test_approval_replay_and_immutable_results(tmp_path):
    _, rs, ds, run = example(tmp_path)
    with pytest.raises(ValueError, match="전송 내용"):
        rs.claim(ds, run["id"], "b" * 64, request_budget=2, max_usd=0.01)
    rs.claim(ds, run["id"], "a" * 64, request_budget=2, max_usd=0.01)
    with pytest.raises(ValueError, match="이미 실행"):
        rs.claim(ds, run["id"], "a" * 64, request_budget=2, max_usd=0.01)
    rs.finish(ds, run["id"], {"predictions": []})
    with pytest.raises(ValueError, match="덮어쓸"):
        rs.finish(ds, run["id"], {})
    with pytest.raises(KeyError):
        rs.get(ds, "../outside")


def test_annotations_summary_evidence_and_exports(tmp_path):
    _, rs, ds, run = example(tmp_path)
    rs.finish(ds, run["id"], {"predictions": [
        {"sentence_id": "s1", "aspect": "맛", "label": "positive", "probability": 0.9},
        {"sentence_id": "s2", "aspect": "맛", "label": "negative", "probability": 0.9}]})
    corrected = rs.annotate(ds, run["id"], "s2", "맛", "notmentioned", "잘못 포함됨")
    assert corrected["result"]["predictions"][1]["label"] == "negative"
    summary = aspect_summary(corrected)[0]
    assert summary["documents"] == summary["positive"] == 1 and summary["percent"]["positive"] == 100
    assert evidence(corrected, aspect="맛")["total"] == 1
    assert evidence(corrected, word="맛", page=2, size=1)["rows"][0]["document"]["no"] == 2
    with pytest.raises(ValueError):
        rs.annotate(ds, run["id"], "missing", "맛", "positive")
    raw, media = export_bytes(corrected, "zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        manifest = json.loads(z.read("manifest.json"))
        assert all(hashlib.sha256(z.read(name)).hexdigest() == value for name, value in manifest.items())
        saved = json.loads(z.read("research.json"))
        assert saved["annotations"][0]["label"] == "notmentioned"
        sheets = pd.read_excel(io.BytesIO(z.read("results.xlsx")), sheet_name=None)
        assert {"summary", "taxonomy", "documents", "sentences", "annotations", "execution", "settings"} <= sheets.keys()
    assert media == "application/zip"
    assert digest(corrected["snapshot"]["documents"]) == corrected["snapshot"]["content_hash"]


def test_document_summary_mixed_not_sentence_weighted(tmp_path):
    _, rs, ds, run = example(tmp_path)
    rs.finish(ds, run["id"], {"predictions": [
        {"sentence_id": "s1", "aspect": "맛", "label": "positive"},
        {"sentence_id": "s1", "aspect": "맛", "label": "negative"},
        {"sentence_id": "s2", "aspect": "맛", "label": "neutral"}]})
    summary = aspect_summary(rs.get(ds, run["id"]))[0]
    assert summary["documents"] == 2 and summary["mixed"] == 1 and summary["neutral"] == 1


@pytest.mark.parametrize("filters", [
    {"word": "없는단어", "source": "upload:review"},
    {"word": "맛", "topic": 99, "source": "upload:review"},
    {"word": "맛", "topic": 0, "source": "없는출처"},
    {"word": "없는단어", "topic": 99, "source": "없는출처"},
])
def test_aspect_evidence_composes_all_filters(tmp_path, filters):
    _, rs, ds, run = example(tmp_path)
    rs.finish(ds, run["id"], {"predictions": [
        {"sentence_id": "s1", "aspect": "맛", "label": "positive"},
        {"sentence_id": "s2", "aspect": "맛", "label": "negative"}],
        "topic_assignments": [{"no": 1, "topic": 0}, {"no": 2, "topic": 1}]})
    result = evidence(rs.get(ds, run["id"]), aspect="맛", **filters)
    assert result["total"] == 0 and result["rows"] == []


def test_aspect_filters_use_tokens_and_apply_before_pagination(tmp_path):
    _, rs, ds, run = example(tmp_path)
    rs.finish(ds, run["id"], {"predictions": [
        {"sentence_id": "s1", "aspect": "맛", "label": "positive"},
        {"sentence_id": "s2", "aspect": "맛", "label": "negative"}],
        "topic_assignments": [{"no": 1, "topic": 0}, {"no": 2, "topic": 1}]})
    saved = rs.get(ds, run["id"])
    result = evidence(saved, aspect="맛", word="맛", topic=1, source="upload:review", size=1)
    assert result["total"] == 1 and result["rows"][0]["document"]["no"] == 2
    assert evidence(saved, aspect="맛", word="맛", topic=1, source="upload:review", page=2, size=1)["rows"] == []
    # The source contains 가격, but this refined snapshot only retained the token 맛.
    assert evidence(saved, aspect="맛", word="가격")["total"] == 0


def test_aspect_topic_filter_without_assignments_returns_empty(tmp_path):
    _, rs, ds, run = example(tmp_path)
    rs.finish(ds, run["id"], {"predictions": [
        {"sentence_id": "s1", "aspect": "맛", "label": "positive"}]})
    result = evidence(rs.get(ds, run["id"]), aspect="맛", word="맛", topic=0, source="upload:review")
    assert result["total"] == 0 and result["rows"] == []
