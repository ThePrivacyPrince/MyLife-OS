"""KEEP-*: payday autopilot, waiting rules, the weekly money meeting, habits and Vault levels."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.errors import ValidationError
from lifeos.services import capital as CP
from lifeos.services import decisions as DL
from lifeos.services import keep as K
from lifeos.services import money as M

THU = dt.date(2026, 12, 10)  # a Thursday


def test_keep01_split_is_exact_and_configurable(s):
    assert K.split_plan(s, 800) == {"vault": D(480), "essentials": D(160), "obligations": D(120), "fun": D(40)}
    p = K.split_plan(s, "777.77")
    assert sum(p.values()) == D("777.77") and p["fun"] == D("38.88")
    with pytest.raises(ValidationError):
        K.configure(s, split={"vault": 70, "essentials": 20, "obligations": 15, "fun": 5})
    K.configure(s, split={"vault": 50, "essentials": 30, "obligations": 15, "fun": 5}, payday=4)
    assert K.split_plan(s, 800)["vault"] == D(400) and K.settings(s)["payday"] == 4
    assert K.import_text(s, "payday: Thursday\nvault_goal: 25000\nincome_jobs:\n  - {source: RXO, job: Living + Vault}\n")["payday"] == 3


def test_keep02_payday_records_vault_obligation_and_income(s):
    debt = M.create_fund(s, name="Tickets", space="owed", target=2000, today=THU)
    with pytest.raises(ValidationError):
        K.record_payday(s, 800, THU)  # obligations need a destination
    done = K.record_payday(s, 800, THU, obligation_fund_id=debt.id)
    assert done == {"vault": D(480), "obligations": D(120), "income": D(800)}
    assert M.balance(K.vault(s)) == D(480) and M.paid(debt) == D(120)
    assert CP.income_entries(s)[0].amount == D(800)
    with pytest.raises(ValidationError):
        K.record_payday(s, 100, THU, vault_amount=90, obligation_amount=20, obligation_fund_id=debt.id)
    lv = K.vault_level(s)
    assert (lv.level, lv.max_level, lv.into_level) == (0, 25, D(480))
    K.record_payday(s, 1000, THU, obligation_amount=0, log_income=False)
    lv = K.vault_level(s)
    assert lv.level == 1 and lv.into_level == D(80) and lv.fraction == 0.08  # 480 + 600 (60% of 1000)


def test_keep03_waiting_rules(s):
    now = dt.datetime(2026, 12, 8, 21, 0)
    assert K.wait_for(40)[0] is None and K.wait_for(60)[1] == "24 hours"
    assert K.wait_for(150)[1] == "72 hours" and K.wait_for(990)[1] == "7 days"
    with pytest.raises(ValidationError):
        K.start_wait(s, "Snacks", 20, now)
    w = K.start_wait(s, "Mini fridge", 990, now)
    with pytest.raises(ValidationError):
        K.resolve_wait(s, w.id, "buy", now + dt.timedelta(days=2))
    K.resolve_wait(s, w.id, "skip", now + dt.timedelta(days=2))  # skipping is allowed any time
    assert M.kept_total(s) == D(990) and K.waiting(s) == []
    g = K.start_wait(s, "Meta glasses", 500, now)
    K.resolve_wait(s, g.id, "buy", now + dt.timedelta(hours=73))
    assert g.decision == "buy"


def test_keep04_money_meeting_and_savings_rate(s):
    debt = M.create_fund(s, name="Tickets", space="owed", target=2000, today=THU)
    K.record_payday(s, 800, THU, obligation_fund_id=debt.id)
    DL.log(s, "Takeout after the overnight", "away", dt.datetime(2026, 12, 9, 7), money_out=28)
    pre = K.meeting_prefill(s, THU)
    assert pre["earned"] == D(800) and pre["kept"] == D(480) and pre["wasted"] == D(28)
    with pytest.raises(ValidationError):
        K.hold_meeting(s, THU, earned=100, kept=480)
    K.hold_meeting(s, THU, earned=pre["earned"], kept=pre["kept"], wasted=28, wasted_on="Takeout")
    assert K.savings_rate(K.meetings(s)) == 0.6


def test_keep05_habits_and_streaks(s):
    with pytest.raises(ValidationError):
        K.tick(s, "vault", THU, True)  # automatic habits can't be ticked
    for i in range(3):
        K.tick(s, "nospend", THU - dt.timedelta(days=i), True)
    K.tick(s, "nospend", THU - dt.timedelta(days=3), False)
    assert K.streak(s, "nospend", THU) == 3
    assert K.habit_status(s, "nospend", THU + dt.timedelta(days=1)) is None
    assert K.streak(s, "nospend", THU + dt.timedelta(days=1)) == 3  # today not ticked yet - streak holds
    assert K.habit_status(s, "vault", THU) is None
    debt = M.create_fund(s, name="Tickets", space="owed", target=2000, today=THU)
    K.record_payday(s, 800, THU, obligation_fund_id=debt.id)
    assert K.habit_status(s, "vault", THU) is True and K.streak(s, "vault", THU) == 1
    assert K.habit_status(s, "nodebt", THU) is None  # month still open, nothing charged
    M.add_entry(s, debt.id, "charge", 30, note="New charge", today=THU)
    assert K.habit_status(s, "nodebt", THU) is False
    assert K.habit_status(s, "decisions", THU) is None
    DL.log(s, "Did outreach", "toward", dt.datetime(2026, 12, 10, 9))
    assert K.habit_status(s, "decisions", THU) is True


def test_keep06_no_free_streaks_before_you_started(s):
    assert K.streak(s, "nodebt", THU) == 0  # nothing recorded yet
    debt = M.create_fund(s, name="Tickets", space="owed", target=2000, today=THU)
    M.add_entry(s, debt.id, "payment", 50, day=dt.date(2026, 10, 5), today=THU)
    assert K.streak(s, "nodebt", THU) == 2  # Oct and Nov finished clean; Dec still open


def test_keep07_meeting_has_cash_and_debt_paid(s):
    debt = M.create_fund(s, name="Tickets", space="owed", target=2000, today=THU)
    K.record_payday(s, 800, THU, obligation_fund_id=debt.id)
    M.set_cash_on_hand(s, 1300, THU)
    pre = K.meeting_prefill(s, THU)
    assert pre["debt_paid"] == D(120) and pre["cash"] == D(1300)
    m = K.hold_meeting(s, THU, earned=800, kept=480, cash_available=pre["cash"], debt_paid=pre["debt_paid"])
    assert m.cash_available == D(1300) and m.debt_paid == D(120)
