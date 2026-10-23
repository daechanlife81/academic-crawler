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
