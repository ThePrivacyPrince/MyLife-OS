"""Personal risk register and CAPA (pure).

Risk scoring (likelihood × impact, each 1-5):
    15-25 🔴 High · 8-14 🟠 Medium · 1-7 🟢 Low
    Inherent = before controls; residual = after them. A residual above inherent is an error.
    A risk can be tied to a KRI: when that KRI is red, the risk is flagged "early warning firing".
    Every risk has a review date; past it, the risk is flagged "review due".
CAPA (corrective and preventive action), facts first and no shame:
    incident -> my contribution (inside my control) vs outside it -> root cause -> control upgrade (becomes a task)
    -> implemented (task done) -> verified (did it hold? checked 30+ days later)
"""

from __future__ import annotations

import datetime as dt

DOMAINS = {
    "financial": "💵 Financial", "career": "💼 Career", "business": "🌊 Entrepreneurship", "fatherhood": "👨‍👦 Fatherhood",
    "health": "💪 Health", "relationships": "🤝 Relationships", "personal": "🧭 Personal development",
    "time": "⏱️ Time & capacity", "legacy": "🌱 Legacy",
}
VERIFY_AFTER_DAYS = 30


def score(likelihood: int | None, impact: int | None) -> int | None:
    return None if likelihood is None or impact is None else likelihood * impact


def rating(sc: int | None) -> str:
    if sc is None:
        return "unknown"
    return "red" if sc >= 15 else "amber" if sc >= 8 else "green"


def validate_scores(*vals: int | None) -> None:
    for v in vals:
        if v is not None and not 1 <= int(v) <= 5:
            raise ValueError("Likelihood and impact are 1 to 5.")


def capa_stage(task_done: bool, verified_on: dt.date | None) -> str:
    if verified_on is not None:
        return "verified"
    return "implemented" if task_done else "open"


def verify_due(task_done_on: dt.date | None, verified_on: dt.date | None, today: dt.date) -> bool:
    return task_done_on is not None and verified_on is None and (today - task_done_on).days >= VERIFY_AFTER_DAYS
