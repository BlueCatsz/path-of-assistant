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


def test_class_options_preserve_graph_and_isolate_search_results():
    tree = get_passive_tree()
    shadow = tree.for_character("Shadow")
    monk = tree.for_character("Monk")
    assert shadow.nodes["36479"] == tree.for_character("Assassin").nodes["36479"]
    assert shadow.nodes["36479"]["name"] == "Weak Points"
    assert monk.nodes["36479"]["name"] == "Essence of the Storm"
    assert tree.nodes["36479"]["name"] == "Essence of the Storm"
    assert shadow.nodes["36479"]["neighbors"] == monk.nodes["36479"]["neighbors"]
    assert shadow.canonical_id("13829") == monk.canonical_id("53574") == "36479"
    hit = tree.search_nodes("Weak Points", class_origin="Shadow")["results"][0]
    assert hit["id"] == "36479" and "Impale" in hit["stats"][0]
    assert monk.resolve_node_id("Weak Points") is None
    plan = tree.plan_path("Assassin", ["Weak Points"])
    assert plan["targets_reached"][0]["stats"] == hit["stats"]
    nearby = tree.find_nearby_notables("Shadow", 8, "Impale")["nearby_nodes"]
    assert any(n["name"] == "Weak Points" for n in nearby)


def test_all_switchable_options_use_the_original_graph_id():
    tree = get_passive_tree()
    for nid, node in tree.nodes.items():
        for character, option in node.get("options", {}).items():
            resolved = tree.for_character(character).nodes[nid]
            assert resolved["id"] == nid
            for field in ("name", "stats", "ascendancyName"):
                if field in option:
                    assert resolved[field] == option[field]


def test_abyssal_lich_override_is_isolated_from_lich():
    tree = get_passive_tree()
    abyssal = tree.for_character("Witch", "Abyssal Lich").nodes["59"]
    lich = tree.for_character("Witch", "Lich").nodes["59"]
    assert abyssal["ascendancyName"] == "Abyssal Lich"
    assert lich["ascendancyName"] == tree.nodes["59"]["ascendancyName"] == "Lich"
    assert abyssal["stats"] == lich["stats"]


def test_layout_switches_between_classes():
    import asyncio
    from app.main import passive_tree_layout_endpoint

    for character, nid, name in (
        ("Shadow", "36479", "Weak Points"),
        ("Monk", "36479", "Essence of the Storm"),
        ("Duelist", "11037", "Combatant"),
        ("Mercenary", "11037", "Volatile Catalyst"),
        ("Witch", "3823", "Power of the Dead"),
        ("Sorceress", "3823", "Elemental Force"),
        ("Huntress", "19104", "Reflex Action"),
        ("Ranger", "19104", "Eagle Eye"),
        ("Druid", "5777", "Natural Essence"),
        ("Warrior", "5710", "Brutal"),
    ):
        layout = asyncio.run(passive_tree_layout_endpoint(character))
        node = next(n for n in layout["nodes"] if n["id"] == nid)
        assert node["n"] == name
        assert node["s"] == get_passive_tree().for_character(character).nodes[nid]["stats"]
