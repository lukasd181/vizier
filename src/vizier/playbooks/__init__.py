"""Leader playbooks: curated strategy per civ and leader, checked against the live game.

One JSON file per civ (america.json, ...). For each leader persona it holds
what the abilities do (numbers checked against the game's rules database),
the core loop, goals per era, government / policy / wonder picks, how to
counter them, and milestones whose `done_if` is evaluated against the
EmpireSnapshot, so the guide can say what you've done, what's overdue and
what's next. Strategy text is paraphrased from the source each file names.

done_if conditions (all optional, combined with all_of / any_of):
  tech, civic                  the tech or civic is researched
  government_any               current government is one of these
  policy_any                   one of these policies is slotted
  pantheon                     a pantheon is founded
  building_any                 some city has one of these buildings (wonders included)
  building_count {type, min}   cities with that building
  district_count {type, min}   cities with that district
  cities_min                   number of cities
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from vizier.models import EmpireSnapshot

ERAS = ["ERA_ANCIENT", "ERA_CLASSICAL", "ERA_MEDIEVAL", "ERA_RENAISSANCE", "ERA_INDUSTRIAL",
        "ERA_MODERN", "ERA_ATOMIC", "ERA_INFORMATION", "ERA_FUTURE"]


@lru_cache(maxsize=1)
def all_playbooks() -> dict[str, dict[str, Any]]:
    """civ type -> playbook, from every JSON file in this folder."""
    out = {}
    for path in sorted(Path(__file__).parent.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[data["civ"]] = data
    return out


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("_", " ").replace("-", " ").split())


def find(query: str) -> tuple[dict[str, Any], str | None] | None:
    """Resolve "bull moose", "LEADER_T_ROOSEVELT", "america"... to (playbook,
    leader type or None for the whole civ)."""
    q = _norm(query)
    if not q:
        return None
    for civ in all_playbooks().values():
        for ltype, leader in civ["leaders"].items():
            names = [ltype, leader["persona"], *leader.get("aliases", [])]
            if q in {_norm(n) for n in names}:
                return civ, ltype
    for civ in all_playbooks().values():
        if q in {_norm(n) for n in [civ["civ"], civ["name"], *civ.get("aliases", [])]}:
            return civ, None
    return None


def for_leader(leader_type: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for civ in all_playbooks().values():
        if leader_type in civ["leaders"]:
            return civ, civ["leaders"][leader_type]
    return None


def era_index(era_type: str) -> int:
    return ERAS.index(era_type) if era_type in ERAS else -1


def check(cond: dict[str, Any], s: EmpireSnapshot) -> bool:
    """True when every condition in `cond` holds for the snapshot."""
    for key, val in cond.items():
        if key == "all_of":
            ok = all(check(c, s) for c in val)
        elif key == "any_of":
            ok = any(check(c, s) for c in val)
        elif key == "tech":
            ok = val in s.techs
        elif key == "civic":
            ok = val in s.civics
        elif key == "government_any":
            ok = s.government in val
        elif key == "policy_any":
            ok = bool(s.slotted_policies & set(val))
        elif key == "pantheon":
            ok = s.has_pantheon == bool(val)
        elif key == "building_any":
            ok = any(b in c.buildings for c in s.cities for b in val)
        elif key == "building_count":
            ok = sum(val["type"] in c.buildings for c in s.cities) >= val["min"]
        elif key == "district_count":
            ok = sum(val["type"] in c.districts for c in s.cities) >= val["min"]
        elif key == "cities_min":
            ok = len(s.cities) >= val
        else:
            raise ValueError(f"unknown playbook condition '{key}'")
        if not ok:
            return False
    return True


def milestones(leader: dict[str, Any], s: EmpireSnapshot) -> list[dict[str, Any]]:
    """Each milestone with a status: done, overdue (its era has started),
    next (due by the next era) or later."""
    out = []
    for m in leader.get("milestones", []):
        by = era_index(m["by_era"])
        if check(m["done_if"], s):
            status = "done"
        elif s.era_index >= 0 and s.era_index >= by:
            status = "overdue"
        elif s.era_index >= 0 and by == s.era_index + 1:
            status = "next"
        else:
            status = "later"
        out.append({**m, "status": status})
    return out


def phase(leader: dict[str, Any], era_idx: int) -> dict[str, Any] | None:
    """The goals for the current era: the latest phase that has started."""
    current = None
    for p in leader.get("phases", []):
        if era_index(p["era"]) <= max(era_idx, 0):
            current = p
    return current
