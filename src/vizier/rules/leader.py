"""Leader playbook rule: the one overdue milestone that matters most for the
leader you're playing (see vizier/playbooks). Info-level, so it never crowds
out a real threat; optional milestones (contested wonders) never fire."""

from __future__ import annotations

from vizier import playbooks
from vizier.models import SEVERITY_INFO, Alert
from vizier.rules.base import RuleContext, rule


@rule("leader_plan")
def leader_plan(ctx: RuleContext) -> list[Alert]:
    s = ctx.snap
    found = playbooks.for_leader(s.leader_type)
    if not found:
        return []
    _, leader = found
    overdue = [m for m in playbooks.milestones(leader, s) if m["status"] == "overdue" and not m.get("optional")]
    if not overdue:
        return []
    m = overdue[0]
    more = f" ({len(overdue) - 1} more overdue: get_leader_guide)" if len(overdue) > 1 else ""
    return [
        Alert(
            rule="leader_plan",
            key=m["id"],
            severity=SEVERITY_INFO,
            category="planning",
            title=f"{leader['persona']}: {m['text']}",
            detail=f"Your playbook has this done by the {m['by_era'].replace('ERA_', '').title()} era{more}.",
            data={"milestone": m["id"], "overdue": [o["id"] for o in overdue]},
            fix_tool="get_leader_guide",
        )
    ]
