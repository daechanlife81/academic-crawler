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
    # c·d 만 연결 3, 나머지 2: (3-2)×4 / (5×4) = 0.2. 매개: c·d 각 0.6(정규화 전 6), 나머지 0 → (6×4) / (5²×4/2) = 0.48
    assert a["Degree Centralization"] == 0.2 and a["Betweenness Centralization"] == 0.48 and a["Graph Density"] == round(7 / 15, 4)
    c = network.centrality(M).set_index("word")
    assert list(c.columns) == ["degree", "closeness", "betweenness", "eigenvector", "pagerank", "clustering"]
    assert c["betweenness"].idxmax() in ("c", "d") and c.loc["a", "betweenness"] == 0
    assert c.loc["a", "clustering"] == 1 and c.loc["c", "clustering"] == round(1 / 3, 4) and abs(c["pagerank"].sum() - 1) < 1e-3


def test_ego_shortest():
    e = network.ego(M, "c")
    # c 의 알터 a·b·d: a-b 만 이어짐 → Ties 1, Pairs 3, Broker 2. a-d·b-d 는 c 를 거쳐야 하므로 Ego Between 2
    assert e["ego_attr"].iloc[0].tolist() == ["c", 3, 1, 3, round(1 / 3, 4), 2, 2.0] and list(e["ego_matrix"].index) == ["c", "a", "b", "d"]
    assert list(e["ego_centrality"]["타자(Alter)"]) == ["a", "b", "d"] and set(e["ego_centrality"]["에고(Ego)"]) == {"c"}
    s = network.shortest(M, "a", "f")
    assert s["paths"].iloc[0].tolist() == ["a", "f", 3, 1, "a → c → d → f"]


def test_concor_and_clusters_find_two_groups():
    blocks = network.concor(M, 2).set_index("word")["block"]
    assert blocks["a"] == blocks["b"] == blocks["c"] != blocks["d"] == blocks["e"] == blocks["f"]
    for method in network.METHODS:
        df, q = network.cluster(M, method)
        g = df.set_index("word")["cluster"]
        assert g["a"] == g["b"] == g["c"] != g["d"] == g["e"] == g["f"], method
        assert q > 0.3
