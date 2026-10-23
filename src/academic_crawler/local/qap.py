"""QAP 가설검정 (TEXTOM QAP 상관분석·회귀분석). 같은 단어로 이루어진 매트릭스끼리 비교한다.

행·열을 같은 순서로 무작위로 섞는(permutation) 분포와 실제 값을 비교해 p-value 를 구한다 (순열 p).
"""

from pathlib import Path

import numpy as np
import pandas as pd

KINDS = ("pearson", "jaccard", "euclidean")
KIND_NAMES = {"pearson": "피어슨 상관계수", "jaccard": "자카드 계수", "euclidean": "유클리디안 거리"}
# TEXTOM 알림 문구 그대로
FILES_ERROR = "매트릭스 파일을 두개 이상 선택 해 주세요."
REG_ERROR = "종속변수 매트릭스는 1개, 독립변수 매트릭스는 1개 이상 선택 해 주세요."
COLUMNS_ERROR = "매트릭스 파일들의 컬럼이 동일하지 않습니다.\n파일을 확인 해 주세요."
MATRIX_ERROR = "매트릭스 형식이 아닙니다.\n파일을 확인 해 주세요."


def read_matrix(path: Path) -> pd.DataFrame:
    """매트릭스 xlsx/csv (첫 열 = 행 단어, 첫 행 = 열 단어). TEXTOM·acrawl 매트릭스 다운로드 그대로."""
    path = Path(path)
    try:
        df = pd.read_csv(path, index_col=0, encoding="utf-8-sig") if path.suffix.lower() == ".csv" else pd.read_excel(path, index_col=0)
    except ImportError as e:  # .xls 는 xlrd 가 있어야 읽힌다
        raise ValueError("xls 파일은 xlrd 패키지가 있어야 읽을 수 있습니다. xlsx 로 저장해 올려 주세요.") from e
    except Exception as e:  # 깨진 파일·엑셀이 아닌 파일
        raise ValueError(MATRIX_ERROR) from e
    df.index, df.columns = df.index.astype(str), df.columns.astype(str)
    if df.empty or list(df.index) != list(df.columns):  # 행과 열이 같은 단어인 1-Mode 매트릭스만
        raise ValueError(MATRIX_ERROR)
    return df.apply(pd.to_numeric, errors="coerce").fillna(0)


def align(matrices: dict[str, pd.DataFrame]) -> dict[str, np.ndarray]:
    names = list(matrices)
    words = sorted(matrices[names[0]].index)
    if any(sorted(matrices[n].index) != words for n in names[1:]):
        raise ValueError(COLUMNS_ERROR)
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
    """TEXTOM QAP 상관분석 표: 빈 모서리 칸 + 파일 이름 머리글, 대각 1 (P-Values 는 '-'), 값은 반올림하지 않는다."""
    if kind not in KINDS:
        raise ValueError(f"파라미터는 {', '.join(KINDS)} 중 하나")
    if len(matrices) < 2:
        raise ValueError(FILES_ERROR)
    a = align(matrices)
    names, n = list(a), len(next(iter(a.values())))
    rng = np.random.default_rng(seed)
    perms = [rng.permutation(n) for _ in range(permutations)]
    corr, pval = np.eye(len(names)), np.full((len(names),) * 2, "-", dtype=object)
    for i, p in enumerate(names):
        for j in range(i + 1, len(names)):
            q = names[j]
            obs = _stat(a[p], a[q], kind)
            dist = np.array([_stat(a[p], a[q][np.ix_(pm, pm)], kind) for pm in perms])
            # 거리는 작을수록, 상관·자카드는 클수록 관련이 강하다
            corr[i, j] = corr[j, i] = obs
            pval[i, j] = pval[j, i] = float(np.mean(dist <= obs)) if kind == "euclidean" else float(np.mean(dist >= obs))
    def table(m):
        df = pd.DataFrame(m, columns=names)
        df.insert(0, "", names)  # 머리글이 빈 첫 열 = 행 이름 (TEXTOM 의 빈 모서리 칸)
        return df
    info = pd.DataFrame([("유사성 지표", KIND_NAMES[kind]), ("Permutation", permutations),
                         ("P-Value", "순열(permutation) p: 한 매트릭스의 행·열을 같은 순서로 섞어 계산한 값이 실제 값 이상"
                                     "(유클리디안 거리는 이하)인 비율")], columns=["구분", "값"], dtype=object)
    return {"qap_corr": table(corr), "qap_pvalue": table(pval), "qap_info": info}


def qap_reg(y_name: str, matrices: dict[str, pd.DataFrame], permutations: int = 3000, seed: int = 0) -> dict[str, pd.DataFrame]:
    """MRQAP (Y 순열): 종속 매트릭스 y_name 을 나머지 매트릭스로 회귀한다 (TEXTOM QAP 회귀분석 표, 소수 6자리).
    Parameters 의 P-Value 는 R², 계수의 P-Value 는 |계수| 가 순열에서 실제 값 이상인 비율. 표준오차는 OLS 표준오차."""
    if y_name not in matrices or len(matrices) < 2:
        raise ValueError(REG_ERROR)
    a = align(matrices)
    xn = [k for k in a if k != y_name]
    y, xs = _off(a[y_name]), [_off(a[k]) for k in xn]
    x = np.column_stack([np.ones(len(y)), *xs])
    xp, tss = np.linalg.pinv(x), ((y - y.mean()) ** 2).sum()  # 순열은 y 만 바뀌므로 X 의 유사역행렬을 한 번만 구한다

    def fit(yv):
        b = xp @ yv
        resid = yv - x @ b
        return b, resid, (1 - resid @ resid / tss) if tss else 0.0
    b, resid, r2 = fit(y)
    dof = len(y) - x.shape[1]
    se = np.sqrt(np.diag(np.linalg.pinv(x.T @ x)) * (resid @ resid) / dof) if dof > 0 else np.full(len(b), np.nan)
    sd_y = y.std()
    std_b = [b[i + 1] * xs[i].std() / sd_y if sd_y else 0.0 for i in range(len(xs))]
    n = len(a[y_name])
    rng = np.random.default_rng(seed)
    count, count_r2 = np.zeros(len(xs)), 0
    for _ in range(permutations):
        pm = rng.permutation(n)
        bp, _, r2p = fit(_off(a[y_name][np.ix_(pm, pm)]))
        count += np.abs(bp[1:]) >= np.abs(b[1:])
        count_r2 += r2p >= r2
    params = pd.DataFrame([("단어 개수(N)", n), ("R-Square", round(float(r2), 6)), ("P-Value", round(count_r2 / permutations, 6))],
                          columns=["구분", "값"], dtype=object)
    r6 = lambda v: np.round(v, 6) + 0.0  # noqa: E731 (+ 0.0: -0.0 을 0.0 으로)
    coef = pd.DataFrame({"변수": xn, "비표준화 계수": r6(b[1:]), "표준화 계수": r6(std_b), "P-Value": r6(count / permutations),
                         "표준오차": r6(se[1:])})
    info = pd.DataFrame([("종속변수", y_name), ("Permutation", permutations),
                         ("P-Value", "순열(permutation) p: 종속 매트릭스의 행·열을 같은 순서로 섞어 다시 회귀한 R²·|계수| 가 "
                                     "실제 값 이상인 비율")], columns=["구분", "값"], dtype=object)
    return {"qap_params": params, "qap_coef": coef, "qap_info": info}
