"""네트워크 분석 (TEXTOM 네트워크 분석 메뉴). 입력은 1-mode 동시출현 매트릭스(선택 단어).

전체 네트워크 속성 · 중심성 · 에고 네트워크 · 최단경로 · CONCOR · 클러스터링.
연결선 가중치 = 공출현 빈도. 거리(경로·근접·매개)는 연결 여부만 본다(가중치 없음).
"""

import math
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


def _t(x) -> float:
    """TEXTOM 표 숫자: 소수 5자리에서 자른다 (0.971428… → 0.97142)."""
    return math.trunc(float(x) * 1e5) / 1e5 if x == x else 0.0


def attributes(m: pd.DataFrame) -> pd.DataFrame:
    """전체 네트워크 구조 통계 (TEXTOM Network Measures 10행, 이름·순서 같음). 중앙집중도는 Freeman 식 (별 모양 = 1).
    연결정도 중앙집중도는 TEXTOM 처럼 가중 연결정도(공출현 합)로 구한다 (매뉴얼 예: 34.35714)."""
    g = graph(m)
    n, e = g.vcount(), g.ecount()
    deg, strength = g.degree(), g.strength(weights="weight")
    clo = [c if c == c else 0.0 for c in g.closeness(normalized=True)]
    bet = g.betweenness(directed=False)
    rows = [
        ("Nodes", n), ("Total Edges", e),
        ("Diameter", g.diameter(directed=False) if e else 0),
        ("Average Degree", _t(np.mean(deg)) if n else 0),
        ("Average Path Length", _t(g.average_path_length(directed=False)) if e else 0),
        ("Degree Centralization", _t(sum(max(strength) - s for s in strength) / ((n - 1) * (n - 2))) if n > 2 else 0),
        ("Closeness Centralization", _t(sum(max(clo) - c for c in clo) / ((n - 1) * (n - 2) / (2 * n - 3))) if n > 2 else 0),
        ("Betweenness Centralization", _t(sum(max(bet) - b for b in bet) / ((n - 1) ** 2 * (n - 2) / 2)) if n > 2 else 0),
        ("Connected Components", len(g.connected_components())),
        ("Graph Density", _t(g.density()) if n > 1 else 0),
    ]
    return pd.DataFrame(rows, columns=["metric", "value"], dtype=object)


def centrality(m: pd.DataFrame) -> pd.DataFrame:
    """단어별 중심성 (TEXTOM 6종, 단어는 매트릭스 순 = 빈도 순):
    연결 = 가중 연결정도/(n-1) · 근접(정규화) · 매개(정규화) · 아이겐벡터(가중치 없음, 길이 1) · 페이지 랭크(가중) · 클러스터링 계수."""
    g = graph(m)
    n = g.vcount()
    if g.ecount():
        eig = np.array(g.eigenvector_centrality(scale=True))
        eig = eig / (np.linalg.norm(eig) or 1)
    else:
        eig = np.zeros(n)
    bet = g.betweenness(directed=False)
    return pd.DataFrame({
        "word": g.vs["name"],
        "degree": [_t(x / (n - 1)) if n > 1 else 0 for x in g.strength(weights="weight")],
        "closeness": [_t(c) for c in g.closeness(normalized=True)],
        "betweenness": [_t(b / ((n - 1) * (n - 2) / 2)) if n > 2 else 0 for b in bet],
        "eigenvector": [_t(x) for x in eig],
        "pagerank": [_t(x) for x in (g.pagerank(weights="weight") if g.ecount() else [1 / n if n else 0] * n)],
        "clustering": [_t(x) for x in g.transitivity_local_undirected(mode="zero")],
    })


def ego(m: pd.DataFrame, word: str) -> dict[str, pd.DataFrame]:
    """에고(중심) 단어와 그 이웃(알터)만 남긴 네트워크 (TEXTOM 표 그대로).
    속성: Size = 알터 수, Ties = 에고 네트워크의 연결선 수(에고 연결 포함), Pairs = 알터 쌍 수 Size(Size-1)/2,
    Broker = 서로 이어지지 않은 알터 쌍 수, Ego-Density = Broker/Pairs, Ego Between = 에고 네트워크 안 에고의 매개중심성.
    (TEXTOM 매뉴얼 예: 알터 13개가 모두 이어진 GS25 → 13 · 91 · 78 · 0 · 0 · 0)
    중심성은 에고 네트워크 안에서 에고를 포함한 단어마다 계산한다."""
    if word not in m.index:
        raise ValueError(f"에고 단어 '{word}' 이(가) 분석 단어에 없습니다.")
    nbr = {w for w in m.columns if w != word and m.at[word, w] > 0}
    nodes = [w for w in m.index if w == word or w in nbr]  # 매트릭스 순 = 빈도 순
    sub = m.loc[nodes, nodes]
    alters = [w for w in nodes if w != word]
    n = len(alters)
    alter_ties = int((sub.loc[alters, alters].to_numpy() > 0).sum() // 2)
    pairs = n * (n - 1) // 2
    g = graph(sub)
    attr = pd.DataFrame([(word, n, alter_ties + n, pairs, _t((pairs - alter_ties) / pairs) if pairs else 0, pairs - alter_ties,
                          _t(g.betweenness(vertices=nodes.index(word), directed=False)) if n > 1 else 0)],
                        columns=["에고(Ego)", "Size", "Ties", "Pairs", "Ego-Density", "Broker", "Ego Between"], dtype=object)
    c = centrality(sub)
    cent = pd.DataFrame({"에고(Ego)": word, "타자(Alter)": c["word"], "연결정도": c["degree"], "근접": c["closeness"], "매개": c["betweenness"],
                         "아이겐벡터": c["eigenvector"], "페이지 랭크": c["pagerank"], "클러스터링 계수": c["clustering"]})
    return {"ego_attr": attr, "ego_centrality": cent, "ego_matrix": sub}


def shortest(m: pd.DataFrame, source: str, target: str, max_paths: int = 100) -> dict[str, pd.DataFrame]:
    """두 단어 사이 최단경로 (TEXTOM 표: 시작단어 · 도착단어 · 최단경로 길이 · 최단경로 수 · 경로) 와 생키 연결.
    경로 수는 층(거리)별로 더해 세고 표에는 max_paths 개까지만 적는다 (층마다 갈래가 곱해져 수십만 개가 되면 나열이 메모리를 다 쓴다)."""
    for w in (source, target):
        if w not in m.index:
            raise ValueError(f"'{w}' 이(가) 분석 단어에 없습니다.")
    g = graph(m)
    s, t = g.vs.find(name=source).index, g.vs.find(name=target).index
    ds, dt = g.distances(source=s)[0], g.distances(source=t)[0]
    length = ds[t]
    if source == target or length == math.inf:
        raise ValueError("최단경로 분석 결과가 없습니다.")
    names = g.vs["name"]
    # 최단경로 위의 연결선 u → v = 시작→u + 1 + v→도착 이 최단경로 길이인 것. 층(ds) 순서로 보면 v 의 경로 수는 앞 층 u 들의 합이다
    layered = sorted((u for u in range(g.vcount()) if ds[u] + dt[u] == length), key=ds.__getitem__)
    nxt = {u: sorted(v for v in g.neighbors(u) if ds[u] + 1 + dt[v] == length) for u in layered}
    count = {u: 0 for u in layered} | {s: 1}
    for u in layered:
        for v in nxt[u]:
            count[v] += count[u]
    listed, stack = [], [[s]]
    while stack and len(listed) < max_paths:
        p = stack.pop()
        if p[-1] == t:
            listed.append(p)
        else:
            stack.extend([*p, v] for v in reversed(nxt[p[-1]]))  # 번호(매트릭스 순)가 작은 이웃부터
    row = (source, target, int(length), count[t], "\n".join(",".join(names[i] for i in p) for p in listed))  # TEXTOM: "GS25,후기"
    links = [(names[u], names[v], int(m.at[names[u], names[v]])) for u in layered for v in nxt[u]]
    return {"paths": pd.DataFrame([row], columns=["시작단어", "도착단어", "최단경로 길이", "최단경로 수", "경로"]),
            "sankey": pd.DataFrame(links, columns=["source", "target", "weight"])}


def edge_graph(rows: list[list], max_words: int = 50) -> dict:
    """커스터마이징 엣지리스트 행(word1 · word2 · weight, 머리글 뺀 것) → 노드 좌표 · 군집 (TEXTOM get_network_graph_upload_data 자리).
    단어는 처음 나온 순서로 max_words 개까지(TEXTOM 안내: 최대 50개), 좌표는 Fruchterman-Reingold, 군집은 루베인. 연결은 파일 순서·원래 방향 그대로."""
    words, edges = [], []
    for r in rows:
        if len(r) < 2 or r[0] in (None, "") or r[1] in (None, ""):
            continue
        a, b = str(r[0]).strip(), str(r[1]).strip()
        try:
            v = int(float(r[2])) if len(r) > 2 and r[2] not in (None, "") else 0
        except (TypeError, ValueError):
            v = 0  # TEXTOM 처럼 숫자가 아니면 0
        words += [w for w in (a, b) if w not in words]
        edges.append((a, b, v))
    if not words:
        raise ValueError("엣지리스트(word1, word2, weight) 형식의 파일을 올려 주세요. 예시파일을 참고하세요.")
    words = words[:max_words]
    keep = set(words)
    edges = [e for e in edges if e[0] in keep and e[1] in keep]
    m = pd.DataFrame(0.0, index=pd.Index(words, name="word"), columns=words)
    for a, b, v in edges:
        if a != b and v > 0:
            m.at[a, b] += v
            m.at[b, a] += v
    xy = layout(m).set_index("word")
    group = dict(cluster(m)[0][["word", "cluster"]].itertuples(index=False))
    return {"data_list": [{"name": w, "x": float(xy.at[w, "x"]), "y": float(xy.at[w, "y"]), "category": int(group[w])} for w in words],
            "edge_list": [{"source": a, "target": b, "value": v} for a, b, v in edges],
            "categories": len(set(group.values()))}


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
