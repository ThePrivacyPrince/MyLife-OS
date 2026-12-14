"""Focus: one task a day, recovery days, and a parking lot for new ideas.

- One task a day: title, start step, 'done when', and a bad-day version. Doing the bad-day version counts as a win.
  Linking it to a LIFE OS task completes that task when you mark it done.
- Recovery days: rest is part of the plan. A recovery day isn't a miss anywhere (one task, daily habits).
- Parking lot: capture ideas instantly; they can't become tasks the day they appear, and they're decided at the
  weekly (Sunday) review - keep (becomes a task for next week), drop, or leave parked.
- Rhythm, not streaks: never miss twice (see engines/rhythm)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.config import get_settings
from lifeos.engines.rhythm import Rhythm, never_twice
from lifeos.errors import NotFound, ValidationError
from lifeos.models import DailyFocus, ParkedIdea, PlanEvent, RecoveryDay
from lifeos.services import tasks as T

OUTCOMES = {"done": "✅ Done", "bad_day": "🟡 Bad-day version (counts as a win)"}


def _log(s: Session, code: str, event: str, to=None) -> None:
    s.add(PlanEvent(entity_type="focus", entity_code=code[:56], event_type=event, to_value=None if to is None else str(to)[:200]))
    s.flush()


# ---------------------------------------------------------------- one task a day
def set_focus(s: Session, day: dt.date, title: str, *, start_step: str = "", done_when: str = "", bad_day: str = "",
              task_id: int | None = None) -> DailyFocus:
    title = (title or "").strip()
    if len(title) < 3:
        raise ValidationError("Name the one task.")
    if not (start_step or "").strip():
        raise ValidationError("Add a start step - the first two minutes, so starting is easy.")
    if task_id is not None:
        T.get_task(s, task_id)
    f = s.get(DailyFocus, day) or DailyFocus(day=day)
    if f.outcome:
        raise ValidationError("That day's task is already finished - change it at the next review.")
    f.title, f.start_step, f.done_when, f.bad_day, f.task_id = (title[:200], start_step.strip(), (done_when or "").strip(),
                                                                 (bad_day or "").strip(), task_id)
    s.add(f)
    s.flush()
    _log(s, f"day:{day}", "focus_set", to=title)
    return f


def get_focus(s: Session, day: dt.date) -> DailyFocus | None:
    return s.get(DailyFocus, day)


def finish(s: Session, day: dt.date, outcome: str, today: dt.date, note: str = "") -> DailyFocus:
    if day > today:
        raise ValidationError("You can't finish a future day's task.")
    f = get_focus(s, day)
    if f is None:
        raise NotFound("No one task set for that day.")
    if outcome not in OUTCOMES:
        raise ValidationError("Done or bad-day version.")
    if outcome == "bad_day" and not f.bad_day:
        raise ValidationError("Write the bad-day version first (it's what makes a hard day still count).")
    f.outcome, f.note = outcome, (note or "").strip()
    if f.task_id and outcome == "done":
        task = T.get_task(s, f.task_id)
        if task.status not in ("completed", "cancelled"):
            # the one task was chosen on purpose, so the priority gate is overridden - with the reason on record
            T.transition(s, task.id, "completed", today=today,
                         override_reason=f"Chosen as the one task for {day:%a %b %d}")
    _log(s, f"day:{day}", "focus_finished", to=outcome)
    return f


def week(s: Session, start: dt.date) -> list[tuple[dt.date, DailyFocus | None]]:
    return [(start + dt.timedelta(days=i), get_focus(s, start + dt.timedelta(days=i))) for i in range(7)]


# ---------------------------------------------------------------- recovery days
def is_recovery(s: Session, day: dt.date) -> bool:
    return s.get(RecoveryDay, day) is not None


def set_recovery(s: Session, day: dt.date, on: bool, note: str = "") -> None:
    row = s.get(RecoveryDay, day)
    if on and row is None:
        s.add(RecoveryDay(day=day, note=(note or "").strip()))
        _log(s, f"day:{day}", "recovery_day", to=note or "rest")
    elif not on and row is not None:
        s.delete(row)
        _log(s, f"day:{day}", "recovery_removed")
    s.flush()


def recovery_days(s: Session, lo: dt.date, hi: dt.date) -> set[dt.date]:
    return set(s.scalars(select(RecoveryDay.day).where(RecoveryDay.day >= lo, RecoveryDay.day <= hi)))


# ---------------------------------------------------------------- rhythm (never miss twice)
def focus_rhythm(s: Session, today: dt.date, days: int = 14) -> Rhythm:
    """Days with a one task: kept if done or bad-day version; missed if the day passed unfinished; recovery and
    days with no task set are skipped; today stays open until it's finished."""
    lo = today - dt.timedelta(days=days - 1)
    rest = recovery_days(s, lo, today)
    out: list[bool | None] = []
    for i in range(days):
        d = lo + dt.timedelta(days=i)
        f = get_focus(s, d)
        if d in rest or f is None:
            out.append(None)
        elif f.outcome:
            out.append(True)
        else:
            out.append(None if d == today else False)
    return never_twice(out)


# ---------------------------------------------------------------- parking lot
def park(s: Session, text: str, today: dt.date) -> ParkedIdea:
    text = (text or "").strip()
    if len(text) < 3:
        raise ValidationError("Write the idea in a few words.")
    idea = ParkedIdea(day=today, text=text)
    s.add(idea)
    s.flush()
    return idea


def parked(s: Session, status: str = "parked") -> list[ParkedIdea]:
    return list(s.scalars(select(ParkedIdea).where(ParkedIdea.status == status).order_by(ParkedIdea.day, ParkedIdea.id)))


def review_day() -> int:
    return get_settings().planner.weekly_review_day


def decide(s: Session, iid: int, decision: str, today: dt.date, *, pillar: str = "BUS", priority: int = 3) -> ParkedIdea:
    """keep -> becomes a task scheduled for next week · drop · park (leave it for another Sunday).
    Only at the weekly review, and never the same day the idea appeared."""
    idea = s.get(ParkedIdea, iid)
    if idea is None:
        raise NotFound("Idea not found.")
    if decision not in ("keep", "drop", "park"):
        raise ValidationError("Keep, drop or park.")
    if today.weekday() != review_day() and today.weekday() != (review_day() + 1) % 7:
        raise ValidationError("Ideas are decided at the weekly review - park it until then.")
    if idea.day == today:
        raise ValidationError("Never act on an idea the day it appears - it'll still be good next week.")
    if decision == "park":
        return idea
    idea.status, idea.decided_on = ("kept" if decision == "keep" else "dropped"), today
    if decision == "keep":
        monday = today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)
        task = T.create_task(s, title=idea.text[:200], pillar=pillar, priority=priority, scheduled_date=monday,
                             description="From the parking lot")
        idea.task_id = task.id
    s.flush()
    return idea
