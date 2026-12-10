"""Leader-specific analysis on top of the game data.

Bull Moose Teddy: which tiles get his +2 science / +2 culture now, which are
one step away, and what would get them there. The rule is his ability as the
ruleset defines it (appeal 4+, next to a mountain or natural wonder for
science, next to woods or a world wonder for culture), checked against the
TraitModifiers and requirement sets in DebugGameplay.sqlite.

Rough Rider Teddy: where envoys go furthest. Each envoy in a city-state you
trade with gives one extra, so the plan is: trade route first, then envoys.
"""

from __future__ import annotations

from typing import Any

from vizier.models import EmpireSnapshot

BULL_MOOSE = "LEADER_T_ROOSEVELT"
ROUGH_RIDER = "LEADER_T_ROOSEVELT_ROUGHRIDER"
BREATHTAKING = 4
CHARMING = 2
APPEAL_DISTRICTS = "Holy Site, Theater Square, Preserve or Entertainment Complex"


def _name(t: str) -> str:
    for pre in ("IMPROVEMENT_", "DISTRICT_", "FEATURE_"):
        if t.startswith(pre):
            t = t[len(pre):]
    return t.replace("_", " ").title()


def appeal_report(data: dict[str, Any], snap: EmpireSnapshot) -> dict[str, Any]:
    """Classify tiles that can earn Bull Moose's bonus: active (Breathtaking
    now), near (Charming: 1-2 appeal short) or far, with ways to close the gap."""
    conservation = "CIVIC_CONSERVATION" in snap.civics
    tiles = []
    for t in data["tiles"]:
        if t["is_mountain_or_wonder"] or t["district"]:
            continue  # can't be worked for yields
        science = t["adj_mountains"] + t["adj_natural_wonders"] > 0
        culture = t["adj_woods"] + t["adj_wonders"] > 0
        if not (science or culture):
            continue
        appeal = t["appeal"]
        status = "active" if appeal >= BREATHTAKING else "near" if appeal >= CHARMING else "far"
        fixes = []
        if status != "active":
            for n in t["negatives"]:
                fixes.append(f"remove the {_name(n['type'])} at ({n['x']},{n['y']}) (+1)")
            if t["free_neighbours"]:
                fixes.append(f"a {APPEAL_DISTRICTS} on a free tile next to it (+1)")
            fixes.append("plant woods next to it (+1)" if conservation else "after Conservation, plant woods next to it (+1)")
        tiles.append(
            t | {
                "bonus": (["science"] if science else []) + (["culture"] if culture else []),
                "status": status,
                "gap": max(0, BREATHTAKING - appeal),
                "fixes": fixes,
            }
        )
    tiles.sort(key=lambda r: ({"active": 0, "near": 1, "far": 2}[r["status"]], r["gap"], -len(r["bonus"])))
    cities = {}
    for cid, name in data["cities"].items():
        mine = [r for r in tiles if r["city_id"] == int(cid)]
        cities[int(cid)] = {
            "name": name,
            "active": sum(r["status"] == "active" for r in mine),
            "active_unworked": sum(r["status"] == "active" and not r["worked"] for r in mine),
            "near": sum(r["status"] == "near" for r in mine),
        }
    return {"bull_moose": snap.leader_type == BULL_MOOSE, "conservation": conservation, "tiles": tiles, "cities": cities}


def city_state_plan(data: dict[str, Any], snap: EmpireSnapshot) -> dict[str, Any]:
    """Rank met city-states by where the next Trader or envoy does the most."""
    rough_rider = snap.leader_type == ROUGH_RIDER
    rows = []
    for cs in data["city_states"]:
        if cs["at_war"]:
            action, prio = "at war: no envoys go here until peace", 5
        elif cs["suzerain"] == "you":
            if rough_rider and not cs["routes"]:
                action, prio = "you're suzerain; a trade route would make future envoys here count double", 3
            else:
                action, prio = "you're suzerain: hold, spend envoys elsewhere", 4
        elif cs["routes"]:
            action = "put envoys here: each one counts double" if rough_rider else "you trade here; envoys are a good fit"
            prio = 0 if rough_rider else 1
        elif cs["distance"] >= 0:
            action = ("send a Trader here first, then envoys (they'll count double)" if rough_rider
                      else "worth a trade route if you want this suzerain bonus")
            prio = 1 if rough_rider else 2
        else:
            action, prio = "capital not revealed yet: explore toward it to judge trade range", 4
        rows.append(cs | {"action": action, "priority": prio})
    rows.sort(key=lambda r: (r["priority"], -r["envoys"], r["distance"] if r["distance"] >= 0 else 99))
    return {
        "rough_rider": rough_rider,
        "envoys_to_give": data["envoys_to_give"],
        "free_trade_routes": max(0, snap.trade_capacity - snap.trade_active),
        "city_states": rows,
    }
