"""Week Builder: fixed time first, tier order, never past a day's limit or a due date, approve before anything moves."""
import datetime as dt

import pytest
from sqlalchemy import select

from lifeos.engines import weekbuilder as E
from lifeos.enums import EventType
from lifeos.errors import ValidationError
from lifeos.models import TaskEvent
from lifeos.services import focus as FO
from lifeos.services import focus_areas as FA
from lifeos.services import keep as K
from lifeos.services import planner_cal as PC
from lifeos.services import tasks as T
from lifeos.services import weekbuilder as WB

MON = dt.date(2027, 1, 4)          # a Monday
DAY = (7 * 60, 23 * 60)


def day(d, busy=(), work=(), budget=180, **kw):
    return E.Day(d, E.gaps(DAY, list(busy)), [g for w in work for g in E.gaps(w, [])], budget, **kw)


def item(key, tier, minutes=60, due=None, lane="personal", estimated=True, outcome=False):
    return E.Item(key, f"Task {key}", tier, minutes, estimated, due, lane, outcome)


# ---------------------------------------------------------------- engine
def test_wb01_critical_before_moderate_when_only_one_fits():
    p = E.build([item(1, "moderate"), item(2, "critical")], [day(MON, budget=60)], MON)
    assert [x.key for x in p.placements] == [2]
    assert p.deferred[0].key == 1 and "next week" in p.deferred[0].reason and not p.deferred[0].decision


def test_wb02_never_over_fixed_time_or_past_the_days_limit():
    # busy all day except 7:00-7:30: a 60-minute task can't go there
    p = E.build([item(1, "high")], [day(MON, busy=[(7 * 60 + 30, 23 * 60)])], MON)
    assert not p.placements and p.deferred
    # two 90-minute tasks against a 180-minute day: both fit, a third doesn't
    p = E.build([item(k, "high", 90) for k in (1, 2, 3)], [day(MON)], MON)
    assert sum(x.minutes for x in p.placements) == 180 and len(p.deferred) == 1


def test_wb03_never_after_due_and_critical_that_cannot_fit_is_a_decision():
    tue, wed = MON + dt.timedelta(days=1), MON + dt.timedelta(days=2)
    p = E.build([item(1, "high", due=tue)], [day(MON, budget=0), day(tue, budget=0), day(wed)], MON)
    assert not p.placements
    assert p.deferred[0].decision and "decide what gives" in p.deferred[0].reason
    p = E.build([item(1, "high", due=tue)], [day(MON, budget=0), day(tue), day(wed)], MON)
    assert p.placements[0].day == tue and "due Tue" in p.placements[0].reason


def test_wb04_work_tasks_go_in_work_hours_and_use_own_time_without_them():
    tue = MON + dt.timedelta(days=1)
    work = (9 * 60, 17 * 60)
    p = E.build([item(1, "high", lane="work")], [day(MON, busy=[work], work=[work], budget=0)], MON)
    assert p.placements[0].lane == "work" and p.placements[0].start == dt.time(9, 0)
    p = E.build([item(1, "high", lane="work")], [day(tue)], tue)  # before the job starts: no work block
    assert p.placements[0].lane == "personal"


def test_wb05_recovery_day_takes_critical_only_and_payday_money_comes_first():
    p = E.build([item(1, "high"), item(2, "critical")], [day(MON, recovery=True, payday=True)], MON)
    assert p.placements[0].key is None and p.placements[0].start == dt.time(7, 0)   # money block, first
    assert {x.key for x in p.placements} == {None, 2} and p.deferred[0].key == 1


def test_wb06_outcomes_after_critical_unknown_estimates_say_so_and_focus_is_top_tier():
    p = E.build([item(1, "high"), item(2, "moderate", outcome=True), item(3, "low", estimated=False, minutes=30)],
                [day(MON, budget=150)], MON)
    order = [x.key for x in sorted(p.placements, key=lambda x: x.start)]
    assert order == [2, 1, 3]                       # the outcome's next step goes before High
    assert "no estimate - counted as 30 min" in next(x for x in p.placements if x.key == 3).reason
    assert p.focus[MON] == 2


# ---------------------------------------------------------------- service
def _task(s, title, **kw):
    kw.setdefault("pillar", "ENV")
    kw.setdefault("priority", 2)
    return T.create_task(s, title=title, **kw)


def test_wb07_nothing_moves_until_approved_then_every_placement_is_audited(s):
    a = _task(s, "Renew the registration", due_date=MON + dt.timedelta(days=2), estimated_minutes=60)
    FA.set_consequence(s, a.id, "severe")
    b = _task(s, "Clean out the closet", priority=3, estimated_minutes=500)   # too big for any day
    plan = WB.build_week(s, MON, MON)
    assert a.scheduled_date is None and plan.status == "proposed"
    rows = WB.items(s, plan.id)
    assert any(r.task_id == a.id and r.kind == "task" for r in rows)
    assert any(r.task_id == b.id and r.kind == "deferred" for r in rows)
    out = WB.approve(s, plan.id, MON)
    assert out["planned"] == 1 and out["pushed"] == 1 and out["focus"] >= 1
    assert a.scheduled_date is not None and a.scheduled_date <= a.due_date
    assert b.scheduled_date == MON + dt.timedelta(days=7)
    ev = s.scalars(select(TaskEvent).where(TaskEvent.task_id == a.id, TaskEvent.event_type == EventType.PLANNED)).all()
    assert ev and ev[-1].reason.startswith("Week Builder:")
    assert FO.get_focus(s, a.scheduled_date).task_id == a.id
    with pytest.raises(ValidationError):
        WB.approve(s, plan.id, MON)


def test_wb08_drop_or_move_a_line_before_approving(s):
    a = _task(s, "Call the insurer", estimated_minutes=30)
    plan = WB.build_week(s, MON, MON)
    line = next(r for r in WB.items(s, plan.id) if r.task_id == a.id)
    WB.edit_item(s, line.id, day=MON + dt.timedelta(days=3))
    assert line.day == MON + dt.timedelta(days=3) and "moved by you" in line.reason
    with pytest.raises(ValidationError):
        WB.edit_item(s, line.id, day=MON + dt.timedelta(days=9))
    WB.edit_item(s, line.id, included=False)
    WB.approve(s, plan.id, MON)
    assert a.scheduled_date is None
    with pytest.raises(ValidationError):
        WB.edit_item(s, line.id, included=True)


def test_wb09_slipped_work_gets_a_replan_you_approve(s):
    a = _task(s, "Send the vendor list", scheduled_date=MON, estimated_minutes=30)
    tue = MON + dt.timedelta(days=1)
    assert WB.replan_due(s, tue)
    plan = WB.build_replan(s, tue)
    assert plan.kind == "replan" and "slipped" in plan.notes
    assert not WB.replan_due(s, tue)           # proposed today: don't nag twice
    WB.approve(s, plan.id, tue)
    assert a.scheduled_date >= tue and not WB.slipped(s, tue)


def test_wb10_phone_export_hides_work_details(s):
    w = _task(s, "Review the vendor's SOC 2 exceptions", pillar="BUS", estimated_minutes=60)
    FA.move_task(s, w.id, "work")
    _task(s, "Pick up the dry cleaning", estimated_minutes=30)
    PC.add_event(s, title="Office", day=MON, start_time=dt.time(9), end_time=dt.time(17), kind="work")
    plan = WB.build_week(s, MON, MON)
    with pytest.raises(ValidationError):
        WB.export_ics(s, plan.id)
    WB.approve(s, plan.id, MON)
    ics = WB.export_ics(s, plan.id)
    assert "SUMMARY:Work block" in ics and "SOC 2" not in ics and "dry cleaning" in ics
    assert ics.startswith("BEGIN:VCALENDAR") and ics.count("BEGIN:VEVENT") == 3   # + the Thursday payday money block


def test_wb11_no_paydays_before_the_first_paycheck(s):
    K.configure(s, pay_days=[1, 15])
    assert K.paydays_between(s, dt.date(2027, 1, 1), dt.date(2027, 1, 31)) == [dt.date(2027, 1, 1), dt.date(2027, 1, 15)]
    K.configure(s, pay_start="2027-02-01")
    assert K.paydays_between(s, dt.date(2027, 1, 1), dt.date(2027, 1, 31)) == []
    assert K.paydays_between(s, dt.date(2027, 1, 1), dt.date(2027, 2, 28)) == [dt.date(2027, 2, 1), dt.date(2027, 2, 15)]
    with pytest.raises(ValidationError):
        K.configure(s, pay_start="next month")
    K.configure(s, pay_start=None)
    assert K.pay_start(s) is None
