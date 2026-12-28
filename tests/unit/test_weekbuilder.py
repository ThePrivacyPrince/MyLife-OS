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


# ---------------------------------------------------------------- review fixes
def test_wb12_next_week_leaves_this_weeks_work_alone(s):
    sun = MON - dt.timedelta(days=1)
    today_task = _task(s, "Laundry", scheduled_date=sun, estimated_minutes=30)
    due_this_week = _task(s, "Return the library books", due_date=sun, estimated_minutes=15)
    later = _task(s, "Unscheduled errand", estimated_minutes=20)
    plan = WB.build_week(s, MON, sun)              # built on Sunday for the coming week
    ids = {r.task_id for r in WB.items(s, plan.id)}
    assert today_task.id not in ids and due_this_week.id not in ids and later.id in ids


def test_wb13_stale_proposal_asks_for_a_rebuild(s):
    _task(s, "Call the bank", estimated_minutes=30, priority=1)
    plan = WB.build_week(s, MON, MON)
    wed = MON + dt.timedelta(days=2)
    assert WB.is_stale(s, plan, wed)
    with pytest.raises(ValidationError, match="rebuild"):
        WB.approve(s, plan.id, wed)
    fresh = WB.build_week(s, MON, wed)
    assert fresh.first_day == wed and not WB.is_stale(s, fresh, wed)
    WB.approve(s, fresh.id, wed)


def test_wb14_any_task_that_cant_fit_before_due_is_a_decision():
    tue = MON + dt.timedelta(days=1)
    p = E.build([item(1, "moderate", due=tue)], [day(MON, budget=0), day(tue, budget=0),
                                                 day(tue + dt.timedelta(days=1))], MON)
    assert not p.placements and p.deferred[0].decision


def test_wb15_your_chosen_day_is_kept_when_it_fits():
    thu = MON + dt.timedelta(days=3)
    days = [day(MON + dt.timedelta(days=i)) for i in range(7)]
    p = E.build([E.Item(1, "DMV", "high", 60, True, preferred=thu)], days, MON)
    assert p.placements[0].day == thu and "kept on the day you chose" in p.placements[0].reason
    days[3] = day(thu, budget=0)
    p = E.build([E.Item(1, "DMV", "high", 60, True, preferred=thu)], days, MON)
    assert p.placements[0].day == MON and "moved from Thu" in p.placements[0].reason


def test_wb16_replan_only_touches_slipped_and_this_weeks_work(s):
    slip = _task(s, "Send the vendor list", scheduled_date=MON, estimated_minutes=30)
    loose = _task(s, "Unscheduled idea", estimated_minutes=30)
    nxt = _task(s, "Film drill clips", scheduled_date=MON + dt.timedelta(days=7), estimated_minutes=30)
    K.configure(s, pay_days=[5])                  # Tue Jan 5 is a payday
    plan = WB.build_replan(s, MON + dt.timedelta(days=1))
    rows = WB.items(s, plan.id)
    ids = {r.task_id for r in rows}
    assert slip.id in ids and loose.id not in ids and nxt.id not in ids
    assert not any(r.kind == "money" for r in rows)


def test_wb17_reexport_keeps_event_ids_stable(s):
    a = _task(s, "Pick up the dry cleaning", estimated_minutes=30)
    p1 = WB.build_week(s, MON, MON)
    WB.approve(s, p1.id, MON)
    uid = f"UID:lifeos-task-{a.id}-{MON:%Y%m%d}@lifeos.local"
    assert uid in WB.export_ics(s, p1.id)
    p2 = WB.build_week(s, MON, MON)
    WB.approve(s, p2.id, MON)
    second = WB.export_ics(s, p2.id)
    assert uid in second and f"SEQUENCE:{p2.id}" in second


def test_wb18_plan_import_sets_consequence_workspace_and_order(s):
    from lifeos.models import Task, TaskDependency
    from lifeos.services.plan_import import import_plan
    import_plan(s, {"plan": "Taxes", "tasks": [
        {"title": "Pull transcripts", "pillar": "FIN", "key": "pull", "consequence": "major", "workspace": "money"},
        {"title": "File the return", "pillar": "FIN", "after": "pull", "consequence": "severe"},
    ]}, MON)
    a = s.scalar(select(Task).where(Task.title == "Pull transcripts"))
    b = s.scalar(select(Task).where(Task.title == "File the return"))
    assert a.consequence == "major" and b.consequence == "severe"
    assert FA.of_task(a) == "money"
    assert s.scalar(select(TaskDependency).where(TaskDependency.task_id == b.id)).depends_on_id == a.id
    with pytest.raises(ValidationError, match="after"):
        import_plan(s, {"plan": "Bad", "tasks": [{"title": "Orphan task", "after": "nope"}]}, MON)


def test_wb19_plan_workspace_puts_goals_and_steps_in_that_workspace(s):
    import datetime as dt
    from lifeos.services import focus_areas as FA
    from lifeos.services.plan_import import import_plan
    data = {"plan": "Handoff", "workspace": "biz_b",
            "goals": [{"key": "g", "pillar": "BUS", "title": "Someone else runs it", "target_date": "2027-09-06"}],
            "objectives": [{"goal": "g", "title": "Write the playbook", "start": "2027-01-04", "end": "2027-03-31"}],
            "tasks": [{"title": "Time audit", "due": "2027-01-10"},
                      {"title": "Money thing", "due": "2027-01-12", "workspace": "money"}]}
    import_plan(s, data, today=dt.date(2026, 12, 28))
    g = FA.goals_in(s, "biz_b")
    assert [x.title for x in g] == ["Someone else runs it"] and FA.goals_in(s, "biz_a") == []
    steps = FA.dated_steps(s, "biz_b", dt.date(2026, 12, 28))
    assert [t.title for v in steps.values() for t in v] == ["Time audit"]       # the money task went to Money
    with pytest.raises(ValidationError):
        FA.set_goal_workspace(s, g[0].code, "biz_b")
    FA.set_goal_workspace(s, g[0].code, "biz_a", "Wrong business")
    assert FA.goals_in(s, "biz_b") == []
