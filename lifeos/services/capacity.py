"""Capacity budget and the WIP limit (Articles I, XI, XIII).

- Weekly capacity: the hours you really have outside sleep and your job. Unknown until you set it.
- Strategic initiatives: at most 3 active at once across every workspace. Starting a 4th means pausing or dropping
  one first, with a reason - the swap is recorded on both.
- Load this week = the hours a week your active initiatives need + what's on your approved (or proposed) week plan.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import governance as GE
from lifeos.errors import NotFound, ValidationError
from lifeos.models import Initiative, WeekPlan, WeekPlanItem
from lifeos.services import money as M

WIP_LIMIT = 3
STATUSES = ("active", "paused", "dropped", "done")


def cap(s: Session) -> Decimal | None:
    v = M.get_setting(s, "capacity.weekly_hours")
    return Decimal(v) if v else None


def set_cap(s: Session, hours) -> None:
    if hours is None or (isinstance(hours, str) and not hours.strip()):
        M.set_setting(s, "capacity.weekly_hours", "")
        return
    h = Decimal(str(hours))
    if not Decimal(1) <= h <= Decimal(112):
        raise ValidationError("Weekly capacity is 1 to 112 hours (what's left after sleep and your job).")
    M.set_setting(s, "capacity.weekly_hours", str(h))


def get(s: Session, iid: int) -> Initiative:
    i = s.get(Initiative, iid)
    if i is None:
        raise NotFound(f"Initiative {iid} not found.")
    return i


def active(s: Session) -> list[Initiative]:
    return list(s.scalars(select(Initiative).where(Initiative.status == "active").order_by(Initiative.started_on)))


def all_rows(s: Session) -> list[Initiative]:
    return list(s.scalars(select(Initiative).order_by(Initiative.status, Initiative.started_on.desc())))


def set_status(s: Session, iid: int, status: str, today: dt.date, reason: str = "") -> Initiative:
    i = get(s, iid)
    if status not in STATUSES:
        raise ValidationError(f"Status is one of {', '.join(STATUSES)}.")
    if status == i.status:
        raise ValidationError("Nothing changed.")
    if status == "active":
        if len(active(s)) >= WIP_LIMIT:
            raise ValidationError(f"You already have {WIP_LIMIT} active initiatives - pause or drop one first (Article XIII).")
    elif status in ("paused", "dropped") and not (reason or "").strip():
        raise ValidationError("Say why - pausing or dropping is a decision, not a drift.")
    i.history = (i.history or "") + f"{today:%Y-%m-%d} {i.status} → {status}" + (f": {reason.strip()}" if reason else "") + "\n"
    i.status = status
    i.ended_on = today if status in ("dropped", "done") else None
    s.flush()
    return i


def start(s: Session, *, title: str, today: dt.date, workspace: str | None = None, hours_week=None,
          why: str = "", replace_id: int | None = None, replace_status: str = "paused", replace_reason: str = "") -> Initiative:
    """Start a strategic initiative. At the limit, name the one you're pausing or dropping to make room."""
    if not (title or "").strip():
        raise ValidationError("Name the initiative.")
    h = None if hours_week in (None, "") else Decimal(str(hours_week))
    if h is not None and h < 0:
        raise ValidationError("Hours a week can't be negative.")
    if len(active(s)) >= WIP_LIMIT:
        if replace_id is None:
            raise ValidationError(f"WIP limit: {WIP_LIMIT} initiatives are already active. To start a 4th, choose one "
                                  "to pause or drop (Article XIII).")
        if replace_status not in ("paused", "dropped", "done"):
            raise ValidationError("Pause, drop or finish the one you're replacing.")
        set_status(s, replace_id, replace_status, today, replace_reason or f"Made room for '{title.strip()}'")
    i = Initiative(title=title.strip()[:200], workspace=workspace, hours_week=h, why=(why or "").strip(),
                   started_on=today, status="active", history=f"{today:%Y-%m-%d} started\n")
    s.add(i)
    s.flush()
    return i


@dataclass(frozen=True)
class Load:
    cap: Decimal | None
    committed: Decimal        # active initiatives' hours a week
    planned: Decimal          # hours on this week's plan (approved, else proposed)
    left: Decimal | None
    level: str


def planned_hours(s: Session, today: dt.date) -> Decimal:
    wk = today - dt.timedelta(days=today.weekday())
    plans = list(s.scalars(select(WeekPlan).where(WeekPlan.week_start == wk, WeekPlan.status.in_(["approved", "proposed"]))
                           .order_by(WeekPlan.id.desc())))
    plan = next((p for p in plans if p.status == "approved"), plans[0] if plans else None)
    if plan is None:
        return Decimal(0)
    mins = sum((i.minutes or 0) for i in s.scalars(select(WeekPlanItem).where(
        WeekPlanItem.plan_id == plan.id, WeekPlanItem.included.is_(True), WeekPlanItem.lane == "personal")))
    return (Decimal(mins) / 60).quantize(Decimal("0.1"))


def load(s: Session, today: dt.date) -> Load:
    c = cap(s)
    committed = sum((i.hours_week or Decimal(0) for i in active(s)), Decimal(0))
    planned = planned_hours(s, today)
    used = max(committed, planned)          # the plan is where the initiatives' hours actually land
    if c is None:
        return Load(None, committed, planned, None, GE.UNKNOWN)
    pct = used * 100 / c
    lv = GE.GREEN if pct <= 85 else GE.AMBER if pct <= 100 else GE.RED
    return Load(c, committed, planned, c - used, lv)


def kri(s: Session, today: dt.date) -> GE.KRI:
    ld = load(s, today)
    n = len(active(s))
    if ld.cap is None:
        return GE.KRI("capacity", "Capacity & WIP", GE.UNKNOWN, f"{n} of {WIP_LIMIT} initiatives · capacity not set",
                      "≤85% of capacity · ≤100% · over", "XIII")
    used = max(ld.committed, ld.planned)
    return GE.KRI("capacity", "Capacity & WIP", ld.level, f"{used} of {ld.cap} h/week · {n} of {WIP_LIMIT} initiatives",
                  "≤85% of capacity · ≤100% · over", "XIII")
