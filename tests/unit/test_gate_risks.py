"""GATE-* (the Miami Gate), RISK-* (personal risk register) and CAPA-* (post-mortems)."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.engines import gate as GE
from lifeos.engines import risk as RE
from lifeos.enums import TaskStatus as S
from lifeos.errors import ValidationError
from lifeos.services import focus_areas as FA
from lifeos.services import gate as GT
from lifeos.services import governance as GV
from lifeos.services import money as M
from lifeos.services import purchases as PU
from lifeos.services import risks as RK
from lifeos.services import tasks as T

TODAY = dt.date(2027, 3, 10)
NOON = dt.datetime(2027, 3, 10, 12)
ANSWERS = {"worst_case": "Lose $300, runway drops a week", "opportunity_cost": "Delays the card payoff by 2 weeks",
           "infrastructure": "Cash yes, time yes", "ego_check": "Yes - I'd still want it"}


def _green(s):
    M.set_cash_on_hand(s, "12000", TODAY)
    GV.set_burn(s, "1500")


def test_gate01_what_goes_through_and_how_long_it_waits():
    assert GE.needs_gate(amount=D(250)) and not GE.needs_gate(amount=D(249))
    assert GE.needs_gate(monthly=D(50)) and GE.needs_gate(hours_week=D("3.5")) and not GE.needs_gate(hours_week=D(3))
    assert GE.window_hours("purchase", "calm", D(300))[0] == 24
    assert GE.window_hours("purchase", "excited", D(300))[0] == 72       # Article IV
    assert GE.window_hours("purchase", "calm", D(1000))[0] == 72
    assert GE.window_hours("capex", "calm", D(300))[0] == 72


def test_gate02_modes_decide_what_can_pass():
    assert GE.mode_allows("red", "need", False)[0] and not GE.mode_allows("red", "growth", True)[0]
    assert GE.mode_allows("amber", "growth", True)[0] and not GE.mode_allows("amber", "growth", False)[0]
    assert not GE.mode_allows("amber", "want", False)[0] and GE.mode_allows("green", "want", False)[0]
    assert not GE.mode_allows("unknown", "want", False)[0]


def test_gate03_no_approval_before_the_window_the_stress_test_and_integrity(s):
    _green(s)
    g = GT.open_review(s, title="Second jet ski", kind="capex", purpose="growth", emotion="excited", now=NOON,
                       amount="6500", revenue=True)
    assert g.wait_until == NOON + dt.timedelta(hours=72) and g.mode_at_open == "green"
    c = GT.check(s, g.id, NOON + dt.timedelta(hours=1))
    assert not c.can_approve and len(c.blockers) == 3              # window, stress test, integrity
    with pytest.raises(ValidationError, match="Not yet"):
        GT.decide(s, g.id, "approve", NOON + dt.timedelta(hours=80))
    GT.answer(s, g.id, integrity_ok=True, **ANSWERS)
    with pytest.raises(ValidationError, match="Restraint window"):
        GT.decide(s, g.id, "approve", NOON + dt.timedelta(hours=71))
    GT.decide(s, g.id, "approve", NOON + dt.timedelta(hours=72))
    assert g.status == "approved" and g.mode_at_decision == "green"
    with pytest.raises(ValidationError):
        GT.decide(s, g.id, "reject", NOON + dt.timedelta(hours=73), "changed my mind")


def test_gate04_red_mode_blocks_growth_even_after_the_window(s):
    M.set_cash_on_hand(s, "1000", TODAY)
    GV.set_burn(s, "1000")
    g = GT.open_review(s, title="Coaching course", kind="purchase", purpose="growth", emotion="calm", now=NOON,
                       amount="400", answers=ANSWERS)
    GT.answer(s, g.id, integrity_ok=True)
    with pytest.raises(ValidationError, match="Red mode"):
        GT.decide(s, g.id, "approve", NOON + dt.timedelta(days=2))
    with pytest.raises(ValidationError):
        GT.decide(s, g.id, "reject", NOON + dt.timedelta(days=2))   # needs a reason
    GT.decide(s, g.id, "reject", NOON + dt.timedelta(days=2), "Runway first")
    assert g.status == "rejected" and GT.open_reviews(s) == []


def test_gate05_big_buy_list_wants_go_through_the_gate(s):
    _green(s)
    p = PU.add(s, title="New TV", category="fun", price="600", today=TODAY, consequence="none", now=NOON)
    g = GT.for_purchase(s, p.id)
    assert g is not None and g.purpose == "want" and g.kind == "purchase"
    with pytest.raises(ValidationError, match="Miami Gate"):
        PU.bought(s, p.id, "600", today=TODAY)
    small = PU.add(s, title="Phone case", category="personal", price="30", today=TODAY, consequence="none")
    need = PU.add(s, title="Root canal", category="health", price="900", today=TODAY, consequence="severe")
    biz = PU.add(s, title="Trailer", category="biz_b", price="1800", today=TODAY, consequence="minor", now=NOON)
    assert GT.for_purchase(s, small.id) is None and GT.for_purchase(s, need.id) is None
    assert GT.for_purchase(s, biz.id).kind == "capex"
    GT.decide(s, g.id, "withdraw", NOON + dt.timedelta(hours=2), "Don't need it")
    assert PU.status_of(p) == "dropped" and M.kept_total(s) == D("600.00")   # a rejected want counts as kept


def test_gate06_approved_purchase_can_be_checked_off(s):
    _green(s)
    p = PU.add(s, title="Desk", category="home", price="300", today=TODAY, consequence="minor", now=NOON)
    g = GT.for_purchase(s, p.id)
    GT.answer(s, g.id, integrity_ok=True, **ANSWERS)
    GT.decide(s, g.id, "approve", NOON + dt.timedelta(hours=24))
    PU.bought(s, p.id, "290", today=TODAY + dt.timedelta(days=1))
    assert PU.status_of(p) == "bought"


def test_risk01_scores_ratings_and_residual_sanity(s):
    assert RE.score(4, 5) == 20 and RE.rating(20) == "red" and RE.rating(9) == "amber" and RE.rating(4) == "green"
    assert RE.rating(None) == "unknown"
    r = RK.add(s, title="Runway collapses after a job loss", domain="financial", today=TODAY, likelihood=3, impact=5,
               controls="6-month Vault; Red mode freezes spending", residual_likelihood=2, residual_impact=4, kri="runway")
    assert r.review_on == TODAY + dt.timedelta(days=90)
    with pytest.raises(ValidationError, match="can't be worse"):
        RK.add(s, title="Bad", domain="health", today=TODAY, likelihood=2, impact=2, residual_likelihood=3)
    with pytest.raises(ValidationError):
        RK.add(s, title="Bad", domain="nope", today=TODAY)
    with pytest.raises(ValidationError):
        RK.add(s, title="Bad", domain="health", today=TODAY, likelihood=7)
    RK.edit(s, r.id, reason="Vault reached 2 months", residual_likelihood=1)
    with pytest.raises(ValidationError):
        RK.edit(s, r.id, residual_likelihood=1)


def test_risk02_flags_review_due_and_early_warning(s):
    M.set_cash_on_hand(s, "1000", TODAY)
    GV.set_burn(s, "1000")                            # runway KRI red
    r = RK.add(s, title="Runway collapses", domain="financial", today=TODAY - dt.timedelta(days=100), likelihood=3,
               impact=5, kri="runway")
    f = RK.flags(s, TODAY)[r.id]
    assert any("review due" in x for x in f) and any("early warning firing" in x for x in f)
    assert "no controls written" in f and "residual not scored" in f
    RK.review(s, r.id, TODAY, "Checked")
    assert not any("review due" in x for x in RK.flags(s, TODAY)[r.id])
    RK.close(s, r.id, "Doesn't apply now")
    assert RK.register(s) == []


def test_risk03_import_skips_what_you_have(s):
    text = "risks:\n  - {title: Overextension, domain: time, likelihood: 4, impact: 4, kri: commitments}\n"
    assert RK.import_text(s, text, TODAY) == {"added": 1}
    assert RK.import_text(s, text, TODAY) == {"added": 0}
    with pytest.raises(ValidationError):
        RK.import_text(s, "risks:\n  - {domain: time}\n", TODAY)


def test_capa01_needs_facts_part_cause_upgrade_and_makes_a_task(s):
    with pytest.raises(ValidationError, match="root cause"):
        RK.open_capa(s, title="Impulse buy", incident="Bought shoes", mine="Didn't wait", root_cause="",
                     control_upgrade="x", today=TODAY)
    c = RK.open_capa(s, title="Impulse buy", incident="Bought $220 shoes after a bad day", mine="Skipped the wait",
                     root_cause="Acted on a temporary emotion", control_upgrade="Lower the waiting threshold to $40",
                     article="IV", today=TODAY)
    assert c.task.title.startswith("CAPA: Lower the waiting") and FA.of_task(c.task) == "gov"
    assert FA.tier_of(s, c.task, TODAY).tier == "high" and RK.capa_stage(c) == "open"
    with pytest.raises(ValidationError):
        RK.verify(s, c.id, TODAY, True, "fine")       # not implemented yet


def test_capa02_verify_after_30_days_or_reopen(s):
    c = RK.open_capa(s, title="Missed workouts", incident="0 sessions in 2 weeks", mine="Stayed up late",
                     root_cause="No protected time", control_upgrade="Block 3 workouts on the calendar", today=TODAY)
    T.transition(s, c.task_id, S.COMPLETED, today=TODAY, override_reason="test")
    assert RK.capa_stage(c) == "implemented"
    first_task = c.task_id
    RK.verify(s, c.id, TODAY + dt.timedelta(days=31), False, "Still skipping")
    assert c.task_id != first_task and RK.capa_stage(c) == "open"          # a new upgrade task
    T.transition(s, c.task_id, S.COMPLETED, today=TODAY, override_reason="test")
    RK.verify(s, c.id, TODAY + dt.timedelta(days=62), True, "12 sessions this month")
    assert RK.capa_stage(c) == "verified"
