"""Week Builder: propose the week from your records, change any line, approve it - then it's applied, audited.

- build_week: a proposal for Monday-Sunday (or the rest of this week) from open tasks, their tiers, the calendar,
  realistic capacity, recovery days, paydays and this week's outcomes. Nothing changes until you approve.
- approve: puts each kept task on its day (a PLANNED TaskEvent, or a reschedule with the plan's reason), pushes
  deferred work to next week with its reason, and sets each day's ONE task if you haven't set it yourself.
- replan_due / build_replan: when yesterday slipped, propose where the missed work goes; approve it the same way.
- export_ics: the approved week as a calendar file for your phone. Work items are titled "Work block" only.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.config import get_settings
from lifeos.engines import weekbuilder as E
from lifeos.enums import TaskKind, TaskStatus as S
from lifeos.errors import NotFound, ValidationError
from lifeos.models import Task, WeekPlan, WeekPlanItem, WeeklyOutcome
from lifeos.services import focus as FO
from lifeos.services import focus_areas as FA
from lifeos.services import keep as K
from lifeos.services import planner_cal as PC
from lifeos.services import purchases as PU
from lifeos.services import tasks as T

PLANNABLE = (S.PENDING, S.IN_PROGRESS)
DAY_START = 7 * 60   # the waking day starts 7am and lasts the Planner's awake minutes


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def _minutes(b: PC.Block, day: dt.date) -> tuple[int, int] | None:
    """A timed block's span on `day`, in minutes from midnight (overnight blocks split at midnight)."""
    if not (b.start and b.end):
        return None
    a, z = b.start.hour * 60 + b.start.minute, b.end.hour * 60 + b.end.minute
    if b.day == day:
        return (a, 24 * 60 if b.overnight else z)
    if b.overnight and b.day + dt.timedelta(days=1) == day:
        return (0, z)
    return None


def _days(s: Session, first: dt.date, last: dt.date) -> list[E.Day]:
    blocks = PC.blocks_between(s, first - dt.timedelta(days=1), last)
    rest = FO.recovery_days(s, first, last)
    pays = set(K.paydays_between(s, first, last))
    out = []
    d = first
    while d <= last:
        cap = PC.capacity_for(s, d)
        window = (DAY_START, min(24 * 60, DAY_START + cap.awake))
        busy, work_spans = [], []
        for b in blocks:
            span = _minutes(b, d)
            if span is None:
                continue
            busy.append(span)
            if b.kind == "work":
                work_spans.append(span)
        work_gaps = [g for sp in work_spans for g in E.gaps(sp, [])]
        out.append(E.Day(d, E.gaps(window, busy), work_gaps, cap.available, d in rest, d in pays))
        d += dt.timedelta(days=1)
    return out


def _items(s: Session, today: dt.date, first: dt.date, last: dt.date, *, replan: bool = False) -> list[E.Item]:
    """The tasks this window should place.
    - A future week leaves alone anything scheduled or due before it starts: that belongs to the current week.
    - A re-plan takes only the slipped tasks and the ones already on a day in the rest of this week - work
      you've left unscheduled or put on a later week isn't pulled back in."""
    cfg = get_settings().planning
    q = select(Task).where(Task.kind == TaskKind.ONE_TIME, Task.status.in_([str(x) for x in PLANNABLE]))
    tasks = []
    for t in s.scalars(q):
        sd = t.scheduled_date
        if replan:
            if sd is not None and sd <= last:
                tasks.append(t)
            continue
        if first > today and ((sd is not None and sd < first) or (t.due_date is not None and t.due_date < first)):
            continue
        if sd is not None and sd > last:
            continue                      # already on a later week
        tasks.append(t)
    week = week_start(today)
    outcome_ids = {o.next_task_id for o in s.scalars(select(WeeklyOutcome).where(WeeklyOutcome.next_task_id.is_not(None)))
                   if o.week_start >= week and o.status in ("open", "waiting")}
    buys = PU.by_task(s)
    paydays = [d for d in K.paydays_between(s, first, last) if d >= today]
    out = []
    for t, r in [(t, r) for rows in FA.board(s, tasks, today).values() for t, r in rows]:
        est = t.estimated_minutes
        pref = t.scheduled_date if t.scheduled_date is not None and first <= t.scheduled_date <= last else None
        title, why = t.title, ""
        if t.id in buys:
            title = PU.week_label(buys[t.id])
            # a purchase you haven't put on a day goes on payday, when the money comes in (if that's before it's due)
            pay = next((d for d in paydays if t.due_date is None or d <= t.due_date), None)
            if pref is None and pay is not None and buys[t.id].price is not None:
                pref, why = pay, "on payday - the money comes in that day"
        out.append(E.Item(t.id, title, r.tier, est or cfg.default_task_estimate_minutes, est is not None,
                          t.due_date, E.WORK if FA.of_task(t) == "work" else "personal", t.id in outcome_ids, pref,
                          why))
    return out


def _save(s: Session, first: dt.date, kind: str, prop: E.Proposal, today: dt.date) -> WeekPlan:
    wk = week_start(first)
    for old in s.scalars(select(WeekPlan).where(WeekPlan.week_start == wk, WeekPlan.status == "proposed")):
        old.status = "superseded"
    plan = WeekPlan(week_start=wk, first_day=first, kind=kind, created_on=today, notes="\n".join(prop.notes))
    s.add(plan)
    s.flush()
    for pl in prop.placements:
        s.add(WeekPlanItem(plan_id=plan.id, task_id=pl.key, kind="money" if pl.key is None else "task", title=pl.title[:200],
                           day=pl.day, start_time=pl.start, minutes=pl.minutes, lane=pl.lane, tier=pl.tier,
                           reason=pl.reason, focus=pl.key is not None and prop.focus.get(pl.day) == pl.key))
    for df in prop.deferred:
        s.add(WeekPlanItem(plan_id=plan.id, task_id=df.key, kind="decision" if df.decision else "deferred",
                           title=df.title[:200], tier=df.tier, reason=df.reason))
    s.flush()
    return plan


def build_week(s: Session, start: dt.date, today: dt.date) -> WeekPlan:
    """Propose the week that starts on `start`'s Monday. A week already under way starts today."""
    wk = week_start(start)
    first = max(wk, today)
    last = wk + dt.timedelta(days=6)
    if first > last:
        raise ValidationError("That week is over - build next week instead.")
    return _save(s, first, "week", E.build(_items(s, today, first, last), _days(s, first, last), today), today)


def slipped(s: Session, today: dt.date) -> list[Task]:
    """Open one-time tasks whose working day has passed without them being done."""
    q = select(Task).where(Task.kind == TaskKind.ONE_TIME, Task.status.in_([str(x) for x in PLANNABLE]),
                           Task.scheduled_date.is_not(None), Task.scheduled_date < today)
    return list(s.scalars(q))


def replan_due(s: Session, today: dt.date) -> bool:
    if not slipped(s, today):
        return False
    done = s.scalar(select(WeekPlan).where(WeekPlan.kind == "replan", WeekPlan.created_on == today,
                                           WeekPlan.status.in_(["proposed", "approved"])))
    return done is None


def build_replan(s: Session, today: dt.date) -> WeekPlan:
    """The rest of this week, re-planned: the slipped work plus what's already on this week's days, from today.
    Payday money isn't proposed again - it was in the week's plan."""
    if not slipped(s, today):
        raise ValidationError("Nothing slipped - no re-plan needed.")
    last = week_start(today) + dt.timedelta(days=6)
    days = _days(s, today, last)
    for d in days:
        d.payday = False
    prop = E.build(_items(s, today, today, last, replan=True), days, today)
    prop.notes.insert(0, f"{len(slipped(s, today))} task(s) slipped - re-planned from {today:%a %b %d}.")
    return _save(s, today, "replan", prop, today)


def get(s: Session, plan_id: int) -> WeekPlan:
    p = s.get(WeekPlan, plan_id)
    if p is None:
        raise NotFound(f"No week plan #{plan_id}.")
    return p


def items(s: Session, plan_id: int) -> list[WeekPlanItem]:
    return list(s.scalars(select(WeekPlanItem).where(WeekPlanItem.plan_id == plan_id)
                          .order_by(WeekPlanItem.day.is_(None), WeekPlanItem.day, WeekPlanItem.start_time,
                                    WeekPlanItem.id)))


def latest(s: Session, week: dt.date, status: str | None = None) -> WeekPlan | None:
    q = select(WeekPlan).where(WeekPlan.week_start == week_start(week))
    if status:
        q = q.where(WeekPlan.status == status)
    return s.scalar(q.order_by(WeekPlan.id.desc()))


def edit_item(s: Session, item_id: int, *, day: dt.date | None = ..., included: bool | None = None) -> WeekPlanItem:
    """Change a line before approving: move it to another day of the plan, or drop it."""
    it = s.get(WeekPlanItem, item_id)
    if it is None:
        raise NotFound(f"No plan line #{item_id}.")
    plan = get(s, it.plan_id)
    if plan.status != "proposed":
        raise ValidationError("Only a proposed plan can be changed - build a new one.")
    if included is not None:
        it.included = bool(included)
    if day is not ...:
        if it.kind not in ("task", "money"):
            raise ValidationError("Deferred lines go to next week; move the task itself if you want it this week.")
        last = plan.week_start + dt.timedelta(days=6)
        if day is None or not plan.first_day <= day <= last:
            raise ValidationError(f"Pick a day from {plan.first_day:%a %b %d} to {last:%a %b %d}.")
        if it.day != day:
            it.day, it.start_time = day, None
            it.reason = (it.reason + " · moved by you").strip(" ·")
    s.flush()
    return it


def is_stale(s: Session, plan: WeekPlan, today: dt.date) -> bool:
    """A proposal with work on a day that has already passed can't be applied as it stands - rebuild it."""
    return plan.status == "proposed" and any(
        r.included and r.kind == "task" and r.day is not None and r.day < today for r in items(s, plan.id))


def approve(s: Session, plan_id: int, today: dt.date) -> dict:
    plan = get(s, plan_id)
    if plan.status != "proposed":
        raise ValidationError("This plan isn't waiting for approval.")
    if is_stale(s, plan, today):
        raise ValidationError(f"This proposal is from {plan.created_on:%a %b %d} and has work on days that have "
                              "passed - rebuild it so it starts from today.")
    next_week = plan.week_start + dt.timedelta(days=7)
    out = {"planned": 0, "pushed": 0, "focus": 0, "decisions": 0}
    rows = [r for r in items(s, plan_id) if r.included]
    for r in rows:
        if r.task_id is None:
            continue
        t = T.get_task(s, r.task_id)
        if t.status not in PLANNABLE:
            continue
        if r.kind == "task":
            if t.scheduled_date != r.day:
                PC.plan_task_on(s, t.id, r.day, today, reason=f"Week Builder: {r.reason}")
                out["planned"] += 1
        elif r.kind == "deferred":
            if t.scheduled_date is None or t.scheduled_date < next_week:
                PC.plan_task_on(s, t.id, next_week, today, reason=f"Week Builder: {r.reason}")
                out["pushed"] += 1
        elif r.kind == "decision":
            out["decisions"] += 1
    for r in rows:
        if r.kind == "task" and r.focus and r.day >= today and FO.get_focus(s, r.day) is None:
            FO.set_focus(s, r.day, r.title, start_step=f"Open it and do the first 2 minutes of '{r.title[:80]}'",
                         task_id=r.task_id)
            out["focus"] += 1
    for old in s.scalars(select(WeekPlan).where(WeekPlan.week_start == plan.week_start, WeekPlan.status == "approved")):
        old.status = "superseded"
    plan.status, plan.approved_on = "approved", today
    s.flush()
    return out


def _ics_text(v: str) -> str:
    return v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def export_ics(s: Session, plan_id: int) -> str:
    """The approved week's timed lines as an .ics file. Work items are only ever called 'Work block'."""
    plan = get(s, plan_id)
    if plan.status != "approved":
        raise ValidationError("Approve the plan first - only an approved week goes to your calendar.")
    tz = get_settings().tz
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LIFE OS//Week Builder//EN", "CALSCALE:GREGORIAN"]
    for r in items(s, plan_id):
        if not r.included or r.kind not in ("task", "money") or r.day is None:
            continue
        work = r.lane == E.WORK or (r.task_id is not None and FA.of_task(T.get_task(s, r.task_id)) == "work")
        title = "Work block" if work else r.title
        uid = (f"lifeos-task-{r.task_id}-{plan.week_start:%Y%m%d}" if r.task_id is not None
               else f"lifeos-money-{r.day:%Y%m%d}")    # stable: a re-plan updates the event instead of adding one
        lines += ["BEGIN:VEVENT", f"UID:{uid}@lifeos.local", f"SEQUENCE:{plan.id}", f"DTSTAMP:{stamp}",
                  f"SUMMARY:{_ics_text(title)}"]
        if r.start_time is not None:
            a = dt.datetime.combine(r.day, r.start_time, tzinfo=tz).astimezone(dt.timezone.utc)
            z = a + dt.timedelta(minutes=r.minutes or 30)
            lines += [f"DTSTART:{a:%Y%m%dT%H%M%SZ}", f"DTEND:{z:%Y%m%dT%H%M%SZ}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{r.day:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{r.day + dt.timedelta(days=1):%Y%m%d}"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
