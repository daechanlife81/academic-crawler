import subprocess
import sys
import threading
from contextlib import suppress

import pytest

from academic_crawler.web import store as store_module
from academic_crawler.web.store import Store


def run_together(*targets):
    threads = [threading.Thread(target=t) for t in targets]
    [t.start() for t in threads]
    [t.join() for t in threads]


def wait_for_the_other(gate):
    """둘 다 모이면 같이 지나가고, 잠금이 둘째를 막아 못 오면 혼자 지나간다."""
    with suppress(threading.BrokenBarrierError):
        gate.wait(timeout=0.5)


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


def test_lock_blocks_another_process(tmp_path):
    from academic_crawler.fileio import locked
    lock = tmp_path / ".lock"
    code = ("import sys\nfrom academic_crawler.fileio import locked\n"
            f"with locked({str(lock)!r}):\n    print('held', flush=True)\n    sys.stdin.readline()\n")
    holder = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "held"
    got = []

    def take():
        with locked(lock):
            got.append(True)
    waiter = threading.Thread(target=take)
    waiter.start()
    waiter.join(0.3)
    assert not got  # 다른 프로세스가 쥐고 있는 동안은 잡지 못한다
    holder.communicate("\n")
    waiter.join(5)
    assert got and holder.returncode == 0


def test_concurrent_add_version_keeps_versions_distinct_and_whole(tmp_path, monkeypatch):
    st = Store(tmp_path)
    ds = st.create("사과", "local", [{"title": "a", "content": "b"}])["id"]
    gate, write = threading.Barrier(2), store_module._write_jsonl

    def write_after_both_allocated(path, rows):  # 두 쓰기 모두 번호를 받은 뒤에 저장하게 한다
        wait_for_the_other(gate)
        write(path, rows)
    monkeypatch.setattr(store_module, "_write_jsonl", write_after_both_allocated)
    got = {}

    def add(tag):
        got[tag] = st.add_version(ds, [{"no": 1, "tokens": [tag]}], {"tag": tag})["v"]
    run_together(lambda: add("A"), lambda: add("B"))
    assert sorted(got.values()) == [1, 2]
    for tag, v in got.items():  # 버전마다 메타와 토큰이 같은 쓰기에서 왔다
        assert st.version(ds, v)["tag"] == tag and st.tokens(ds, v)[0]["tokens"] == [tag]


def test_concurrent_save_analysis_keeps_both_patches(tmp_path, monkeypatch):
    st = Store(tmp_path)
    ds = st.create("사과", "local", [{"title": "a", "content": "b"}])["id"]
    st.add_version(ds, [{"no": 1, "tokens": ["사과"]}], {})
    gate, read = threading.Barrier(2), Store.analysis

    def read_then_wait(self, *args):  # 둘 다 같은 상태를 읽은 뒤에 저장하게 한다
        state = read(self, *args)
        wait_for_the_other(gate)
        return state
    monkeypatch.setattr(Store, "analysis", read_then_wait)
    errors = []

    def save(patch):
        try:
            st.save_analysis(ds, 1, "word_freq", patch)
        except Exception as e:
            errors.append(e)
    run_together(lambda: save({"viz": "A"}), lambda: save({"params": "B"}))
    assert errors == []
    state = read(st, ds, 1, "word_freq")
    assert (state["viz"], state["params"]) == ("A", "B")


def test_dict_snapshot_follows_derived_versions_to_their_root(tmp_path):
    st = Store(tmp_path)
    ds = st.create("사과", "local", [{"title": "a", "content": "b"}])["id"]
    st.add_version(ds, [{"no": 1, "tokens": ["a"]}], {"options": {"dictionary": "과일"}})
    snap = {"name": "과일", "words": [["농장", "과수원"]]}
    st.save_dict_snapshot(ds, 1, snap)
    st.add_version(ds, [{"no": 1, "tokens": ["b"]}], {"from": 1, "root": 1})  # 키워드 정제·정제 업로드 버전
    st.add_version(ds, [{"no": 1, "tokens": ["c"]}], {"from": 2})             # root 를 적기 전의 파생 버전
    assert st.dict_snapshot(ds, 2) == snap and st.dict_snapshot(ds, 3) == snap
    with pytest.raises(KeyError):
        st.dict_snapshot(ds, 9)
