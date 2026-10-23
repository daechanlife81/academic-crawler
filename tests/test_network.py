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
    assert a["노드 수"] == 6 and a["연결선 수"] == 7 and a["지름"] == 3 and a["컴포넌트 수"] == 1
    c = network.centrality(M).set_index("word")
    assert c["betweenness"].idxmax() in ("c", "d") and c.loc["a", "betweenness"] == 0
    assert c.loc["c", "weighted_degree"] == 11


def test_ego_shortest():
    e = network.ego(M, "c")
    assert dict(e["ego_attr"].values)["알터 수"] == 3 and list(e["ego_matrix"].index) == ["c", "a", "b", "d"]
    s = network.shortest(M, "a", "f")
    assert s["paths"].iloc[0]["path"] == "a → c → d → f" and s["paths"].iloc[0]["steps"] == 3


def test_concor_and_clusters_find_two_groups():
    blocks = network.concor(M, 2).set_index("word")["block"]
    assert blocks["a"] == blocks["b"] == blocks["c"] != blocks["d"] == blocks["e"] == blocks["f"]
    for method in network.METHODS:
        df, q = network.cluster(M, method)
        g = df.set_index("word")["cluster"]
        assert g["a"] == g["b"] == g["c"] != g["d"] == g["e"] == g["f"], method
        assert q > 0.3
