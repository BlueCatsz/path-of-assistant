from app.passive_tree import get_passive_tree


def test_tree_loads_with_keystones_and_edges():
    tree = get_passive_tree()
    assert tree.version == "1_0"
    assert len(tree.nodes) > 4000
    assert "ranger" in tree.class_start_ids
    assert "monk" in tree.class_start_ids


def test_search_keystones_and_stats_with_distance():
    tree = get_passive_tree()
    res = tree.search_nodes(node_type="keystone", class_origin="Ranger", limit=10)
    assert res["total_matches"] >= 30
    assert len(res["results"]) == 10
    first = res["results"][0]
    assert first["type"] == "keystone"
    assert len(first["stats"]) > 0
    assert "points_from_start" in first
    assert first["points_from_start"] > 0


def test_search_deadeye_ascendancy():
    tree = get_passive_tree()
    res = tree.search_nodes(ascendancy="Deadeye", limit=15)
    assert res["total_matches"] > 0
    assert all(r["ascendancy"] == "Deadeye" for r in res["results"])
    assert any(len(r["stats"]) > 0 for r in res["results"])


def test_plan_passive_path_computes_exact_points_and_stats():
    tree = get_passive_tree()
    # Pick 2 closest keystones/notables to Ranger dynamically so test is resilient across patches
    nearby = tree.find_nearby_notables(anchor="Ranger", max_distance=10, limit=5)
    assert nearby["count"] >= 2
    t1 = nearby["nearby_nodes"][0]["name"]
    t2 = nearby["nearby_nodes"][1]["name"]

    plan = tree.plan_path(start="Ranger", targets=[t1, t2])
    assert "error" not in plan
    assert plan["total_passive_points"] > 0
    assert len(plan["targets_reached"]) == 2
    assert len(plan["aggregated_stats"]) > 0
