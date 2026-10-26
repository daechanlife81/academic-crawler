import json
import math
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier, Event

import pytest
import sklearn

from academic_crawler.local import semantic


@pytest.fixture(autouse=True)
def clear_fitted_index():
    semantic._clear_fit_cache()
    yield
    semantic._clear_fit_cache()


def doc(content="", **fields):
    return {"dataset": "first", "dataset_name": "첫 자료", "version": None, "no": 1,
            "source": "upload", "title": "", "content": content, "url": "", "date": "", **fields}


def test_tfidf_ranking_keeps_full_rows_ties_dataset_identity_and_inputs():
    rows = [doc("고양이 사과", dataset="second", provenance=[{"dataset": "original", "no": 7}]),
            doc("고양이 사과"), doc("바다 고래"), doc("사과")]
    before = deepcopy(rows)
    result = semantic.search(rows, " 사과 ", mode="tfidf", limit=3)
    assert result["query"] == "사과" and result["method"] == result["mode"] == "tfidf"
    assert [r["document"] for r in result["results"]] == [rows[3], rows[0], rows[1]]
    assert [r["rank"] for r in result["results"]] == [1, 2, 3]
    assert result["coverage"] == {"included": 4, "excluded": 0, "characters": 19}
    assert all(math.isfinite(r["score"]) and 0 < r["score"] <= 1 + 1e-12 for r in result["results"])
    assert rows == before and semantic.search(rows, "사과", mode="tfidf", limit=3) == result
    result["results"][1]["document"]["provenance"][0]["no"] = 100
    assert rows == before


def test_raw_uses_title_content_and_english_abstract_not_tokens():
    result = semantic.search([doc(title="apple"), doc(abstract_en="apple"), doc("apple"),
                              doc(tokens=["apple"])], "apple", mode="tfidf")
    assert len(result["results"]) == 3
    assert result["coverage"] == {"included": 3, "excluded": 1, "characters": 15}


def test_raw_saved_plain_text_is_not_html_cleaned_again():
    row = doc("사과 <친구>")
    result = semantic.search([row], "친구", mode="tfidf")
    assert result["results"][0]["document"] == row
    assert result["coverage"]["characters"] == len(row["content"])


def test_refined_uses_only_selected_tokens_and_excludes_empty_saved_rows():
    rows = [doc("삭제어", version=2, tokens=[]), doc("삭제어", version=2, tokens=["고래"]),
            doc("고래", version=3, tokens=["바다"]), doc("삭제어", version=2, tokens=["", "  "])]
    assert semantic.search(rows, "삭제어")["results"] == []
    result = semantic.search(rows, "고래", mode="tfidf")
    assert result["coverage"] == {"included": 2, "excluded": 2, "characters": 4}
    assert [r["document"] for r in result["results"]] == [rows[1]]
    assert any("형태소" in notice for notice in result["notice"])


def test_lsa_is_deterministic_and_exposes_exact_effective_settings():
    rows = [doc(text, no=i) for i, text in enumerate(
        ["사과 배 과일", "사과 바나나 과일", "배 바나나 과일", "고양이 강아지 동물", "강아지 토끼 동물"], 1)]
    first = semantic.search(rows, "사과 과일")
    assert first == semantic.search(rows, "사과 과일")
    assert first["method"] == "lsa" and first["mode"] == "lsa" and first["results"]
    assert first["parameters"] == {"analyzer": "char_wb", "ngram_range": [2, 4], "max_features": 20000,
                                   "sublinear_tf": True, "random_state": 0, "n_components": 2,
                                   "sklearn_version": sklearn.__version__, "score_epsilon": 1e-12}
    assert all(math.isfinite(r["score"]) and r["score"] > 1e-12 for r in first["results"])
    json.dumps(first, allow_nan=False)


@pytest.mark.parametrize("count", [1, 2])
def test_tiny_corpus_falls_back_to_tfidf_with_notice(count):
    result = semantic.search([doc("사과") for _ in range(count)], "사과")
    assert result["method"] == "tfidf" and result["mode"] == "lsa"
    assert result["parameters"]["n_components"] == 0
    assert any("TF-IDF로" in notice for notice in result["notice"])


@pytest.mark.parametrize("mode", ["lsa", "tfidf"])
def test_unknown_query_never_returns_arbitrary_matches(mode):
    result = semantic.search([doc("apple"), doc("apple pear"), doc("pear")], "고래", mode=mode)
    assert result["results"] == [] and any("어휘" in notice for notice in result["notice"])


def test_all_empty_documents_have_coverage_and_notice():
    result = semantic.search([doc(" \n "), doc(version=1, tokens=[])], "query")
    assert result["results"] == []
    assert result["coverage"] == {"included": 0, "excluded": 2, "characters": 0}
    assert any("텍스트가 없습니다" in notice for notice in result["notice"])
    assert semantic.search([], "query")["results"] == []


@pytest.mark.parametrize("query", ["", " \n ", "x" * 501, None, 1])
def test_query_bounds(query):
    with pytest.raises(ValueError):
        semantic.search([], query)


def test_query_bound_is_after_stripping_and_default_result_limit_is_20():
    result = semantic.search([doc("a", no=i) for i in range(30)], " " + "a" * 500 + " ", mode="tfidf")
    assert len(result["results"]) == 20
    assert len(semantic.search([doc("a")] * 100, "a", mode="tfidf", limit=100)["results"]) == 100


@pytest.mark.parametrize("options", [{"limit": 0}, {"limit": 101}, {"limit": True}, {"limit": 1.0},
                                      {"mode": "embeddings"}])
def test_invalid_settings(options):
    with pytest.raises(ValueError):
        semantic.search([], "query", **options)


@pytest.mark.parametrize("documents", [{}, [None], [doc(version=0)], [doc(version=True)],
                                       [doc(version="raw")], [doc(version=1)], [doc(version=1, tokens="word")],
                                       [doc(version=1, tokens=[1])], [doc(title=3)]])
def test_invalid_document_shapes(documents):
    with pytest.raises(ValueError):
        semantic.search(documents, "query")


def test_included_document_limit_is_exact_and_does_not_count_empty_refined_rows():
    rows = [doc("a")] * 5000 + [doc(version=1, tokens=[])]
    result = semantic.search(rows, "a", mode="tfidf", limit=1)
    assert result["coverage"]["included"] == 5000 and result["coverage"]["excluded"] == 1
    with pytest.raises(ValueError, match="5,000개"):
        semantic.search(rows + [doc("a")], "a")


def test_searchable_character_limit_rejects_before_vectorizing_and_accepts_boundary(monkeypatch):
    assert semantic.MAX_CHARACTERS == 5000000
    with pytest.raises(ValueError, match="5,000,000자"):
        semantic.search([doc("a" * 5000001)], "a")
    monkeypatch.setattr(semantic, "MAX_CHARACTERS", 10)
    assert semantic.search([doc("a" * 10)], "a", mode="tfidf")["coverage"]["characters"] == 10
    with pytest.raises(ValueError):
        semantic.search([doc("a" * 10, title="b")], "a")


def test_zero_and_negative_latent_similarities_are_not_results(monkeypatch):
    import numpy as np

    monkeypatch.setattr(semantic, "cosine_similarity", lambda *_: np.array([[1e-15, 0, -0.2, 0.4]]))
    result = semantic.search([doc("apple", no=i) for i in range(4)], "apple", mode="tfidf")
    assert [r["document"]["no"] for r in result["results"]] == [3]


def test_nonfinite_scores_are_never_returned(monkeypatch):
    import numpy as np

    monkeypatch.setattr(semantic, "cosine_similarity", lambda *_: np.array([[np.nan, np.inf, 0.5]]))
    result = semantic.search([doc("apple", no=i) for i in range(3)], "apple", mode="tfidf")
    assert [r["document"]["no"] for r in result["results"]] == [2]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("mode", ["tfidf", "lsa"])
def test_fitted_index_reuses_corpus_for_new_queries_without_changing_results(monkeypatch, mode):
    rows = [doc(text, no=n) for n, text in enumerate(
        ["apple pear fruit", "apple banana fruit", "pear banana fruit", "cat dog animal", "dog rabbit animal"])]
    original, calls = semantic._fit, []

    def counted(corpus, mode):
        calls.append((tuple(corpus), mode))
        return original(corpus, mode)

    monkeypatch.setattr(semantic, "_fit", counted)
    first = semantic.search(rows, "apple", mode=mode)
    warm = semantic.search(rows, "pear", mode=mode)
    assert len(calls) == 1
    semantic._clear_fit_cache()
    assert semantic.search(rows, "pear", mode=mode) == warm
    assert semantic.search(rows, "apple", mode=mode) == first
    assert len(calls) == 2
    assert not any("cache" in key or "hit" in key for key in warm["parameters"])


def test_fitted_cache_invalidates_on_text_order_mode_configuration_and_evicts_lru(monkeypatch):
    original, calls = semantic._fit, []

    def counted(corpus, mode):
        calls.append((tuple(corpus), mode))
        return original(corpus, mode)

    monkeypatch.setattr(semantic, "_fit", counted)
    rows = [doc("apple"), doc("pear")]
    semantic.search(rows, "apple", mode="tfidf")
    semantic.search(rows[::-1], "apple", mode="tfidf")
    semantic.search(rows, "pear", mode="tfidf")  # first corpus is now most recently used
    semantic.search([doc("banana")], "banana", mode="tfidf")
    assert len(calls) == 3 and len(semantic._FIT_CACHE) == 2
    semantic.search(rows, "apple", mode="tfidf")
    assert len(calls) == 3
    semantic.search(rows[::-1], "apple", mode="tfidf")
    assert len(calls) == 4
    semantic.search(rows[::-1], "apple", mode="lsa")
    assert len(calls) == 5
    monkeypatch.setattr(semantic, "_FIT_CONFIGURATION", (*semantic._FIT_CONFIGURATION, "changed"))
    semantic.search(rows[::-1], "apple", mode="lsa")
    assert len(calls) == 6 and len(semantic._FIT_CACHE) == 2


def test_cached_fit_uses_only_current_evidence_and_refined_search_text(monkeypatch):
    original, calls = semantic._fit, []

    def counted(corpus, mode):
        calls.append(corpus)
        return original(corpus, mode)

    monkeypatch.setattr(semantic, "_fit", counted)
    semantic.search([doc("apple", no=7, provenance=[{"dataset": "old", "no": 8}])], "apple", mode="tfidf")
    current = doc("new original", version=3, tokens=["apple"], dataset="new", no=9,
                  provenance=[{"dataset": "current", "no": 10}])
    result = semantic.search([doc(version=3, tokens=[]), current], "apple", mode="tfidf")
    assert len(calls) == 1
    assert result["coverage"]["excluded"] == 1
    assert result["results"][0]["document"] == current
    result["results"][0]["document"]["provenance"][0]["no"] = 11
    assert current["provenance"][0]["no"] == 10


def test_concurrent_identical_corpora_fit_only_once(monkeypatch):
    original, calls, ready, release, start = semantic._fit, [], Event(), Event(), Barrier(4)

    def counted(corpus, mode):
        calls.append(corpus)
        ready.set()
        assert release.wait(10)
        return original(corpus, mode)

    def run():
        start.wait(timeout=10)
        return semantic.search([doc("apple pear"), doc("pear")], "apple", mode="tfidf")

    monkeypatch.setattr(semantic, "_fit", counted)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(run) for _ in range(4)]
        try:
            assert ready.wait(10)
            assert len(calls) == 1
        finally:
            release.set()
        results = [future.result(timeout=10) for future in futures]
    assert all(result == results[0] for result in results)
    assert len(calls) == 1


def test_limits_are_checked_before_reusing_a_cached_fit(monkeypatch):
    rows = [doc("apple"), doc("pear")]
    semantic.search(rows, "apple", mode="tfidf")

    def forbidden(*args):
        raise AssertionError("limits must precede cache access")

    monkeypatch.setattr(semantic, "_fitted_index", forbidden)
    monkeypatch.setattr(semantic, "MAX_DOCUMENTS", 1)
    with pytest.raises(ValueError, match="5,000개"):
        semantic.search(rows, "apple", mode="tfidf")
    monkeypatch.setattr(semantic, "MAX_DOCUMENTS", 5000)
    monkeypatch.setattr(semantic, "MAX_CHARACTERS", 8)
    with pytest.raises(ValueError, match="5,000,000자"):
        semantic.search(rows, "apple", mode="tfidf")


def test_nonempty_query_with_zero_svd_projection_skips_cosine(monkeypatch):
    import numpy as np

    class ZeroProjection:
        def __init__(self, *, n_components, random_state):
            assert n_components == 2 and random_state == 0

        def fit_transform(self, matrix):
            return np.ones((matrix.shape[0], 2))

        def transform(self, query):
            assert query.nnz > 0
            return np.zeros((1, 2))

    def forbidden(*args):
        raise AssertionError("zero projected query must not reach cosine")

    monkeypatch.setattr(semantic, "TruncatedSVD", ZeroProjection)
    monkeypatch.setattr(semantic, "cosine_similarity", forbidden)
    result = semantic.search([doc("apple"), doc("pear"), doc("banana")], "apple")
    assert result["results"] == [] and result["method"] == "lsa"
    assert result["parameters"]["n_components"] == 2
    assert "질의의 LSA 표현이 수치적 0이므로 결과가 없습니다." in result["notice"]
    assert not any("질의에 검색 어휘가 없어" in notice for notice in result["notice"])
