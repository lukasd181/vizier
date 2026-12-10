"""Execute the real Lua queries against a fake Civ 6 API (tests/fake_civ6.lua).

This can't prove the game accepts every call — only a live game can — but it
does prove the queries run end to end, that the source-side fog checks drop
planted hidden data, and that the parsers read what the Lua prints.
"""

from pathlib import Path

import pytest
from conftest import HIDDEN_MARKERS

from vizier.fog import FogFilter, find_leaks
from vizier.sources import lua_queries as q

lupa = pytest.importorskip("lupa")

FAKE = (Path(__file__).parent / "fake_civ6.lua").read_text()


def execute(lua_source: str) -> list[str]:
    rt = lupa.LuaRuntime(unpack_returned_tuples=True)
    rt.execute(FAKE)
    # The queries are chunks with top-level `return`s; wrap so they run as a function.
    rt.execute("local f = assert(load(...)); f()", lua_source)
    out = rt.globals().OUT
    return [out[i] for i in range(1, len(out) + 1)]


ALL_BUILDERS = {
    "state": lambda: q.build_mentor_state_query([(3, 3), (2, 0)]),
    "tiles_area": lambda: q.build_tiles_query("area", x=2, y=2, radius=3),
    "tiles_city": lambda: q.build_tiles_query("city", city_id=65536),
    "tiles_revealed": lambda: q.build_tiles_query("revealed"),
    "tiles_resource": lambda: q.build_tiles_query("revealed", resource="RESOURCE_SILK"),
    "needs": lambda: q.build_city_needs_query(65536),
    "park": q.build_park_sites_query,
    "districts": lambda: q.build_district_plan_query(3),
}


@pytest.mark.parametrize("name", ALL_BUILDERS)
def test_query_runs_and_ends_with_sentinel(name):
    lines = execute(ALL_BUILDERS[name]())
    assert lines[-1] == "---END---"
    assert not [l for l in lines if l.startswith("WARN|")], lines


@pytest.mark.parametrize("name", ALL_BUILDERS)
def test_query_output_has_no_hidden_data(name):
    lines = execute(ALL_BUILDERS[name]())
    assert find_leaks("\n".join(lines), HIDDEN_MARKERS) == []


def test_state_query_parses():
    st = q.parse_mentor_state(execute(q.build_mentor_state_query([(3, 3), (2, 0)])))
    assert st["government"] == "GOVERNMENT_CHIEFDOM"
    assert st["techs"] == {"TECH_POTTERY"} and st["civics"] == {"CIVIC_CODE_OF_LAWS"}
    assert st["alive_majors"] == 3
    (kyoto,) = st["cities"]
    assert (kyoto["name"], kyoto["amenities"], kyoto["amenities_needed"]) == ("Kyoto", 2, 3)
    assert kyoto["currently_building"] == "BUILDING_ARENA" and kyoto["specialty_districts"] == 1
    assert kyoto["has_garrison"] is True  # the warrior stands on the city
    builder = next(u for u in st["units"] if u["unit_type"] == "UNIT_BUILDER")
    # the visible barbarian at (2,2) is 1 away; the one in fog at (5,5) is ignored;
    # Spain's visible warrior isn't hostile (not at war)
    assert builder["threat_distance"] == 1 and builder["threat_desc"] == "Barbarian UNIT_WARRIOR"
    assert builder["is_civilian"] is True
    # camp at (3,3) is visible; the one at (5,0) is only revealed, so it isn't reported
    assert st["camps_seen"] == [(3, 3, 3)]
    # remembered camp at (2,0) is in sight and gone; (3,3) is still there
    assert st["camps_gone"] == [(2, 0)]
    # Korea (met) founded Buddhism, majority in 2 civs (us + Korea); Spain's religion is hidden
    assert st["religion"] == {1: ("Buddhism", 2)}
    assert set(st["culture"]) == {1}
    assert st["era_countdown"] == 7 and st["age"] == "golden"
    assert st["luxuries"] == {"RESOURCE_SILK": 2}
    assert st["research"]["tech"] == {"item": "TECH_MILITARY_ENGINEERING", "progress": 70.0, "cost": 100.0,
                                      "boosted": False, "boost_pct": 40, "trigger": "Build a quarry"}
    assert st["research"]["civic"]["item"] == "CIVIC_CODE_OF_LAWS" and st["research"]["civic"]["boost_pct"] == 0
    assert st["governors"] == {"can_appoint": True, "can_promote": False, "unassigned": 0}
    assert st["has_pantheon"] is True
    assert st["unplaced_districts"] == [{"district": "DISTRICT_COMMERCIAL_HUB", "cost": 97, "city": "Kyoto"}]


def test_tiles_fog_at_source():
    rows = q.parse_tiles(execute(q.build_tiles_query("revealed")))
    by = {(r["x"], r["y"]): r for r in rows}
    assert (5, 5) not in by  # unrevealed
    fort = by[(4, 0)]  # revealed, not visible
    assert (fort["improvement"], fort["district"], fort["owner"]) == ("", "", "")
    assert fort["feature"] == "FEATURE_FOREST"  # woods show on revealed tiles, as in the game's tooltip
    assert by[(2, 1)]["resource"] == ""  # niter needs a tech
    assert by[(1, 0)]["resource"] == "RESOURCE_SILK"
    worked = by[(0, 1)]
    assert worked["worked"] and worked["has_road"] and worked["city_id"] == 65536
    # and the Python layer agrees
    tiles = FogFilter(full_vision=False).tiles(rows)
    assert len(tiles) == len(rows)


def test_city_needs_parses():
    needs = q.parse_city_needs(execute(q.build_city_needs_query(65536)))
    assert (needs["amenities"], needs["amenities_needed"], needs["population"]) == (2, 3, 5)
    assert needs["amenity_sources"]["Luxuries"] == 2
    assert needs["housing_sources"]["Water"] == 3.0
    (silk,) = needs["unimproved_luxuries"]
    assert silk["resource"] == "RESOURCE_SILK" and silk["builder_id"] == 11 and silk["builder_distance"] == 1
    assert needs["loyalty"] == 90.0 and needs["turns_to_conversion"] == 9
    assert ("Pressure from Korea", -6.0) in needs["loyalty_sources"]


def test_park_sites_only_revealed():
    sites = q.parse_park_sites(execute(q.build_park_sites_query()))
    assert [(s["x"], s["y"]) for s in sites] == [(1, 0)]
    assert sites[0]["city"] == "Kyoto"


def test_city_not_found_raises():
    with pytest.raises(ValueError):
        q.parse_city_needs(execute(q.build_city_needs_query(999)))


def test_mod_lua_compiles():
    src = (Path(__file__).parent.parent / "mod" / "VizierAlerts" / "UI" / "VizierAlerts.lua").read_text()
    rt = lupa.LuaRuntime()
    err = rt.eval("function(s) local f, e = load(s); return e end")(src)
    assert err is None, err


def test_ui_queries_compile():
    rt = lupa.LuaRuntime()
    check = rt.eval("function(s) local f, e = load(s); return e end")
    for src in (
        q.build_highlight_query([(1, 2), (3, 4)], "teal"),
        q.build_clear_highlights_query(),
        q.build_add_pin_query(1, 2, 'Silk "here"'),
        q.build_add_pin_query(1, 2, 'Hub', 'commercial hub'),
        q.build_clear_pins_query(),
        q.build_push_alerts_query(7, [("critical", 'Korea "wins"', "line\nbreak \\ slash")]),
        q.build_turn_seq_query(),
    ):
        assert check(src) is None, src


def test_icon_candidates():
    assert q.icon_candidates("commercial hub")[0] == "DISTRICT_COMMERCIAL_HUB"
    assert q.icon_candidates("DISTRICT_CAMPUS") == ["DISTRICT_CAMPUS"]
    assert q.icon_candidates("") == []


def test_pin_icon_resolves_in_fake_game():
    lua = q.build_add_pin_query(1, 0, "Hub", "campus")
    rt = lupa.LuaRuntime(unpack_returned_tuples=True)
    rt.execute(FAKE)
    rt.execute("""
      local pins = {}
      PlayerConfigurations[0].GetMapPin = function(self, x, y)
        local p = {id = 7}
        function p:GetID() return self.id end
        function p:SetName(n) self.name = n end
        function p:SetIconName(n) self.icon = n; PIN_ICON = n end
        return p
      end
      Network = {BroadcastPlayerInfo = function() end}
    """)
    rt.execute("local f = assert(load(...)); f()", lua)
    out = rt.globals().OUT
    lines = [out[i] for i in range(1, len(out) + 1)]
    assert "PIN|7|DISTRICT_CAMPUS" in lines
    assert rt.globals().PIN_ICON == "ICON_DISTRICT_CAMPUS"


def test_identity_query():
    assert q.parse_identity(execute(q.build_identity_query())) == ("america", -2096689920)


def test_empire_query_parses_and_hides_unmet():
    lines = execute(q.build_empire_query())
    assert find_leaks("\n".join(lines), HIDDEN_MARKERS) == []
    emp = q.parse_empire(lines)
    ov = emp["overview"]
    assert (ov["turn"], ov["civ"], ov["leader"], ov["gold"], ov["gold_per_turn"]) == (11, "Japan", "Teddy Roosevelt", 60.0, 5.0)
    assert ov["favor"] == 7 and ov["favor_per_turn"] == 1  # tier-1 government
    assert emp["era"] == ("Ancient Era", 2, 11, 25)
    assert emp["difficulty"] == "Prince" and emp["speed_multiplier"] == 100
    assert emp["enabled_victories"] == {"VICTORY_TECHNOLOGY", "VICTORY_SCORE"}
    assert emp["me"] == {"military_strength": 20, "science_vp": 0, "science_vp_needed": 50, "diplomatic_vp": 2, "tourism": 1}
    (korea,) = emp["rivals"]  # Spain (unmet) is not listed
    assert (korea["name"], korea["military_strength"], korea["science_vp"], korea["diplomatic_state"]) == ("Korea", 45, 3, "NEUTRAL")
    assert korea["can_declare_friendship"] and not korea["can_form_alliance"]
    assert emp["trade"] == (1, 0, 1)  # the only route's trader no longer exists → ghost
    total = emp["explored"][1]
    assert 0 < emp["explored"][0] <= total
    assert emp["policies"]["slots"][0] == {"slot_index": 0, "slot_type": "SLOT_ECONOMIC", "current_policy": "POLICY_GOD_KING"}
    assert {a["policy_type"] for a in emp["policies"]["available"]} == {"POLICY_GOD_KING", "POLICY_SURVEY"}


def test_production_query_parses():
    opts = q.parse_production(execute(q.build_production_query(65536)))
    by = {o["item_name"]: o for o in opts}
    assert set(by) == {"UNIT_SETTLER", "BUILDING_MONUMENT", "DISTRICT_COMMERCIAL_HUB"}
    assert by["BUILDING_MONUMENT"] == {"category": "BUILDING", "item_name": "BUILDING_MONUMENT", "cost": 80, "turns": 8,
                                       "gold_cost": 240, "is_repair": False}
    assert by["DISTRICT_COMMERCIAL_HUB"]["gold_cost"] == -1


def test_settle_query_ranks_legal_revealed_sites():
    lines = execute(q.build_settle_query(limit=3))
    assert find_leaks("\n".join(lines), HIDDEN_MARKERS) == []
    spots, total = q.parse_settle(lines)
    assert total > 0 and spots
    best = spots[0]
    # (4,2): fresh water, hills, a mountain next to it, and the game's advisor's pick
    assert (best["x"], best["y"]) == (4, 2)
    assert best["fresh_water"] and best["hills"] and best["adjacent_mountains"] == 1 and best["game_recommends"]
    for s in spots:
        assert s["distance"] >= 4  # IsValidFoundLocation in the fake: 4+ from the capital
        assert not (s["x"] >= 4 and s["y"] >= 4)  # never an unrevealed plot
    for a in spots:
        for b in spots:
            if a is not b:
                assert max(abs(a["x"] - b["x"]), abs(a["y"] - b["y"])) >= 4


def test_rules_query_reads_live_tables():
    rules = q.parse_rules(execute(q.build_rules_query()))
    assert rules["entertainment_buildings"] == {"BUILDING_ARENA": 2, "BUILDING_PALACE": 2}
    assert rules["housing_buildings"] == {"BUILDING_PALACE": 1}
    assert rules["luxury_cities"]["RESOURCE_SILK"] == 4


def test_settle_counts_reef_and_owned_luxuries():
    spots, _ = q.parse_settle(execute(q.build_settle_query(limit=3)))
    best = spots[0]
    assert (best["x"], best["y"]) == (4, 2)
    # mountain (+1) + reef (+2) next to it
    assert best["adjacent_reefs"] == 1 and best["campus_adjacency"] == 3
    # Silk is already in our borders, so it never counts as a new luxury type
    for s in spots:
        if "RESOURCE_SILK" in s["luxuries"]:
            assert s["new_luxury_types"] == 0


def _run_with_mode(lua_source: str, mode_lua: str) -> list[str]:
    rt = lupa.LuaRuntime(unpack_returned_tuples=True)
    rt.execute(FAKE)
    rt.execute(mode_lua)
    rt.execute("local f = assert(load(...)); f()", lua_source)
    out = rt.globals().OUT
    return [out[i] for i in range(1, len(out) + 1)]


NO_SILK = "Map.GetPlot(1, 0).res = nil"  # frees the river tile next to the city centre


def _plan(mode: str = "") -> dict:
    return q.parse_district_plan(_run_with_mode(q.build_district_plan_query(3), mode))


def test_district_plan_pairs_industrial_zone_with_aqueduct():
    plan = _plan(NO_SILK)
    assert plan["unlocked"] == {"iz": True, "aq": False, "gov": True} and plan["reach"] == 6
    best, second = plan["industrial"]
    # (2,1): +1 from the engine now, +2 from an Aqueduct at (1,0) beats (0,1)'s +2 with no Aqueduct spot
    assert (best["x"], best["y"], best["adjacency"], best["aqueduct"], best["aqueduct_bonus"]) == (2, 1, 1, (1, 0), 2)
    assert best["adjacency_source"] == best["tiles_source"] == "engine"
    assert (second["x"], second["y"], second["aqueduct"]) == (0, 1, None)
    assert best["reach_cities"] == ["Kyoto"]
    # The Aqueduct isn't unlocked: its tile comes from the placement rules (river next to the city centre)
    (aq,) = plan["aqueduct"]
    assert (aq["x"], aq["y"], aq["tiles_source"], aq["industrial_spots"]) == (1, 0, "estimate", 1)


def test_district_plan_never_offers_a_luxury_tile():
    # With Silk on the river tile there's nowhere legal for the Aqueduct, so no pair either
    plan = _plan()
    assert plan["aqueduct"] == [] and ("aqueduct", 65536) in plan["none"]
    assert all(r["aqueduct"] is None for r in plan["industrial"])


def test_district_plan_government_plaza_boosts_neighbours():
    plan = _plan(NO_SILK)
    top = plan["government"][0]
    # every legal tile touches the Campus at (1,1); (1,0) leaves the most room for more districts
    assert (top["x"], top["y"], top["gain"], top["boosts"]) == (1, 0, 1, [("DISTRICT_CAMPUS", "YIELD_SCIENCE", "1")])
    assert top["free_neighbours"] >= max(r["free_neighbours"] for r in plan["government"][1:])
    assert plan["government_at"] is None


def test_district_plan_text_marks_estimates():
    from vizier import narrate as nr

    text = nr.district_plan(_plan(NO_SILK))
    assert "Industrial Zone + Aqueduct (exact" in text
    assert "1. Industrial Zone (2,1): +1 production adjacency, +2 more with an Aqueduct at (1,0) → +3" in text
    assert "Aqueduct (1,0)" in text and "estimate: needs Military Engineering" in text
    assert "1. Kyoto (1,0): +1 science (Campus) → +1 now" in text
    assert "no legal Aqueduct tile" in nr.district_plan(_plan())


# (2,0) becomes one of Kyoto's tiles, so an Entertainment Complex can sit beside (2,1)
WITH_2_0 = ("Map.GetPlot(2, 0).owner = 0 "
            "Map.GetCityPlots = function() return { GetPurchasedPlots = function() return { 0, 1, 2, 6, 8 } end } end")


def test_district_sites_theater_counts_wonders_and_suggests_partner():
    res = q.parse_district_sites(_run_with_mode(q.build_district_sites_query("DISTRICT_THEATER", 3), WITH_2_0))
    assert (res["yield"], res["unlocked"], res["prereq"]) == ("YIELD_CULTURE", False, "TECH_MILITARY_ENGINEERING")
    best = res["sites"][0]
    # (2,1) and (2,0) both touch the wonder at (3,1) (+2) and each other, so either
    # leads with the other as its Entertainment Complex (+2 more)
    assert (best["x"], best["y"]) in {(2, 1), (2, 0)}
    assert (best["adjacency"], best["adjacency_source"]) == (2, "estimate")
    assert (best["partner"], best["partner_bonus"]) == ("DISTRICT_ENTERTAINMENT_COMPLEX", 2)
    assert best["partner_at"] in {(2, 0), (2, 1)} and best["partner_at"] != (best["x"], best["y"])
    # (0,1) only touches the Campus and the centre: +1 per 2 districts, no wonder
    other = next(r for r in res["sites"] if (r["x"], r["y"]) == (0, 1))
    assert other["adjacency"] == 1
    # the Silk tile is never a district site
    assert all((r["x"], r["y"]) != (1, 0) for r in res["sites"])


def test_district_sites_encampment_avoids_city_centre():
    res = q.parse_district_sites(execute(q.build_district_sites_query("DISTRICT_ENCAMPMENT", 3)))
    tiles = {(r["x"], r["y"]) for r in res["sites"]}
    assert (0, 1) not in tiles  # next to Kyoto's centre at (0,0)
    assert (2, 1) in tiles


def test_district_sites_reports_existing_and_unknown():
    res = q.parse_district_sites(execute(q.build_district_sites_query("DISTRICT_CAMPUS", 3)))
    assert res["has"] and res["has"][0]["city_id"] == 65536
    with pytest.raises(ValueError, match="Unknown district"):
        q.parse_district_sites(execute(q.build_district_sites_query("DISTRICT_NOPE", 3)))


def test_district_sites_text():
    from vizier import narrate as nr

    res = q.parse_district_sites(_run_with_mode(q.build_district_sites_query("DISTRICT_THEATER", 3), WITH_2_0))
    text = nr.district_sites(res)
    assert text.startswith("Theater (culture adjacency; needs Military Engineering; estimate")
    assert ": +2 culture, +2 more with an Entertainment Complex at (2," in text and "→ +4" in text


# --- Wiki, appeal and city-states ------------------------------------------------


def test_empire_query_reports_leader_type_and_era():
    emp = q.parse_empire(execute(q.build_empire_query()))
    ov = emp["overview"]
    assert (ov["leader_type"], ov["civ_type"], ov["era_index"]) == ("LEADER_T_ROOSEVELT", "CIVILIZATION_AMERICA", 0)


def test_wiki_for_your_leader_reads_the_ruleset():
    w = q.parse_civ_wiki(execute(q.build_civ_wiki_query("")))
    assert (w["leader_type"], w["civ"]) == ("LEADER_T_ROOSEVELT", "America")
    traits = {(t["scope"], t["name"]) for t in w["traits"]}
    assert ("leader", "Antiquities and Parks") in traits and ("civ", "Founding Fathers") in traits
    assert all(t["name"] for t in w["traits"])  # AI-only traits without text are skipped
    assert not any("LOC_" in t["name"] + t["description"] for t in w["traits"])  # untranslated keys too
    (film,) = w["buildings"]
    assert (film["name"], film["cost"], film["replaces"]) == ("Film Studio", 440, "BUILDING_BROADCAST_CENTER")
    assert w["units"] == []  # the Rough Rider belongs to the other persona
    assert w["start_bias"] == [{"type": "TERRAIN_GRASS_MOUNTAIN", "tier": 3}]
    assert w["agendas"][0]["name"] == "The Bull Moose"


def test_wiki_search_finds_the_other_persona():
    w = q.parse_civ_wiki(execute(q.build_civ_wiki_query("rough rider")))
    assert w["leader_type"] == "LEADER_T_ROOSEVELT_ROUGHRIDER"
    (rr,) = w["units"]
    assert (rr["name"], rr["combat"], rr["moves"], rr["cost"], rr["replaces"]) == ("Rough Rider", 67, 5, 385, "UNIT_CUIRASSIER")
    with pytest.raises(ValueError, match="No leader or civilization matches"):
        q.parse_civ_wiki(execute(q.build_civ_wiki_query("atlantis")))


APPEAL_SETUP = (
    "Map.GetPlot(2, 2).mountain = true "                                   # science source next to (2,1)
    "Map.GetPlot(2, 1).appeal = 4 "                                        # Breathtaking, next to the wonder at (3,1)
    "Map.GetPlot(0, 1).appeal = 3 "                                        # Charming, next to woods
    "Map.GetPlot(0, 2).feature = GameInfo.Features['FEATURE_FOREST'].Index "
    "Map.GetPlot(1, 2).imp = GameInfo.Improvements['IMPROVEMENT_MINE'].Index "
)


def test_appeal_query_and_bull_moose_report():
    from vizier.leaders import appeal_report
    from vizier.models import EmpireSnapshot

    data = q.parse_appeal(_run_with_mode(q.build_appeal_query(), APPEAL_SETUP))
    assert find_leaks("\n".join(map(str, data["tiles"])), HIDDEN_MARKERS) == []
    snap = EmpireSnapshot(turn=1, civ="America", leader="Teddy", leader_type="LEADER_T_ROOSEVELT")
    rep = appeal_report(data, snap)
    by = {(t["x"], t["y"]): t for t in rep["tiles"]}
    assert rep["bull_moose"]
    # (2,1): appeal 4 beside a mountain and a wonder: both bonuses now
    assert by[(2, 1)]["status"] == "active" and by[(2, 1)]["bonus"] == ["science", "culture"]
    # (0,1): appeal 3 beside woods; the mine at (1,2) is the fix
    near = by[(0, 1)]
    assert (near["status"], near["gap"], near["bonus"]) == ("near", 1, ["culture"])
    assert near["fixes"][0] == "remove the Mine at (1,2) (+1)"
    assert "after Conservation" in near["fixes"][-1]
    assert rep["cities"][65536]["active"] == 1


def test_city_state_plan_for_rough_rider():
    from vizier.leaders import city_state_plan
    from vizier.models import EmpireSnapshot

    setup = (
        "Players[10] = { IsAlive = function() return true end, IsMajor = function() return false end, "
        "  IsBarbarian = function() return false end, "
        "  GetInfluence = function() return { CanReceiveInfluence = function() return true end, "
        "    GetTokensReceived = function() return 2 end, GetSuzerain = function() return -1 end } end, "
        "  GetCities = function() return { GetCapitalCity = function() return { GetX = function() return 3 end, GetY = function() return 3 end } end } end } "
        "PlayerConfigurations[10] = { GetCivilizationShortDescription = function() return 'Granada' end, "
        "  GetLeaderTypeName = function() return 'LEADER_MINOR_CIV_GRANADA' end } "
        "local d0 = Players[0].GetDiplomacy "
        "Players[0].GetDiplomacy = function(self) local d = d0(self); d.HasMet = function(_, o) return o == 1 or o == 0 or o == 10 end; return d end "
        "Players[0].GetInfluence = function() return { GetTokensToGive = function() return 3 end, CanReceiveInfluence = function() return false end } end "
    )
    lines = _run_with_mode(q.build_city_states_query(), setup + "for _, c in Players[0]:GetCities():Members() do "
                           "c.GetTrade = function() return { GetOutgoingRoutes = function() return { { DestinationCityPlayer = 10 } } end } end end")
    data = q.parse_city_states(lines)
    assert data["envoys_to_give"] == 3
    (cs,) = data["city_states"]
    assert (cs["name"], cs["type"], cs["envoys"], cs["routes"], cs["distance"]) == ("Granada", "Militaristic", 2, 1, 3)
    plan = city_state_plan(data, EmpireSnapshot(turn=1, civ="America", leader="Teddy",
                                                leader_type="LEADER_T_ROOSEVELT_ROUGHRIDER", trade_capacity=2, trade_active=1))
    assert plan["city_states"][0]["action"] == "put envoys here: each one counts double"
    assert plan["free_trade_routes"] == 1


BREATHTAKING_NEAR_42 = "Map.GetPlot(5, 1).appeal = 4 "  # next to the mountain at (5,2), one tile from (4,2)
WOODS_ON_42 = "Map.GetPlot(4, 2).feature = GameInfo.Features['FEATURE_FOREST'].Index "


def test_settle_for_bull_moose_counts_breathtaking_and_never_settles_on_woods():
    from vizier import narrate as nr

    spots, _ = q.parse_settle(_run_with_mode(q.build_settle_query(limit=3), BREATHTAKING_NEAR_42))
    best = spots[0]
    assert (best["x"], best["y"]) == (4, 2) and best["bull_moose"] and best["breathtaking_nearby"] == 1
    assert "never offered as the city tile" in nr.settle_spots(spots, len(spots))
    # Woods on the best site: Teddy is never sent to settle on it
    spots, _ = q.parse_settle(_run_with_mode(q.build_settle_query(limit=3), BREATHTAKING_NEAR_42 + WOODS_ON_42))
    assert (4, 2) not in {(s["x"], s["y"]) for s in spots}


def test_settle_flags_woods_sites_for_other_leaders():
    from vizier import narrate as nr

    hojo = "PlayerConfigurations[0].GetLeaderTypeName = function() return 'LEADER_HOJO' end "
    spots, _ = q.parse_settle(_run_with_mode(q.build_settle_query(limit=3), hojo + WOODS_ON_42))
    best = next(s for s in spots if (s["x"], s["y"]) == (4, 2))
    assert best["site_feature"] == "FEATURE_FOREST" and not best["bull_moose"]
    assert "city tile is Forest: settling clears it" in nr.settle_spots(spots, len(spots))
