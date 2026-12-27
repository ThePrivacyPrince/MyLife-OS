"""BUY-*: the buy list - tiered purchases, check-off with the real price, spending by category and period,
monitoring flags, the calendar file and the Week Builder."""
import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from lifeos.engines import purchases as E
from lifeos.enums import EventType
from lifeos.errors import ReasonRequired, ValidationError
from lifeos.models import TaskEvent
from lifeos.services import focus_areas as FA
from lifeos.services import money as M
from lifeos.services import purchases as PU
from lifeos.services import tasks as T
from lifeos.services import weekbuilder as WB

MON = dt.date(2027, 1, 4)        # a Monday; Thursday Jan 7 is the default payday


def _events(s, task_id):
    return list(s.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id)))


def test_buy01_add_keeps_unknown_price_unknown_and_tiers_like_a_task(s):
    p = PU.add(s, title="Contacts", category="health", today=MON, consequence="severe")
    assert p.price is None and p.planned
    assert FA.of_task(p.task) == "money" and FA.tier_of(s, p.task, MON).tier == "critical"
    q = PU.add(s, title="Life jackets", category="biz_b", price="240", today=MON, due=MON + dt.timedelta(days=20))
    assert q.price == D("240.00") and FA.of_task(q.task) == "biz_b"
    assert any("buy list: biz_b" in (e.to_value or "") for e in _events(s, q.task_id))
    with pytest.raises(ValidationError):
        PU.add(s, title="Thing", category="nope", today=MON)
    with pytest.raises(ValidationError):
        PU.add(s, title="Thing", category="other", price="-5", today=MON)


def test_buy02_check_off_records_what_it_cost_and_ignores_the_priority_gate(s):
    T.create_task(s, title="Something more important", pillar="FIN", priority=1)
    p = PU.add(s, title="Glasses", category="health", price="300", today=MON, consequence="major", priority=3)
    with pytest.raises(ValidationError):
        PU.bought(s, p.id, "280", today=MON, day=MON + dt.timedelta(days=1))   # can't pay in the future
    PU.bought(s, p.id, "280.50", today=MON)
    assert PU.status_of(p) == "bought" and p.paid == D("280.50") and p.paid_on == MON and p.paid_tier == "high"
    ev = _events(s, p.task_id)
    assert any(e.event_type == EventType.STATUS_CHANGE and e.to_value == "completed" for e in ev)
    assert any("paid=280.50" in (e.to_value or "") for e in ev)
    with pytest.raises(ValidationError):
        PU.bought(s, p.id, "1", today=MON)


def test_buy03_undo_needs_a_reason_and_keeps_the_history(s):
    p = PU.add(s, title="Shoes", category="personal", price="90", today=MON)
    PU.bought(s, p.id, "90", today=MON)
    with pytest.raises(ReasonRequired):
        PU.undo(s, p.id, "", today=MON)
    PU.undo(s, p.id, "Returned them", today=MON)
    assert PU.status_of(p) == "open" and p.paid is None
    assert any(e.from_value == "paid=90.00 on 2027-01-04" for e in _events(s, p.task_id))


def test_buy04_drop_a_want_counts_as_kept_but_a_need_does_not(s):
    want = PU.add(s, title="Speaker", category="fun", price="150", today=MON, consequence="none")
    need = PU.add(s, title="Tax balance", category="taxes", price="400", today=MON, consequence="severe")
    PU.drop(s, want.id, "Don't need it", today=MON)
    PU.drop(s, need.id, "Turned out to be a refund", today=MON)
    assert M.kept_total(s) == D("150.00")
    assert PU.status_of(want) == "dropped"


def test_buy05_periods_are_calendar_periods():
    d = dt.date(2027, 5, 19)
    assert E.bounds("day", d) == (d, d)
    assert E.bounds("week", d) == (dt.date(2027, 5, 17), dt.date(2027, 5, 23))
    assert E.bounds("month", d) == (dt.date(2027, 5, 1), dt.date(2027, 5, 31))
    assert E.bounds("quarter", d) == (dt.date(2027, 4, 1), dt.date(2027, 6, 30))
    assert E.bounds("year", d) == (dt.date(2027, 1, 1), dt.date(2027, 12, 31))
    assert E.previous("quarter", d) == (dt.date(2027, 1, 1), dt.date(2027, 3, 31))
    assert E.bounds("month", dt.date(2027, 12, 5))[1] == dt.date(2027, 12, 31)


def test_buy06_report_by_category_tier_and_period(s):
    feb = dt.date(2027, 2, 10)
    a = PU.add(s, title="Contacts", category="health", price="180", today=feb, consequence="severe")
    PU.bought(s, a.id, "175", today=feb)
    b = PU.add(s, title="Glasses", category="health", price="300", today=feb, gate=False)
    PU.bought(s, b.id, "300", today=feb, day=dt.date(2027, 1, 20))             # last month
    PU.log_unplanned(s, title="Takeout", amount="40", category="fun", today=feb)
    PU.add(s, title="Trailer tags", category="biz_b", price="120", today=feb, due=dt.date(2027, 2, 25))
    PU.add(s, title="Dock fee", category="biz_b", today=feb, due=dt.date(2027, 2, 26))
    PU.set_budget(s, "health", "150")
    r = PU.report(s, "month", feb, feb)
    assert r.spent == D("215.00") and r.previous == D("300.00") and r.unplanned == D("40.00")
    assert r.by_tier["critical"] == D("175.00")
    assert (r.estimated, r.actual_vs) == (D("180.00"), D("175.00"))
    health = next(x for x in r.lines if x.category == "health")
    assert health.spent == D("175.00") and health.budget == D("150")
    biz = next(x for x in r.lines if x.category == "biz_b")
    assert (biz.coming, biz.coming_count, biz.unpriced) == (D("120.00"), 2, 1)
    q = PU.report(s, "quarter", feb, feb)
    assert q.spent == D("515.00") and next(x for x in q.lines if x.category == "health").budget == D("450")
    assert next(x for x in PU.report(s, "week", feb, feb).lines if x.category == "health").budget is None
    with pytest.raises(ValidationError):
        PU.report(s, "decade", feb, feb)
    PU.set_budget(s, "health", "")
    assert PU.budgets(s) == {}


def test_buy07_monitoring_flags(s):
    late = PU.add(s, title="Registration", category="transport", price="90", today=MON, consequence="severe",
                  due=MON - dt.timedelta(days=3))
    PU.add(s, title="Insurance deposit", category="biz_b", today=MON, consequence="major")
    PU.add(s, title="Contacts", category="health", price="180", today=MON, due=MON + dt.timedelta(days=5))
    over = PU.add(s, title="Brake pads", category="transport", price="100", today=MON)
    PU.bought(s, over.id, "160", today=MON)
    PU.set_budget(s, "transport", "120")
    PU.log_unplanned(s, title="Gadget", amount="200", category="fun", today=MON)
    fl = {f.level + ":" + f.text.split(":")[0] for f in PU.flags(s, MON)}
    text = " | ".join(f.text for f in PU.flags(s, MON))
    assert any(f.level == "red" and late.id in f.keys for f in PU.flags(s, MON))
    assert "no price" in text and "Insurance deposit" in text
    assert "over this month's budget" in text and "Brake pads $160.00 vs $100.00" in text
    assert "Due in the next 7 days: 1 purchase(s), $180.00" in text
    assert any(x.startswith("amber:55% of this month") for x in fl)


def test_buy08_wants_over_50_wait_needs_do_not(s):
    want = PU.add(s, title="Headphones", category="fun", price="120", today=MON, consequence="minor")
    need = PU.add(s, title="Inhaler", category="health", price="120", today=MON, consequence="severe")
    cheap = PU.add(s, title="Socks", category="personal", price="20", today=MON, consequence="none")
    assert PU.wait_needed(s, want.id, MON) and PU.wait_needed(s, need.id, MON) is None
    assert PU.wait_needed(s, cheap.id, MON) is None


def test_buy09_calendar_file_has_open_dated_items_and_hides_work(s):
    PU.add(s, title="Contacts", category="health", price="180", today=MON, due=MON + dt.timedelta(days=3))
    PU.add(s, title="Undated", category="other", today=MON)
    PU.add(s, title="Client gift", category="work", price="50", today=MON, due=MON + dt.timedelta(days=4))
    done = PU.add(s, title="Done already", category="other", price="5", today=MON, due=MON)
    PU.bought(s, done.id, "5", today=MON)
    ics = PU.export_ics(s, MON)
    assert ics.count("BEGIN:VEVENT") == 2 and "Contacts - about $180.00" in ics
    assert "Client gift" not in ics and "Work purchase" in ics and "Undated" not in ics
    assert f"UID:lifeos-buy-" in ics and "DTSTART;VALUE=DATE:20270107" in ics


def test_buy10_week_builder_puts_purchases_on_payday_with_the_price(s):
    p = PU.add(s, title="Contacts", category="health", price="180", today=MON, consequence="major",
               due=MON + dt.timedelta(days=5))
    PU.add(s, title="Dock quote", category="biz_b", today=MON, consequence="minor")     # no price: no payday pull
    plan = WB.build_week(s, MON, MON)
    rows = {r.task_id: r for r in WB.items(s, plan.id) if r.task_id}
    line = rows[p.task_id]
    assert line.title == "🛒 Contacts (~$180)" and line.day == dt.date(2027, 1, 7)
    assert "on payday" in line.reason


def test_buy11_categories_use_your_workspace_names_and_edits_are_logged(s):
    FA.rename(s, "biz_b", name="Boats Co", icon="🚤")
    assert PU.categories(s)["biz_b"] == "🚤 Boats Co"
    p = PU.add(s, title="Trailer", category="other", today=MON)
    PU.edit(s, p.id, price="900", category="biz_b")
    assert p.price == D("900.00") and p.category == "biz_b"
    ev = [e.to_value for e in _events(s, p.task_id)]
    assert "price=900.00" in ev and "category=biz_b" in ev
    with pytest.raises(ValidationError):
        PU.edit(s, p.id, price="900")


def test_buy12_plan_files_load_purchases_in_order(s):
    from lifeos.services.plan_import import import_plan
    out = import_plan(s, {"plan": "Buys", "tasks": [{"title": "Get a dock quote", "pillar": "FIN", "key": "quote"}],
                          "purchases": [{"title": "Dock deposit", "category": "biz_b", "after": "quote",
                                         "consequence": "major", "due": "2027-03-01"},
                                        {"title": "Contacts", "category": "health", "price": 180}]}, MON)
    assert out["summary"]["purchases"] == 2
    rows = {r.title: r for r in PU.rows(s, MON)}
    assert rows["Dock deposit"].price is None and rows["Contacts"].price == D("180.00")
    dep = PU.get(s, rows["Dock deposit"].key).task.prerequisites[0]
    assert dep.depends_on.title == "Get a dock quote"
