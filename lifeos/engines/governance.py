"""Governance (pure): LIFE OS as your personal second line of defense.

Everything here is deterministic and explains itself. Unknown data stays unknown: a KRI with no data is
"unknown" (grey), never green.

Runway and governance modes (one scale, used everywhere):
    runway months = liquid cash / bare-bones monthly burn
    🔴 Red   < 3 months  - Survival & stabilization: discretionary spending and new business spending are frozen
    🟠 Amber 3-6 months  - Foundation building: needs, debt payoff and recurring-revenue investments only
    🟢 Green ≥ 6 months  - Controlled expansion: vetted growth spending unlocked

KRIs (Green / Amber / Red):
    runway            ≥6 mo / 3-5.9 / <3
    savings rate      ≥20% / 10-19% / <10%      (money meetings, last 30 days)
    sleep             ≥7 h / 6-6.9 / <6         (7-day average of your check-ins)
    family time       all protected blocks kept / 1 rescheduled or missed / 2+ missed   (last 7 days)
    commitments       0-2 / 3-5 / >5 overdue    (your word is a control)
    creative output   ≥2 h this week / some / none for 2 weeks
    income source     top source ≤70% of income / ≤90% / >90%   (the ability to walk away, last 90 days)

Health infrastructure alert: under 6 hours of sleep on 3 days in a row.
Storm forming: 2+ red KRIs, or 3+ red/amber together - act before it becomes a crisis.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

GREEN, AMBER, RED, UNKNOWN = "green", "amber", "red", "unknown"
DOT = {GREEN: "🟢", AMBER: "🟠", RED: "🔴", UNKNOWN: "⚪"}
RUNWAY_RED, RUNWAY_GREEN = Decimal(3), Decimal(6)
MODES = {
    RED: ("🔴 Red mode", "Survival & stabilization - discretionary spending and new business spending are frozen."),
    AMBER: ("🟠 Amber mode", "Foundation building - needs, debt payoff and recurring-revenue investments only."),
    GREEN: ("🟢 Green mode", "Controlled expansion - vetted growth spending is unlocked."),
    UNKNOWN: ("⚪ Mode unknown", "Enter your cash on hand and your bare-bones monthly burn to see your runway."),
}
SLEEP_ALERT_HOURS = Decimal(6)
SLEEP_ALERT_DAYS = 3


@dataclass(frozen=True)
class KRI:
    key: str
    name: str
    level: str
    value: str           # what it reads now, in words
    why: str             # the threshold it was judged against
    article: str = ""    # the Constitution Article it protects


def runway_months(liquid: Decimal | None, burn: Decimal | None) -> Decimal | None:
    if liquid is None or burn is None or burn <= 0:
        return None
    return (liquid / burn).quantize(Decimal("0.1"))


def mode(months: Decimal | None) -> str:
    if months is None:
        return UNKNOWN
    return RED if months < RUNWAY_RED else AMBER if months < RUNWAY_GREEN else GREEN


def kri_runway(months: Decimal | None) -> KRI:
    lv = mode(months)
    return KRI("runway", "Liquid runway", lv, "unknown" if months is None else f"{months} months",
               "≥6 months green · 3-5.9 amber · <3 red", "VIII · XII")


def kri_savings(rate: float | None) -> KRI:
    if rate is None:
        return KRI("savings", "Savings rate", UNKNOWN, "no money meetings in 30 days", "≥20% · 10-19% · <10%", "VIII")
    pct = rate * 100
    lv = GREEN if pct >= 20 else AMBER if pct >= 10 else RED
    return KRI("savings", "Savings rate", lv, f"{pct:.0f}% kept of earned", "≥20% · 10-19% · <10%", "VIII")


def kri_sleep(hours: list[Decimal]) -> KRI:
    if len(hours) < 3:
        return KRI("sleep", "Sleep", UNKNOWN, f"{len(hours)} check-in(s) this week - need 3", "≥7 h · 6-6.9 · <6", "XI")
    avg = sum(hours, Decimal(0)) / len(hours)
    lv = GREEN if avg >= 7 else AMBER if avg >= 6 else RED
    return KRI("sleep", "Sleep", lv, f"{avg:.1f} h/night (7-day average)", "≥7 h · 6-6.9 · <6", "XI")


def kri_family(statuses: list[str], blocks: int) -> KRI:
    """statuses: kept | rescheduled | missed for each protected block that has happened in the last 7 days."""
    if not blocks:
        return KRI("family", "Protected family time", UNKNOWN, "no protected blocks on the calendar",
                   "all kept · 1 moved or missed · 2+ missed", "VII")
    missed, moved = statuses.count("missed"), statuses.count("rescheduled")
    unlogged = blocks - len(statuses)
    lv = RED if missed >= 2 else AMBER if (missed or moved) else GREEN
    bits = [f"{statuses.count('kept')} of {blocks} kept"] + ([f"{moved} moved"] if moved else []) + \
           ([f"{missed} missed"] if missed else []) + ([f"{unlogged} not marked yet"] if unlogged else [])
    return KRI("family", "Protected family time", lv, ", ".join(bits), "all kept · 1 moved or missed · 2+ missed", "VII")


def kri_commitments(overdue: int) -> KRI:
    lv = GREEN if overdue <= 2 else AMBER if overdue <= 5 else RED
    return KRI("commitments", "Overdue commitments", lv, f"{overdue} overdue (not counting Low)",
               "0-2 · 3-5 · >5", "VI")


def kri_creative(minutes_7: int | None, minutes_14: int | None) -> KRI:
    if minutes_7 is None:
        return KRI("creative", "Creative & coaching output", UNKNOWN, "no check-ins yet", "≥2 h/week · some · 0 for 2 weeks", "XV")
    lv = GREEN if minutes_7 >= 120 else RED if not minutes_14 else AMBER
    return KRI("creative", "Creative & coaching output", lv, f"{minutes_7 / 60:.1f} h this week",
               "≥2 h/week · some · 0 for 2 weeks", "XV")


def kri_concentration(shares: dict[str, Decimal]) -> KRI:
    total = sum(shares.values(), Decimal(0))
    if not total:
        return KRI("income", "Income concentration", UNKNOWN, "no income recorded in 90 days",
                   "top source ≤70% · ≤90% · >90%", "XII")
    top, amt = max(shares.items(), key=lambda kv: kv[1])
    pct = amt * 100 / total
    lv = GREEN if pct <= 70 else AMBER if pct <= 90 else RED
    return KRI("income", "Income concentration", lv, f"{pct:.0f}% from {top}", "top source ≤70% · ≤90% · >90%", "XII")


def fatigue_alert(sleep_by_day: dict[dt.date, Decimal], today: dt.date) -> bool:
    """Under 6 hours on 3 days in a row, ending today or yesterday (so a morning check-in counts last night)."""
    for end in (today, today - dt.timedelta(days=1)):
        days = [end - dt.timedelta(days=i) for i in range(SLEEP_ALERT_DAYS)]
        if all(d in sleep_by_day and sleep_by_day[d] < SLEEP_ALERT_HOURS for d in days):
            return True
    return False


def storm(kris: list[KRI]) -> bool:
    reds = sum(1 for k in kris if k.level == RED)
    return reds >= 2 or sum(1 for k in kris if k.level in (RED, AMBER)) >= 3


# ---------------------------------------------------------------- the Constitution, as controls
# The Articles' own words live in your private database (Principles, source "Constitution · Article N").
# Here is only which LIFE OS control enforces each one - generic, so nothing personal is in Git.
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV"]
CONTROLS: dict[str, list[str]] = {
    "I": ["capacity", "runway"],
    "II": ["gate"],
    "III": ["buylist", "gate"],
    "IV": ["gate"],
    "V": ["capa"],
    "VI": ["commitments"],
    "VII": ["family"],
    "VIII": ["runway", "savings"],
    "IX": ["capa"],
    "X": ["gate", "partner"],
    "XI": ["sleep"],
    "XII": ["income", "runway"],
    "XIII": ["capacity"],
    "XIV": ["capa"],
    "XV": ["partner", "creative"],
}
CONTROL_NAMES = {
    "runway": "Runway gauge & governance modes",
    "savings": "Savings rate KRI",
    "sleep": "Sleep KRI & health alert",
    "family": "Protected family blocks",
    "commitments": "Overdue commitments KRI",
    "creative": "Creative & coaching output KRI",
    "income": "Income concentration meter",
    "gate": "Miami Gate (cooling-off + stress test)",
    "buylist": "Buy list & waiting rules",
    "capa": "Post-mortem & CAPA log",
    "capacity": "Capacity budget & WIP limit",
    "partner": "Governance partner (bear case first)",
}


@dataclass
class Article:
    roman: str
    text: str | None                      # None = not loaded into Principles yet
    controls: list[tuple[str, str]] = field(default_factory=list)   # (control name, level or "live")


def article_number(source: str) -> str | None:
    """'Constitution · Article IV' -> 'IV'."""
    src = (source or "").strip()
    if "Article" not in src:
        return None
    tail = src.split("Article", 1)[1].strip().split()[0].strip(".:,")
    return tail if tail in ROMAN else None
