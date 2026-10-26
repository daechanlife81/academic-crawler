"""선택한 로컬 문서만으로 계산하는 TF-IDF/LSA 문서 유사도."""

from collections import OrderedDict
from copy import deepcopy
from threading import RLock

import numpy as np
import sklearn
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

MAX_DOCUMENTS = 5000
MAX_CHARACTERS = 5000000
SCORE_EPSILON = 1e-12
_FIT_CONFIGURATION = ("char_wb", (2, 4), 20000, True, 0, 64, sklearn.__version__, np.__version__)
_FIT_CACHE = OrderedDict()
_FIT_LOCK = RLock()


def _clear_fit_cache():
    with _FIT_LOCK:
        _FIT_CACHE.clear()


def _fit(corpus, mode):
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=20000, sublinear_tf=True)
    matrix = vectorizer.fit_transform(corpus)
    components = min(64, max(2, len(corpus) // 5), len(corpus) - 1, matrix.shape[1] - 1)
    model = None
    if mode == "lsa" and components >= 2:
        model = TruncatedSVD(n_components=components, random_state=0)
        # 동일한 문서만 있는 자료는 설명분산이 정의되지 않아도 검색 벡터는 유한하다.
        with np.errstate(divide="ignore", invalid="ignore"):
            matrix = model.fit_transform(matrix)
    else:
        components = 0
    return vectorizer, matrix, model, components


def _fitted_index(corpus, mode):
    key = (tuple(corpus), mode, _FIT_CONFIGURATION)
    # 학습 중에도 잠가 같은 자료의 동시 요청이 중복 학습하지 않게 한다.
    with _FIT_LOCK:
        if key not in _FIT_CACHE:
            _FIT_CACHE[key] = _fit(corpus, mode)
            if len(_FIT_CACHE) > 2:
                _FIT_CACHE.popitem(last=False)
        _FIT_CACHE.move_to_end(key)
        return _FIT_CACHE[key]


def _text(document: dict) -> str:
    version = document.get("version")
    if version is not None:
        if type(version) is not int or version < 1:
            raise ValueError("version: 원문은 null, 정제 버전은 양의 정수여야 합니다.")
        tokens = document.get("tokens")
        if not isinstance(tokens, list) or not all(isinstance(token, str) for token in tokens):
            raise ValueError("tokens: 정제 버전에는 문자열 목록이 필요합니다.")
        return " ".join(token for token in tokens if token.strip()).strip()
    values = ["" if document.get(field) is None else document[field] for field in ("title", "content", "abstract_en")]
    if not all(isinstance(value, str) for value in values):
        raise ValueError("title/content/abstract_en: 문자열이 필요합니다.")
    return " ".join(value.strip() for value in values if value.strip())


def search(documents: list[dict], query: str, *, mode: str = "lsa", limit: int = 20) -> dict:
    if not isinstance(documents, list) or not all(isinstance(document, dict) for document in documents):
        raise ValueError("documents: 문서 사전 목록이 필요합니다.")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        raise ValueError("query: 공백을 제외하고 1~500자여야 합니다.")
    if mode not in ("lsa", "tfidf"):
        raise ValueError("mode: lsa/tfidf 중 하나여야 합니다.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit: 1~100 사이 정수여야 합니다.")

    corpus, rows, characters = [], [], 0
    for document in documents:
        text = _text(document)
        if not text:
            continue
        corpus.append(text)
        rows.append(document)
        characters += len(text)
        if len(rows) > MAX_DOCUMENTS:
            raise ValueError("검색 문서는 5,000개 이하여야 합니다.")
        if characters > MAX_CHARACTERS:
            raise ValueError("검색 텍스트는 5,000,000자 이하여야 합니다.")

    parameters = {"analyzer": "char_wb", "ngram_range": [2, 4], "max_features": 20000,
                  "sublinear_tf": True, "random_state": 0, "n_components": 0,
                  "sklearn_version": sklearn.__version__, "score_epsilon": SCORE_EPSILON}
    notices = ["선택한 자료 내부의 상대적 코사인 유사도이며 신뢰도나 사실 여부를 뜻하지 않습니다.",
               "문자 TF-IDF 어휘는 최대 20,000개입니다. 선택된 어휘에 없는 표현은 검색할 수 없습니다.",
               "반복 탐색은 같은 프로세스에 보관된 학습 인덱스를 재사용할 수 있습니다."]
    if any(document.get("version") is not None for document in documents):
        notices.append("정제본은 저장된 토큰을 공백으로 이어 검색합니다. 질의에도 같은 문자 TF-IDF를 쓰며 형태소 분석은 다시 하지 않습니다.")
    result = {"query": query.strip(), "mode": mode, "method": "tfidf", "parameters": parameters,
              "coverage": {"included": len(rows), "excluded": len(documents) - len(rows), "characters": characters},
              "notice": notices, "results": []}
    if not rows:
        notices.append("검색할 텍스트가 없습니다.")
        return result

    vectorizer, matrix, model, components = _fitted_index(corpus, mode)
    query_vector = vectorizer.transform([result["query"]])
    if model is not None:
        projected_query = model.transform(query_vector)
        parameters["n_components"] = components
        result["method"] = "lsa"
        notices.append("LSA는 선택한 자료 안에서 학습한 연관성입니다. 사전학습 언어모델이나 범용 동의어·다국어 검색은 아닙니다.")
    else:
        projected_query = query_vector
        if mode == "lsa":
            notices.append("자료나 어휘가 적어 LSA 성분 2개를 만들 수 없습니다. TF-IDF로 검색합니다.")
    if query_vector.nnz == 0:
        notices.append("질의에 검색 어휘가 없어 결과가 없습니다.")
        return result
    if result["method"] == "lsa" and np.linalg.norm(projected_query) <= SCORE_EPSILON:
        notices.append("질의의 LSA 표현이 수치적 0이므로 결과가 없습니다.")
        return result

    scores = cosine_similarity(projected_query, matrix).ravel()
    matches = [index for index, score in enumerate(scores) if np.isfinite(score) and score > SCORE_EPSILON]
    matches.sort(key=lambda index: -scores[index])
    result["results"] = [{"rank": rank, "score": float(scores[index]), "document": deepcopy(rows[index])}
                         for rank, index in enumerate(matches[:limit], 1)]
    if not result["results"]:
        notices.append("양의 유사도를 가진 문서가 없습니다.")
    return result
