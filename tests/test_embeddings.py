import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import pairwise
from threading import Barrier
from types import SimpleNamespace

import numpy as np
import pytest

from academic_crawler.local import embeddings
from academic_crawler.local.semantic import _text


def doc(content="", **fields):
    return {"dataset": "first", "dataset_name": "자료", "version": None, "no": 1,
            "source": "upload", "title": "", "content": content, "url": "", "date": "", **fields}


def vector(*values):
    result = np.zeros(embeddings.DIMENSIONS, dtype=np.float32)
    result[:len(values)] = values
    return result


class FakeEncoder:
    """Deterministic plumbing fixture; these associations do not measure E5 quality."""
    def __init__(self):
        self.calls = []

    def offsets(self, text):
        return [(index, index + 1) for index, char in enumerate(text) if not char.isspace()]

    def token_count(self, text):
        return len(self.offsets(text)) + 2

    def encode(self, texts, prefix):
        self.calls.append((prefix, tuple(texts)))
        return np.array([vector(1, 0, 0) if "apple" in text or "사과" in text else
                         vector(0, 1, 0) if "sea" in text or "고래" in text else vector(0, 0, 1)
                         for text in texts])


@pytest.fixture
def encoder(monkeypatch):
    fake = FakeEncoder()
    monkeypatch.setattr(embeddings, "_get_encoder", lambda: fake)
    monkeypatch.setattr(embeddings, "_runtime_versions", lambda: {"torch": "fake", "transformers": "fake", "numpy": "fake"})
    return fake


def run(rows, query, tmp_path, **kwargs):
    return embeddings.search(rows, query, cache_dir=tmp_path / "cache", **kwargs)


def test_best_passage_current_provenance_ties_and_deep_copy(encoder, tmp_path):
    rows = [doc("x" * 720 + "apple" + "x" * 60, provenance=[{"no": 7}]),
            doc("apple", dataset="second", no=2), doc("sea", no=3)]
    original = deepcopy(rows)
    result = run(rows, " apple ", tmp_path)
    assert result["query"] == "apple" and result["method"] == result["mode"] == "embedding"
    assert [hit["document"] for hit in result["results"]] == rows[:2]
    assert [hit["rank"] for hit in result["results"]] == [1, 2]
    best = result["results"][0]["passage"]
    assert best == {"text": rows[0]["content"][640:], "start": 640, "end": 785,
                    "representation": "searchable_text"}
    assert all(hit["score"] == 1 for hit in result["results"])
    assert rows == original
    result["results"][0]["document"]["provenance"][0]["no"] = 99
    assert rows == original
    json.dumps(result, allow_nan=False)


def test_input_helper_raw_and_refined_text_and_fake_cross_language_fixture(encoder, tmp_path):
    rows = [doc(title="사과", abstract_en="apple", tokens=["ignored"]),
            doc("original", version=3, tokens=["사과", "apple"], provenance=[{"dataset": "kept"}]),
            doc("apple", version=3, tokens=[])]
    result = run(rows, "apple", tmp_path)
    assert [hit["document"] for hit in result["results"]] == rows[:2]
    assert result["coverage"] == {"included": 2, "documents": 2, "excluded": 1, "characters": 16,
                                  "passages": 2, "covered_tokens": 14}
    assert all(hit["passage"]["text"] == _text(hit["document"]) for hit in result["results"])
    assert any("형태소" in notice for notice in result["notice"])


@pytest.mark.parametrize("text", ["  " + "가나다abc " * 160 + " \n", "x" * 384, "x" * 385, "one\n\ttwo"])
def test_windows_cover_every_character_with_bounded_content_and_overlap(encoder, text):
    ranges, covered_tokens = embeddings._windows(text, encoder)
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert covered_tokens == len(encoder.offsets(text))
    assert set().union(*(set(range(start, end)) for start, end in ranges)) == set(range(len(text)))
    assert all(len(encoder.offsets(text[start:end])) <= 384 for start, end in ranges)
    assert all(encoder.token_count("passage: " + text[start:end]) <= 512 for start, end in ranges)
    for first, second in pairwise(ranges):
        assert len(encoder.offsets(text[second[0]:first[1]])) >= 64


def test_token_free_text_still_has_full_character_range(encoder, tmp_path):
    encoder.offsets = lambda text: []
    assert embeddings._windows("\u200b\u200c", encoder) == ([(0, 2)], 0)
    result = run([doc("\u200b\u200c")], "q", tmp_path)
    assert result["coverage"]["passages"] == 1 and result["coverage"]["covered_tokens"] == 0
    assert result["results"][0]["passage"]["text"] == "\u200b\u200c"


def test_substring_retokenization_cannot_exceed_content_limit(encoder):
    original = encoder.offsets

    def offsets(text):
        values = original(text)
        if 300 < len(text) <= 384:
            values.append(values[-1])
        return values

    encoder.offsets = offsets
    text = "x" * 900
    ranges, _ = embeddings._windows(text, encoder)
    assert all(len(offsets(text[start:end])) <= 384 for start, end in ranges)
    assert ranges[0][0] == 0 and ranges[-1][1] == len(text)


def test_mean_pool_masks_padding_and_normalizes_float32():
    hidden = np.array([[vector(3, 0), vector(0, 4), vector(999, 999)],
                       [vector(0, 2), vector(999, 999), vector(999, 999)]])
    pooled = embeddings._mean_pool(hidden, [[1, 1, 0], [1, 0, 0]])
    assert pooled.dtype == np.float32 and pooled.shape == (2, 384)
    np.testing.assert_allclose(pooled[0, :2], [0.6, 0.8], atol=1e-7)
    np.testing.assert_allclose(pooled[1, :2], [0, 1], atol=1e-7)
    np.testing.assert_allclose(np.linalg.norm(pooled, axis=1), [1, 1])


@pytest.mark.parametrize("bad", [np.nan, np.inf, 0])
def test_invalid_outputs_are_sanitized_and_never_poison_cache(encoder, tmp_path, bad):
    def encode(texts, prefix):
        if prefix == "query: ":
            return np.array([vector(1)])
        return np.full((len(texts), 384), bad)

    encoder.encode = encode
    with pytest.raises(ValueError, match="E5 임베딩"):
        run([doc("apple")], "apple", tmp_path)
    assert not list((tmp_path / "cache").glob("*.json"))
    assert not list((tmp_path / "cache").glob("*.f32"))


def test_invalid_pool_shapes_mask_and_zero_norm():
    for hidden, mask in [(np.zeros((1, 2, 383)), [[1, 1]]), (np.ones((1, 2, 384)), [[0, 0]]),
                         (np.ones((1, 2, 384)), [[1, 2]]), (np.zeros((1, 2, 384)), [[1, 1]])]:
        with pytest.raises(ValueError, match="E5 임베딩"):
            embeddings._mean_pool(hidden, mask)


def test_cache_reuses_only_documents_always_encodes_queries_and_current_evidence(encoder, tmp_path):
    old = doc("apple", dataset="old", provenance=[{"no": 1}])
    first = run([old], "apple", tmp_path)
    current = doc("changed original", dataset="new", no=9, version=2, tokens=["apple"], provenance=[{"no": 8}])
    second = run([current], "apple", tmp_path)
    assert [prefix for prefix, _ in encoder.calls] == ["query: ", "passage: ", "query: "]
    assert second["results"][0]["document"] == current
    assert first["parameters"] == second["parameters"]
    assert not any("cache" in key or "hit" in key for key in second["parameters"])
    third = run([current], "sea", tmp_path)
    assert third["results"] == []
    assert encoder.calls[-1] == ("query: ", ("sea",))
    assert len(list((tmp_path / "cache").glob("*.f32"))) == 1


def test_duplicate_text_reuses_numeric_vectors_and_text_mutations_invalidate(encoder, tmp_path):
    run([doc("apple", no=1), doc("apple", no=2)], "apple", tmp_path)
    assert sum(prefix == "passage: " for prefix, _ in encoder.calls) == 1
    run([doc("apple changed")], "apple", tmp_path)
    assert sum(prefix == "passage: " for prefix, _ in encoder.calls) == 2
    assert len(list((tmp_path / "cache").glob("*.json"))) == 2


@pytest.mark.parametrize("change", ["revision", "runtime", "window"])
def test_cache_identity_invalidates_model_settings_and_runtime(encoder, tmp_path, monkeypatch, change):
    run([doc("apple")], "apple", tmp_path)
    if change == "revision":
        monkeypatch.setitem(embeddings.models.MODEL_SPECS["e5"], "revision", "different")
    elif change == "runtime":
        monkeypatch.setattr(embeddings, "_runtime_versions", lambda: {"torch": "new"})
    else:
        monkeypatch.setattr(embeddings, "WINDOW_TOKENS", 383)
    run([doc("apple")], "apple", tmp_path)
    assert sum(prefix == "passage: " for prefix, _ in encoder.calls) == 2
    assert len(list((tmp_path / "cache").glob("*.f32"))) == 2


@pytest.mark.parametrize("corruption", ["json", "large_integer", "metadata_size", "shape", "range", "bool_range", "dtype", "checksum",
                                        "truncated", "oversized", "nonfinite", "norm", "missing_data"])
def test_corrupt_cache_rebuilds_with_bounded_safe_raw_floats(encoder, tmp_path, corruption, caplog):
    expected = run([doc("apple")], "apple", tmp_path)
    folder = tmp_path / "cache"
    metadata_path = next(folder.glob("*.json"))
    data_path = next(folder.glob("*.f32"))
    record = json.loads(metadata_path.read_text())
    if corruption == "json":
        metadata_path.write_text("{not json")
    elif corruption == "large_integer":
        metadata_path.write_text('{"schema": ' + "1" * 5000 + '}')
    elif corruption == "metadata_size":
        metadata_path.write_bytes(b" " * (embeddings.MAX_METADATA_BYTES + 1))
    elif corruption == "missing_data":
        data_path.unlink()
    elif corruption in {"shape", "range", "bool_range", "dtype", "checksum"}:
        record.update({"shape": {"shape": [1, 385]}, "range": {"ranges": [[0, 4]]},
                       "bool_range": {"ranges": [[False, 5]]},
                       "dtype": {"dtype": "pickle"}, "checksum": {"checksum": "0" * 64}}[corruption])
        metadata_path.write_text(json.dumps(record))
    elif corruption == "truncated":
        data_path.write_bytes(data_path.read_bytes()[:-1])
    elif corruption == "oversized":
        data_path.write_bytes(data_path.read_bytes() + b"x")
    else:
        data = np.full((1, 384), np.nan if corruption == "nonfinite" else 2, dtype="<f4").tobytes()
        record["checksum"] = hashlib.sha256(data).hexdigest()
        data_path.write_bytes(data)
        metadata_path.write_text(json.dumps(record))
    with caplog.at_level("INFO", logger=embeddings.__name__):
        assert run([doc("apple")], "apple", tmp_path) == expected
    assert sum(prefix == "passage: " for prefix, _ in encoder.calls) == 2
    assert data_path.stat().st_size == 384 * 4
    assert "embedding cache rebuild" in caplog.text
    assert str(tmp_path) not in caplog.text and "apple" not in caplog.text


@pytest.mark.parametrize("suffix", [".json", ".f32", ".lock"])
def test_cache_symlinks_are_rejected_without_following_targets(encoder, tmp_path, suffix):
    run([doc("apple")], "apple", tmp_path)
    artifact = next((tmp_path / "cache").glob("*" + suffix))
    target = tmp_path / "private"
    target.write_text("unchanged")
    artifact.unlink()
    artifact.symlink_to(target)
    with pytest.raises(ValueError, match="심볼릭 링크"):
        run([doc("apple")], "apple", tmp_path)
    assert target.read_text() == "unchanged"


def test_concurrent_identical_cache_writes_are_atomic_and_encode_documents_once(encoder, tmp_path):
    barrier = Barrier(4)

    def request():
        barrier.wait(timeout=10)
        return run([doc("apple")], "apple", tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [future.result(timeout=10) for future in [pool.submit(request) for _ in range(4)]]
    assert all(result == results[0] for result in results)
    assert sum(prefix == "query: " for prefix, _ in encoder.calls) == 4
    assert sum(prefix == "passage: " for prefix, _ in encoder.calls) == 1
    assert not list((tmp_path / "cache").glob("*.tmp"))


def test_cache_permission_errors_are_sanitized(encoder, tmp_path, monkeypatch):
    def denied(*args):
        raise PermissionError("private path /secret/cache")

    monkeypatch.setattr(embeddings, "_write_data", denied)
    with pytest.raises(ValueError, match="저장 권한") as error:
        run([doc("apple")], "apple", tmp_path)
    assert "/secret" not in str(error.value)


def test_empty_inputs_do_not_require_encoder_or_cache(tmp_path, monkeypatch):
    def forbidden():
        raise AssertionError("empty input must not require model")

    monkeypatch.setattr(embeddings, "_get_encoder", forbidden)
    result = run([doc(" \n "), doc(version=1, tokens=[])], "q", tmp_path)
    assert result["results"] == [] and result["coverage"]["excluded"] == 2
    assert any("텍스트가 없습니다" in notice for notice in result["notice"])
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("query", [None, 1, "", " \n ", "x" * 501])
def test_query_character_bounds(encoder, tmp_path, query):
    with pytest.raises(ValueError, match="query"):
        run([], query, tmp_path)


@pytest.mark.parametrize("limit", [0, 101, True, 1.5, "1"])
def test_strict_result_limit(encoder, tmp_path, limit):
    with pytest.raises(ValueError, match="limit"):
        run([], "apple", tmp_path, limit=limit)


@pytest.mark.parametrize("rows", [{}, [None], [doc(version=0)], [doc(version=True)], [doc(version=1)],
                                   [doc(version=1, tokens=[1])], [doc(title=1)]])
def test_document_validation_reuses_text_contract(encoder, tmp_path, rows):
    with pytest.raises(ValueError):
        run(rows, "apple", tmp_path)


def test_all_limits_precede_inference_and_persistent_cache(encoder, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("rejected input reached inference/cache")

    monkeypatch.setattr(encoder, "encode", forbidden)
    monkeypatch.setattr(embeddings, "_document_vectors", forbidden)
    with pytest.raises(ValueError, match="5,000개"):
        run([doc("a")] * 5001, "apple", tmp_path)
    with pytest.raises(ValueError, match="5,000,000자"):
        run([doc("a" * 5000001)], "apple", tmp_path)
    monkeypatch.setattr(embeddings, "MAX_PASSAGES", 2)
    with pytest.raises(ValueError, match="20,000개"):
        run([doc("a"), doc("b"), doc("c")], "apple", tmp_path)
    with pytest.raises(ValueError, match="20,000개"):
        run([doc("x" * 1100)], "apple", tmp_path)
    assert not (tmp_path / "cache").exists()


def test_query_token_limit_never_truncates_or_infers(encoder, tmp_path):
    encoder.token_count = lambda text: 513
    with pytest.raises(ValueError, match="query.*512 토큰"):
        run([doc("apple")], "가" * 500, tmp_path)
    assert not encoder.calls and not (tmp_path / "cache").exists()


def test_exact_query_token_limit_is_accepted_with_no_truncation(encoder, tmp_path):
    encoder.token_count = lambda text: 512
    assert run([doc("apple")], "apple", tmp_path)["results"]
    assert encoder.calls[0] == ("query: ", ("apple",))


def test_invalid_query_vector_fails_before_cache_writes(encoder, tmp_path):
    encoder.encode = lambda texts, prefix: np.full((1, 384), np.nan)
    with pytest.raises(ValueError, match="E5 임베딩"):
        run([doc("apple")], "apple", tmp_path)
    assert not (tmp_path / "cache").exists()


def test_negative_and_zero_cosine_scores_are_excluded(encoder, tmp_path):
    encoder.encode = lambda texts, prefix: np.array([vector(1) if prefix == "query: " else
                                                    vector(-1) if text == "negative" else vector(0, 1)
                                                    for text in texts])
    result = run([doc("negative"), doc("zero")], "apple", tmp_path)
    assert result["results"] == [] and any("양의 유사도" in notice for notice in result["notice"])


def test_boundaries_and_default_result_limit(encoder, tmp_path, monkeypatch):
    monkeypatch.setattr(embeddings, "MAX_CHARACTERS", 10)
    result = run([doc("appleapple"), doc(version=1, tokens=[])], "apple", tmp_path)
    assert result["coverage"]["characters"] == 10 and result["coverage"]["excluded"] == 1
    monkeypatch.setattr(embeddings, "MAX_CHARACTERS", 5000000)
    result = run([doc("apple", no=index) for index in range(5000)], "apple", tmp_path)
    assert result["coverage"]["included"] == 5000 and len(result["results"]) == 20
    assert len(run([doc("apple")] * 100, "apple", tmp_path, limit=100)["results"]) == 100


def test_parameters_document_exact_fixed_model_and_numerical_settings(encoder, tmp_path):
    result = run([doc("apple")], "apple", tmp_path)
    assert result["parameters"] == {
        "model": {"repo": "intfloat/multilingual-e5-small", "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3"},
        "dimensions": 384, "window_tokens": 384, "overlap_tokens": 64, "max_tokens": 512,
        "pooling": "attention_mask_mean", "normalization": "l2", "dtype": "float32",
        "prefixes": {"query": "query: ", "passage": "passage: "}, "score_aggregation": "max_positive_cosine",
        "batch_size": 16, "cpu_threads": 4, "score_epsilon": 1e-12,
        "runtime_versions": {"torch": "fake", "transformers": "fake", "numpy": "fake"}}
    assert any("자동 삭제" in notice for notice in result["notice"])


def test_lazy_encoder_uses_local_safe_imports_cpu_eval_inference_and_small_batches(tmp_path, monkeypatch):
    calls = []

    class Tensor:
        def __init__(self, value):
            self.value = np.array(value)
            self.shape = self.value.shape

        def float(self):
            return self

        def cpu(self):
            return self

        def numpy(self):
            return self.value

    class Tokenizer:
        is_fast = True

        @classmethod
        def from_pretrained(cls, path, **kwargs):
            assert path == str(tmp_path)
            assert kwargs == {"use_fast": True, "local_files_only": True, "trust_remote_code": False}
            calls.append("tokenizer")
            return cls()

        def __call__(self, texts, **kwargs):
            assert kwargs.get("truncation") is False
            if isinstance(texts, str):
                assert kwargs["add_special_tokens"] in {True, False}
                return {"offset_mapping": [(0, len(texts))], "input_ids": [1, 2, 3]}
            assert len(texts) <= 16 and all(text.startswith(("query: ", "passage: ")) for text in texts)
            calls.append(tuple(texts))
            return {"input_ids": Tensor([[1, 2]] * len(texts)), "attention_mask": Tensor([[1, 0]] * len(texts))}

    class Model:
        @classmethod
        def from_pretrained(cls, path, **kwargs):
            assert path == str(tmp_path)
            assert kwargs == {"local_files_only": True, "trust_remote_code": False, "use_safetensors": True}
            calls.append("model")
            return cls()

        def to(self, device):
            assert device == "cpu"
            calls.append("cpu")
            return self

        def eval(self):
            calls.append("eval")
            return self

        def __call__(self, **inputs):
            assert calls[-2] == "inference" or any(call == "inference" for call in calls)
            count = inputs["input_ids"].shape[0]
            return SimpleNamespace(last_hidden_state=Tensor([[vector(3, 4), vector(999, 999)]] * count))

    class Inference:
        def __enter__(self):
            calls.append("inference")

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(embeddings.models, "path", lambda key: tmp_path)
    monkeypatch.setattr(embeddings.models, "status", lambda key: {"runtime_ready": True})
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(AutoTokenizer=Tokenizer, AutoModel=Model))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        set_num_threads=lambda count: calls.append(("threads", count)), inference_mode=Inference))
    monkeypatch.setattr(embeddings, "_ENCODER", None)
    encoder = embeddings._get_encoder()
    assert calls == ["tokenizer"] and embeddings._get_encoder() is encoder
    assert encoder.offsets("가나다") == [(0, 3)] and encoder.token_count("query: 사과") == 3
    output = encoder.encode(["사과"] * 33, "passage: ")
    assert output.shape == (33, 384) and calls.count("model") == 1
    np.testing.assert_allclose(output[:, :2], [[0.6, 0.8]] * 33, atol=1e-7)
    encoder.encode(["apple"], "query: ")
    assert calls.count("model") == 1 and ("threads", 4) in calls
