from pathlib import Path

import pandas as pd


def _with_index(name: str, df: pd.DataFrame) -> bool:
    """행 단어가 있는 표(매트릭스·유사도·2-mode)는 행 이름을 첫 열로 쓴다. xlsx 와 csv 가 같은 기준이어야 한다."""
    return df.index.name is not None or name == "matrix"


def write_tables(tables: dict[str, pd.DataFrame], path: Path) -> Path | list[Path]:
    """.xlsx 면 표마다 시트 하나, .csv 면 표마다 <stem>_<이름>.csv (엑셀 호환 utf-8-sig)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".xlsx":
        with pd.ExcelWriter(path) as xw:
            for name, df in tables.items():
                df.to_excel(xw, sheet_name=name[:31], index=_with_index(name, df))
        return path
    if path.suffix == ".csv":
        out = []
        for name, df in tables.items():
            p = path.with_name(f"{path.stem}_{name}.csv")
            df.to_csv(p, index=_with_index(name, df), encoding="utf-8-sig")
            out.append(p)
        return out
    raise ValueError("출력 파일은 .xlsx 또는 .csv 여야 합니다.")
