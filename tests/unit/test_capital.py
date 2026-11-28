"""CAP-*: capital plan - income forecast (Decimal), phases with carryover, bars filled by Money, gaps and checks."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.engines import capital as E
from lifeos.errors import ValidationError
from lifeos.services import capital as CP
from lifeos.services import debt_plan as DP
from lifeos.services import money as M

T = dt.date(2026, 11, 28)
SRC = [E.Source(1, "Weekly job", "weekly", dt.date(2026, 12, 4), D(80), rate=D(25), hours_first=D(30), hours=D(40),
                end_date=dt.date(2027, 5, 28)),
       E.Source(2, "Stipend part 1", "one_time", dt.date(2027, 1, 29), D(80), amount=D(2500)),
       E.Source(3, "Stipend part 2", "one_time", dt.date(2027, 3, 26), D(80), amount=D(2700))]


def test_cap01_weekly_and_monthly_forecast_math():
    pays = E.payments(SRC, dt.date(2026, 12, 1), dt.date(2027, 5, 31))
    assert len([p for p in pays if p.key == 1]) == 26
    assert sum(p.gross for p in pays if p.key == 1) == D(25750)
    assert sum(p.net for p in pays) == D("24760.00")
    w = E.weekly(SRC, D(600), dt.date(2026, 12, 4), dt.date(2027, 5, 28))
    assert w[0].cumulative == D("461.54") and w[-1].cumulative == D("21160.00")
    m = E.monthly(SRC, D(600), dt.date(2026, 12, 1), dt.date(2027, 5, 31))
    assert [r.savings for r in m] == [D(2400), D(5400), D(2600), D(4760), D(3400), D(2600)]


def test_cap02_phase_carryover_and_gaps():
    m = E.monthly(SRC, D(600), dt.date(2026, 12, 1), dt.date(2027, 9, 30))
    ph = E.phase_money([E.PhaseIn(1, dt.date(2026, 12, 1), dt.date(2027, 2, 28), D(10000)),
                        E.PhaseIn(2, dt.date(2027, 3, 1), dt.date(2027, 5, 31), D(8000)),
                        E.PhaseIn(3, dt.date(2027, 6, 1), dt.date(2027, 9, 30), D(10000)),
                        E.PhaseIn(9, None, None, D(500))], m)
    assert [x.carry_out for x in ph[:2]] == [D(400), D(3160)]
    assert ph[2].forecast == D(-2400)  # living costs continue after the paychecks stop
    assert ph[2].gap == D(9240) and len(ph) == 3


def test_cap03_bookings_needed_and_countdown():
    assert E.bookings_needed(D(6840), D(270), D(55), D(25)) == (62, D("111.38"))
    assert E.bookings_needed(D(0), D(270), D(55), D(25))[0] == 0
    assert E.countdown(dt.date(2026, 12, 1), dt.date(2027, 2, 28), T)[0] == "starts in 3 days"
    assert E.countdown(dt.date(2026, 12, 1), dt.date(2027, 2, 28), dt.date(2027, 2, 18))[0] == "10 days left"


def _plan(s):
    CP.set_living_monthly(s, 600)
    CP.add_source(s, name="Weekly job", kind="weekly", first_date=dt.date(2026, 12, 4), rate=25, hours_first=30,
                  hours=40, end_date=dt.date(2027, 5, 28))
    CP.add_source(s, name="Stipend part 1", kind="one_time", first_date=dt.date(2027, 1, 29), amount=2500)
    p1 = CP.add_phase(s, number=1, name="Accumulation", start=dt.date(2026, 12, 1), end=dt.date(2027, 2, 28))
    later = CP.add_phase(s, number=5, name="Later (discretionary)")
    return p1, later


def test_cap04_items_fill_from_money_funds(s):
    p1, later = _plan(s)
    ski = CP.add_item(s, p1.id, title="Jet ski #1", amount=5000, category="buy", due=dt.date(2027, 1, 29))
    owe = CP.add_item(s, p1.id, title="Pay back friend", amount=1500, category="debt")
    tickets = CP.add_item(s, p1.id, title="Tickets", amount=2000, category="debt")
    f = CP.create_fund_for(s, ski.id, T)
    assert f.space == "business" and f.target == D(5000) and f.deadline == dt.date(2027, 1, 29)
    d = CP.create_fund_for(s, owe.id, T)
    assert d.space == "owed" and d.kind == "debt"
    M.add_entry(s, f.id, "add", 1200, today=T)
    M.add_entry(s, d.id, "payment", 1500, today=T)
    with pytest.raises(ValidationError):
        CP.set_funded(s, ski.id, 100)  # linked items follow their fund
    CP.set_funded(s, tickets.id, 500)
    assert CP.item_progress(ski) == D(1200) and CP.item_progress(tickets) == D(500)
    assert CP.item_progress(owe) == D(1500)  # paid off -> full
    r = CP.report(s, T)
    v = r.phases[0]
    assert v.needs == D(8500) and v.done == D(3200) and v.complete == 1 and r.count == 3
    assert r.phases[1].money is None and r.phases[1].countdown.startswith("no dates")
    assert any("Jet ski #1" in m[1] for m in r.milestones)


def test_cap05_debts_outside_any_phase_are_called_out_and_phase_moves_need_reasons(s):
    p1, _ = _plan(s)
    rent = M.create_fund(s, name="Last rent payment", space="owed", target=3200, today=T)
    DP.set_profile(s, rent.id, debt_status="payment_plan")
    assert [f.name for f in CP.report(s, T).unplanned_debts] == ["Last rent payment"]
    it = CP.add_item(s, p1.id, title="Rent", amount=3200, category="debt", fund_id=rent.id)
    assert CP.report(s, T).unplanned_debts == []
    with pytest.raises(ValidationError):
        CP.update_phase(s, p1.id, end=dt.date(2027, 3, 15))
    CP.update_phase(s, p1.id, end=dt.date(2027, 3, 15), reason="Stipend came late")
    CP.update_item(s, it.id, amount=3000)
    assert it.amount == D(3000)


def test_cap06_forecast_vs_actual_income_and_validation(s):
    _plan(s)
    with pytest.raises(ValidationError):
        CP.log_income(s, 600, T + dt.timedelta(days=7), T)
    with pytest.raises(ValidationError):
        CP.add_source(s, name="Bad", kind="weekly", first_date=T)
    later = dt.date(2026, 12, 12)
    CP.log_income(s, 580, dt.date(2026, 12, 4), later)
    fc, act = CP.forecast_vs_actual(s, later)
    assert fc == D("1400.00") and act == D(580)  # Dec 4 ($600) + Dec 11 ($800) paydays
    assert CP.accelerate(s, T)[2][0] == D(300)


def test_cap07_import_plan_file(s, tmp_path):
    rent = M.create_fund(s, name="Last rent payment", space="owed", target=3200, today=T)
    f = tmp_path / "capital.yaml"
    f.write_text("""
living_monthly: 600
bookings: {avg_booking: 270, margin_pct: 55, tax_reserve_pct: 25}
income:
  - {name: Weekly job, kind: weekly, first_date: 2026-12-04, rate: 25, hours_first: 30, hours: 40, end_date: 2027-05-28, take_home_pct: 80}
  - {name: Stipend part 1, kind: one_time, first_date: 2027-01-29, amount: 2500}
phases:
  - number: 1
    name: Accumulation
    start: 2026-12-01
    end: 2027-02-28
    items:
      - {title: "Jet ski #1", amount: 5000, category: buy, due: 2027-01-29}
      - {title: Rent, amount: 3200, category: debt, fund: Last rent payment}
  - number: 5
    name: Later
    items:
      - {title: Glasses, amount: 500, category: want}
""")
    assert CP.import_plan(s, f, T) == {"phases": 2, "items": 3, "income": 2}
    r = CP.report(s, T)
    assert r.total == D(8700) and r.unplanned_debts == []
    assert CP.booking_assumptions(s) == (D(270), D(55), D(25))
    assert CP.import_plan(s, f, T)["items"] == 3 and len(CP.phases(s)) == 2  # re-import replaces, never duplicates
    assert rent.status == "active"


def test_cap08_deployment_order_funds_first_items_first(s):
    _plan(s)
    p3 = CP.add_phase(s, number=3, name="Summer", start=dt.date(2027, 6, 1), end=dt.date(2027, 9, 30))
    a = CP.add_item(s, p3.id, title="Ski #3", amount=5000)
    b = CP.add_item(s, p3.id, title="Truck", amount=12500)
    v = next(x for x in CP.report(s, T).phases if x.phase.id == p3.id)
    # Phase 1 has no items here, so its surplus carries into summer: ski #3 is covered first, the truck gets the rest
    order = CP.deployment(v)
    assert [i.id for i, _ in order] == [a.id, b.id]
    assert order[0][1] == 0 and D(0) < order[1][1] < D(12500)
    assert sum(x for _, x in order) == v.money.gap
    assert M.fmt(D(-2400)) == "-$2,400"


def test_cap09_missing_or_bad_plan_file_gives_a_clear_message(s, tmp_path):
    with pytest.raises(ValidationError, match="upload button"):
        CP.import_plan(s, tmp_path / "nope.yaml", T)
    with pytest.raises(ValidationError, match="quotes"):
        CP.import_plan_text(s, "phases:\n  - {title: Jet ski #1, amount: 5000\n", T)
    out = CP.import_plan_text(s, "phases:\n  - {number: 1, name: P1, items: [{title: 'Jet ski #1', amount: 5000}]}\n", T)
    assert out["items"] == 1
