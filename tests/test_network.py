import pandas as pd

from academic_crawler.local import network

# 두 덩어리(a,b,c) (d,e,f) 가 c-d 한 줄로 이어진 그래프
W = ["a", "b", "c", "d", "e", "f"]
E = {("a", "b"): 5, ("a", "c"): 5, ("b", "c"): 5, ("d", "e"): 5, ("d", "f"): 5, ("e", "f"): 5, ("c", "d"): 1}
M = pd.DataFrame(0, index=pd.Index(W, name="word"), columns=W)
for (x, y), v in E.items():
    M.loc[x, y] = M.loc[y, x] = v


def test_attributes_and_centrality():
    a = dict(network.attributes(M).values)
    assert list(a) == ["Nodes", "Total Edges", "Diameter", "Average Degree", "Average Path Length", "Degree Centralization",
                       "Closeness Centralization", "Betweenness Centralization", "Connected Components", "Graph Density"]
    assert a["Nodes"] == 6 and a["Total Edges"] == 7 and a["Diameter"] == 3 and a["Connected Components"] == 1
    # 가중 연결정도: c·d 11, 나머지 10 → (1×4) / (5×4) = 0.2. 매개: c·d 6, 나머지 0 → (6×4) / (5²×4/2) = 0.48. 밀도 7/15 은 5자리에서 자른다
    assert a["Degree Centralization"] == 0.2 and a["Betweenness Centralization"] == 0.48 and a["Graph Density"] == 0.46666
    c = network.centrality(M)
    assert list(c["word"]) == W  # 매트릭스(빈도) 순 그대로
    c = c.set_index("word")
    assert list(c.columns) == ["degree", "closeness", "betweenness", "eigenvector", "pagerank", "clustering"]
    assert c.loc["c", "degree"] == 2.2 and c.loc["a", "degree"] == 2.0  # 가중 연결정도 / (n-1)
    assert c["betweenness"].idxmax() in ("c", "d") and c.loc["a", "betweenness"] == 0
    assert c.loc["a", "clustering"] == 1 and c.loc["c", "clustering"] == 0.33333 and abs(c["pagerank"].sum() - 1) < 1e-3
    assert abs((c["eigenvector"] ** 2).sum() - 1) < 1e-3  # 길이 1 (networkx 와 같은 정규화)


def test_ego_shortest():
    e = network.ego(M, "c")
    # c 의 알터 a·b·d: 알터끼리는 a-b 하나 + 에고 연결 3 → Ties 4, Pairs 3, Broker 2, Ego-Density 2/3. a-d·b-d 는 c 를 거쳐야 하므로 Ego Between 2
    assert e["ego_attr"].iloc[0].tolist() == ["c", 3, 4, 3, 0.66666, 2, 2.0] and list(e["ego_matrix"].index) == ["a", "b", "c", "d"]
    assert list(e["ego_centrality"]["타자(Alter)"]) == ["a", "b", "c", "d"] and set(e["ego_centrality"]["에고(Ego)"]) == {"c"}
    s = network.shortest(M, "a", "f")
    assert s["paths"].iloc[0].tolist() == ["a", "f", 3, 1, "a,c,d,f"]


def test_concor_and_clusters_find_two_groups():
    blocks = network.concor(M, 2).set_index("word")["block"]
    assert blocks["a"] == blocks["b"] == blocks["c"] != blocks["d"] == blocks["e"] == blocks["f"]
    for method in network.METHODS:
        df, q = network.cluster(M, method)
        g = df.set_index("word")["cluster"]
        assert g["a"] == g["b"] == g["c"] != g["d"] == g["e"] == g["f"], method
        assert q > 0.3


def test_edge_graph_from_custom_rows():
    rows = [["a", "b", 5], ["a", "c", "3"], ["b", "c", "x"], ["d", "", 1], ["c", "a", 2]]
    g = network.edge_graph(rows)
    # 단어는 처음 나온 순서, 숫자가 아닌 가중치는 0, 빈 칸 행은 뺀다. 연결은 파일 순서·방향 그대로
    assert [n["name"] for n in g["data_list"]] == ["a", "b", "c"]
    assert g["edge_list"] == [{"source": "a", "target": "b", "value": 5}, {"source": "a", "target": "c", "value": 3},
                              {"source": "b", "target": "c", "value": 0}, {"source": "c", "target": "a", "value": 2}]
    assert all(-1 <= n["x"] <= 1 and n["category"] >= 1 for n in g["data_list"]) and g["categories"] >= 1
    assert len(network.edge_graph([[f"w{i}", f"w{i + 1}", 1] for i in range(80)])["data_list"]) == 50  # TEXTOM 안내: 최대 50개


def test_shortest_counts_every_path_but_lists_at_most_100():
    # s → (a1|b1) → … → (aL|bL) → t: 층마다 갈래가 2배라 최단경로가 2^L 개다. 다 나열하면 L=18 에 26만 줄·661MB 가 된다
    L = 12
    layer = lambda i: (f"a{i}", f"b{i}")  # noqa: E731
    steps = [("s",), *(layer(i) for i in range(1, L + 1)), ("t",)]
    words = [w for step in steps for w in step]
    m = pd.DataFrame(0, index=pd.Index(words, name="word"), columns=words)
    for prev, cur in zip(steps, steps[1:]):
        for x in prev:
            for y in cur:
                m.loc[x, y] = m.loc[y, x] = 1
    s = network.shortest(m, "s", "t")
    assert list(s["paths"].columns) == ["시작단어", "도착단어", "최단경로 길이", "최단경로 수", "경로"]
    src, dst, length, count, cell = s["paths"].iloc[0].tolist()
    lines = cell.split("\n")
    assert (src, dst, length, count) == ("s", "t", L + 1, 2 ** L) and len(lines) == 100 and len(set(lines)) == 100
    for line in lines:  # 적힌 경로는 모두 실제 최단경로
        p = line.split(",")
        assert p[0] == "s" and p[-1] == "t" and len(p) == L + 2 and all(m.loc[x, y] > 0 for x, y in zip(p, p[1:]))
    assert len(s["sankey"]) == 4 * L  # 생키는 최단경로 위의 연결선 전부 (화면이 이 연결선에 경로 색을 칠한다)
