"""고정 E5 모델의 로컬 구간 검색과 실행 불가능한 숫자 캐시."""

import fcntl
import hashlib
import json
import logging
import os
import stat
import tempfile
from contextlib import contextmanager, suppress
from copy import deepcopy
from pathlib import Path
from threading import RLock

import numpy as np

from academic_crawler.fileio import write_text_atomic
from academic_crawler.local import models
from academic_crawler.local.semantic import (
    MAX_CHARACTERS,
    MAX_DOCUMENTS,
    SCORE_EPSILON,
    _text,
)

MAX_PASSAGES = 20000
WINDOW_TOKENS = 384
OVERLAP_TOKENS = 64
MAX_TOKENS = 512
DIMENSIONS = 384
BATCH_SIZE = 16
CPU_THREADS = 4
MAX_METADATA_BYTES = 2 * 1024 * 1024
_ENCODER = None
_ENCODER_LOCK = RLock()
_LOG = logging.getLogger(__name__)
_MODEL_ERROR = "E5 임베딩을 계산할 수 없습니다. 모델 파일과 research-ai 설치를 확인하세요."
_CACHE_ERROR = "임베딩 캐시를 읽거나 저장할 수 없습니다. 저장 권한과 디스크 여유를 확인하세요."


def _runtime_versions():
    return {**models.status("e5")["runtime_versions"], "numpy": np.__version__}


def _parameters():
    spec = models.MODEL_SPECS["e5"]
    return {"model": {"repo": spec["repo"], "revision": spec["revision"]}, "dimensions": DIMENSIONS,
            "window_tokens": WINDOW_TOKENS, "overlap_tokens": OVERLAP_TOKENS, "max_tokens": MAX_TOKENS,
            "pooling": "attention_mask_mean", "normalization": "l2", "dtype": "float32",
            "prefixes": {"query": "query: ", "passage": "passage: "}, "score_aggregation": "max_positive_cosine",
            "batch_size": BATCH_SIZE, "cpu_threads": CPU_THREADS, "score_epsilon": SCORE_EPSILON,
            "runtime_versions": _runtime_versions()}


def _unit_vectors(vectors, count):
    try:
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.shape != (count, DIMENSIONS) or not np.isfinite(vectors).all():
            raise ValueError
        norms = np.linalg.norm(vectors.astype(np.float64), axis=1)
        if not np.isfinite(norms).all() or np.any(norms <= SCORE_EPSILON):
            raise ValueError
        return (vectors / norms[:, None]).astype(np.float32)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(_MODEL_ERROR) from None


def _mean_pool(hidden, attention_mask):
    """마스크 밖 패딩을 제외한 평균 후 float32 단위 벡터를 만든다."""
    hidden = np.asarray(hidden, dtype=np.float32)
    mask = np.asarray(attention_mask)
    if (hidden.ndim != 3 or hidden.shape[2] != DIMENSIONS or mask.shape != hidden.shape[:2]
            or not np.isfinite(hidden).all() or not np.isin(mask, [0, 1]).all()):
        raise ValueError(_MODEL_ERROR)
    weights = mask.astype(np.float32)
    lengths = weights.sum(axis=1)
    if np.any(lengths == 0):
        raise ValueError(_MODEL_ERROR)
    pooled = (hidden * weights[:, :, None]).sum(axis=1) / lengths[:, None]
    return _unit_vectors(pooled, len(hidden))


class _E5Encoder:
    def __init__(self):
        self._lock = RLock()
        self._model = None
        self._snapshot = models.path("e5")
        if not models.status("e5")["runtime_ready"]:
            raise ValueError(f"E5 실행 도구가 없습니다. {models.INSTALL_HINT}로 설치하세요.")
        try:
            from transformers import AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(
                str(self._snapshot), use_fast=True, local_files_only=True, trust_remote_code=False)
            if not self._tokenizer.is_fast:
                raise ValueError("offsets required")
        except Exception:  # noqa: BLE001 -- optional runtimes may expose paths in arbitrary errors.
            raise ValueError(_MODEL_ERROR) from None

    def offsets(self, text):
        try:
            return self._tokenizer(text, add_special_tokens=False, return_offsets_mapping=True,
                                   return_attention_mask=False, truncation=False)["offset_mapping"]
        except Exception:  # noqa: BLE001 -- tokenizer errors must not expose local paths or raw text.
            raise ValueError(_MODEL_ERROR) from None

    def token_count(self, text):
        try:
            return len(self._tokenizer(text, add_special_tokens=True, return_attention_mask=False,
                                       truncation=False)["input_ids"])
        except Exception:  # noqa: BLE001 -- tokenizer errors must not expose local paths or raw text.
            raise ValueError(_MODEL_ERROR) from None

    def encode(self, texts, prefix):
        try:
            import torch
            from transformers import AutoModel

            batches = []
            with self._lock:
                torch.set_num_threads(CPU_THREADS)
                if self._model is None:
                    model = AutoModel.from_pretrained(str(self._snapshot), local_files_only=True,
                                                      trust_remote_code=False, use_safetensors=True)
                    model.to("cpu").eval()
                    self._model = model
                with torch.inference_mode():
                    for start in range(0, len(texts), BATCH_SIZE):
                        inputs = self._tokenizer([prefix + text for text in texts[start:start + BATCH_SIZE]],
                                                 padding=True, truncation=False, return_tensors="pt")
                        if inputs["input_ids"].shape[1] > MAX_TOKENS:
                            raise ValueError("token bound")
                        hidden = self._model(**inputs).last_hidden_state.float().cpu().numpy()
                        batches.append(_mean_pool(hidden, inputs["attention_mask"].cpu().numpy()))
            return np.concatenate(batches)
        except Exception:  # noqa: BLE001 -- sanitize optional runtime/model failures at this boundary.
            raise ValueError(_MODEL_ERROR) from None


def _get_encoder():
    global _ENCODER
    with _ENCODER_LOCK:
        if _ENCODER is None:
            _ENCODER = _E5Encoder()
        return _ENCODER


def _windows(text, encoder):
    offsets = encoder.offsets(text)
    previous = (0, 0)
    for offset in offsets:
        if (not isinstance(offset, (tuple, list)) or len(offset) != 2
                or any(type(value) is not int for value in offset)
                or not 0 <= offset[0] <= offset[1] <= len(text)
                or offset[0] < previous[0] or offset[1] < previous[1]):
            raise ValueError(_MODEL_ERROR)
        previous = offset
    if not offsets:
        ranges = [(0, len(text))]
    else:
        ranges, cursor = [], 0
        while cursor < len(offsets):
            stop = min(cursor + WINDOW_TOKENS, len(offsets))
            start = 0 if cursor == 0 else offsets[cursor][0]
            while True:
                end = len(text) if stop == len(offsets) else max(offsets[stop - 1][1], offsets[stop][0])
                # A substring can have a different first subword from the full text.
                count = len(encoder.offsets(text[start:end]))
                if count <= WINDOW_TOKENS:
                    break
                stop -= max(1, count - WINDOW_TOKENS)
                if stop <= cursor:
                    raise ValueError("문서 구간이 384 토큰 한도에 들어가지 않습니다. 텍스트를 확인하세요.")
            if end <= start:
                raise ValueError(_MODEL_ERROR)
            ranges.append((start, end))
            if len(ranges) > MAX_PASSAGES:
                raise ValueError("검색 구간은 20,000개 이하여야 합니다.")
            if stop == len(offsets):
                break
            cursor = max(cursor + 1, stop - OVERLAP_TOKENS)
    for start, end in ranges:
        if encoder.token_count("passage: " + text[start:end]) > MAX_TOKENS:
            raise ValueError("문서 구간이 접두어를 포함해 512 토큰을 초과합니다.")
    return ranges, len(offsets)


class _InvalidCache(Exception):
    pass


def _regular_artifact(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISREG(mode):
        raise ValueError("임베딩 캐시 파일에 심볼릭 링크나 특수 파일을 사용할 수 없습니다.")


@contextmanager
def _cache_lock(path):
    _regular_artifact(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _read_bounded(path, bound):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > bound:
            raise _InvalidCache("size")
        data = handle.read(bound + 1)
    if len(data) > bound:
        raise _InvalidCache("size")
    return data


def _read_cache(meta_path, data_path, expected):
    try:
        metadata = json.loads(_read_bounded(meta_path, MAX_METADATA_BYTES))
        if (not isinstance(metadata, dict) or set(metadata) != {*expected, "checksum"}
                or json.dumps({key: metadata[key] for key in expected}, sort_keys=True) != json.dumps(expected, sort_keys=True)
                or not isinstance(metadata.get("checksum"), str) or len(metadata["checksum"]) != 64):
            raise _InvalidCache("metadata")
        count = expected["shape"][0]
        data = _read_bounded(data_path, min(MAX_PASSAGES * DIMENSIONS * 4, count * DIMENSIONS * 4))
        if len(data) != count * DIMENSIONS * 4 or hashlib.sha256(data).hexdigest() != metadata["checksum"]:
            raise _InvalidCache("checksum")
        vectors = np.frombuffer(data, dtype="<f4").reshape(count, DIMENSIONS).copy()
        norms = np.linalg.norm(vectors.astype(np.float64), axis=1)
        if not np.isfinite(vectors).all() or not np.allclose(norms, 1, rtol=0, atol=1e-4):
            raise _InvalidCache("vectors")
        return vectors
    except (FileNotFoundError, ValueError, RecursionError):
        raise _InvalidCache("missing_or_json") from None


def _write_data(path, data):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temporary, path)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(temporary)
        raise


def _document_vectors(text, ranges, encoder, cache_dir, parameters):
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    identity = {"schema": 1, "text_sha256": text_hash, "parameters": parameters}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()
    expected = {**identity, "ranges": [list(pair) for pair in ranges], "shape": [len(ranges), DIMENSIONS], "dtype": "<f4"}
    meta_path, data_path = cache_dir / f"{key}.json", cache_dir / f"{key}.f32"
    try:
        if cache_dir.is_symlink():
            raise ValueError("임베딩 캐시 폴더에 심볼릭 링크를 사용할 수 없습니다.")
        cache_dir.mkdir(parents=True, exist_ok=True)
        with _cache_lock(cache_dir / f"{key}.lock"):
            _regular_artifact(meta_path)
            _regular_artifact(data_path)
            try:
                return _read_cache(meta_path, data_path, expected)
            except _InvalidCache as error:
                _LOG.info("embedding cache rebuild: %s %s", key, str(error))
            vectors = _unit_vectors(encoder.encode([text[start:end] for start, end in ranges], "passage: "), len(ranges))
            data = vectors.astype("<f4", copy=False).tobytes()
            record = json.dumps({**expected, "checksum": hashlib.sha256(data).hexdigest()},
                                sort_keys=True, ensure_ascii=True)
            if len(record.encode("utf-8")) > MAX_METADATA_BYTES or len(data) > MAX_PASSAGES * DIMENSIONS * 4:
                raise ValueError("임베딩 캐시 크기 한도를 초과했습니다.")
            _write_data(data_path, data)
            write_text_atomic(meta_path, record)  # Metadata commits last, under the same reader/writer lock.
            return vectors
    except OSError:
        raise ValueError(_CACHE_ERROR) from None


def search(documents: list[dict], query: str, *, limit: int = 20, cache_dir: Path) -> dict:
    if not isinstance(documents, list) or not all(isinstance(document, dict) for document in documents):
        raise ValueError("documents: 문서 사전 목록이 필요합니다.")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        raise ValueError("query: 공백을 제외하고 1~500자여야 합니다.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit: 1~100 사이 정수여야 합니다.")
    rows, corpus, characters = [], [], 0
    for document in documents:
        text = _text(document)
        if not text:
            continue
        rows.append(document)
        corpus.append(text)
        characters += len(text)
        if len(rows) > MAX_DOCUMENTS:
            raise ValueError("검색 문서는 5,000개 이하여야 합니다.")
        if characters > MAX_CHARACTERS:
            raise ValueError("검색 텍스트는 5,000,000자 이하여야 합니다.")
    parameters = _parameters()
    notices = ["코사인 유사도는 상대적 관련성이며 신뢰도나 사실 여부가 아닙니다. 검색 간 점수를 직접 비교하지 마세요.",
               "구간 위치는 검색 문자열의 문자 위치이며 원본 HTML이나 파일 바이트 위치가 아닙니다.",
               "문서 벡터 캐시는 자동 삭제하지 않아 디스크 사용량이 늘어납니다. 필요하면 캐시 폴더를 명시적으로 삭제할 수 있습니다."]
    if any(document.get("version") is not None for document in documents):
        notices.append("정제본은 저장된 토큰을 공백으로 이어 검색하며 형태소 분석을 다시 하지 않습니다.")
    result = {"query": query.strip(), "mode": "embedding", "method": "embedding", "parameters": parameters,
              "coverage": {"included": len(rows), "documents": len(rows), "excluded": len(documents) - len(rows),
                           "characters": characters, "passages": 0, "covered_tokens": 0},
              "notice": notices, "results": []}
    if not rows:
        notices.append("검색할 텍스트가 없습니다.")
        return result
    encoder = _get_encoder()
    if encoder.token_count("query: " + result["query"]) > MAX_TOKENS:
        raise ValueError("query: 접두어를 포함해 512 토큰 이하여야 합니다. 검색어를 줄이세요.")
    plans = {}
    for text in corpus:
        if text not in plans:
            plans[text] = _windows(text, encoder)
        ranges, tokens = plans[text]
        result["coverage"]["passages"] += len(ranges)
        result["coverage"]["covered_tokens"] += tokens
        if result["coverage"]["passages"] > MAX_PASSAGES:
            raise ValueError("검색 구간은 20,000개 이하여야 합니다.")
    # All bounds, including passage counts, precede inference and persistent cache access.
    query_vector = _unit_vectors(encoder.encode([result["query"]], "query: "), 1)[0]
    vectors = {text: _document_vectors(text, ranges, encoder, Path(cache_dir), parameters)
               for text, (ranges, _) in plans.items()}
    matches = []
    for index, text in enumerate(corpus):
        scores = vectors[text] @ query_vector
        best = int(np.argmax(scores))
        score = float(np.clip(scores[best], -1, 1))
        if np.isfinite(score) and score > SCORE_EPSILON:
            matches.append((index, best, score))
    matches.sort(key=lambda match: -match[2])
    for rank, (index, best, score) in enumerate(matches[:limit], 1):
        text = corpus[index]
        start, end = plans[text][0][best]
        result["results"].append({"rank": rank, "score": score, "document": deepcopy(rows[index]),
                                  "passage": {"text": text[start:end], "start": start, "end": end,
                                              "representation": "searchable_text"}})
    if not result["results"]:
        notices.append("양의 유사도를 가진 문서가 없습니다.")
    return result
