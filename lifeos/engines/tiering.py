"""Tiering (pure): tier every task the way TPRM tiers a vendor - by consequence, not by how loud it is.

Rubric (deterministic; every step writes its reason):
  Base tier from the consequence of missing it:
      severe (legal, money penalty, job, custody, health)  -> Critical
      major  (real cost or a broken commitment)           -> High
      minor  (inconvenient, recoverable)                  -> Moderate
      none   (nice to have)                               -> Low
  Consequence not set -> start from priority (P1 High, P2 Moderate, P3 Low) and say so. Unknown is never invented.
  +1 tier if overdue, or if the due date is within DUE_SOON_DAYS days.
  +1 tier if other open tasks wait on it.
  Capped at Critical.
  An override replaces the result, and needs a reason (logged on the task).

Consistency check: a Critical/High task sitting at P3, or a Low task at P1, is flagged as a mismatch -
the tier and the priority gate disagree, so one of them is wrong.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

TIERS = ("critical", "high", "moderate", "low")
RANK = {"critical": 4, "high": 3, "moderate": 2, "low": 1}
BY_RANK = {v: k for k, v in RANK.items()}
LABEL = {"critical": "🔴 Critical", "high": "🟠 High", "moderate": "🟡 Moderate", "low": "⚪ Low"}
CONSEQUENCES = {
    "severe": ("critical", "Severe: legal, money penalty, the job, custody or health"),
    "major": ("high", "Major: a real cost or a broken commitment"),
    "minor": ("moderate", "Minor: inconvenient but recoverable"),
    "none": ("low", "None: nice to have"),
}
FROM_PRIORITY = {1: "high", 2: "moderate", 3: "low"}
DUE_SOON_DAYS = 2


@dataclass(frozen=True)
class Tiered:
    tier: str
    rationale: list[str] = field(default_factory=list)
    computed: str = ""            # the rubric's answer, before any override
    overridden: bool = False
    consequence_set: bool = False
    mismatch: str | None = None   # tier vs priority disagreement, in words


def _bump(tier: str, n: int) -> str:
    return BY_RANK[max(1, min(4, RANK[tier] + n))]


def tier(*, priority: int, consequence: str | None, due_date: dt.date | None, today: dt.date,
         blocks: int = 0, override: str | None = None, override_reason: str | None = None) -> Tiered:
    why: list[str] = []
    if consequence in CONSEQUENCES:
        t = CONSEQUENCES[consequence][0]
        why.append(f"Base {LABEL[t]} - consequence if missed is {consequence}")
    else:
        t = FROM_PRIORITY.get(priority, "low")
        why.append(f"Base {LABEL[t]} - consequence not set, so it starts from priority P{priority}")
    if due_date is not None:
        days = (due_date - today).days
        if days < 0:
            t = _bump(t, 1)
            why.append(f"+1 overdue by {-days} day(s)")
        elif days <= DUE_SOON_DAYS:
            t = _bump(t, 1)
            why.append("+1 due " + ("today" if days == 0 else f"in {days} day(s)"))
    if blocks > 0:
        t = _bump(t, 1)
        why.append(f"+1 {blocks} other task(s) wait on it")
    computed = t
    overridden = False
    if override in RANK and override != computed:
        why.append(f"Override → {LABEL[override]}: {override_reason or 'no reason given'}")
        t, overridden = override, True
    mismatch = None
    if RANK[t] >= RANK["high"] and priority == 3:
        mismatch = f"{LABEL[t]} but P3 - raise the priority, or lower the consequence"
    elif t == "low" and priority == 1:
        mismatch = "⚪ Low but P1 - is it really first? Lower the priority, or set a consequence"
    return Tiered(t, why, computed, overridden, consequence in CONSEQUENCES, mismatch)


@dataclass(frozen=True)
class Quality:
    total: int
    consequence_set: int
    mismatches: int
    overrides: int

    @property
    def coverage(self) -> float | None:
        return self.consequence_set / self.total if self.total else None


def quality(rows: list[Tiered]) -> Quality:
    """The 2LoD check on your own tiering: how much is evidence-based, how much disagrees, how much is overridden."""
    return Quality(len(rows), sum(r.consequence_set for r in rows), sum(r.mismatch is not None for r in rows),
                   sum(r.overridden for r in rows))
