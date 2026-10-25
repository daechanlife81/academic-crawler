"""TEXTOM 내부 API 클라이언트. 엔드포인트와 body 형식은 docs/textom-api.md 참고."""

import itertools
import json
import re
import threading
import time
from pathlib import Path

import httpx

from .session import ORIGIN, TextomSession

CHANNELS = {
    "naver": {"blog", "news", "cafe", "kin", "web"},
    "daum": {"blog", "news", "cafe", "web"},
    "google": {"web", "news", "facebook"},
}
DOWNLOAD_METHODS = ("word_freq", "tfidf", "bigram", "trigram")
MATRIX_TYPES = ("", "edge", "euclidean", "cosine", "jaccard", "peason")
WORD_PAGE = 1000  # 웹 UI 는 100 씩 받지만 서버는 더 큰 값도 받는다 (실측: 5000 -> 0.2초)
# set_version 은 계정 전체에 하나뿐인 '선택' 이라, 선택과 등록 사이에 다른 refine 이 끼어들면 남의 수집을 내 옵션으로 (유료로) 돌린다.
# ponytail: 한 프로세스(웹·MCP) 안의 refine 만 직렬화한다. CLI 나 TEXTOM 웹사이트와 겹치는 것은 막지 못한다
_REFINE_LOCK = threading.Lock()


class TextomError(RuntimeError):
    pass


def parse_channels(spec: str) -> dict:
    """'naver_blog,naver_news,google_web' -> {"target": [...], "category": {...}}"""
    category: dict[str, list[str]] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        portal, _, cate = item.partition("_")
        if cate not in CHANNELS.get(portal, ()):
            raise ValueError(f"알 수 없는 채널: {item} (가능: {', '.join(f'{p}_{c}' for p, cs in CHANNELS.items() for c in sorted(cs))})")
        category.setdefault(portal, []).append(cate)
    if not category:
        raise ValueError("채널을 하나 이상 지정하세요.")
    return {"target": list(category), "category": category}


def preprocess_history(columns=("title", "contents"), pos=("noun",), language="ko",
                       dedup=True, dictionary: dict | None = None) -> dict:
    pos_select = ["noun", *[p for p in pos if p != "noun"]]
    return {
        "select_data": {"column": list(columns)},
        "pos_analysis": {
            "apply": "True",
            "language": language,
            "pos_tagger": "mecab" if language == "ko" else "CoreNLP",
            "pos_select": pos_select,
            "user_dictionary": {
                "apply": "True" if dictionary else "False",
                "dictionary_no": dictionary["idx"] if dictionary else "-",
                "dictionary_file_path": dictionary["file_name"] if dictionary else "-",
            },
        },
        "preprocess": {
            "apply": "True",
            "duplicate": {
                "apply": "True" if dedup else "False",
                "duplicate_type": "perfect_match" if dedup else "-",
                "column": list(columns) if dedup else [],
                "threshold": "-",
            },
            "spam_filtering": {"apply": "False", "column": [], "keyword_list": []},
        },
        "is_integration": False,
    }


class TextomClient:
    def __init__(self, session: TextomSession, delay: float = 1.0, transport: httpx.BaseTransport | None = None):
        self.user_id = session.user_id
        self.delay = delay
        self._last = 0.0
        self.http = httpx.Client(
            base_url=ORIGIN, cookies=session.cookies, timeout=120, transport=transport,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh) Chrome/154", "X-Requested-With": "XMLHttpRequest"},
        )

    def _request(self, method: str, path: str, data=None) -> httpx.Response:
        # 쓰기(POST)는 TEXTOM 에 닿기 전에 실패한 연결 오류만 다시 보낸다. 응답만 잃은 요청(읽기 시간 초과·5xx)을 다시 보내면
        # 유료 수집 등록이 두 번 된다
        idempotent = method == "GET"
        for attempt in range(3):
            wait = self._last + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.http.request(method, path, data=data)
            except httpx.TransportError as e:
                if attempt == 2 or not (idempotent or isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout))):
                    raise
                continue
            finally:
                self._last = time.monotonic()
            if r.status_code < 500 or attempt == 2 or not idempotent:
                break
        if r.status_code in (301, 302) or "/login" in str(r.url):
            raise TextomError("TEXTOM 세션이 만료되었습니다. 브라우저에서 다시 로그인하세요.")
        if r.status_code >= 400:
            raise TextomError(f"{method} {path} -> HTTP {r.status_code}")
        return r

    def _post(self, path: str, data: dict) -> dict:
        res = self._request("POST", path, data).json()
        if not res.get("success", True):
            raise TextomError(f"{path}: {res.get('message') or res.get('error')}")
        data_ = res.get("data", res)
        if isinstance(data_, dict) and data_.get("is_success") is False:
            raise TextomError(f"{path}: {data_.get('error_message')}")
        return data_

    # 수집
    def collect(self, keywords: list[str], start: str, end: str, channels: dict) -> None:
        # 성공 응답 본문이 JSON 이 아니다 (웹 UI 도 HTTP 상태만 본다)
        self._request("POST", "/collect/collect_portal_sns", {
            "user_id": self.user_id, "keywords[]": keywords, "start_date": start, "end_date": end,
            "unit": "N", "channels": json.dumps(channels, ensure_ascii=False)})

    def collect_list(self, keyword: str = "", page: int = 1) -> list[dict]:
        d = self._post("/collect_list/get_collect_list",
                       {"user_id": self.user_id, "keyword": keyword, "collect_type": "list", "offset": page})
        states = {o["idx"]: o["state"] for o in d.get("order_res", [])}
        return [{**item, "collect_state": states.get(item["idx"], item["state"])} for item in d.get("data_list", [])]

    def collect_table(self, idx: int) -> dict:
        return self._post("/collect_list/get_collect_data_table", {"data_no": idx, "collect_type": "list", "parent": "Y"})

    # 전처리
    def _find_collect(self, collect_idx: int) -> dict:
        """수집리스트를 넘기며 수집 idx 를 찾는다 (새 수집이 쌓이면 뒷 쪽으로 밀린다). 새 항목이 없는 쪽이 나오면 없는 것이다."""
        seen: set[str] = set()
        for page in itertools.count(1):
            items = [i for i in self.collect_list(page=page) if str(i["idx"]) not in seen]
            if not items:
                raise TextomError(f"수집 {collect_idx} 를 수집리스트에서 찾을 수 없습니다.")
            seen.update(str(i["idx"]) for i in items)
            if item := next((i for i in items if str(i["idx"]) == str(collect_idx)), None):
                return item

    def refine(self, collect_idx: int, history: dict) -> dict:
        item = self._find_collect(collect_idx)
        if item["collect_state"] != "finish":
            raise TextomError(f"수집 {collect_idx} 가 아직 완료되지 않았습니다 (state={item['collect_state']}).")
        with _REFINE_LOCK:
            self._post("/collect_list/set_version",
                       {"head_collect_index": collect_idx, "user_id": self.user_id, "data_type": "list", "data_count": 1})
            return self.submit_pretreat(history, collect_idx)

    def pending_pretreat(self, collect_idx: int | None = None) -> dict:
        """set_version 으로 선택된(대기 중인) 전처리 대상. merge_idx 는 수집 idx 와 다른 값이다."""
        pre = self._request("POST", "/preprocess/get_pretreat_list", {"user_id": self.user_id}).json()
        if pre.get("error_code") == 402:
            if collect_idx is None:
                raise TextomError("전처리 초기화에는 수집 idx 가 필요합니다.")
            init = self._request("POST", "/preprocess/init_pretreat", {
                "user_id": self.user_id, "data_type": "list", "merge_idx": collect_idx, "sv_no": pre.get("sv_no")}).json()
            if not init.get("is_success"):
                raise TextomError(f"init_pretreat 실패: {init.get('error_message')}")
            pre = self._request("POST", "/preprocess/get_pretreat_list", {"user_id": self.user_id}).json()
        if pre.get("error_code") == 403 or "pretreat_list" not in pre:
            raise TextomError(f"선택된 전처리 대상이 없습니다: {pre.get('error_message')}")
        return pre["pretreat_list"]

    def submit_pretreat(self, history: dict, collect_idx: int | None = None) -> dict:
        p = self.pending_pretreat(collect_idx)
        res = self._request("POST", "/preprocess/pretreat_submit", {
            "user_id": self.user_id, "data_type": p["keyword_type"], "merge_idx": p["merge_idx"],
            "size": p["total_size"], "preprocess_history": json.dumps(history, ensure_ascii=False)}).json()
        if not res.get("is_success"):
            raise TextomError(f"전처리 등록 실패: {res.get('error_message')}")
        return res  # 응답의 sv_no 는 대기열 번호다. 완성된 정제 버전 no 는 clean_list 에 새로 생긴다

    def user_dicts(self) -> list[dict]:
        return self._request("POST", "/preprocess/get_user_dict_list", {"user_id": self.user_id}).json().get("user_dict", [])

    def clean_list(self, keyword: str = "", page: int = 1) -> list[dict]:
        d = self._post("/clean_list/get_version_group_list", {"user_id": self.user_id, "search_keyword": keyword, "offset": page})
        return d["viewData"]["data_list"]

    def data_info(self, sv_no: int) -> dict:
        return self._post("/analyze_list/get_data_info", {"sv_no": sv_no, "user_id": self.user_id})["viewData"]

    # 분석 결과
    def word_list(self, sv_no: int, kind: str = "word") -> list[dict]:
        rows, offset = [], 0
        while True:
            d = self._post("/analyze/get_analyzed_word_list", {
                "sv_no": sv_no, "offset": offset, "anal_type": kind, "search_keyword": "",
                "unit_count": WORD_PAGE, "match_correct": "", "match_upper": ""})
            batch = d.get("data_list") or []
            rows += batch
            if len(batch) < WORD_PAGE:
                return rows
            offset += len(batch)

    def freq(self, sv_no: int) -> list[dict]:
        return [dict(zip(("word", "freq", "percent", "cum_percent"), r["detail"])) for r in self.word_list(sv_no, "word")]

    def tfidf(self, sv_no: int) -> list[dict]:
        return [{"word": r["word"], "tfidf": r["value"], "df": r["value1"], "idf": r["value2"]}
                for r in self.word_list(sv_no, "tfidf")]

    def matrix(self, sv_no: int, top: int = 50, matrix_type: str = "", timeout: float = 600) -> list[dict]:
        words = [f"{r['word']}\t{r['freq']}\t{r['percent']}\t{r['cum_percent']}" for r in self.freq(sv_no)[:top]]
        if not 2 <= len(words) <= 200:
            raise ValueError("매트릭스 단어 수는 2~200 개여야 합니다.")
        self._post("/analyze/set_matrix_mode_1", {"sv_no": sv_no, "words": json.dumps(words, ensure_ascii=False)})
        deadline = time.monotonic() + timeout
        while self._post("/analyze/monit_matrix_mode_1", {"sv_no": sv_no}).get("working"):
            if time.monotonic() > deadline:
                raise TextomError("매트릭스 분석이 시간 안에 끝나지 않았습니다.")
            time.sleep(5)
        return self.matrix_data(sv_no, matrix_type)

    def matrix_data(self, sv_no: int, matrix_type: str = "") -> list[dict]:
        """행마다 {"word": 단어, 열단어: 값, ...}. 응답은 column_list(첫 칸 '') + data_list([단어, 값...]) 이고 offset 으로 페이지를 넘긴다."""
        rows, columns = [], []
        while True:
            d = self._post("/analyze/get_matrix_data",
                           {"sv_no": sv_no, "offset": len(rows), "mode_type": "1mode", "matrix_type": matrix_type})
            columns = d.get("column_list") or columns
            batch = d.get("data_list") or []
            rows += batch
            if not batch or len(rows) >= int(d.get("total_count", 0)):
                return [dict(zip(["word", *columns[1:]], r)) for r in rows]

    def bigram(self, sv_no: int) -> list[dict]:
        """TEXTOM 은 N-gram 을 xlsx 로만 준다: 헤더 없이 [단어1, 단어2, 빈도]."""
        import tempfile

        import pandas as pd
        with tempfile.TemporaryDirectory() as tmp:
            df = pd.read_excel(self.download_result(sv_no, "bigram", Path(tmp)), header=None, names=["w1", "w2", "freq"])
        return [{"ngram": f"{a} {b}", "freq": int(f)} for a, b, f in df.itertuples(index=False)]

    # 다운로드
    def _save(self, path: str, out_dir: Path) -> Path:
        r = self._request("GET", path)
        if not r.content.startswith(b"PK"):
            raise TextomError(f"{path}: xlsx 가 아닌 응답 ({r.headers.get('content-type')})")
        m = re.search(r'filename="([^"]+)"', r.headers.get("content-disposition", ""))
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / (m.group(1) if m else Path(path).name + ".xlsx")
        dest.write_bytes(r.content)
        return dest

    def download_content(self, sv_no: int, out_dir: Path) -> Path:
        return self._save(f"/clean_list/download_content/{sv_no}", out_dir)

    def download_result(self, sv_no: int, method: str, out_dir: Path) -> Path:
        if method not in DOWNLOAD_METHODS:
            raise ValueError(f"method 는 {DOWNLOAD_METHODS} 중 하나")
        return self._save(f"/analyze_/download_result/{sv_no}/{method}", out_dir)
