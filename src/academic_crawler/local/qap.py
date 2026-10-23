"""QAP 가설검정 (TEXTOM QAP 상관분석·회귀분석). 같은 단어로 이루어진 매트릭스끼리 비교한다.

행·열을 같은 순서로 무작위로 섞는(permutation) 분포와 실제 값을 비교해 p-value 를 구한다.
"""

from pathlib import Path

import numpy as np
import pandas as pd

KINDS = ("pearson", "jaccard", "euclidean")


def read_matrix(path: Path) -> pd.DataFrame:
    """매트릭스 xlsx/csv (첫 열 = 행 단어, 첫 행 = 열 단어). TEXTOM·acrawl 매트릭스 다운로드 그대로."""
    path = Path(path)
    df = pd.read_csv(path, index_col=0, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path, index_col=0)
    df.index, df.columns = df.index.astype(str), df.columns.astype(str)
    if list(df.index) != list(df.columns):
        raise ValueError(f"{path.name}: 행과 열이 같은 단어인 1-Mode 매트릭스가 아닙니다.")
    return df.apply(pd.to_numeric, errors="coerce").fillna(0)


def align(matrices: dict[str, pd.DataFrame]) -> dict[str, np.ndarray]:
    names = list(matrices)
    words = sorted(matrices[names[0]].index)
    for n in names[1:]:
        if sorted(matrices[n].index) != words:
            raise ValueError(f"모든 매트릭스는 같은 단어로 이루어져야 합니다 ({names[0]} ≠ {n}).")
    return {n: matrices[n].loc[words, words].to_numpy(dtype=float) for n in names}


def _off(a: np.ndarray) -> np.ndarray:
    return a[~np.eye(len(a), dtype=bool)]


def _stat(a: np.ndarray, b: np.ndarray, kind: str) -> float:
    x, y = _off(a), _off(b)
    if kind == "pearson":
        return float(np.corrcoef(x, y)[0, 1]) if x.std() and y.std() else 0.0
    if kind == "jaccard":
        bx, by = x > 0, y > 0
        union = (bx | by).sum()
        return float((bx & by).sum() / union) if union else 0.0
    return float(np.sqrt(((x - y) ** 2).sum()))


def qap_corr(matrices: dict[str, pd.DataFrame], kind: str = "pearson", permutations: int = 3000,
             seed: int = 0) -> dict[str, pd.DataFrame]:
    if kind not in KINDS:
        raise ValueError(f"파라미터는 {', '.join(KINDS)} 중 하나")
    if len(matrices) < 2:
        raise ValueError("매트릭스 파일을 2개 이상 올려 주세요.")
    a = align(matrices)
    names, n = list(a), len(next(iter(a.values())))
    rng = np.random.default_rng(seed)
    perms = [rng.permutation(n) for _ in range(permutations)]
    corr = pd.DataFrame(np.eye(len(names)) if kind != "euclidean" else np.zeros((len(names),) * 2), index=names, columns=names)
    pval = pd.DataFrame(0.0, index=names, columns=names)
    for i, p in enumerate(names):
        for j in range(i + 1, len(names)):
            q = names[j]
            obs = _stat(a[p], a[q], kind)
            dist = np.array([_stat(a[p], a[q][np.ix_(pm, pm)], kind) for pm in perms])
            # 거리는 작을수록, 상관·자카드는 클수록 관련이 강하다
            pv = float(np.mean(dist <= obs)) if kind == "euclidean" else float(np.mean(dist >= obs))
            corr.loc[p, q] = corr.loc[q, p] = round(obs, 4)
            pval.loc[p, q] = pval.loc[q, p] = round(pv, 4)
    corr.index.name = pval.index.name = "matrix"
    return {"qap_corr": corr, "qap_pvalue": pval}


def _ols(y: np.ndarray, xs: list[np.ndarray]) -> tuple[np.ndarray, float]:
    x = np.column_stack([np.ones(len(y)), *xs])
    b, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ b
    tss = ((y - y.mean()) ** 2).sum()
    return b, (1 - (resid ** 2).sum() / tss) if tss else 0.0


def qap_reg(y_name: str, matrices: dict[str, pd.DataFrame], permutations: int = 3000, seed: int = 0) -> dict[str, pd.DataFrame]:
    """MRQAP (Y 순열): 종속 매트릭스 y_name 을 나머지 매트릭스로 회귀한다."""
    if y_name not in matrices or len(matrices) < 2:
        raise ValueError("종속 매트릭스 1개와 독립 매트릭스 1개 이상이 필요합니다.")
    a = align(matrices)
    xn = [k for k in a if k != y_name]
    y, xs = _off(a[y_name]), [_off(a[k]) for k in xn]
    b, r2 = _ols(y, xs)
    sd_y = y.std()
    std_b = [b[i + 1] * xs[i].std() / sd_y if sd_y else 0 for i in range(len(xs))]
    n = len(a[y_name])
    rng = np.random.default_rng(seed)
    count = np.zeros(len(b))
    for _ in range(permutations):
        pm = rng.permutation(n)
        bp, _ = _ols(_off(a[y_name][np.ix_(pm, pm)]), xs)
        count += np.abs(bp) >= np.abs(b)
    pv = count / permutations
    obs = len(y)
    adj = 1 - (1 - r2) * (obs - 1) / (obs - len(xs) - 1) if obs - len(xs) - 1 > 0 else r2
    params = pd.DataFrame([("종속 매트릭스", y_name), ("관측치(셀) 수", obs), ("R²", round(r2, 4)), ("Adj R²", round(adj, 4)),
                           ("Permutations", permutations)], columns=["metric", "value"], dtype=object)
    coef = pd.DataFrame({"variable": ["(절편)", *xn], "coef": np.round(b, 4), "std_coef": [None, *np.round(std_b, 4)],
                         "p_value": np.round(pv, 4)})
    return {"qap_params": params, "qap_coef": coef}
