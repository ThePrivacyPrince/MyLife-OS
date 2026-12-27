"""GOV-*: the runway gauge and governance modes, KRIs, the daily check-in, protected family time, the health alert
and the Constitution."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.engines import governance as E
from lifeos.errors import ValidationError
from lifeos.services import capital as CP
from lifeos.services import focus_areas as FA
from lifeos.services import governance as GV
from lifeos.services import keep as K
from lifeos.services import money as M
from lifeos.services import planner_cal as PC
from lifeos.services import principles as PR
from lifeos.services import purchases as PU
from lifeos.services import tasks as T

TODAY = dt.date(2027, 3, 10)   # a Wednesday


def test_gov01_runway_and_mode_from_cash_and_burn(s):
    rw = GV.runway(s, TODAY)
    assert rw.months is None and rw.mode == "unknown"          # nothing known - nothing invented
    M.set_cash_on_hand(s, "5000", TODAY)
    assert GV.runway(s, TODAY).mode == "unknown"
    CP.set_living_monthly(s, "2500")
    rw = GV.runway(s, TODAY)
    assert (rw.months, rw.mode, rw.burn_source) == (D("2.0"), "red", "Capital living expenses")
    GV.set_burn(s, "1250")
    assert GV.runway(s, TODAY).months == D("4.0") and GV.current_mode(s, TODAY) == "amber"
    GV.set_burn(s, "800")
    assert GV.current_mode(s, TODAY) == "green"
    assert GV.runway(s, TODAY + dt.timedelta(days=15)).stale
    with pytest.raises(ValidationError):
        GV.set_burn(s, "0")


def test_gov02_kri_thresholds():
    assert E.kri_runway(D("6")).level == "green" and E.kri_runway(D("5.9")).level == "amber"
    assert E.kri_runway(D("2.9")).level == "red" and E.kri_runway(None).level == "unknown"
    assert [E.kri_savings(x).level for x in (0.25, 0.15, 0.05, None)] == ["green", "amber", "red", "unknown"]
    assert E.kri_sleep([D(7), D(8), D(7)]).level == "green" and E.kri_sleep([D(6), D(6), D("6.5")]).level == "amber"
    assert E.kri_sleep([D(5), D(6), D(5)]).level == "red" and E.kri_sleep([D(8)]).level == "unknown"
    assert [E.kri_commitments(n).level for n in (2, 5, 6)] == ["green", "amber", "red"]
    assert E.kri_creative(120, 200).level == "green" and E.kri_creative(30, 30).level == "amber"
    assert E.kri_creative(0, 0).level == "red" and E.kri_creative(None, None).level == "unknown"
    assert E.kri_family(["kept", "kept"], 2).level == "green"
    assert E.kri_family(["kept", "rescheduled"], 2).level == "amber"
    assert E.kri_family(["missed", "missed"], 3).level == "red" and E.kri_family([], 0).level == "unknown"
    assert E.kri_concentration({"Job": D(900), "Side": D(100)}).level == "amber"
    assert E.kri_concentration({"Job": D(950), "Side": D(50)}).level == "red"
    assert E.kri_concentration({"Job": D(600), "Side": D(400)}).level == "green"


def test_gov03_check_in_and_the_health_alert(s):
    for i, h in enumerate(("5.5", "5", "5.8")):
        GV.check_in(s, TODAY - dt.timedelta(days=2 - i), sleep=h, energy=2, stress=4, creative_minutes=0)
    assert GV.fatigue_alert(s, TODAY)
    GV.check_in(s, TODAY, sleep="7.5")                     # correcting today breaks the run of three
    assert not GV.fatigue_alert(s, TODAY)
    v = GV.check_in(s, TODAY, sleep="", energy=None)
    assert v.sleep_hours is None and v.energy is None      # blank stays unknown
    with pytest.raises(ValidationError):
        GV.check_in(s, TODAY, energy=9)
    with pytest.raises(ValidationError):
        GV.check_in(s, TODAY, sleep="30")


def test_gov04_health_alert_moves_nonessential_business_work(s):
    t = T.create_task(s, title="Redo the booking page", pillar="BUS", priority=3, scheduled_date=TODAY)
    FA.move_task(s, t.id, "biz_b")
    keep = T.create_task(s, title="Renew the insurance", pillar="BUS", priority=1, scheduled_date=TODAY)
    FA.move_task(s, keep.id, "biz_b")
    FA.set_consequence(s, keep.id, "severe")
    found = GV.nonessential_business(s, TODAY)
    assert [x.id for x in found] == [t.id]
    GV.defer_nonessential(s, TODAY, [t.id])
    assert t.scheduled_date == TODAY + dt.timedelta(days=3)
    assert "Health Infrastructure Alert" in T.history(s, t.id)[-1].reason


def test_gov05_protected_family_time_kri_and_violations(s):
    PC.add_event(s, title="Park with my son", day=TODAY - dt.timedelta(days=1), start_time=dt.time(16),
                 end_time=dt.time(18), kind="family")
    PC.add_event(s, title="Dinner", day=TODAY - dt.timedelta(days=3), start_time=dt.time(18),
                 end_time=dt.time(19), kind="family")
    assert GV.family_kri(s, TODAY).level == "green"            # nothing marked yet - not judged as missed
    b = GV.family_blocks(s, TODAY - dt.timedelta(days=1), TODAY - dt.timedelta(days=1))[0]
    with pytest.raises(ValidationError):
        GV.log_block(s, b.day, GV._key(b), "missed")           # a miss needs a note
    GV.log_block(s, b.day, GV._key(b), "missed", note="Late shift")
    assert GV.family_kri(s, TODAY).level == "amber"
    GV.log_block(s, b.day, GV._key(b), "kept", note="Made it after all")    # latest wins, history stays
    assert GV.family_kri(s, TODAY).level == "green"
    PC.add_event(s, title="Client call", day=TODAY - dt.timedelta(days=1), start_time=dt.time(17),
                 end_time=dt.time(17, 30), kind="work")
    v = GV.violations(s, TODAY - dt.timedelta(days=1), TODAY)
    assert len(v) == 1 and v[0][1].title == "Client call"


def test_gov06_kris_together_and_storm_forming(s):
    M.set_cash_on_hand(s, "1000", TODAY)
    GV.set_burn(s, "1000")                                     # 1 month: red
    for i in range(3):
        GV.check_in(s, TODAY - dt.timedelta(days=i), sleep="5", creative_minutes=0)
    ks = {k.key: k for k in GV.kris(s, TODAY)}
    assert ks["runway"].level == "red" and ks["sleep"].level == "red" and ks["creative"].level == "red"
    assert set(ks) == {"runway", "savings", "sleep", "family", "commitments", "creative", "income", "capacity"}
    assert GV.storm(s, TODAY)


def test_gov07_income_concentration_reads_recorded_income(s):
    job = CP.add_source(s, name="Day job", kind="one_time", first_date=TODAY, amount=1000)
    side = CP.add_source(s, name="Rentals", kind="one_time", first_date=TODAY, amount=100)
    CP.log_income(s, "3000", TODAY - dt.timedelta(days=10), TODAY, source_id=job.id)
    CP.log_income(s, "1000", TODAY - dt.timedelta(days=5), TODAY, source_id=side.id)
    CP.log_income(s, "9000", TODAY - dt.timedelta(days=200), TODAY, source_id=job.id)   # outside 90 days
    k = next(k for k in GV.kris(s, TODAY) if k.key == "income")
    assert k.level == "amber" and k.value == "75% from Day job"


def test_gov08_red_mode_freezes_wants_on_the_buy_list(s):
    M.set_cash_on_hand(s, "1000", TODAY)
    GV.set_burn(s, "1000")
    want = PU.add(s, title="Speaker", category="fun", price="150", today=TODAY, consequence="none")
    need = PU.add(s, title="Inhaler", category="health", price="40", today=TODAY, consequence="severe")
    assert PU.frozen(s, want.id, TODAY) and PU.frozen(s, need.id, TODAY) is None
    with pytest.raises(ValidationError, match="Red mode"):
        PU.bought(s, want.id, "150", today=TODAY)
    PU.bought(s, want.id, "150", today=TODAY, override_reason="Gift already promised")
    PU.bought(s, need.id, "40", today=TODAY)
    assert any(e.event_type == "gate_override" and e.reason == "Gift already promised"
               for e in T.history(s, want.task_id))


def test_gov09_constitution_maps_articles_to_controls(s):
    PR.add(s, "Never make permanent decisions based on temporary emotions.", TODAY, tier="core",
           source="Constitution · Article IV")
    arts = {a.roman: a for a in GV.constitution(s, TODAY)}
    assert len(arts) == 15 and arts["IV"].text.startswith("Never make permanent")
    assert arts["I"].text is None                              # not loaded yet - shown as missing, not invented
    assert ("Protected family blocks", "unknown") in arts["VII"].controls
    assert E.article_number("Constitution · Article XII") == "XII" and E.article_number("book") is None
