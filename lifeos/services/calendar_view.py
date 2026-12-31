"""What the calendar and the inbox show. Read-only: it never changes a task or an event.

- days(): for each day, timed blocks (events, recurring series, protected family time) laid out in lanes, plus the
  untimed things on that day (tasks scheduled or due, all-day events, goal deadlines). Overdue work shows on today.
- inbox(): Overdue · Inbox (open tasks with no date yet) · Today.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import calgrid as G
from lifeos.engines.state_machine import OPEN_STATES
from lifeos.enums import TaskStatus as S
from lifeos.models import Task
from lifeos.services import focus_areas as FA
from lifeos.services import planner_cal as PC

INBOX_LIMIT = 25


@dataclass
class Item:
    title: str
    kind: str                       # event kind (work, family, health, ...) or "task" / "deadline"
    time: str = ""                  # "7:30" or ""
    start: int | None = None        # minutes after midnight, None = untimed
    end: int | None = None
    lane: int = 0
    lanes: int = 1
    task_id: int | None = None
    done: bool = False
    late: bool = False              # overdue, or due today
    tag: str | None = None          # workspace key, for the coloured tag


@dataclass
class DayCol:
    day: dt.date
    timed: list[Item] = field(default_factory=list)
    untimed: list[Item] = field(default_factory=list)


def _hm(t: dt.time) -> str:
    return t.strftime("%-H:%M")


def _mins(t: dt.time) -> int:
    return t.hour * 60 + t.minute


def days(s: Session, start: dt.date, n: int, today: dt.date) -> tuple[list[DayCol], tuple[int, int]]:
    cols = []
    slots_all: list[G.Slot] = []
    for a in PC.agenda(s, start, n, today):
        col = DayCol(a.day)
        pairs: list[tuple[G.Slot, Item]] = []
        for b in a.blocks + a.carry_in:
            if not b.start:
                col.untimed.append(Item(b.title, b.kind, task_id=b.task_id))
                continue
            if b in a.carry_in:          # the part after midnight of an overnight block
                lo, hi = 0, _mins(b.end)
            else:
                lo = _mins(b.start)
                hi = lo + b.minutes_on(a.day) if b.end else lo + 30
            it = Item(b.title, b.kind, time=_hm(b.start), start=lo, end=hi, task_id=b.task_id)
            pairs.append((G.Slot(lo, hi), it))
        G.lay_out([p[0] for p in pairs])
        for sl, it in pairs:
            it.start, it.end, it.lane, it.lanes = sl.start, sl.end, sl.lane, sl.lanes
            col.timed.append(it)
            slots_all.append(sl)
        for t in a.tasks:
            d = t.due_date
            col.untimed.append(Item(t.title, "task", task_id=t.id, done=t.status == S.COMPLETED,
                                    late=t.status in OPEN_STATES and d is not None and d <= a.day and a.day <= today,
                                    tag=FA.of_task(t), time=f"due {d:%b %d}" if d and d < a.day else ""))
        for dl in a.deadlines:
            col.untimed.append(Item(dl.title, "deadline", time="deadline"))
        cols.append(col)
    return cols, G.hour_range(slots_all)


def inbox(s: Session, today: dt.date) -> dict[str, list[Task]]:
    out: dict[str, list[Task]] = {"Overdue": [], "Today": [], "Inbox": []}
    for t in s.scalars(select(Task).where(Task.status.in_(list(OPEN_STATES)))):
        d = t.effective_date
        if t.due_date is not None and t.due_date < today:
            out["Overdue"].append(t)
        elif d is not None and d <= today:
            out["Today"].append(t)
        elif d is None:
            out["Inbox"].append(t)
    for k in out:
        out[k].sort(key=lambda t: (t.due_date or dt.date.max, t.priority, t.id))
    out["Inbox"] = out["Inbox"][:INBOX_LIMIT]
    return out
