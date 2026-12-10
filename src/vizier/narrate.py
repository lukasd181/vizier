"""Plain-text renderings of mentor results for the LLM.

Short, number-first, and explicit about what is an estimate. The LLM adds
the judgement ("which matters now and why"); these only state facts.
"""

from __future__ import annotations

import json
from typing import Any

from vizier.fog import tile_to_dict
from vizier.models import SEVERITY_NAMES, CityView, Commitment, EmpireSnapshot, FixOption, Goal, TileView
from vizier.rules import Review

_SEV_MARK = {1: "!!", 2: "!", 3: "-"}


def turn_review(rv: Review, snap: EmpireSnapshot, goal: Goal | None, coach: bool = False) -> str:
    lines = [
        f"Turn {snap.turn} · {snap.civ} · {len(snap.cities)} cities · "
        f"{snap.gold:.0f} gold ({snap.gold_per_turn:+.0f}) · {snap.faith:.0f} faith · "
        f"explored {snap.explored_pct:.0f}%",
        _era_line(snap),
        *_research_lines(snap),
        f"Goal: {goal.victory} ({goal.help_level}, {goal.pace} pace)" if goal else "Goal: not set (set_goal to tailor advice)",
        *_city_lines(snap),
        *_unit_lines(snap),
        "",
    ]
    if goal and goal.help_level == "off":
        lines.append("Help level is off: no alerts. Ask anything and I'll still answer.")
        return "\n".join(lines)
    if not rv.top:
        lines.append("Nothing needs your attention this turn.")
    else:
        lines.append(f"Top {len(rv.top)} of {len(rv.all)} alerts:")
        for a in rv.top:
            lines.append(f"{_SEV_MARK[a.severity]} [{SEVERITY_NAMES[a.severity]}] {a.title}")
            lines.append(f"   {a.detail}")
            tail = f"   id={a.id}"
            if a.fix_tool:
                tail += f" · options: {a.fix_tool}"
            lines.append(tail)
    rest = [a for a in rv.all if a not in rv.top and a.id not in rv.suppressed]
    if rest:
        lines.append("")
        lines.append("Also noted (not shown in-game): " + "; ".join(a.title for a in rest[:6]) + ("…" if len(rest) > 6 else ""))
    if coach and rv.top:
        lines.append("")
        lines.append(
            "Coach mode: before giving answers, ask the player which of these they'd tackle first and why; "
            "explain the reasoning behind each alert in a sentence."
        )
    if rv.errors:
        lines.append("")
        lines.append("Rule errors (please report): " + "; ".join(rv.errors))
    return "\n".join(lines)


def _name(t: str) -> str:
    for pre in ("UNIT_", "BUILDING_", "DISTRICT_", "PROJECT_"):
        if t.startswith(pre):
            t = t[len(pre):]
    return t.replace("_", " ").title()


def _city_lines(snap: EmpireSnapshot) -> list[str]:
    if not snap.cities:
        return []
    out = ["Cities:"]
    for c in snap.cities:
        if c.queue_empty:
            building = "building NOTHING"
        else:
            turns = f", {c.production_turns_left} turn(s)" if c.production_turns_left else ""
            building = f"building {_name(c.currently_building)}{turns}"
        loyalty = f" · loyalty {c.loyalty:.0f} ({c.loyalty_per_turn:+.1f})" if c.loyalty_per_turn < 0 else ""
        out.append(
            f"  {c.name} (pop {c.population}{', capital' if c.is_capital else ''}): {building} · "
            f"{c.production:.0f} production · amenities {c.net_amenities:+d} · "
            f"housing {c.housing:.0f} for {c.population} pop{loyalty}"
        )
        # What's already there, so advice never suggests a building the city has.
        districts = [_name(d) for d in c.districts if d != "DISTRICT_CITY_CENTER"]
        buildings = [_name(b) for b in c.buildings if b != "BUILDING_PALACE"]
        has = ", ".join(buildings) or "no buildings"
        out.append(f"    has: {has} · districts: {', '.join(districts) or 'none'}")
    return out


def _unit_lines(snap: EmpireSnapshot, limit: int = 10) -> list[str]:
    if not snap.units:
        return []
    # Civilians in danger first, then civilians, then the rest.
    units = sorted(snap.units, key=lambda u: (u.threat_distance is None, not u.is_civilian, u.unit_type))
    out = ["Units:"]
    for u in units[:limit]:
        moves = f"{u.moves_remaining:g} move(s) left" if u.moves_remaining else "no moves left"
        hp = f" · {u.health} HP" if u.health < 100 else ""
        threat = " ".join(_name(w) if w.startswith("UNIT_") else w for w in u.threat_desc.split())
        danger = f" · {threat} {u.threat_distance} tile(s) away!" if u.threat_distance is not None else ""
        out.append(f"  {_name(u.unit_type)} at ({u.x},{u.y}) · {moves}{hp}{danger}")
    if len(units) > limit:
        rest: dict[str, int] = {}
        for u in units[limit:]:
            rest[_name(u.unit_type)] = rest.get(_name(u.unit_type), 0) + 1
        out.append("  …and " + ", ".join(f"{n} {k}" for k, n in rest.items()))
    return out


def _research_lines(snap: EmpireSnapshot) -> list[str]:
    out = []
    for kind, label, word in (("tech", "Researching", "eureka"), ("civic", "Civic", "inspiration")):
        r = snap.research.get(kind)
        if not r or r.get("cost", 0) <= 0:
            continue
        name = r["item"].split("_", 1)[-1].replace("_", " ").title()
        pct = 100 * r["progress"] / r["cost"]
        if not r.get("boost_pct"):
            boost = f"no {word}"
        elif r.get("boosted"):
            boost = f"{word} done"
        else:
            boost = f"{word} not yet: {r.get('trigger') or '?'}"
        out.append(f"{label}: {name} {pct:.0f}% · {boost}")
    return out


def _era_line(snap: EmpireSnapshot) -> str:
    if snap.era_golden_threshold <= 0:
        return f"Era: {snap.era or '?'}"
    age = f" · {snap.age} age" if snap.age else ""
    left = f" · era ends in {snap.era_countdown} turn(s)" if snap.era_countdown > 0 else ""
    return (
        f"Era: {snap.era}{age} · era score {snap.era_score} "
        f"(normal age at {snap.era_dark_threshold}, golden at {snap.era_golden_threshold}){left}"
    )


def explain(alert: dict[str, Any] | None, alert_id: str) -> str:
    if alert is None:
        return f"No record of alert '{alert_id}' in this game. Run get_turn_review first."
    turns = alert.get("history", [])
    since = f"first raised T{turns[0]}, {len(turns)} turn(s) total" if turns else ""
    return "\n".join(
        [
            f"{alert['title']} ({SEVERITY_NAMES.get(alert['severity'], '?')}, rule {alert['rule']})",
            alert["detail"],
            since,
            "Data behind it:",
            json.dumps(alert["data"], indent=2, default=str),
        ]
    )


def fix_options(
    problem: str,
    city: CityView,
    needs: dict[str, Any],
    opts: list[FixOption],
    combo: list[FixOption],
    headline: str,
    gap: float = 0,
) -> str:
    lines = [f"{city.name} — {headline}", ""]
    if not opts:
        lines.append(f"No {problem} options found from what this city can do right now.")
        return "\n".join(lines)
    lines.append(f"{len(opts)} option(s), fastest first:")
    for i, o in enumerate(opts, 1):
        when = "now" if o.turns == 0 else (f"{o.turns} turn(s)" if o.turns is not None else "depends")
        conf = "" if o.confidence == "exact" else f" [{o.confidence}]"
        lines.append(f"{i}. {o.action}: {o.gain:+g} {o.gain_unit}, {when}, costs {o.cost}{conf}")
        if o.notes:
            lines.append(f"   {o.notes}")
    if combo:
        total = sum(o.gain for o in combo)
        slowest = max((o.turns or 0) for o in combo)
        lines += [
            "",
            f"Fastest combination: {' + '.join(o.action for o in combo)} → {total:+g} {combo[0].gain_unit} within {slowest} turn(s).",
        ]
        if gap and total < gap:
            lines.append(
                f"That closes {total:g} of the {gap:g} needed; the rest depends on options with uncertain timing (deals, peace) or none listed."
            )
    elif gap:
        lines += ["", f"No option with known timing closes any of the {gap:g} needed."]
    return "\n".join(lines)


def amenity_headline(city: CityView, needs: dict[str, Any]) -> str:
    have, need = needs.get("amenities", city.amenities), needs.get("amenities_needed", city.amenities_needed)
    srcs = ", ".join(f"{k} {v:+d}" for k, v in needs.get("amenity_sources", {}).items() if v)
    lost = ", ".join(f"{k} -{v}" for k, v in needs.get("amenity_losses", {}).items() if v)
    net = have - need
    s = f"{have} amenities for {need} needed ({net:+d})"
    if 0 <= net < 3:
        s += f"; {3 - net} more reaches Happy (+10% yields)"
    elif 3 <= net < 5:
        s += f"; {5 - net} more reaches Ecstatic (+20% yields)"
    if srcs:
        s += f". From: {srcs}"
    if lost:
        s += f". Lost to: {lost}"
    return s


def loyalty_headline(city: CityView, needs: dict[str, Any]) -> str:
    loy = needs.get("loyalty") if needs.get("loyalty") is not None else city.loyalty
    lpt = needs.get("loyalty_per_turn") if needs.get("loyalty_per_turn") is not None else city.loyalty_per_turn
    srcs = ", ".join(f"{s} {v:+.1f}" for s, v in needs.get("loyalty_sources", []))
    s = f"loyalty {loy:.0f}/100, {lpt:+.1f}/turn"
    if lpt < 0:
        s += f" (~{int(loy / -lpt)} turns to zero)"
    if srcs:
        s += f". Breakdown: {srcs}"
    return s


def housing_headline(city: CityView, needs: dict[str, Any]) -> str:
    srcs = ", ".join(f"{k} {v:+g}" for k, v in needs.get("housing_sources", {}).items() if v)
    s = f"{city.population} pop, {city.housing:.1f} housing ({city.housing_left:+.1f} spare)"
    return s + (f". From: {srcs}" if srcs else "")


def tiles(ts: list[TileView], limit: int = 60) -> str:
    if not ts:
        return "No revealed tiles match."
    out = [f"{len(ts)} tile(s)" + (f", first {limit}:" if len(ts) > limit else ":")]
    for t in ts[:limit]:
        d = tile_to_dict(t)
        x, y = d.pop("x"), d.pop("y")
        out.append(f"({x},{y}) " + " ".join(f"{k}={v}" for k, v in d.items()))
    out.append("Only revealed tiles; for tiles not in sight, only terrain and resources are shown.")
    return "\n".join(out)


def goal_status(st: dict[str, Any]) -> str:
    return json.dumps(st, indent=2, default=str)


def commitments(cs: list[Commitment], turn: int) -> str:
    if not cs:
        return "No commitments yet. add_commitment turns a plan into something I check every turn."
    out = []
    for c in cs:
        check = "" if c.check_kind == "manual" else f" [auto: {c.check_kind} {c.check_arg}]"
        when = f"done T{c.done_turn}" if c.status == "done" else f"due T{c.due_turn}"
        if c.status in ("open", "overdue") and turn > c.due_turn:
            when += f", {turn - c.due_turn} late"
        out.append(f"#{c.id} {c.status.upper()} {when}: {c.text}{check}")
    return "\n".join(out)


def rivals(snap: EmpireSnapshot, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "You haven't met any other civilizations yet."
    out = [f"Your military strength: {snap.our_military_strength}"]
    for r in rows:
        rel = "ALLY" if r["is_ally"] else ("FRIEND" if r["is_friend"] else r["diplomatic_state"])
        out.append(
            f"{r['name']} (id {r['player_id']}): {rel}{' · AT WAR' if r['at_war'] else ''} · score {r['score']} · "
            f"{r['num_cities']} cities · military {r['military_strength']}"
            + (f" ({r['military_ratio']}x yours)" if r["military_ratio"] else "")
        )
        parts = []
        if r["science_vp"]:
            parts.append(f"space race {r['science_vp']}/{r['science_vp_needed']}")
        if r["diplomatic_vp"]:
            parts.append(f"diplomatic {r['diplomatic_vp']}/20")
        if r["religion_civs_converted"]:
            parts.append(f"{r['religion_name'] or 'religion'} majority in {r['religion_civs_converted']} civs")
        if r["culture_civs_dominated"]:
            parts.append(f"culturally dominates {r['culture_civs_dominated']} known civs")
        if parts:
            out.append("   victory: " + ", ".join(parts))
        eta = {k: v for k, v in r["turns_to_win"].items() if v is not None}
        if eta:
            out.append("   at current pace: " + ", ".join(f"{k} in ~{v} turns" for k, v in eta.items()))
        todo = []
        if not r["we_have_delegation"] and not r["we_have_embassy"]:
            todo.append("no delegation")
        if r["can_declare_friendship"]:
            todo.append("friendship available")
        if r["can_form_alliance"]:
            todo.append("alliance available")
        if todo:
            out.append("   diplomacy: " + ", ".join(todo))
    out.append("Only civilizations you have met; numbers are what the World Rankings screen shows.")
    return "\n".join(out)


def settle_spots(spots: list[dict[str, Any]], total: int) -> str:
    if not spots:
        return "No legal, revealed city sites found within 9 tiles. Explore further to reveal more land."
    out = [f"Top {len(spots)} of {total} legal revealed sites (each at least 4 tiles from the others):"]
    for i, s in enumerate(spots, 1):
        tags = []
        if s["fresh_water"]:
            tags.append("fresh water")
        elif s["coastal"]:
            tags.append("coast")
        else:
            tags.append("no fresh water")
        if s["hills"]:
            tags.append("hills")
        if s["luxuries"]:
            lux = ", ".join(sorted({r.replace("RESOURCE_", "").title() for r in s["luxuries"]}))
            tags.append(f"luxury: {lux}" + (f" ({s['new_luxury_types']} new type)" if s["new_luxury_types"] else ""))
        if s.get("campus_adjacency"):
            bits = []
            if s["adjacent_mountains"]:
                bits.append(f"{s['adjacent_mountains']} mountain")
            if s.get("adjacent_reefs"):
                bits.append(f"{s['adjacent_reefs']} reef")
            tags.append(f"Campus adjacency nearby ~+{s['campus_adjacency']}" + (f" ({', '.join(bits)})" if bits else ""))
        if s.get("breathtaking_nearby"):
            tags.append(f"{s['breathtaking_nearby']} Breathtaking tile(s) next to mountains or woods within 2 tiles")
        if s.get("site_feature"):
            tags.append(f"city tile is {_plain(s['site_feature'])}: settling clears it")
        if s["strategics"]:
            tags.append(f"{s['strategics']} strategic")
        if s["foreign_tiles"]:
            tags.append(f"{s['foreign_tiles']} foreign tile(s) nearby")
        rec = " · the game's advisor recommends this too" if s["game_recommends"] else ""
        out.append(
            f"{i}. ({s['x']},{s['y']}) score {s['score']} · {s['distance']} tiles away · "
            f"food {s['food']} / production {s['production']} nearby{rec}"
        )
        out.append("   " + "; ".join(tags))
        if s["unrevealed_nearby"] >= 4:
            out.append(f"   {s['unrevealed_nearby']} nearby tiles still unexplored: worth a look before committing")
    out.append("Scores weigh nearby food and production (first ring double), fresh water, luxuries, hills and mountains; only revealed tiles count.")
    if spots and spots[0].get("bull_moose"):
        out.append("As Bull Moose Teddy: woods and Breathtaking tiles are never offered as the city tile (settling would clear "
                   "or use them up), and each Breathtaking tile next to mountains or woods nearby adds to the score.")
    return "\n".join(out)


def _plain(t: str) -> str:
    """TECH_APPRENTICESHIP → Apprenticeship, YIELD_SCIENCE → science."""
    for pre in ("TECH_", "CIVIC_", "YIELD_", "RESOURCE_", "IMPROVEMENT_", "FEATURE_", "DISTRICT_", "TERRAIN_", "UNIT_", "BUILDING_"):
        if t.startswith(pre):
            word = t[len(pre):].replace("_", " ")
            return word.lower() if pre == "YIELD_" else word.title()
    return t


def _removed(tile: list[str]) -> str:
    """What placing a district on the tile clears (a river stays)."""
    return ", ".join(_plain(t) for t in tile if t != "RIVER")


def _tile(row: dict[str, Any]) -> str:
    tile = row.get("tile", [])
    extra = _removed(tile)
    out = f"tile {row['tile_yields']} food/prod/gold" + (f" ({extra}, removed)" if extra else "")
    return out + (" · on a river" if "RIVER" in tile else "")


def district_plan(plan: dict[str, Any], which: str = "all") -> str:
    cities = {int(k): v for k, v in plan["cities"].items()}
    est = "estimate: not unlocked yet, so tiles and adjacency follow the game's rule tables, not its placement screen"
    out: list[str] = []

    def lock(fam: str, label: str) -> str:
        if plan["unlocked"].get(fam, True):
            return f"{label} (exact: the game's own legal tiles and adjacency)"
        return f"{label} (needs {_plain(plan['prereq'].get(fam, ''))}; {est})"

    if which in ("all", "industrial", "aqueduct"):
        out.append(lock("iz", "Industrial Zone + Aqueduct"))
        for cid, c in cities.items():
            tags = [t for t in ("capital" if c["capital"] else "", f"{c['production']:.0f} production",
                                "fresh water" if c["fresh_water"] else "no fresh water") if t]
            out.append(f"{c['name']} ({', '.join(tags)}):")
            if c["industrial"]:
                ex = c["industrial"]
                out.append(f"  has an Industrial Zone at ({ex['x']},{ex['y']})")
            iz = [r for r in plan["industrial"] if r["city_id"] == cid]
            for i, r in enumerate(iz, 1):
                total = r["adjacency"] + r["aqueduct_bonus"]
                line = f"  {i}. Industrial Zone ({r['x']},{r['y']}): +{r['adjacency']} production adjacency"
                if r["aqueduct"]:
                    ax, ay = r["aqueduct"]
                    line += f", +{r['aqueduct_bonus']} more with an Aqueduct at ({ax},{ay})"
                    if _removed(r.get("aqueduct_tile", [])):
                        line += f" (on {_removed(r['aqueduct_tile'])}, removed)"
                    line += f" → +{total}"
                line += f" · Factory/Power Plant reach {r['reach']} cit{'y' if r['reach'] == 1 else 'ies'}"
                if r["reach_cities"]:
                    line += f" ({', '.join(r['reach_cities'])})"
                out.append(line + f" · {_tile(r)}")
            if c["aqueduct"]:
                ex = c["aqueduct"]
                out.append(f"  has an Aqueduct at ({ex['x']},{ex['y']})")
            elif which != "industrial":
                aq = [r for r in plan["aqueduct"] if r["city_id"] == cid]
                for r in aq[:1 if which == "all" else None]:
                    why = (f"gives the Industrial Zone +{r['gives_industrial']}" if r["gives_industrial"]
                           else f"leaves {r['industrial_spots']} Industrial Zone spot(s) beside it")
                    tag = f" · estimate: needs {_plain(plan['prereq'].get('aq', ''))}" if r["tiles_source"] == "estimate" else ""
                    out.append(f"  Aqueduct ({r['x']},{r['y']}): {why} · {_tile(r)}{tag}")
                if aq:
                    out.append("  " + ("Housing: already on fresh water, so the Aqueduct is the smaller housing boost."
                                       if c["fresh_water"] else "Housing: no fresh water, so the Aqueduct is this city's big housing boost."))
            if ("industrial", cid) in plan["none"] and not c["industrial"]:
                out.append("  no legal Industrial Zone tile in this city's borders right now")
            if ("aqueduct", cid) in plan["none"] and not c["aqueduct"]:
                out.append("  no legal Aqueduct tile (needs a river, lake, oasis or mountain next to the city centre)")
        if plan.get("reach"):
            out.append(f"Factories and Power Plants give their production to every city centre within {plan['reach']} tiles; "
                       "the same building doesn't stack, so spread Industrial Zones to cover different cities.")

    if which in ("all", "government"):
        if out:
            out.append("")
        if plan.get("government_at"):
            g = plan["government_at"]
            out.append(f"Government Plaza: already built in {g['city']} at ({g['x']},{g['y']}); you can only have one.")
        else:
            out.append(lock("gov", "Government Plaza (one per civilization; +1 to each adjacent district)"))
            for i, r in enumerate(plan["government"], 1):
                c = cities.get(int(r["city_id"]), {"name": "?"})
                boosts = ", ".join(f"+{v} {_plain(y)} ({_plain(d)})" for d, y, v in r["boosts"])
                line = f"{i}. {c['name']} ({r['x']},{r['y']}): " + (f"{boosts} → +{r['gain']} now" if boosts else "no districts beside it yet")
                line += f" · {r['free_neighbours']} open tile(s) beside it for future districts · {_tile(r)}"
                out.append(line)
            if not plan["government"]:
                out.append("No legal tile found in any city.")
    return "\n".join(out) if out else "Nothing to plan."


def district_sites(res: dict[str, Any]) -> str:
    name = _plain(res["district"])
    yld = _plain(res["yield"]) if res.get("yield") else "adjacency"
    if res["unlocked"]:
        out = [f"{name} ({yld} adjacency; exact: the game's own legal tiles and adjacency)"]
    else:
        out = [f"{name} ({yld} adjacency; needs {_plain(res['prereq'])}; estimate: tiles and adjacency follow "
               "the game's rule tables until it's unlocked)"]
    has = {h["city_id"]: h for h in res["has"]}
    for cid, city in {int(k): v for k, v in res["cities"].items()}.items():
        if cid in has:
            out.append(f"{city}: has one at ({has[cid]['x']},{has[cid]['y']})")
            continue
        rows = [r for r in res["sites"] if r["city_id"] == cid]
        if not rows:
            if cid in res["none"]:
                out.append(f"{city}: no legal tile in its borders right now")
            continue
        out.append(f"{city}:")
        for i, r in enumerate(rows, 1):
            line = f"  {i}. ({r['x']},{r['y']}): +{r['adjacency']} {yld}"
            if r["partner"]:
                px, py = r["partner_at"]
                partner = _plain(r["partner"])
                article = "an" if partner[:1].upper() in "AEIOU" else "a"
                line += (f", +{r['partner_bonus']} more with {article} {partner} at ({px},{py})"
                         f" → +{r['adjacency'] + r['partner_bonus']}")
            out.append(line + f" · {_tile(r)}")
    out.append("Partner districts come from the same rule tables: a district that boosts this one, "
               "not built in that city yet, with a legal tile right next to the pick.")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Wiki, leader guides and leader-specific planners
# ---------------------------------------------------------------------------


def civ_wiki(e: dict[str, Any]) -> str:
    out = [f"{e['leader']} ({e['civ']}) · {e['leader_type']}"]
    if e.get("cached_on"):
        out[0] += f" · from Vizier's cache ({e['cached_on']}); the game wasn't reachable"
    if len(e.get("matches", [])) > 1:
        others = ", ".join(f"{m['leader']} ({m['civ']})" for m in e["matches"][1:6])
        out.append(f"Also matching: {others}. Ask for one of those by name for its entry.")
    for scope in ("leader", "civ"):
        for t in [t for t in e["traits"] if t["scope"] == scope]:
            out.append(f"{'Leader' if scope == 'leader' else 'Civilization'} ability: {t['name']}: {t['description']}")
    for u in e["units"]:
        stats = f"{u['combat']} strength" + (f", {u['ranged']} ranged" if u["ranged"] else "") + f", {u['moves']} moves, {u['cost']} production"
        rep = f", replaces {_plain(u['replaces'])}" if u["replaces"] else ""
        out.append(f"Unique unit: {u['name']} ({stats}; {_plain(u['unlock'])}{rep}): {u['description']}")
    for kind, rows in (("building", e["buildings"]), ("district", e["districts"])):
        for b in rows:
            rep = f", replaces {_plain(b['replaces'])}" if b["replaces"] else ""
            out.append(f"Unique {kind}: {b['name']} ({b['cost']} production; {_plain(b['unlock'])}{rep}): {b['description']}")
    for i in e["improvements"]:
        out.append(f"Unique improvement: {i['name']} ({_plain(i['unlock'])}): {i['description']}")
    if e["start_bias"]:
        bias = ", ".join(f"{_plain(b['type'])} (tier {b['tier']})" for b in e["start_bias"])
        out.append(f"Start bias: {bias} (tier 1 is placed first)")
    for a in e["agendas"]:
        out.append(f"AI agenda: {a['name']}: {a['description']}")
    out.append("From the game's own rules and text, so mods and patches are reflected.")
    return "\n".join(out)


_STATUS_MARK = {"done": "✓", "overdue": "!", "next": "→", "later": "·"}


def leader_guide(civ: dict[str, Any], leader_type: str, wiki: dict[str, Any] | None,
                 snap: EmpireSnapshot | None, goal: Goal | None, brief: bool = False) -> str:
    from vizier import playbooks as pb

    ld = civ["leaders"][leader_type]
    yours = snap is not None and snap.leader_type == leader_type
    out = [f"{ld['persona']} ({civ['name']}): {ld['tagline']}"]
    skew = sorted(ld["victory_skew"].items(), key=lambda kv: -kv[1])
    out.append("Victory lean (out of 10): " + " · ".join(f"{k} {v}" for k, v in skew))
    if yours and goal:
        fit = ld["victory_skew"].get(goal.victory)
        out.append(f"Your goal: {goal.victory}" + (f" ({fit}/10 for this leader)" if fit else ""))

    if not brief:
        out.append("")
        out.append("Abilities (checked against the game's rules):")
        if wiki and wiki.get("traits"):
            for t in wiki["traits"]:
                out.append(f"- {t['name']}: {t['description']}")
            for u in wiki.get("units", []):
                out.append(f"- {u['name']}: {u['combat']} strength, {u['moves']} moves, {u['cost']} production ({_plain(u['unlock'])})")
            for b in wiki.get("buildings", []):
                out.append(f"- {b['name']}: {b['cost']} production ({_plain(b['unlock'])})")
        else:
            out += [f"- {a}" for a in ld["ability"]]
        out += [f"- {n}" for n in civ.get("civ_notes", [])[:2]]
        out.append("")
        out.append("How to play:")
        out += [f"- {c}" for c in ld["core_loop"]]

    if snap is not None and yours:
        era = pb.ERAS[snap.era_index].replace("ERA_", "").title() if 0 <= snap.era_index < len(pb.ERAS) else "?"
        out.append("")
        out.append(f"Now ({era} era, turn {snap.turn}):")
        ph = pb.phase(ld, snap.era_index)
        if ph:
            out += [f"- {g}" for g in ph["goals"]]
        ms = pb.milestones(ld, snap)
        shown = [m for m in ms if m["status"] in ("done", "overdue", "next")]
        if shown:
            out.append("Checklist:")
            for m in sorted(shown, key=lambda m: ("overdue", "next", "done").index(m["status"])):
                tag = {"overdue": "overdue", "next": "next era", "done": "done"}[m["status"]]
                opt = " (optional)" if m.get("optional") else ""
                out.append(f"  {_STATUS_MARK[m['status']]} {m['text']}{opt} · {tag}")
        later = sum(m["status"] == "later" for m in ms)
        if later:
            out.append(f"  {later} more for later eras")
    elif snap is not None:
        out.append("")
        out.append(f"(You're playing {snap.leader} in this game, so the live checklist is off; this is the general guide.)")
    if not brief:
        out.append("")
        g = ld["government"]
        out.append(f"Governments: {g['tier1']} → {g['tier2']} → {g['tier3']} → {g['tier4']}")
        out.append(f"Pantheon: {ld['pantheon']}" + (f" · Beliefs: {', '.join(ld['beliefs'])}" if ld["beliefs"] else ""))
        out.append("Wonders: " + ", ".join(ld["wonders"]))
        out.append("Policies: " + "; ".join(ld["policies"]))
        out.append("Dedications: " + "; ".join(ld["dedications"]))
        out.append("City-states: " + "; ".join(ld["city_states"]))
        out.append("Great People: " + "; ".join(ld["great_people"]))
    out.append("Avoid: " + " ".join(ld["avoid"]))
    out.append("Vizier tools for this leader: " + ", ".join(ld["tools"]))
    src = civ["source"]
    out.append(f"Strategy paraphrased from {src['title']} by {src['author']} ({src['where']}); ability numbers from the game's rules.")
    return "\n".join(out)


def leader_counter(civ: dict[str, Any], leader_type: str) -> str:
    ld = civ["leaders"][leader_type]
    return f"Playing against {ld['persona']}:\n" + "\n".join(f"- {c}" for c in ld["counter"])


def appeal_tiles(rep: dict[str, Any], limit: int = 12) -> str:
    out = []
    if rep["bull_moose"]:
        out.append("Bull Moose tiles: Breathtaking (appeal 4+) next to a mountain or natural wonder = +2 science; "
                   "next to woods or a world wonder = +2 culture.")
    else:
        out.append("You're not playing Bull Moose Teddy, so these tiles get no science/culture bonus; their appeal still "
                   "matters for National Parks, Neighbourhood housing and Beach Resorts.")
    for c in rep["cities"].values():
        line = f"{c['name']}: {c['active']} tile(s) earning it now"
        if c["active_unworked"]:
            line += f" ({c['active_unworked']} not worked: assign citizens there)"
        line += f", {c['near']} within reach"
        out.append(line)
    near = [t for t in rep["tiles"] if t["status"] == "near"][:limit]
    if near:
        out.append("Closest to Breathtaking:")
        for t in near:
            out.append(f"- ({t['x']},{t['y']}) appeal {t['appeal']}, needs +{t['gap']} for {' and '.join(t['bonus'])}: "
                       + "; or ".join(t["fixes"][:3]))
    active = [t for t in rep["tiles"] if t["status"] == "active"]
    if active:
        out.append("Earning it now: " + ", ".join(f"({t['x']},{t['y']}) {'/'.join(t['bonus'])}" for t in active[:limit])
                   + (" …" if len(active) > limit else ""))
        out.append("Keep mines, quarries, Industrial Zones, Encampments and Aerodromes away from these: each costs neighbours 1 appeal.")
    if not near and not active:
        out.append("No tiles next to mountains, natural wonders, woods or wonders in your borders yet.")
    return "\n".join(out)


def city_state_plan(plan: dict[str, Any]) -> str:
    out = []
    if plan["rough_rider"]:
        out.append("Rough Rider Teddy: every envoy in a city-state you trade with gives one extra. Trade route first, then envoys.")
    out.append(f"Envoys to give: {plan['envoys_to_give']} · free trade route slots: {plan['free_trade_routes']}")
    if not plan["city_states"]:
        return "\n".join(out + ["No city-states met yet: explore to meet them."])
    for cs in plan["city_states"]:
        bits = [cs["type"] or "?", f"{cs['envoys']} envoy(s)"]
        if cs["suzerain"] and cs["suzerain"] != "you":
            bits.append(f"suzerain: {cs['suzerain']}")
        if cs["routes"]:
            bits.append(f"{cs['routes']} route(s)")
        if cs["distance"] >= 0:
            bits.append(f"{cs['distance']} tiles away")
        out.append(f"- {cs['name']} ({', '.join(bits)}): {cs['action']}")
    out.append("Envoy bonuses kick in at 1, 3 and 6; the suzerain is whoever has the most (3 or more).")
    return "\n".join(out)
