import pytest

from academic_crawler.web.store import Store


def test_store_dataset_and_versions(tmp_path):
    st = Store(tmp_path)
    meta = st.create("사과", "local", [{"source": "naver:blog", "title": "a", "content": "b", "date": "2026-01-02"},
                                       {"source": "naver:blog", "title": "c", "content": "d", "date": "2026-01-01"}])
    assert meta["period"] == ["2026-01-01", "2026-01-02"] and meta["channels"] == {"naver:blog": 2}
    assert [d["no"] for d in st.docs(meta["id"])] == [1, 2]
    v1 = st.add_version(meta["id"], [{"no": 1, "tokens": ["사과"]}], {"options": {}})
    v2 = st.add_version(meta["id"], [{"no": 1, "tokens": ["배"]}], {"options": {}})
    assert (v1["v"], v2["v"]) == (1, 2)
    assert st.tokens(meta["id"], 2)[0]["tokens"] == ["배"]
    st.delete_version(meta["id"], 1)
    assert [v["v"] for v in st.get(meta["id"])["versions"]] == [2]
    assert st.add_version(meta["id"], [], {})["v"] == 3
    st.rename(meta["id"], "배")
    assert st.list()[0]["name"] == "배"
    st.delete(meta["id"])
    assert st.list() == []
    with pytest.raises(KeyError):
        st.get("../../etc")
    with pytest.raises(ValueError):
        st.create("빈", "local", [])


def test_rows_tokens_docs_size_and_analysis_state(tmp_path):
    st = Store(tmp_path)
    meta = st.create("사과", "local", [{"title": "a", "content": "b"}, {"title": "c", "content": "d"}])
    assert st.get(meta["id"])["size"] > 0
    v = st.add_version(meta["id"], [{"no": 1, "tokens": ["사과"]}, {"no": 2, "tokens": []}], {})
    assert (v["count"], v["docs"]) == (2, 1)  # 빈 행은 번호를 지키려고 남기되 분석 대상 수에서 뺀다
    assert len(st.rows(meta["id"], 1)) == 2 and [d["no"] for d in st.tokens(meta["id"], 1)] == [1]
    assert st.analysis(meta["id"], 1, "word_freq") == {}
    st.save_analysis(meta["id"], 1, "word_freq", {"words": ["사과"]})
    state = st.save_analysis(meta["id"], 1, "word_freq", {"viz": {"type": "bar"}})
    assert state["words"] == ["사과"] and state["viz"] == {"type": "bar"} and "saved" in state
    st.update_version(meta["id"], 1, [{"no": 1, "tokens": ["배"]}, {"no": 2, "tokens": []}])
    assert st.analysis(meta["id"], 1, "word_freq") == {}  # 버전이 바뀌면 분석 상태를 버린다
    st.save_analysis(meta["id"], 1, "word_freq", {"words": ["배"]})
    st.delete_version(meta["id"], 1)
    st.add_version(meta["id"], [{"no": 1, "tokens": ["감"]}], {})
    assert st.analysis(meta["id"], 1, "word_freq") == {}  # 번호를 다시 써도 예전 상태가 남지 않는다


def test_version_groups_root(tmp_path):
    st = Store(tmp_path)
    meta = st.create("사과", "local", [{"title": "a", "content": "b"}])
    st.add_version(meta["id"], [{"no": 1, "tokens": ["a"]}], {})              # 전처리 → 그룹 1
    st.add_version(meta["id"], [{"no": 1, "tokens": ["b"]}], {"from": 1})     # 키워드 정제 (예전 버전엔 root 없음)
    st.add_version(meta["id"], [{"no": 1, "tokens": ["c"]}], {})              # 다시 전처리 → 그룹 3
    st.add_version(meta["id"], [{"no": 1, "tokens": ["d"]}], {"from": 3, "root": 3})
    assert [(v["v"], v["root"]) for v in st.get(meta["id"])["versions"]] == [(1, 1), (2, 1), (3, 3), (4, 3)]
    st.set_version_fields(meta["id"], 3, name="두 번째 정제", memo="메모")
    assert st.version(meta["id"], 3)["name"] == "두 번째 정제"
