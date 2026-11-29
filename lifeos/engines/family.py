"""Parenting-time math (pure): scheduled vs actual overnights, deviations, and what a proposed change would cost
or give each parent. Facts only - no scoring of either parent."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

WHO = ("me", "other", "split")
SHARE = {"me": 1.0, "other": 0.0, "split": 0.5}


@dataclass(frozen=True)
class DayIn:
    day: dt.date
    scheduled: str | None
    actual: str | None
    proposed: str | None


@dataclass(frozen=True)
class TimeStats:
    scheduled_days: int
    scheduled_mine: float
    actual_days: int
    actual_mine: float
    deviations: list          # days where actual differs from scheduled
    proposal_days: list       # days with a pending proposal that differs from the schedule
    proposal_change: float    # + you gain overnights, - you lose, if every proposal were accepted

    @property
    def scheduled_pct(self) -> float | None:
        return self.scheduled_mine / self.scheduled_days if self.scheduled_days else None

    @property
    def actual_pct(self) -> float | None:
        return self.actual_mine / self.actual_days if self.actual_days else None


def stats(days: list[DayIn]) -> TimeStats:
    sched = [d for d in days if d.scheduled in SHARE]
    act = [d for d in days if d.actual in SHARE]
    dev = [d for d in days if d.scheduled in SHARE and d.actual in SHARE and d.actual != d.scheduled]
    prop = [d for d in days if d.proposed in SHARE and d.proposed != d.scheduled]
    change = sum(SHARE[d.proposed] - SHARE.get(d.scheduled, 0.0) for d in prop if d.scheduled in SHARE)
    return TimeStats(len(sched), sum(SHARE[d.scheduled] for d in sched), len(act), sum(SHARE[d.actual] for d in act),
                     dev, prop, change)


def month_grid(year: int, month: int) -> list[list[dt.date | None]]:
    """Weeks (Sunday first) for a month calendar."""
    import calendar
    cal = calendar.Calendar(firstweekday=6)
    return [[d if d.month == month else None for d in week] for week in cal.monthdatescalendar(year, month)]


# ---------------------------------------------------------------- risk scoring (GRC)
def risk_score(likelihood: int | None, impact: int | None) -> int | None:
    """Likelihood x impact on 1-5 scales. Unrated stays None - never guessed."""
    if likelihood is None or impact is None:
        return None
    if not (1 <= likelihood <= 5 and 1 <= impact <= 5):
        raise ValueError("Likelihood and impact are 1-5.")
    return likelihood * impact


def rating(score: int | None) -> str:
    if score is None:
        return "not rated"
    return "critical" if score >= 16 else "high" if score >= 10 else "medium" if score >= 5 else "low"


def heatmap(pairs: list[tuple[int | None, int | None]]) -> dict[tuple[int, int], int]:
    """(likelihood, impact) -> number of risks."""
    out: dict[tuple[int, int], int] = {}
    for li, im in pairs:
        if li is not None and im is not None:
            out[(li, im)] = out.get((li, im), 0) + 1
    return out


def coverage(verified_facts: int, facts_with_evidence: int, facts: int) -> str:
    """How well a best-interests factor is supported by your record."""
    if facts == 0:
        return "gap"
    if verified_facts and facts_with_evidence:
        return "supported"
    return "weak"
