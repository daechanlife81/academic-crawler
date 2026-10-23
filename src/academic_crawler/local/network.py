"""네트워크 분석 (TEXTOM 네트워크 분석 메뉴). 입력은 1-mode 동시출현 매트릭스(선택 단어).

전체 네트워크 속성 · 중심성 · 에고 네트워크 · 최단경로 · CONCOR · 클러스터링.
연결선 가중치 = 공출현 빈도. 거리(경로·근접·매개)는 연결 여부만 본다(가중치 없음).
"""

import random

import igraph as ig
import numpy as np
import pandas as pd

METHODS = {"louvain": "루베인(Louvain)", "leiden": "레이든(Leiden)", "girvan_newman": "Girvan-Newman",
           "cnm": "Clauset-Newman-Moore"}


def graph(m: pd.DataFrame) -> ig.Graph:
    words = [str(w) for w in m.index]
    a = m.to_numpy(dtype=float)
    edges = [(i, j) for i in range(len(words)) for j in range(i + 1, len(words)) if a[i, j] > 0]
    g = ig.Graph(n=len(words), edges=edges)
    g.vs["name"] = words
    g.es["weight"] = [a[i, j] for i, j in edges]
    return g


def _r(x) -> float:
    return round(float(x), 4) if x == x else 0.0  # NaN → 0


def attributes(m: pd.DataFrame) -> pd.DataFrame:
    """전체 네트워크 구조 통계."""
    g = graph(m)
    n, e = g.vcount(), g.ecount()
    deg = g.degree()
    rows = [
        ("노드 수", n), ("연결선 수", e), ("밀도", _r(g.density()) if n > 1 else 0),
        ("평균 연결정도", _r(np.mean(deg)) if n else 0),
        ("평균 가중 연결정도", _r(np.mean(g.strength(weights="weight"))) if n else 0),
        ("지름", g.diameter(directed=False) if e else 0),
        ("평균 경로 길이", _r(g.average_path_length(directed=False)) if e else 0),
        ("군집계수(전체)", _r(g.transitivity_undirected())),
        ("군집계수(평균)", _r(g.transitivity_avglocal_undirected(mode="zero"))),
        ("연결정도 중앙집중도", _r((max(deg) * n - sum(deg)) / ((n - 1) * (n - 2))) if n > 2 else 0),
        ("컴포넌트 수", len(g.connected_components())),
    ]
    return pd.DataFrame(rows, columns=["metric", "value"], dtype=object)


def centrality(m: pd.DataFrame) -> pd.DataFrame:
    """단어별 중심성: 연결정도(정규화)·가중 연결정도·근접·매개(정규화)·위세(고유벡터)."""
    g = graph(m)
    n = g.vcount()
    df = pd.DataFrame({
        "word": g.vs["name"],
        "degree": [d / (n - 1) if n > 1 else 0 for d in g.degree()],
        "weighted_degree": g.strength(weights="weight"),
        "closeness": [_r(c) for c in g.closeness(normalized=True)],
        "betweenness": g.betweenness(directed=False),
        "eigenvector": g.eigenvector_centrality(weights="weight", scale=True) if g.ecount() else [0] * n,
    })
    if n > 2:
        df["betweenness"] = df["betweenness"] / ((n - 1) * (n - 2) / 2)
    return df.round(4).sort_values(["degree", "weighted_degree"], ascending=False, ignore_index=True)


def ego(m: pd.DataFrame, word: str) -> dict[str, pd.DataFrame]:
    """에고(중심) 단어와 그 이웃(알터)만 남긴 네트워크의 속성·중심성."""
    if word not in m.index:
        raise ValueError(f"에고 단어 '{word}' 이(가) 분석 단어에 없습니다.")
    nbr = [w for w in m.columns if w != word and m.at[word, w] > 0]
    sub = m.loc[[word, *nbr], [word, *nbr]]
    attrs = attributes(sub)
    ties = sub.loc[word, nbr]
    extra = pd.DataFrame([("에고 단어", word), ("알터 수", len(nbr)), ("에고 연결 강도 합", int(ties.sum())),
                          ("에고 평균 연결 강도", _r(ties.mean()) if nbr else 0)], columns=["metric", "value"], dtype=object)
    return {"ego_attr": pd.concat([extra, attrs], ignore_index=True), "ego_centrality": centrality(sub), "ego_matrix": sub}


def shortest(m: pd.DataFrame, source: str, target: str) -> dict[str, pd.DataFrame]:
    """두 단어 사이 모든 최단경로(거치는 단어 수 기준)와 생키 연결."""
    for w in (source, target):
        if w not in m.index:
            raise ValueError(f"'{w}' 이(가) 분석 단어에 없습니다.")
    g = graph(m)
    paths = g.get_all_shortest_paths(g.vs.find(name=source).index, to=g.vs.find(name=target).index)
    if source == target or not paths:
        raise ValueError(f"'{source}'에서 '{target}'(으)로 가는 경로가 없습니다.")
    names = g.vs["name"]
    rows, links = [], {}
    for k, p in enumerate(paths, 1):
        w = [m.at[names[a], names[b]] for a, b in zip(p, p[1:])]
        rows.append((k, " → ".join(names[i] for i in p), len(p) - 1, int(sum(w))))
        for a, b in zip(p, p[1:]):
            links[(names[a], names[b])] = int(m.at[names[a], names[b]])
    return {"paths": pd.DataFrame(rows, columns=["path_no", "path", "steps", "weight_sum"]),
            "sankey": pd.DataFrame([(a, b, v) for (a, b), v in links.items()], columns=["source", "target", "weight"])}


def concor(m: pd.DataFrame, blocks: int = 4, max_iter: int = 50) -> pd.DataFrame:
    """CONCOR: 상관계수 행렬을 반복해서 ±1 로 수렴시켜 둘로 나누기를 blocks(2·4·8·16) 개가 될 때까지 되풀이한다."""
    if blocks not in (2, 4, 8, 16):
        raise ValueError("군집 수는 2, 4, 8, 16 중 하나")
    a = m.to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        base = np.nan_to_num(np.corrcoef(a.T)) if len(a) > 1 else np.ones((1, 1))

    def split(idx: list[int]) -> list[list[int]]:
        if len(idx) < 2:
            return [idx]
        x = base[np.ix_(idx, idx)]
        for _ in range(max_iter):
            if np.all(np.abs(x) > 0.999):
                break
            with np.errstate(divide="ignore", invalid="ignore"):
                x = np.nan_to_num(np.corrcoef(x))
        pos = [i for i, v in zip(idx, x[0]) if v >= 0]
        neg = [i for i in idx if i not in pos]
        return [pos, neg] if neg else [idx]

    groups = [list(range(len(a)))]
    while len(groups) < blocks:
        nxt = [part for grp in groups for part in split(grp)]
        if len(nxt) == len(groups):  # 더 나눌 수 없음
            break
        groups = nxt
    label = {i: k for k, grp in enumerate(groups, 1) for i in grp}
    return pd.DataFrame({"word": [str(w) for w in m.index], "block": [label[i] for i in range(len(a))]}
                        ).sort_values(["block", "word"], ignore_index=True)


def cluster(m: pd.DataFrame, method: str = "louvain") -> tuple[pd.DataFrame, float]:
    """클러스터링 (계층적 군집·모듈성). (단어별 군집 표, 모듈성) 을 돌려준다."""
    if method not in METHODS:
        raise ValueError(f"분석모델은 {', '.join(METHODS)} 중 하나")
    g = graph(m)
    random.seed(0)  # igraph 는 파이썬 random 을 쓴다 → 같은 입력이면 같은 결과
    if g.ecount() == 0:
        parts = ig.VertexClustering(g, list(range(g.vcount())))
    elif method == "louvain":
        parts = g.community_multilevel(weights="weight")
    elif method == "leiden":
        parts = g.community_leiden(objective_function="modularity", weights="weight", n_iterations=-1)
    elif method == "girvan_newman":
        parts = g.community_edge_betweenness(directed=False).as_clustering()
    else:
        parts = g.community_fastgreedy(weights="weight").as_clustering()
    q = g.modularity(parts.membership, weights="weight") if g.ecount() else 0.0
    df = pd.DataFrame({"word": g.vs["name"], "cluster": [c + 1 for c in parts.membership],
                       "weighted_degree": g.strength(weights="weight")})
    return df.sort_values(["cluster", "weighted_degree"], ascending=[True, False], ignore_index=True), round(q, 4)
