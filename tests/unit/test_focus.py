"""FOC-*: one task a day, never miss twice, recovery days, the parking lot."""
import datetime as dt

import pytest

from lifeos.engines.rhythm import never_twice
from lifeos.errors import ValidationError
from lifeos.services import focus as F

MON = dt.date(2026, 12, 14)
SUN = dt.date(2026, 12, 20)


def test_foc01_never_miss_twice():
    assert never_twice([]).state == "no data"
    assert never_twice([True, False, True]).state == "on track"
    r = never_twice([True, True, False, None])
    assert (r.state, r.kept, r.counted, r.score) == ("one miss", 2, 3, "2 of 3")
    assert never_twice([True, False, None, False]).state == "missed twice"  # a recovery day doesn't break the run


def test_foc02_one_task_with_start_step_and_bad_day_version(s, mk):
    with pytest.raises(ValidationError, match="start step"):
        F.set_focus(s, MON, "AI risk assessment, part 1")
    t = mk(title="Draft AI risk assessment", pillar="BUS", priority=3)
    mk(title="Something urgent", pillar="FIN", priority=1, due_date=MON)  # a P1 is open: the gate would object
    F.set_focus(s, MON, "AI risk assessment, part 1", start_step="Open a blank doc, write 5 headings",
                done_when="System + top 5 risks drafted", task_id=t.id)
    with pytest.raises(ValidationError, match="bad-day"):
        F.finish(s, MON, "bad_day", MON)
    with pytest.raises(ValidationError):
        F.finish(s, MON + dt.timedelta(days=1), "done", MON)
    F.finish(s, MON, "done", MON)
    assert t.status == "completed"  # completed with the override reason on record
    s.expire(t, ["events"])
    assert any((e.reason or "").startswith("Chosen as the one task") for e in t.events)
    with pytest.raises(ValidationError, match="finished"):
        F.set_focus(s, MON, "Changed my mind", start_step="x")


def test_foc03_recovery_days_and_rhythm(s):
    for i, title in enumerate(["Mon", "Tue", "Wed", "Thu"]):
        F.set_focus(s, MON + dt.timedelta(days=i), title + " task", start_step="start", bad_day="20 min version")
    F.finish(s, MON, "done", MON)
    F.finish(s, MON + dt.timedelta(days=1), "bad_day", MON + dt.timedelta(days=1))  # still a win
    F.set_recovery(s, MON + dt.timedelta(days=2), True, "wrecked after overnight")
    r = F.focus_rhythm(s, MON + dt.timedelta(days=3))
    assert r.state == "on track" and r.score == "2 of 2"  # Wed was recovery, Thu still open
    r = F.focus_rhythm(s, MON + dt.timedelta(days=4))
    assert r.state == "one miss"  # Thu passed unfinished
    F.set_recovery(s, MON + dt.timedelta(days=2), False)
    assert F.focus_rhythm(s, MON + dt.timedelta(days=4)).state == "missed twice"


def test_foc04_parking_lot_only_decided_at_the_weekly_review(s):
    idea = F.park(s, "Sell RentalOS to marinas too", MON)
    with pytest.raises(ValidationError, match="weekly review"):
        F.decide(s, idea.id, "keep", MON + dt.timedelta(days=2))
    same = F.park(s, "Start a podcast", SUN)
    with pytest.raises(ValidationError, match="day it appears"):
        F.decide(s, same.id, "keep", SUN)
    F.decide(s, idea.id, "keep", SUN, pillar="BUS")
    assert idea.status == "kept" and idea.task_id is not None
    F.decide(s, same.id, "drop", SUN + dt.timedelta(days=1))  # Monday after a skipped Sunday is fine too
    assert same.status == "dropped" and F.parked(s) == []


def test_foc05_rhythm_replaces_reset_streaks(s):
    from lifeos.services import decisions as DL
    from lifeos.services import keep as K
    from tests.unit.test_mission import PLAN
    from lifeos.services import mission as MS
    # decisions: one bad day is a warning, not a reset; a recovery day in between doesn't count
    DL.log(s, "Outreach", "toward", dt.datetime(2026, 12, 14, 9))
    DL.log(s, "Doomscrolled", "away", dt.datetime(2026, 12, 15, 23))
    assert DL.rhythm(s, dt.date(2026, 12, 15)).state == "one miss"
    F.set_recovery(s, dt.date(2026, 12, 16), True)
    DL.log(s, "Skipped the gym", "away", dt.datetime(2026, 12, 17, 18))
    assert DL.rhythm(s, dt.date(2026, 12, 17)).state == "missed twice"
    # keep habits: unticked past days are unknown (skipped), not misses; recovery skipped
    K.tick(s, "nospend", dt.date(2026, 12, 14), True)
    K.tick(s, "nospend", dt.date(2026, 12, 15), False)
    r = K.habit_rhythm(s, "nospend", dt.date(2026, 12, 17))
    assert (r.state, r.score) == ("one miss", "1 of 2")
    # mission: a week with no check-in counts as missed; the current week stays open
    MS.import_text(s, PLAN)
    MS.save_week(s, dt.date(2026, 11, 30), {"lead:outreach": 10, "lead:athletes": 5}, dt.date(2026, 12, 6))
    assert MS.mission_rhythm(s, dt.date(2026, 12, 10)).state == "on track"
    assert MS.mission_rhythm(s, dt.date(2026, 12, 17)).state == "one miss"  # week of Dec 7: no check-in
