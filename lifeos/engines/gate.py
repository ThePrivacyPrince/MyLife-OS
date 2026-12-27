"""The Miami Gate (pure): friction in front of irreversible decisions. Articles I, II, IV, VIII, X; Lesson III.

What goes through the gate (any one):
    a one-time spend of $250+ · a recurring commitment of $50+/month · a new project needing more than 3 h/week
The restraint window (no approval before it ends - there is no override):
    24 hours, or 72 hours if: you logged it in any state but calm, it's $1,000+, or it's a project or business spend
Before it can be approved:
    the four stress-test answers (worst case, opportunity cost, infrastructure, ego check) and an integrity check
And your governance mode must allow it:
    🔴 Red    needs and debt payoff only
    🟠 Amber  needs, debt payoff, and growth that brings recurring revenue
    🟢 Green  anything that passes the stress test
    ⚪ unknown  needs and debt only, until you know your runway - growth and wants wait
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

ONE_TIME_LIMIT = Decimal(250)
MONTHLY_LIMIT = Decimal(50)
HOURS_LIMIT = Decimal(3)
BIG_SPEND = Decimal(1000)
SHORT, LONG = 24, 72

KINDS = {"purchase": "🛒 Purchase", "recurring": "🔁 Recurring commitment", "project": "🧱 New project",
         "capex": "🌊 Business spend (capex)"}
PURPOSES = {"need": "A need (health, legal, keeping the job, family)", "debt": "Paying down debt",
            "growth": "Growth / investment", "want": "A want"}
EMOTIONS = {"calm": "😌 Calm", "excited": "🤩 Excited", "angry": "😠 Angry", "afraid": "😨 Afraid",
            "lonely": "😔 Lonely", "desperate": "😰 Desperate", "tired": "🥱 Tired", "proving": "😤 Proving someone wrong"}
STRESS_TEST = {
    "worst_case": "Worst case: if this goes to zero, what happens to my runway?",
    "opportunity_cost": "Opportunity cost: what debt payoff or reserve goal does this delay?",
    "infrastructure": "Infrastructure: do I have the cash, time and energy for this right now?",
    "ego_check": "Ego check: would I still want this if nobody knew I had it?",
}
ALLOWED = {"red": {"need", "debt"}, "amber": {"need", "debt"}, "green": set(PURPOSES), "unknown": {"need", "debt"}}


def needs_gate(amount: Decimal | None = None, monthly: Decimal | None = None, hours_week: Decimal | None = None) -> bool:
    return bool((amount is not None and amount >= ONE_TIME_LIMIT) or (monthly is not None and monthly >= MONTHLY_LIMIT)
                or (hours_week is not None and hours_week > HOURS_LIMIT))


def window_hours(kind: str, emotion: str, amount: Decimal | None) -> tuple[int, str]:
    if emotion != "calm":
        return LONG, f"logged while {emotion} - 72 hours (Article IV)"
    if amount is not None and amount >= BIG_SPEND:
        return LONG, "$1,000 or more - 72 hours"
    if kind in ("project", "capex"):
        return LONG, "a project or business spend - 72 hours"
    return SHORT, "24 hours"


def mode_allows(mode: str, purpose: str, revenue: bool) -> tuple[bool, str]:
    if purpose in ALLOWED.get(mode, set()):
        return True, ""
    if mode == "amber" and purpose == "growth" and revenue:
        return True, ""
    if mode == "unknown":
        return False, "Your runway is unknown - only needs and debt payoff pass until you enter cash and burn"
    if mode == "red":
        return False, "🔴 Red mode (runway under 3 months): only needs and debt payoff pass (Article VIII)"
    return False, ("🟠 Amber mode: growth passes only if it brings recurring revenue; wants wait for Green"
                   if purpose in ("growth", "want") else "Not allowed in this mode")


@dataclass
class Check:
    can_approve: bool
    blockers: list[str] = field(default_factory=list)
    wait_left: dt.timedelta | None = None


def check(*, now: dt.datetime, wait_until: dt.datetime, answers: dict[str, str], integrity_ok: bool | None,
          mode: str, purpose: str, revenue: bool, extra: list[str] | tuple = ()) -> Check:
    out: list[str] = []
    left = wait_until - now if now < wait_until else None
    if left is not None:
        h = int(left.total_seconds() // 3600)
        out.append(f"🧊 Restraint window: {h} h {int(left.total_seconds() % 3600 // 60)} min left - true power is restraint")
    missing = [STRESS_TEST[k].split(":")[0] for k in STRESS_TEST if not (answers.get(k) or "").strip()]
    if missing:
        out.append("Stress test not finished: " + ", ".join(missing))
    if integrity_ok is not True:
        out.append("Integrity check not passed - nothing about this cuts a corner on my character (Article X)")
    ok, why = mode_allows(mode, purpose, revenue)
    if not ok:
        out.append(why)
    out.extend(extra)
    return Check(not out, out, left)
