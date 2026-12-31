"""CAL-*: the calendar grid (lanes, hours) and the inbox."""
import datetime as dt

from lifeos.engines import calgrid as G
from lifeos.services import calendar_view as CV
from lifeos.services import planner_cal as PC
from lifeos.services import tasks as T

TODAY = dt.date(2027, 3, 10)


def test_cal01_overlaps_get_side_by_side_lanes():
    a, b, c, d = G.Slot(600, 660), G.Slot(630, 675), G.Slot(700, 720), G.Slot(450, 455)
    G.lay_out([a, b, c, d])
    assert (a.lane, b.lane, a.lanes, b.lanes) == (0, 1, 2, 2)
    assert (c.lane, c.lanes) == (0, 1) and d.end == 480            # short items get at least 30 minutes
    assert G.hour_range([a, b, c, d]) == (7, 18) and G.hour_range([]) == (8, 18)
    assert G.hour_range([G.Slot(1380, 1440)]) == (8, 24)


def test_cal02_days_place_blocks_and_tasks(s):
    PC.add_event(s, title="Run", day=TODAY, start_time=dt.time(9), end_time=dt.time(9, 45), kind="training")
    PC.add_event(s, title="Shift", day=TODAY, start_time=dt.time(22), end_time=dt.time(6), kind="work")
    T.create_task(s, title="Insurance", pillar="FIN", priority=1, due_date=TODAY)
    T.create_task(s, title="Old thing", pillar="FIN", priority=1, due_date=TODAY - dt.timedelta(days=3))
    cols, hours = CV.days(s, TODAY, 3, TODAY)
    assert [c.day for c in cols] == [TODAY, TODAY + dt.timedelta(days=1), TODAY + dt.timedelta(days=2)]
    run = next(i for i in cols[0].timed if i.title == "Run")
    assert (run.start, run.end, run.time) == (540, 585, "9:00")
    shift_next = next(i for i in cols[1].timed if i.title == "Shift")
    assert (shift_next.start, shift_next.end) == (0, 360)          # the overnight part lands on the next day
    titles = {i.title: i for i in cols[0].untimed}
    assert titles["Insurance"].late and titles["Old thing"].late and titles["Old thing"].time == "due Mar 07"
    assert hours == (0, 24)


def test_cal03_inbox_sections(s):
    T.create_task(s, title="Late", pillar="FIN", priority=2, due_date=TODAY - dt.timedelta(days=1))
    T.create_task(s, title="Now", pillar="FIN", priority=2, due_date=TODAY)
    T.create_task(s, title="Someday", pillar="FIN", priority=2)
    T.create_task(s, title="Later", pillar="FIN", priority=2, due_date=TODAY + dt.timedelta(days=5))
    box = CV.inbox(s, TODAY)
    assert [t.title for t in box["Overdue"]] == ["Late"] and [t.title for t in box["Today"]] == ["Now"]
    assert [t.title for t in box["Inbox"]] == ["Someday"]
