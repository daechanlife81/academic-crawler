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


def layout(m: pd.DataFrame) -> pd.DataFrame:
    """노드 배치 좌표 (TEXTOM 처럼 서버에서 계산해 화면은 그대로 그린다). Fruchterman-Reingold, -1~1 로 맞춘다."""
    g = graph(m)
    if g.vcount() < 2:
        return pd.DataFrame({"word": g.vs["name"], "x": [0.0] * g.vcount(), "y": [0.0] * g.vcount()})
    random.seed(0)  # igraph 는 파이썬 random 을 쓴다 → 같은 입력이면 같은 배치
    xy = np.array(g.layout_fruchterman_reingold(weights="weight" if g.ecount() else None).coords)
    xy = (xy - xy.min(0)) / np.where(np.ptp(xy, 0) == 0, 1, np.ptp(xy, 0)) * 2 - 1
    return pd.DataFrame({"word": g.vs["name"], "x": xy[:, 0].round(4), "y": xy[:, 1].round(4)})


def _r(x) -> float:
    return round(float(x), 4) if x == x else 0.0  # NaN → 0


def attributes(m: pd.DataFrame) -> pd.DataFrame:
    """전체 네트워크 구조 통계 (TEXTOM Network Measures 10행, 이름·순서 같음). 중앙집중도는 Freeman 식 (별 모양 = 1)."""
    g = graph(m)
    n, e = g.vcount(), g.ecount()
    deg = g.degree()
    clo = [c if c == c else 0.0 for c in g.closeness(normalized=True)]
    bet = g.betweenness(directed=False)
    rows = [
        ("Nodes", n), ("Total Edges", e),
        ("Diameter", g.diameter(directed=False) if e else 0),
        ("Average Degree", _r(np.mean(deg)) if n else 0),
        ("Average Path Length", _r(g.average_path_length(directed=False)) if e else 0),
        ("Degree Centralization", _r(sum(max(deg) - d for d in deg) / ((n - 1) * (n - 2))) if n > 2 else 0),
        ("Closeness Centralization", _r(sum(max(clo) - c for c in clo) / ((n - 1) * (n - 2) / (2 * n - 3))) if n > 2 else 0),
        ("Betweenness Centralization", _r(sum(max(bet) - b for b in bet) / ((n - 1) ** 2 * (n - 2) / 2)) if n > 2 else 0),
        ("Connected Components", len(g.connected_components())),
        ("Graph Density", _r(g.density()) if n > 1 else 0),
    ]
    return pd.DataFrame(rows, columns=["metric", "value"], dtype=object)


def centrality(m: pd.DataFrame) -> pd.DataFrame:
    """단어별 중심성 (TEXTOM 6종): 연결(정규화) · 근접 · 매개(정규화) · 아이겐벡터 · 페이지 랭크 · 클러스터링 계수."""
    g = graph(m)
    n = g.vcount()
    weighted = g.strength(weights="weight")
    df = pd.DataFrame({
        "word": g.vs["name"],
        "degree": [d / (n - 1) if n > 1 else 0 for d in g.degree()],
        "closeness": [_r(c) for c in g.closeness(normalized=True)],
        "betweenness": g.betweenness(directed=False),
        "eigenvector": g.eigenvector_centrality(weights="weight", scale=True) if g.ecount() else [0] * n,
        "pagerank": g.pagerank(weights="weight") if g.ecount() else [1 / n if n else 0] * n,
        "clustering": g.transitivity_local_undirected(mode="zero"),
    })
    if n > 2:
        df["betweenness"] = df["betweenness"] / ((n - 1) * (n - 2) / 2)
    order = sorted(range(n), key=lambda i: (-df.at[i, "degree"], -weighted[i]))  # 연결 많은 순, 같으면 공출현 합 순
    return df.round(4).iloc[order].reset_index(drop=True)


def ego(m: pd.DataFrame, word: str) -> dict[str, pd.DataFrame]:
    """에고(중심) 단어와 그 이웃(알터)만 남긴 네트워크 (TEXTOM 표 그대로).
    속성은 Burt·UCINET 에고 지표: Size = 알터 수, Ties = 알터끼리 연결 수, Pairs = 알터 쌍 수 Size(Size-1)/2,
    Ego-Density = Ties/Pairs, Broker = 서로 이어지지 않은 알터 쌍 수, Ego Between = 에고 네트워크 안 에고의 매개중심성.
    중심성은 에고 네트워크 안에서 알터마다 계산한다."""
    if word not in m.index:
        raise ValueError(f"에고 단어 '{word}' 이(가) 분석 단어에 없습니다.")
    nbr = [w for w in m.columns if w != word and m.at[word, w] > 0]
    sub = m.loc[[word, *nbr], [word, *nbr]]
    n = len(nbr)
    ties = int((sub.loc[nbr, nbr].to_numpy() > 0).sum() // 2)
    pairs = n * (n - 1) // 2
    g = graph(sub)
    attr = pd.DataFrame([(word, n, ties, pairs, _r(ties / pairs) if pairs else 0, pairs - ties,
                          _r(g.betweenness(vertices=0, directed=False)) if n > 1 else 0)],
                        columns=["에고(Ego)", "Size", "Ties", "Pairs", "Ego-Density", "Broker", "Ego Between"], dtype=object)
    c = centrality(sub)
    c = c[c["word"] != word]
    cent = pd.DataFrame({"에고(Ego)": word, "타자(Alter)": c["word"], "연결정도": c["degree"], "근접": c["closeness"], "매개": c["betweenness"],
                         "아이겐벡터": c["eigenvector"], "페이지 랭크": c["pagerank"], "클러스터링 계수": c["clustering"]}).reset_index(drop=True)
    return {"ego_attr": attr, "ego_centrality": cent, "ego_matrix": sub}


def shortest(m: pd.DataFrame, source: str, target: str) -> dict[str, pd.DataFrame]:
    """두 단어 사이 모든 최단경로 (TEXTOM 표: 시작단어 · 도착단어 · 최단경로 길이 · 최단경로 수 · 경로) 와 생키 연결."""
    for w in (source, target):
        if w not in m.index:
            raise ValueError(f"'{w}' 이(가) 분석 단어에 없습니다.")
    g = graph(m)
    paths = g.get_all_shortest_paths(g.vs.find(name=source).index, to=g.vs.find(name=target).index)
    if source == target or not paths:
        raise ValueError("최단경로 분석 결과가 없습니다.")
    names = g.vs["name"]
    links = {}
    for p in paths:
        for a, b in zip(p, p[1:]):
            links[(names[a], names[b])] = int(m.at[names[a], names[b]])
    row = (source, target, len(paths[0]) - 1, len(paths), "\n".join(" → ".join(names[i] for i in p) for p in paths))
    return {"paths": pd.DataFrame([row], columns=["시작단어", "도착단어", "최단경로 길이", "최단경로 수", "경로"]),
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
