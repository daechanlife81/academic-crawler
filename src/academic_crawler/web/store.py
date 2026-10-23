"""웹 데이터셋 저장소. TEXTOM 의 수집리스트·정제리스트처럼 원문과 정제 버전을 파일로 둔다.

<root>/<id>/meta.json            데이터명·출처·건수·기간·채널별 건수
<root>/<id>/raw.jsonl            원문 docs {no, source, title, content, url, date}
<root>/<id>/versions/<v>.jsonl   정제 docs (원문 + text + tokens)
<root>/<id>/versions/<v>.json    전처리 옵션·변경단어·메모
"""

import json
import re
import shutil
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..local.refine import clean_text


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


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

    # ── 수집 데이터 ──────────────────────────────────────────────

    def create(self, name: str, origin: str, docs: list[dict], info: dict | None = None) -> dict:
        if not docs:
            raise ValueError("수집된 문서가 없습니다.")
        ds_id = uuid.uuid4().hex[:12]
        d = self.root / ds_id
        # 검색 API 의 <b> 강조 태그·HTML 엔티티는 지우고 저장한다
        rows = [{"no": i, "source": doc.get("source", ""), "title": clean_text(doc.get("title", "")),
                 "content": clean_text(doc.get("content", "")),
                 "url": doc.get("url", ""), "date": doc.get("date", "") or ""} for i, doc in enumerate(docs, 1)]
        dates = sorted(r["date"] for r in rows if r["date"])
        meta = {"id": ds_id, "name": name, "origin": origin, "created": _now(), "count": len(rows),
                "period": [dates[0], dates[-1]] if dates else None,
                "channels": dict(Counter(r["source"] for r in rows).most_common()), "info": info or {}}
        _write_jsonl(d / "raw.jsonl", rows)
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return meta

    def list(self) -> list[dict]:
        if not self.root.is_dir():
            return []
        metas = [self.get(p.name) for p in self.root.iterdir() if (p / "meta.json").is_file()]
        return sorted(metas, key=lambda m: m["created"], reverse=True)

    def get(self, ds_id: str) -> dict:
        d = self._dir(ds_id)
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        meta["versions"] = [json.loads(p.read_text(encoding="utf-8"))
                            for p in sorted((d / "versions").glob("*.json"), key=lambda p: int(p.stem))]
        return meta

    def docs(self, ds_id: str) -> list[dict]:
        return _read_jsonl(self._dir(ds_id) / "raw.jsonl")

    def rename(self, ds_id: str, name: str) -> None:
        path = self._dir(ds_id) / "meta.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        meta["name"] = name
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    def delete(self, ds_id: str) -> None:
        shutil.rmtree(self._dir(ds_id))

    # ── 정제 버전 ────────────────────────────────────────────────

    def add_version(self, ds_id: str, token_docs: list[dict], info: dict) -> dict:
        vdir = self._dir(ds_id) / "versions"
        v = max((int(p.stem) for p in vdir.glob("*.json")), default=0) + 1
        return self._save_version(ds_id, v, token_docs, info)

    def _save_version(self, ds_id: str, v: int, token_docs: list[dict], info: dict) -> dict:
        vdir = self._dir(ds_id) / "versions"
        meta = {"v": v, "created": _now(), "count": len(token_docs), "changes": [], "memo": "", **info}
        _write_jsonl(vdir / f"{v}.jsonl", token_docs)
        (vdir / f"{v}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return meta

    def update_version(self, ds_id: str, v: int, token_docs: list[dict], **info) -> dict:
        """기존 버전에 덮어쓴다 (키워드 정제 '기존버전 적용'). info 의 changes 는 이어 붙인다."""
        meta = self.version(ds_id, v)
        meta.update(count=len(token_docs), updated=_now(), **{k: v_ for k, v_ in info.items() if k != "changes"})
        meta["changes"] = meta.get("changes", []) + info.get("changes", [])
        vdir = self._dir(ds_id) / "versions"
        _write_jsonl(vdir / f"{v}.jsonl", token_docs)
        (vdir / f"{v}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return meta

    def version(self, ds_id: str, v: int) -> dict:
        path = self._dir(ds_id) / "versions" / f"{v}.json"
        if not path.is_file():
            raise KeyError(f"정제 버전을 찾을 수 없습니다: {v}")
        return json.loads(path.read_text(encoding="utf-8"))

    def tokens(self, ds_id: str, v: int) -> list[dict]:
        self.version(ds_id, v)
        return _read_jsonl(self._dir(ds_id) / "versions" / f"{v}.jsonl")

    def delete_version(self, ds_id: str, v: int) -> None:
        self.version(ds_id, v)
        for ext in ("json", "jsonl"):
            (self._dir(ds_id) / "versions" / f"{v}.{ext}").unlink()
