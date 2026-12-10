"""Leader playbooks, the live checklist, the leader rule, and the wiki cache."""

import pytest
from conftest import MIDGAME, run

from vizier import playbooks as pb
from vizier.models import CityView, EmpireSnapshot

REQUIRED = {"persona", "aliases", "tagline", "victory_skew", "ability", "core_loop", "phases", "milestones",
            "government", "policies", "pantheon", "beliefs", "wonders", "dedications", "city_states",
            "great_people", "avoid", "tools", "counter"}


def snap(**kw) -> EmpireSnapshot:
    base = dict(turn=60, civ="America", leader="Teddy Roosevelt", leader_type="LEADER_T_ROOSEVELT", era_index=1)
    return EmpireSnapshot(**(base | kw))


def city(name, districts=(), buildings=()) -> CityView:
    return CityView(city_id=len(name), name=name, x=0, y=0, population=5, amenities=0, amenities_needed=0,
                    housing=5, districts=list(districts), buildings=list(buildings))


def test_every_playbook_is_complete_and_well_formed():
    assert "CIVILIZATION_AMERICA" in pb.all_playbooks()
    for civ in pb.all_playbooks().values():
        assert civ["source"]["author"] and civ["civ_notes"]
        for ltype, ld in civ["leaders"].items():
            assert ltype.startswith("LEADER_")
            assert REQUIRED <= set(ld), (ltype, REQUIRED - set(ld))
            assert all(pb.era_index(p["era"]) >= 0 for p in ld["phases"])
            ids = [m["id"] for m in ld["milestones"]]
            assert len(ids) == len(set(ids))
            for m in ld["milestones"]:
                assert pb.era_index(m["by_era"]) >= 0, m
                pb.check(m["done_if"], snap())  # every condition key is understood


def test_aliases_resolve_personas():
    assert pb.find("Bull Moose")[1] == "LEADER_T_ROOSEVELT"
    assert pb.find("rough-rider")[1] == "LEADER_T_ROOSEVELT_ROUGHRIDER"
    assert pb.find("abe")[1] == "LEADER_ABRAHAM_LINCOLN"
    assert pb.find("USA") == (pb.all_playbooks()["CIVILIZATION_AMERICA"], None)
    assert pb.find("gorgo") is None


def test_checklist_statuses_follow_the_game():
    _, bm = pb.for_leader("LEADER_T_ROOSEVELT")
    # Medieval era (2): pantheon done, Mysticism missing (due by classical → overdue), Theaters due next era
    s = snap(era_index=2, has_pantheon=True, civics={"CIVIC_CODE_OF_LAWS"}, government="GOVERNMENT_AUTOCRACY",
             cities=[city("Washington", districts=["DISTRICT_HOLY_SITE"])])
    st = {m["id"]: m["status"] for m in pb.milestones(bm, s)}
    assert st["bm_pantheon"] == "done" and st["bm_appeal_district"] == "done" and st["bm_gov1"] == "done"
    assert st["bm_mysticism"] == "overdue"
    assert st["bm_theaters"] == "next"
    assert st["bm_film"] == "later"
    assert pb.phase(bm, 2)["era"] == "ERA_MEDIEVAL"


def test_leader_rule_flags_the_first_overdue_milestone_only_for_your_leader():
    from vizier.rules import leader
    from vizier.rules.base import RuleContext

    late = snap(era_index=2)  # no pantheon, no Mysticism, tier-0 government
    (alert,) = leader.leader_plan(RuleContext(late))
    assert alert.title == "Bull Moose Teddy: Found a pantheon (Earth Goddess ideal: faith on every Breathtaking tile)"
    assert "more overdue" in alert.detail and alert.severity == 3
    assert leader.leader_plan(RuleContext(snap(leader_type="LEADER_HOJO", era_index=5))) == []
    # optional milestones (contested wonders) never fire
    done = snap(era_index=6, has_pantheon=True, civics={"CIVIC_MYSTICISM", "CIVIC_NATURAL_HISTORY", "CIVIC_CONSERVATION"},
                government="GOVERNMENT_DEMOCRACY",
                cities=[city("A", ["DISTRICT_PRESERVE", "DISTRICT_THEATER"]), city("Bb", ["DISTRICT_THEATER"])])
    assert leader.leader_plan(RuleContext(done)) == []


def test_leader_guide_text_shows_checklist_for_your_leader():
    from vizier import narrate as nr

    civ, _ = pb.for_leader("LEADER_T_ROOSEVELT")
    text = nr.leader_guide(civ, "LEADER_T_ROOSEVELT", None, snap(era_index=2, has_pantheon=True), None)
    assert text.startswith("Bull Moose Teddy (America)")
    assert "Now (Medieval era, turn 60):" in text and "✓ Found a pantheon" in text and "! Research Mysticism" in text
    assert "Strategy paraphrased from Zigzagzigal" in text
    other = nr.leader_guide(civ, "LEADER_T_ROOSEVELT_ROUGHRIDER", None, snap(), None)
    assert "live checklist is off" in other and "Checklist:" not in other
    assert "Fight him at sea" in nr.leader_counter(civ, "LEADER_T_ROOSEVELT_ROUGHRIDER")


class _WikiSource:
    def __init__(self, entry=None):
        self.entry = entry

    async def civ_wiki(self, query):
        if self.entry is None:
            raise ConnectionError("game not running")
        return self.entry


def test_wiki_is_cached_for_when_the_game_is_closed(tmp_path):
    from vizier.mentor import Mentor
    from vizier.sources.base import SourceUnavailable
    from vizier.store import Store

    entry = {"leader_type": "LEADER_T_ROOSEVELT_ROUGHRIDER", "leader": "Teddy Roosevelt (Rough Rider)", "civ": "America",
             "matches": [], "traits": [], "units": [], "buildings": [], "districts": [], "improvements": [],
             "start_bias": [], "agendas": []}
    store = Store(tmp_path / "w.sqlite3")
    assert run(Mentor(_WikiSource(entry), store).civ_wiki("rough rider"))["leader"] == entry["leader"]
    offline = Mentor(_WikiSource(None), store)
    cached = run(offline.civ_wiki("rough rider"))  # alias → leader type → cache
    assert cached["leader_type"] == "LEADER_T_ROOSEVELT_ROUGHRIDER" and cached["cached_on"]
    assert run(offline.civ_wiki("america"))["civ"] == "America"  # name search in the cache
    with pytest.raises(SourceUnavailable, match="nothing is cached"):
        run(offline.civ_wiki("gorgo"))
    store.close()


def test_new_tools_over_mcp(tmp_path, monkeypatch):
    from test_server import _calls

    monkeypatch.setenv("VIZIER_FIXTURE", str(MIDGAME))
    monkeypatch.setenv("VIZIER_DB", str(tmp_path / "s.sqlite3"))
    outs = run(_calls([
        ("get_leader_guide", {"leader": "bull moose"}),
        ("get_leader_guide", {"leader": "america"}),
        ("get_leader_guide", {"leader": "rough rider", "brief": True, "against": True}),
        ("civ_wiki", {"leader": "gorgo"}),
        ("find_appeal_tiles", {}),
        ("plan_city_states", {}),
        ("get_leader_guide", {}),
    ]))
    assert outs[0].startswith("Bull Moose Teddy (America)") and "You're playing Hojo Tokimune" in outs[0]
    assert "Rough Rider Teddy" in outs[1] and "Abraham Lincoln" in outs[1]
    assert "Playing against Rough Rider Teddy" in outs[2] and "Governments:" not in outs[2]
    assert "nothing is cached" in outs[3]
    assert "no recorded appeal map" in outs[4] and "no recorded city-states" in outs[5]
    # your own leader without a playbook (the recorded game is Hojo): the wiki is tried, not "can't reach"
    assert "Hojo Tokimune" in outs[6] and "Can't reach the game" not in outs[6]
