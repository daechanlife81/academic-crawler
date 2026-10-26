"""CLI 와 웹이 같이 쓰는 로컬 분석 단계: 표 파일 읽기, 분석 표 만들기."""

import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import analyze
from .metadata import FIELDS, extra_fields

KINDS = ("freq", "tfidf", "ngram", "matrix")  # 기본 분석
EXTRA_KINDS = ("edgelist", "similarity", "similarity2", "matrix2", "series")  # 단어를 고르거나 날짜가 있어야 하는 분석
ALL_KINDS = KINDS + EXTRA_KINDS

# TEXTOM '정제 데이터 다운로드' xlsx 컬럼
TEXTOM_COLUMNS = {"title": "제목", "content": "본문", "url": "url", "date": "시작 날짜"}
# 빅카인즈(bigkinds.or.kr) 뉴스 검색 결과 엑셀에 늘 있는 컬럼 (뉴스 식별자·언론사는 TEXTOM 파일에 없다)
BIGKINDS = {"뉴스 식별자", "일자", "언론사", "제목", "본문"}


def _read_df(path: Path, nrows: int | None = None) -> pd.DataFrame:
    if path.suffix.lower() != ".csv":
        return pd.read_excel(path, nrows=nrows)
    try:
        return pd.read_csv(path, encoding="utf-8-sig", nrows=nrows)
    except UnicodeDecodeError:  # 한글 엑셀에서 저장한 csv
        return pd.read_csv(path, encoding="cp949", nrows=nrows)


def _dates(col: pd.Series) -> pd.Series:
    """날짜 컬럼 → 'YYYY-MM-DD' (못 읽으면 ''). 8자리 숫자(20240315, 20240315.0, '20240315')는 YYYYMMDD 로 읽는다
    (pd.to_datetime 은 정수 20240315 를 1970-01-01 로 바꾼다)."""
    text = col.astype(str).str.strip().str.replace(r"^(\d{8})\.0$", r"\1", regex=True)
    ymd = text.str.fullmatch(r"\d{8}")
    iso = lambda s, **kw: pd.to_datetime(s, errors="coerce", **kw).dt.strftime("%Y-%m-%d")  # noqa: E731
    return iso(text.where(ymd), format="%Y%m%d").fillna(iso(col.where(~ymd))).fillna("")


def read_table(path: Path, title_col: str | None = None, content_col: str | None = None, *,
               preset: str | None = None, mapping: dict | None = None) -> list[dict]:
    """txt/xlsx/csv → docs. 컬럼을 안 주면 빅카인즈 뉴스 엑셀, TEXTOM 형식(제목/본문), title/content 순으로 찾고,
    없으면 TEXTOM 보유데이터 규칙대로 위치로 읽는다 (A 제목, B 본문, C 채널, D 날짜 · 컬럼이 하나면 A 가 본문).
    txt 는 한 줄이 문서 하나다."""
    path = Path(path)
    if preset is not None or mapping is not None:
        _, docs, errors = _mapped_table(path, preset, mapping)
        if errors:
            raise ValueError("; ".join(f"{e['row']}행: {e['message']}" for e in errors))
        return docs
    if path.suffix.lower() == ".txt":
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp949")
        return [{"source": "upload", "title": "", "content": line.strip(), "url": "", "date": ""}
                for line in text.splitlines() if line.strip()]
    df = _read_df(path).fillna("")
    cols = set(df.columns)
    channel_col = date_col = None
    # 빅카인즈의 언론사·키워드(기사에 붙은 단어 목록, 수집 단어가 아님)는 넣지 않는다
    bigkinds = content_col is None and BIGKINDS <= cols
    if bigkinds:
        title_col, content_col, date_col = "제목", "본문", "일자"
    elif content_col is None:
        if {"제목", "본문"} <= cols:
            title_col, content_col = "제목", "본문"
        elif "content" in cols:
            title_col, content_col = ("title" if "title" in cols else None), "content"
        else:
            pos = list(df.columns)
            if len(pos) == 1:
                content_col = pos[0]
            else:
                title_col, content_col = pos[0], pos[1]
                channel_col, date_col = (pos[2] if len(pos) > 2 else None), (pos[3] if len(pos) > 3 else None)
    for c in (title_col, content_col):
        if c and c not in cols:
            raise ValueError(f"컬럼 '{c}' 이 없습니다. 컬럼: {', '.join(map(str, df.columns))}")
    if bigkinds:
        source = "bigkinds:news"
    elif {"채널", "세부채널"} <= cols:
        source = df["채널"].astype(str) + ":" + df["세부채널"].astype(str)
    elif channel_col or "채널" in cols:  # 머리글(제목/본문)로 읽은 파일도 채널 열만 있으면 쓴다 (세부채널이 없는 예시파일)
        source = df[channel_col or "채널"].astype(str).str.strip().replace("", "upload")
    else:
        source = "upload"
    # TEXTOM xlsx 의 '시작 날짜'는 수집 기간 시작일이라 문서 날짜로 쓰지 않는다
    date_col = date_col or next((c for c in ("date", "날짜", "작성일") if c in cols), None)
    url_col = "URL" if bigkinds and "URL" in cols else "url" if "url" in cols else None
    out = pd.DataFrame({
        "source": source,
        "title": df[title_col].astype(str) if title_col else "",
        "content": df[content_col].astype(str),
        "url": df[url_col].astype(str) if url_col else "",
        "date": _dates(df[date_col]) if date_col else "",
    })
    if "정제데이터" in cols:  # TEXTOM 정제 결과(공백으로 나눈 단어)
        out["refined"] = df["정제데이터"].astype(str)
    return out.to_dict("records")


def columns_of(path: Path) -> list[str]:
    path = Path(path)
    return [] if path.suffix.lower() == ".txt" else [str(c) for c in _read_df(path, nrows=0).columns]


MAPPING_FIELDS = ("title", "content", "source", "date", "url", "platform_id", "parent_id", "parent_url",
                  "rating", "rating_scale", "published_at")


def _mapped_frame(path: Path) -> pd.DataFrame:
    if path.suffix.lower() not in (".csv", ".xlsx", ".xls"):
        raise ValueError("컬럼 매핑은 csv/xlsx 표 파일에만 사용할 수 있습니다.")
    if path.suffix.lower() != ".csv":
        return pd.read_excel(path, dtype=str, keep_default_na=False)
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False, skip_blank_lines=False, encoding="utf-8-sig")
    except UnicodeDecodeError:
        return pd.read_csv(path, dtype=str, keep_default_na=False, skip_blank_lines=False, encoding="cp949")


def _strict_date(value: str) -> str:
    value = value.strip()
    if len(value) == 8 and value.isdigit():
        return datetime.strptime(value, "%Y%m%d").date().isoformat()
    if len(value) == 10:
        return date.fromisoformat(value).isoformat()
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed).date().isoformat()


def _mapped_table(path: Path, preset: str | None, mapping: dict | None) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    df = _mapped_frame(path)
    errors, docs, seen = [], [], set()
    preset = preset or "general"
    if preset not in ("general", "review", "community"):
        return df, [], [{"row": 0, "message": "알 수 없는 preset 입니다."}]
    if not isinstance(mapping, dict) or not mapping.get("content"):
        return df, [], [{"row": 0, "message": "본문(content) 컬럼 매핑이 필요합니다."}]
    for field, column in mapping.items():
        if field not in MAPPING_FIELDS:
            errors.append({"row": 0, "message": f"지원하지 않는 매핑: {field}"})
        elif column and (not isinstance(column, str) or column not in df.columns):
            errors.append({"row": 0, "message": f"컬럼 '{column}' 이 없습니다."})
    if errors:
        return df, [], errors
    for number, row in enumerate(df.to_dict("records"), 2):
        doc = {field: str(row[column]) for field, column in mapping.items() if column}
        doc = {"source": "upload" if preset == "general" else f"upload:{preset}", "title": "", "url": "", "date": "", **doc,
               "kind": {"general": "document", "review": "review", "community": "comment"}[preset]}
        doc["source"] = doc["source"].strip() or ("upload" if preset == "general" else f"upload:{preset}")
        if not doc["content"].strip():
            errors.append({"row": number, "message": "본문이 비어 있습니다."})
        identity = doc.get("platform_id", "").strip()
        if identity and identity in seen:
            errors.append({"row": number, "message": f"중복 platform_id: {identity}"})
        if identity:
            seen.add(identity)
        for field in ("date", "published_at"):
            value = doc.get(field, "")
            if value.strip():
                try:
                    parsed = _strict_date(value)
                    if field == "date":
                        doc[field] = parsed
                    elif not doc["date"]:
                        doc["date"] = parsed
                except (ValueError, OverflowError):
                    errors.append({"row": number, "message": f"{field}: 올바른 날짜가 필요합니다."})
        for field in ("rating", "rating_scale"):
            value = doc.get(field, "")
            if not value.strip():
                doc.pop(field, None)
                continue
            try:
                doc[field] = float(value)
                if not math.isfinite(doc[field]):
                    raise ValueError
            except ValueError:
                errors.append({"row": number, "message": f"{field}: 유한한 숫자가 필요합니다."})
                doc.pop(field, None)
        try:
            extra_fields(doc)
        except ValueError as exc:
            errors.append({"row": number, "message": str(exc)})
        docs.append(doc)
    return df, docs, errors


def preview_table(path: Path, preset: str | None = None, mapping: dict | None = None) -> dict:
    """원본 첫 20행과 전체 행의 매핑 오류. 오류가 있는 행도 미리보기에서 숨기지 않는다."""
    path = Path(path)
    if preset is not None or mapping is not None:
        df, _, errors = _mapped_table(path, preset, mapping)
    else:
        df, errors = _mapped_frame(path), []
    return {"columns": [str(c) for c in df.columns], "rows": df.head(20).to_dict("records"),
            "total": len(df), "errors": errors}


def analyze_tables(token_docs: list[dict], kinds=KINDS, top: int = 50, n: int = 2, words: list[str] | None = None,
                   rows: list[str] | None = None, cols: list[str] | None = None, coef: str = "cosine",
                   unit: str = "M", trend: bool = False) -> dict[str, pd.DataFrame]:
    """words: 매트릭스·계수·시계열 단어, rows/cols: 2-mode 행·열 단어, coef: 계수 종류, unit: 시계열 기간단위.
    tokens 가 빈 문서(중복으로 비운 행 등)는 분석에서 뺀다."""
    token_docs = [d for d in token_docs if d["tokens"]]
    tokens = [d["tokens"] for d in token_docs]
    selected = lambda: words or analyze.freq(tokens)["word"].head(top).tolist()  # noqa: E731
    fns = {"freq": lambda: analyze.freq(tokens), "tfidf": lambda: analyze.tfidf(tokens),
           "ngram": lambda: analyze.ngram(tokens, n), "matrix": lambda: analyze.matrix(tokens, top, words),
           "edgelist": lambda: analyze.edgelist(analyze.matrix(tokens, top, words)),
           "similarity": lambda: analyze.similarity(tokens, selected(), coef),
           "similarity2": lambda: analyze.similarity2(tokens, rows or selected(), cols or selected(), coef),
           "matrix2": lambda: analyze.matrix2(tokens, rows or selected(), cols or selected()),
           "series": lambda: analyze.series(token_docs, unit, words, trend)}
    return {k: fns[k]() for k in kinds}


def documents_table(token_docs: list[dict]) -> pd.DataFrame:
    return (pd.DataFrame(token_docs).assign(tokens=lambda d: d["tokens"].str.join(" "))
            .drop(columns=["text", *FIELDS], errors="ignore"))


NETWORK_KINDS = ("attr", "centrality", "ego", "shortest", "concor", "cluster")


def network_tables(token_docs: list[dict], kinds=NETWORK_KINDS, top: int = 30, words: list[str] | None = None,
                   ego: str | None = None, source: str | None = None, target: str | None = None, blocks: int = 4,
                   method: str = "louvain") -> dict[str, pd.DataFrame]:
    """[매트릭스] 1-mode 선택 단어(없으면 빈도 상위 top)로 네트워크 분석 표를 만든다. 매트릭스도 함께 돌려준다."""
    from . import network
    if bad := set(kinds) - set(NETWORK_KINDS):
        raise ValueError(f"알 수 없는 네트워크 분석: {', '.join(bad)} (가능: {', '.join(NETWORK_KINDS)})")
    m = analyze.matrix([d["tokens"] for d in token_docs if d["tokens"]], top, words)
    out = {"matrix": m, "layout": network.layout(m)}
    if "attr" in kinds:
        out["attr"] = network.attributes(m)
    if "centrality" in kinds:
        out["centrality"] = network.centrality(m)
    if "ego" in kinds:
        out.update(network.ego(m, ego or str(m.index[0])))
    if "shortest" in kinds:
        if not (source and target):
            raise ValueError("최단경로는 시작단어와 도착단어가 필요합니다.")
        out.update(network.shortest(m, source, target))
    if "concor" in kinds:
        out["concor"] = network.concor(m, blocks)
    if "cluster" in kinds:
        df, q = network.cluster(m, method)
        out["cluster"] = df
        out["cluster_info"] = pd.DataFrame([("분석모델", network.METHODS[method]), ("군집 수", int(df["cluster"].max())),
                                            ("모듈성", q)], columns=["metric", "value"], dtype=object)
    return out


# ── 커스터마이징 (시각화 파일) ──────────────────────────────────────────

CUSTOM_TYPES = ("wordcloud", "bar", "ego", "pie", "line", "ngramnet", "wordtree", "treemap", "matrix", "network")


def read_rows(path: Path) -> list[list]:
    """시각화 파일 → 행 목록 (첫 시트). TEXTOM 처럼 머리글을 따로 보지 않는다:
    단어·빈도·트리맵·라인 파일은 머리글이 없고, 엣지리스트·N-gram 파일은 첫 행이 word1·word2·weight 다 (시각화가 건너뛴다)."""
    path = Path(path)
    df = pd.read_csv(path, header=None, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path, header=None)
    df = df.dropna(how="all")
    if df.empty or len(df.columns) < 2:
        raise ValueError("시각화 파일은 2열 이상이어야 합니다. 예시파일을 참고하세요.")
    return json.loads(df.to_json(orient="values", force_ascii=False))


# 커스터마이징 예시파일: TEXTOM 예시파일과 같은 구조 (내용은 acrawl 예시)
_EX_WORDS = [("디지털웰빙", 876), ("스마트폰", 586), ("사용", 356), ("시간", 325), ("건강", 243), ("청소년", 225), ("디지털", 180),
             ("설정", 179), ("기능", 177), ("확인", 133), ("교육", 115), ("습관", 98), ("디톡스", 80)]
_EX_EDGES = [("디지털웰빙", w, v) for w, v in [("스마트폰", 412), ("사용", 335), ("시간", 298), ("건강", 241), ("청소년", 198), ("디지털", 176),
                                              ("설정", 160), ("기능", 152), ("확인", 120), ("교육", 101), ("습관", 96), ("디톡스", 88),
                                              ("알림", 74), ("수면", 61), ("가족", 52), ("운동", 47)]]
_EX_NGRAM = [("디지털", "웰빙", 396), ("사용", "시간", 207), ("스마트폰", "사용", 102), ("웰빙", "기능", 95), ("디지털", "디톡스", 82),
             ("디지털", "기기", 71), ("스크린", "타임", 66), ("사용", "제한", 58), ("앱", "사용", 54), ("알림", "설정", 49),
             ("수면", "모드", 45), ("청소년", "스마트폰", 41), ("집중", "모드", 38), ("건강", "관리", 36), ("시간", "관리", 33),
             ("디지털", "습관", 31), ("스마트폰", "중독", 29), ("가족", "시간", 26), ("운동", "시간", 24), ("화면", "시간", 22)]


def custom_example(kind: str) -> tuple[pd.DataFrame, bool]:
    """커스터마이징 예시파일 (데이터, 머리글 여부). 단어·빈도 / 트리맵 / 라인은 머리글 없음, 엣지리스트 · N-gram 은 word1 · word2 · weight."""
    if kind in ("wordcloud", "bar", "pie"):
        return pd.DataFrame(_EX_WORDS), False
    if kind == "treemap":
        return pd.DataFrame([(w, v, "가" if i < 4 else "나" if i < 9 else "다") for i, (w, v) in enumerate(_EX_WORDS)]), False
    if kind == "line":
        return pd.DataFrame([("블로그", 2022, 120), ("블로그", 2023, 260), ("블로그", 2024, 410), ("뉴스", 2023, 150), ("뉴스", 2024, 250),
                             ("뉴스", 2025, 520), ("카페", 2023, 200), ("카페", 2024, 330), ("카페", 2025, 380)]), False
    if kind == "ngramnet":
        return pd.DataFrame(_EX_NGRAM, columns=["word1", "word2", "weight"]), True
    if kind in ("wordtree", "matrix", "network", "ego"):
        return pd.DataFrame(_EX_EDGES, columns=["word1", "word2", "weight"]), True
    raise ValueError(f"알 수 없는 시각화: {kind}")
