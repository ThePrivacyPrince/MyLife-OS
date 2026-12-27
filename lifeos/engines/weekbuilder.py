"""Week Builder (pure): place a week of tasks around fixed time, by tier, within a realistic day.

Rules (deterministic; every placement and every deferral writes its reason):
  1. Fixed time comes first: calendar blocks are never planned over. Payday gets a 10-minute money block
     before anything else.
  2. Tasks go in tier order - Critical, then the week's outcomes, then High, Moderate, Low - and inside a tier
     by due date. A task is never placed after its due date.
  3. Each day has a personal budget (the Planner's realistic minutes) and is never filled past it. Work-workspace
     tasks go inside the day's work blocks; on a day with no work block they use personal time.
  4. A recovery day takes Critical work only.
  5. What doesn't fit is deferred to next week with the reason - or, for any task that can't fit before its due
     date, flagged as a decision you have to make (never pushed past it). Nothing is silently dropped.
  A task you already put on a day is tried on that day first.
  6. Each day's ONE task is its highest-tier placement.
  A task with no estimate counts as the default estimate, and says so.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

RANK = {"critical": 5, "outcome": 4, "high": 3, "moderate": 2, "low": 1}
LABEL = {"critical": "🔴 Critical", "outcome": "🎯 Outcome", "high": "🟠 High", "moderate": "🟡 Moderate",
         "low": "⚪ Low"}
MONEY_MINUTES = 10
MIN_GAP = 15
WORK = "work"


@dataclass(frozen=True)
class Item:
    key: int
    title: str
    tier: str                  # critical | high | moderate | low
    minutes: int
    estimated: bool            # False = no estimate, the default was used
    due: dt.date | None = None
    lane: str = "personal"     # "work" for work-workspace tasks
    outcome: bool = False      # the next step of one of this week's outcomes
    preferred: dt.date | None = None   # the day you already put it on - tried first
    why_preferred: str = ""            # why the preferred day was picked, when it isn't a day you chose


@dataclass
class Day:
    day: dt.date
    personal: list[tuple[int, int]]            # free gaps, minutes from midnight
    work: list[tuple[int, int]] = field(default_factory=list)
    budget: int = 0                            # realistic personal minutes
    recovery: bool = False
    payday: bool = False


@dataclass(frozen=True)
class Placement:
    key: int | None            # task id; None for the money block
    title: str
    day: dt.date
    start: dt.time | None
    minutes: int
    lane: str
    tier: str
    reason: str


@dataclass(frozen=True)
class Deferred:
    key: int
    title: str
    tier: str
    reason: str
    decision: bool = False     # True: Critical/High that can't fit before it's due - you decide what gives


@dataclass
class Proposal:
    placements: list[Placement] = field(default_factory=list)
    deferred: list[Deferred] = field(default_factory=list)
    focus: dict[dt.date, int] = field(default_factory=dict)   # day -> task id of the ONE task
    notes: list[str] = field(default_factory=list)


def _t(minute: int) -> dt.time:
    return dt.time(minute // 60, minute % 60)


def _label(minute: int) -> str:
    h, m = divmod(minute, 60)
    return f"{(h % 12) or 12}{f':{m:02d}' if m else ''}{'am' if h < 12 else 'pm'}"


def gaps(window: tuple[int, int], busy: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Free stretches of at least MIN_GAP minutes inside `window`, around `busy` (minutes from midnight)."""
    out, cur = [], window[0]
    for a, b in sorted(busy):
        if a > cur:
            out.append((cur, min(a, window[1])))
        cur = max(cur, b)
        if cur >= window[1]:
            break
    if cur < window[1]:
        out.append((cur, window[1]))
    return [(a, b) for a, b in out if b - a >= MIN_GAP]


def _take(slots: list[tuple[int, int]], minutes: int) -> int | None:
    """Reserve `minutes` in the first gap that holds them; returns the start minute, or None."""
    for i, (a, b) in enumerate(slots):
        if b - a >= minutes:
            slots[i] = (a + minutes, b)
            if slots[i][1] - slots[i][0] < MIN_GAP:
                slots.pop(i)
            return a
    return None


def _rank(it: Item) -> int:
    return RANK["outcome"] if it.outcome and RANK[it.tier] < RANK["outcome"] else RANK[it.tier]


def build(items: list[Item], days: list[Day], today: dt.date) -> Proposal:
    days = [d for d in sorted(days, key=lambda x: x.day) if d.day >= today]
    p = Proposal()
    if not days:
        p.notes.append("No days left to plan in this window.")
        return p
    budget = {d.day: d.budget for d in days}
    personal = {d.day: list(d.personal) for d in days}
    work = {d.day: list(d.work) for d in days}

    for d in days:
        if d.payday:
            start = _take(personal[d.day], MONEY_MINUTES)
            budget[d.day] -= MONEY_MINUTES
            p.placements.append(Placement(None, "💵 Money: move the Vault share, pay the minimums", d.day,
                                          None if start is None else _t(start), MONEY_MINUTES, "personal", "critical",
                                          "Payday - money first, before it gets spent"))

    order = sorted(items, key=lambda it: (-_rank(it), it.due or dt.date.max, it.key))
    for it in order:
        rank = _rank(it)
        tier_word = "outcome" if rank == RANK["outcome"] and it.tier != "critical" else it.tier
        allowed = [d for d in days if it.due is None or d.day <= it.due or it.due < days[0].day]
        if it.preferred is not None:
            allowed.sort(key=lambda d: d.day != it.preferred)   # your chosen day first, then earliest
        overdue = it.due is not None and it.due < days[0].day
        placed = False
        for d in allowed:
            if d.recovery and it.tier != "critical":
                continue
            use_work = it.lane == WORK and work[d.day]
            slots = work[d.day] if use_work else personal[d.day]
            if not use_work and budget[d.day] < it.minutes:
                continue
            start = _take(slots, it.minutes)
            if start is None:
                continue
            if not use_work:
                budget[d.day] -= it.minutes
            why = [LABEL[tier_word]]
            if it.preferred is not None:
                if d.day == it.preferred:
                    why.append(it.why_preferred or "kept on the day you chose")
                else:
                    why.append(f"moved from {it.preferred:%a} - no room left that day")
            if overdue:
                why.append(f"overdue since {it.due:%a %b %d} - earliest open time")
            elif it.due:
                why.append(f"due {it.due:%a %b %d}")
            why.append(f"fits {_label(start)}-{_label(start + it.minutes)} {d.day:%a}"
                       + (" (work hours)" if use_work else ""))
            if not it.estimated:
                why.append(f"no estimate - counted as {it.minutes} min")
            p.placements.append(Placement(it.key, it.title, d.day, _t(start), it.minutes,
                                          WORK if use_work else "personal", tier_word, " · ".join(why)))
            placed = True
            break
        if placed:
            continue
        if it.due is not None and it.due <= days[-1].day:
            p.deferred.append(Deferred(it.key, it.title, tier_word,
                                       f"{LABEL[tier_word]} due {it.due:%a %b %d}, but no day before then has "
                                       f"{it.minutes} min free - decide what gives (move something, shrink it, "
                                       "or move the due date with a reason)", decision=True))
        else:
            p.deferred.append(Deferred(it.key, it.title, tier_word,
                                       f"{LABEL[tier_word]} - no room this week after higher tiers; next week"))

    best: dict[dt.date, tuple[int, int]] = {}
    for pl in p.placements:
        if pl.key is None:
            continue
        r = RANK[pl.tier]
        if pl.day not in best or r > best[pl.day][0]:
            best[pl.day] = (r, pl.key)
    p.focus = {d: k for d, (_, k) in best.items()}
    p.placements.sort(key=lambda x: (x.day, x.start or dt.time.min))
    return p
