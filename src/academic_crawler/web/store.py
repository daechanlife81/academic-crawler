"""웹 데이터셋 저장소. TEXTOM 의 수집리스트·정제리스트처럼 원문과 정제 버전을 파일로 둔다.

<root>/<id>/meta.json            데이터명·출처·건수·기간·채널별 건수
<root>/<id>/raw.jsonl            원문 docs {no, source, title, content, url, date, keyword?, abstract_en?}
<root>/<id>/versions/<v>.jsonl   정제 docs (원문 + text + tokens)
<root>/<id>/versions/<v>.json    전처리 옵션·변경단어·메모 (count = 전체 행, docs = 분석 대상 행)
<root>/<id>/versions/<v>/analysis/<sub>.json   분석 콘솔 메뉴별 마지막 선택·파라미터·결과
<root>/<id>/versions/<v>/dict.json   정제 때 쓴 사용자 사전

정제 docs 에서 tokens 가 빈 행(중복으로 비운 문서, 키워드 정제에서 제거한 문서)은 번호를 지키려고 남겨 두되 분석에서는 뺀다.
"""

import json
import re
import shutil
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..fileio import locked, write_text_atomic
from ..local.refine import clean_text
from ..local.metadata import extra_fields, with_provenance as add_provenance


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write_json(path: Path, data, indent: int | None = 1) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=indent))


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    write_text_atomic(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def _read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _dir(self, ds_id: str) -> Path:
        d = self.root / ds_id
        if not re.fullmatch(r"[0-9a-f]{12}", ds_id) or not d.is_dir():
            raise KeyError(f"데이터를 찾을 수 없습니다: {ds_id}")
        return d

    def _lock(self, ds_id: str):
        """데이터셋 하나의 읽고-바꾸고-쓰기를 한 번에 하나만 (웹 스레드·MCP 서버·CLI 가 같은 파일을 쓴다)."""
        return locked(self._dir(ds_id) / ".lock")

    # ── 수집 데이터 ──────────────────────────────────────────────

    def create(self, name: str, origin: str, docs: list[dict], info: dict | None = None) -> dict:
        if not docs:
            raise ValueError("수집된 문서가 없습니다.")
        ds_id = uuid.uuid4().hex[:12]
        d = self.root / ds_id
        # 검색 API 의 <b> 강조 태그·HTML 엔티티는 지우고 저장한다
        rows = [{"no": i, "source": doc.get("source", ""), "title": clean_text(doc.get("title", "")),
                 "content": clean_text(doc.get("content", "")), "url": doc.get("url", ""), "date": doc.get("date", "") or "",
                 # 여러 단어로 모은 수집리스트의 수집 단어, 학술 논문의 다국어 초록
                 **({"keyword": doc["keyword"]} if doc.get("keyword") else {}),
                 **({"abstract_en": clean_text(doc["abstract_en"])} if doc.get("abstract_en") else {}),
                 **extra_fields(doc)}
                for i, doc in enumerate(docs, 1)]
        dates = sorted(r["date"] for r in rows if r["date"])
        meta = {"id": ds_id, "name": name, "origin": origin, "created": _now(), "count": len(rows),
                "period": [dates[0], dates[-1]] if dates else None,
                "channels": dict(Counter(r["source"] for r in rows).most_common()), "info": info or {}}
        _write_jsonl(d / "raw.jsonl", rows)
        _write_json(d / "meta.json", meta)
        return meta

    def list(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        metas = [self.get(p.name) for p in self.root.iterdir() if (p / "meta.json").is_file()]
        return sorted(metas, key=lambda m: m["created"], reverse=True)

    def get(self, ds_id: str) -> dict:
        d = self._dir(ds_id)
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        meta["size"] = (d / "raw.jsonl").stat().st_size  # 수집 용량 (bytes)
        meta["versions"] = [json.loads(p.read_text(encoding="utf-8"))
                            for p in sorted((d / "versions").glob("*.json"), key=lambda p: int(p.stem))]
        # 정제 그룹: 전처리 한 번이 그룹 하나(root = 첫 버전), 키워드 정제·정제 업로드 버전은 원본의 그룹을 잇는다
        roots = {}
        for ver in meta["versions"]:
            ver.setdefault("root", roots.get(ver.get("from"), ver["v"]))
            roots[ver["v"]] = ver["root"]
        return meta

    def docs(self, ds_id: str, *, with_provenance: bool = False) -> list[dict]:
        rows = _read_jsonl(self._dir(ds_id) / "raw.jsonl")
        if with_provenance:
            return [add_provenance(doc, ds_id) for doc in rows]
        return rows

    def channel_sizes(self, ds_id: str) -> list[dict]:
        """채널(source)별 문서 수와 용량(raw.jsonl 줄 바이트 합)."""
        out: dict[str, dict] = {}
        with (self._dir(ds_id) / "raw.jsonl").open("rb") as f:
            for line in f:
                if line.strip():
                    row = out.setdefault(json.loads(line)["source"], {"count": 0, "size": 0})
                    row["count"] += 1
                    row["size"] += len(line)
        return [{"source": k, **v} for k, v in out.items()]

    def rename(self, ds_id: str, name: str) -> None:
        with self._lock(ds_id):
            path = self._dir(ds_id) / "meta.json"
            meta = json.loads(path.read_text(encoding="utf-8"))
            meta["name"] = name
            _write_json(path, meta)

    def delete(self, ds_id: str) -> None:
        shutil.rmtree(self._dir(ds_id))

    # ── 정제 버전 ────────────────────────────────────────────────

    def add_version(self, ds_id: str, token_docs: list[dict], info: dict) -> dict:
        with self._lock(ds_id):  # 번호를 받고 저장을 마칠 때까지: 같이 만든 두 버전이 같은 번호를 받지 않는다
            vdir = self._dir(ds_id) / "versions"
            v = max((int(p.stem) for p in vdir.glob("*.json")), default=0) + 1
            return self._save_version(ds_id, v, token_docs, info)

    def _save_version(self, ds_id: str, v: int, token_docs: list[dict], info: dict) -> dict:
        vdir = self._dir(ds_id) / "versions"
        meta = {"v": v, "created": _now(), "count": len(token_docs), "docs": sum(bool(d["tokens"]) for d in token_docs),
                "changes": [], "memo": "", **info}
        _write_jsonl(vdir / f"{v}.jsonl", token_docs)
        _write_json(vdir / f"{v}.json", meta)
        shutil.rmtree(vdir / str(v), ignore_errors=True)  # 지운 버전 번호를 다시 쓸 때 남은 파일이 섞이지 않게
        return meta

    def update_version(self, ds_id: str, v: int, token_docs: list[dict], **info) -> dict:
        """기존 버전에 덮어쓴다 (키워드 정제 '기존버전 적용'). info 의 changes 는 이어 붙인다."""
        with self._lock(ds_id):
            meta = self.version(ds_id, v)
            meta.update(count=len(token_docs), docs=sum(bool(d["tokens"]) for d in token_docs), updated=_now(),
                        **{k: v_ for k, v_ in info.items() if k != "changes"})
            meta["changes"] = meta.get("changes", []) + info.get("changes", [])
            vdir = self._dir(ds_id) / "versions"
            _write_jsonl(vdir / f"{v}.jsonl", token_docs)
            _write_json(vdir / f"{v}.json", meta)
            shutil.rmtree(vdir / str(v) / "analysis", ignore_errors=True)  # 바뀐 버전의 분석 상태는 버린다
            return meta

    def version(self, ds_id: str, v: int) -> dict:
        path = self._dir(ds_id) / "versions" / f"{v}.json"
        if not path.is_file():
            raise KeyError(f"정제 버전을 찾을 수 없습니다: {v}")
        return json.loads(path.read_text(encoding="utf-8"))

    def rows(self, ds_id: str, v: int) -> list[dict]:
        """정제 버전의 모든 행 (빈 행 포함, 번호 순서). 다운로드·업로드·미리보기·키워드 정제용."""
        self.version(ds_id, v)
        return _read_jsonl(self._dir(ds_id) / "versions" / f"{v}.jsonl")

    def tokens(self, ds_id: str, v: int) -> list[dict]:
        """분석 대상 행만 (tokens 가 빈 행은 뺀다)."""
        return [d for d in self.rows(ds_id, v) if d["tokens"]]

    def set_version_fields(self, ds_id: str, v: int, **fields) -> dict:
        with self._lock(ds_id):
            meta = self.version(ds_id, v)
            meta.update(fields)
            _write_json(self._dir(ds_id) / "versions" / f"{v}.json", meta)
            return meta

    def delete_version(self, ds_id: str, v: int) -> None:
        with self._lock(ds_id):
            self.version(ds_id, v)
            vdir = self._dir(ds_id) / "versions"
            for ext in ("json", "jsonl"):
                (vdir / f"{v}.{ext}").unlink()
            shutil.rmtree(vdir / str(v), ignore_errors=True)

    def save_dict_snapshot(self, ds_id: str, v: int, data: dict) -> None:
        _write_json(self._dir(ds_id) / "versions" / str(v) / "dict.json", data, indent=None)

    def dict_snapshot(self, ds_id: str, v: int) -> dict:
        """정제 때 쓴 사전. 키워드 정제·정제 업로드 버전은 그 정제 그룹 첫 버전(root)의 것이다."""
        self.version(ds_id, v)
        root = next(x["root"] for x in self.get(ds_id)["versions"] if x["v"] == v)
        path = self._dir(ds_id) / "versions" / str(root) / "dict.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    # ── 분석 콘솔 상태 (메뉴별 마지막 선택·파라미터·결과) ─────────

    def _analysis_path(self, ds_id: str, v: int, sub: str) -> Path:
        self.version(ds_id, v)
        return self._dir(ds_id) / "versions" / str(v) / "analysis" / f"{sub}.json"

    def analysis(self, ds_id: str, v: int, sub: str) -> dict:
        path = self._analysis_path(ds_id, v, sub)
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def save_analysis(self, ds_id: str, v: int, sub: str, patch: dict) -> dict:
        """얕은 병합 후 원자적으로 쓴다."""
        with self._lock(ds_id):
            path = self._analysis_path(ds_id, v, sub)
            state = {**self.analysis(ds_id, v, sub), **patch, "saved": _now()}
            _write_json(path, state, indent=None)
            return state
