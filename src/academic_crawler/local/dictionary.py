"""사용자사전 (TEXTOM 마이페이지-사용자사전). 그룹마다 '변경할단어 → 수정단어' 목록을 TSV 로 둔다.

<ACRAWL_DICT_DIR>/<그룹>.tsv : before \\t after \\t use(Y/N) \\t created
수정단어를 비우면 그 단어를 제거한다. CLI 와 웹이 같은 파일을 쓴다.
"""

import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..fileio import locked, write_text_atomic

NAME = re.compile(r"^[\w가-힣 .()\-]{1,40}$")


def root() -> Path:
    return Path(os.environ.get("ACRAWL_DICT_DIR", "data/dict"))


def _lock():
    # 사전 폴더 전체에 잠금 하나: move 가 그룹 두 개를 함께 바꾸고, CLI 와 웹이 같은 파일을 쓴다
    return locked(root() / ".lock")


def _path(name: str) -> Path:
    if not NAME.fullmatch(name or "") or name.strip(" .") != name:
        raise ValueError(f"사전 그룹 이름이 올바르지 않습니다: {name!r}")
    return root() / f"{name}.tsv"


def groups() -> list[dict]:
    if not root().is_dir():
        return []
    out = []
    for p in sorted(root().glob("*.tsv")):
        rows = load(p.stem)
        out.append({"name": p.stem, "count": len(rows), "used": sum(r["use"] for r in rows)})
    return out


def load(name: str) -> list[dict]:
    path = _path(name)
    if not path.is_file():
        raise KeyError(f"사전 그룹을 찾을 수 없습니다: {name}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        before, after, use, created = (line.split("\t") + ["", "Y", ""])[:4]
        if not before.strip():  # 빈 변경할단어(예전에 셀 안 줄바꿈으로 생긴 행)는 모든 띄어쓰기를 바꾸는 규칙이 된다
            continue
        rows.append({"before": before, "after": after, "use": use != "N", "created": created})
    return rows


def save(name: str, rows: list[dict]) -> None:
    write_text_atomic(_path(name), "".join(f"{r['before']}\t{r['after']}\t{'Y' if r['use'] else 'N'}\t{r['created']}\n"
                                           for r in rows))


def create(name: str) -> None:
    with _lock():
        if _path(name).exists():
            raise ValueError(f"이미 있는 그룹입니다: {name}")
        save(name, [])


def delete(name: str) -> None:
    with _lock():
        load(name)
        _path(name).unlink()


def add(name: str, pairs: list[tuple[str, str]]) -> int:
    """단어를 추가한다. 같은 변경할단어가 있으면 새 수정단어로 바꾼다(최근 등록 우선). 그룹이 없으면 만든다."""
    now = datetime.now().isoformat(timespec="seconds")
    new = {}
    for before, after in pairs:
        # 셀 안 줄바꿈·탭도 띄어쓰기 하나로 (TSV 의 칸·줄 구분자가 단어 안에 들어가지 않게)
        before, after = " ".join(before.split()), " ".join((after or "").split())
        if before and before != after:
            new[before] = {"before": before, "after": after, "use": True, "created": now}
    with _lock():
        rows = load(name) if _path(name).is_file() else []
        save(name, [r for r in rows if r["before"] not in new] + list(new.values()))
    return len(new)


def remove(name: str, befores: list[str]) -> None:
    drop = set(befores)
    with _lock():
        save(name, [r for r in load(name) if r["before"] not in drop])


def move(name: str, befores: list[str], to: str) -> int:
    """고른 단어를 다른 그룹으로 옮긴다 (옮겨 간 그룹에서는 최근 등록으로 덮는다). 같은 그룹이면 그대로 둔다."""
    pick = set(befores)
    with _lock():
        rows = load(name)
        if to == name:
            return 0
        target = load(to)
        moving = [r for r in rows if r["before"] in pick]
        save(to, [r for r in target if r["before"] not in pick] + moving)
        save(name, [r for r in rows if r["before"] not in pick])
        return len(moving)


def rename(name: str, new: str) -> None:
    with _lock():
        rows = load(name)
        if _path(new).exists():
            raise ValueError(f"이미 있는 그룹입니다: {new}")
        save(new, rows)
        _path(name).unlink()


def set_use(name: str, befores: list[str], use: bool) -> None:
    pick = set(befores)
    with _lock():
        save(name, [{**r, "use": use} if r["before"] in pick else r for r in load(name)])


def import_table(name: str, path: Path) -> int:
    """xlsx/csv 일괄적용: A열 변경할단어, B열 수정단어 (첫 줄이 머리글이면 건너뜀)."""
    path = Path(path)
    df = (pd.read_csv(path, header=None, encoding="utf-8-sig", dtype=str) if path.suffix.lower() == ".csv"
          else pd.read_excel(path, header=None, dtype=str)).fillna("")
    if df.shape[1] < 1:
        raise ValueError("A열(변경할단어)이 비어 있습니다.")
    if df.shape[1] < 2:
        df[1] = ""
    rows = [(str(a), str(b)) for a, b in zip(df[0], df[1])]
    if rows and rows[0][0].strip() in ("변경할단어", "변경 전", "before"):
        rows = rows[1:]
    return add(name, rows)


def export_table(name: str, path: Path) -> Path:
    rows = load(name)
    pd.DataFrame({"변경할단어": [r["before"] for r in rows], "수정단어": [r["after"] for r in rows],
                  "사용여부": ["사용" if r["use"] else "미사용" for r in rows], "등록일": [r["created"] for r in rows]}
                 ).to_excel(path, index=False)
    return path


def pairs(names: list[str]) -> list[tuple[str, str]]:
    """전처리에 쓸 (변경할단어, 수정단어). 사용 중인 단어만, 뒤 그룹이 앞 그룹을 덮는다."""
    out = {}
    for name in names:
        for r in load(name):
            if r["use"]:
                out[r["before"]] = r["after"]
    return list(out.items())
