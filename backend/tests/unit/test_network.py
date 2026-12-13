from app.services.network import describe, graph_from_projects, team_distances


def _p(members, owner=None, joined=()):
    return {"members": [{"user_id": m} for m in members], "owner_id": owner,
            "history": [{"type": "joined", "user_id": j} for j in joined] + [{"type": "left", "user_id": "zz"}]}


def test_co_membership_edges_and_history():
    g = graph_from_projects([_p(["a", "b"], owner="a"), _p(["b", "c"], joined=["d"]), _p(["a", "b"])])
    assert g["a"]["b"]["weight"] == 2            # two shared projects
    assert g.has_edge("c", "d")                  # d joined (from history) even if no longer a member
    assert "zz" not in g                         # "left" events add nobody new


def test_team_distance():
    g = graph_from_projects([_p(["a", "b"]), _p(["b", "c"]), _p(["x", "y"])])
    d = team_distances(g, ["a"], ["b", "c", "x", "new"])
    assert d == {"b": 1, "c": 2, "x": None, "new": None}
    assert team_distances(g, ["nobody"], ["b"]) == {"b": None}


def test_describe():
    s = describe(graph_from_projects([_p(["a", "b", "c"]), _p(["x", "y"])]))
    assert s["nodes"] == 5 and s["edges"] == 4 and s["components"] == 2 and s["largest_component"] == 3
    assert s["avg_clustering"] > 0 and s["communities"] == 2
