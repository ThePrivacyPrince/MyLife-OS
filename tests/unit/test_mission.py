"""MSN-*: the year mission - seasonal pace on floor/target/stretch, KPIs, the relentless streak, check-ins."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.engines import mission as E
from lifeos.errors import ValidationError
from lifeos.services import mission as MS
from lifeos.services import money as M

T = dt.date(2027, 3, 31)
PLAN = """
name: Test year
start: 2026-12-01
end: 2027-12-31
year: 2027
levels: {floor: 100000, target: 150000, stretch: 200000}
engines:
  pro: {title: Professional, allocation: 45, monthly: {1: 8000, 2: 8000, 3: 9000, 4: 10000, 5: 10000, 6: 10000, 7: 10000, 8: 10000, 9: 10000, 10: 10000, 11: 10000, 12: 10000}}
  jet: {title: Jet Life, allocation: 35, monthly: {6: 15000, 7: 20000, 8: 20000, 9: 5000}}
  train: {title: Training, allocation: 15, monthly: {1: 2000, 2: 2500, 3: 2500, 11: 1500, 12: 1500}}
  other: {title: Other, allocation: 5, monthly: {1: 2000, 3: 2160}}
kpis:
  - {title: Paid bookings, kind: sum, field: jet_bookings, target: 371, engine: jet}
  - {title: Training clients, kind: latest, field: train_clients, target: 20, by: 2027-02-28}
  - {title: Avg booking, kind: ratio, num: jet_revenue, den: jet_bookings, target: 270}
  - {title: Year-end reserve, kind: reserves, target: 30000, by: 2027-12-31}
leads:
  - {key: outreach, title: Recruiter / contract outreach, engine: pro, weekly: 10}
  - {key: athletes, title: Athlete sales conversations, engine: train, weekly: 5}
non_negotiables: [7+ hours sleep most nights, Every scheduled day with my son]
noise: [Researching properties]
milestones:
  - {due: 2027-01-31, title: Secure a 50/hr contract, engine: pro}
"""


def test_msn01_seasonal_pace_and_three_lines():
    monthly = {1: D(10000), 2: D(10000), 7: D(30000)}
    assert E.plan_to_date(monthly, 2027, dt.date(2026, 12, 15)) == 0
    assert E.plan_to_date(monthly, 2027, dt.date(2027, 2, 14)) == D("15000.00")  # Jan + half of Feb
    p = E.pace(D(9000), monthly, 2027, dt.date(2027, 2, 14), {"floor": D(25000), "target": D(37500), "stretch": D(50000)})
    assert p.lines == {"floor": D("7500.00"), "target": D("11250.00"), "stretch": D("15000.00")}
    assert p.status == "floor-target"
    assert p.projected == D("30000.00")  # 9000 + remaining 35000 x (9000/15000)


def test_msn02_kpis_streak_and_allocation():
    w = [{"jet_bookings": "10", "jet_revenue": "2700"}, {"jet_bookings": "5", "jet_revenue": "1200", "train_clients": "8"}]
    assert E.kpi_value("sum", w, "jet_bookings") == 15
    assert E.kpi_value("latest", w, "train_clients") == 8
    assert E.kpi_value("ratio", w, num_field="jet_revenue", den_field="jet_bookings") == 260
    leads = [{"key": "a", "engine": "pro", "weekly": 10}, {"key": "b", "engine": "train", "weekly": 5}]
    mon = dt.date(2027, 1, 4)
    weeks = {mon: {"lead:a": 10, "lead:b": 3}, mon + dt.timedelta(7): {"lead:a": 9, "lead:b": 4},
             mon + dt.timedelta(14): {"lead:a": 2}}
    assert E.lead_week_hit(weeks[mon], leads, mon) and not E.lead_week_hit(weeks[mon + dt.timedelta(14)], leads, mon)
    assert E.streak(weeks, leads, mon + dt.timedelta(22), mon) == 0       # last finished week (Jan 18) missed
    assert E.streak(weeks, leads, mon + dt.timedelta(8), mon) == 2        # this week already hit (13/15) + last week
    del weeks[mon + dt.timedelta(14)]
    assert E.streak(weeks, leads, mon + dt.timedelta(15), mon) == 2
    assert E.allocation(list(weeks.values()), leads) == {"pro": 19 / 26, "train": 7 / 26}


def test_msn03_import_validates(s):
    with pytest.raises(ValidationError):
        MS.import_text(s, PLAN.replace("allocation: 5,", "allocation: 9,"))
    assert MS.import_text(s, PLAN) == {"kpis": 4, "leads": 2, "milestones": 1}
    assert MS.import_text(s, PLAN)["milestones"] == 0
    with pytest.raises(ValidationError):
        MS.import_text(s, "name: x\n")


def test_msn04_check_ins_drive_the_scorecard(s):
    MS.import_text(s, PLAN)
    jan4 = dt.date(2027, 1, 4)
    with pytest.raises(ValidationError):
        MS.save_week(s, jan4 + dt.timedelta(days=1), {}, T)  # not a Monday
    with pytest.raises(ValidationError):
        MS.save_week(s, dt.date(2027, 4, 5), {}, T)  # future week
    with pytest.raises(ValidationError):
        MS.save_week(s, jan4, {"noise:0": True}, T)  # noise needs a note
    with pytest.raises(ValidationError):
        MS.save_week(s, jan4, {"nn:1": False}, T)  # a slipped non-negotiable needs a note
    MS.save_week(s, jan4, {"pro_income": "3000", "train_profit": "800", "lead:outreach": 10, "lead:athletes": 5,
                           "train_clients": 6, "nn:0": True, "nn:1": True}, T)
    MS.save_week(s, dt.date(2027, 3, 22), {"pro_income": "2500", "jet_bookings": 3, "jet_revenue": "810",
                                           "lead:outreach": 9, "lead:athletes": 4}, T)
    M.create_fund(s, name="Emergency", space="reserves", target=5000, today=T)
    f = M.funds_in(s, "reserves")[0]
    M.add_entry(s, f.id, "add", 1500, today=T)
    r = MS.report(s, T)
    assert r.pace.actual == D("6300.00") and r.pace.status == "below floor"
    assert r.engines["pro"][0] == D(5500)
    k = {x.title: x for x in r.kpis}
    assert k["Paid bookings"].value == 3 and k["Paid bookings"].status == "not yet"  # Jet Life season hasn't started
    assert k["Training clients"].value == 6 and k["Training clients"].status == "behind"  # past Feb 28, under 20
    assert k["Avg booking"].value == 270 and k["Avg booking"].status == "hit"
    assert k["Year-end reserve"].value == D(1500) and k["Year-end reserve"].status == "not yet"
    assert r.streak == 1 and r.nn_kept == (2, 2) and r.checkins == 2


def test_msn05_check_in_due(s):
    MS.import_text(s, PLAN)
    sun = dt.date(2026, 12, 6)
    assert MS.check_in_due(s, dt.date(2026, 11, 29)) is None       # before the mission starts
    assert MS.check_in_due(s, sun) == dt.date(2026, 11, 30)         # Sunday: check in for this week
    MS.save_week(s, dt.date(2026, 11, 30), {"lead:outreach": 3}, sun)
    assert MS.check_in_due(s, sun) is None
    assert MS.check_in_due(s, dt.date(2026, 12, 15)) == dt.date(2026, 12, 7)  # skipped last week -> overdue


def test_msn06_a_lead_starting_mid_week_counts_that_week():
    lead = {"key": "a", "engine": "pro", "weekly": 5, "from": dt.date(2026, 12, 1), "to": dt.date(2027, 4, 30)}
    assert E.is_active(lead, dt.date(2026, 11, 30))       # week of Mon Nov 30 includes Dec 1
    assert not E.is_active(lead, dt.date(2026, 11, 29))   # the week before doesn't
    assert E.is_active(lead, dt.date(2027, 5, 2)) and not E.is_active(lead, dt.date(2027, 5, 3))
