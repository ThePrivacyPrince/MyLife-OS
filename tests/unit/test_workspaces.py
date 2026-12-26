"""WSP-*: workspaces (one domain at a time), tiering (TPRM-style), lessons learned, pay schedule, salary forecast."""
import datetime as dt
from decimal import Decimal

import pytest

from lifeos.engines import capital as CE
from lifeos.engines import tiering as TR
from lifeos.engines import workspaces as WS
from lifeos.errors import ValidationError
from lifeos.models import Improvement, TaskDependency, Venture
from lifeos.services import focus_areas as FA
from lifeos.services import keep as K
from lifeos.services import lessons as LS
from lifeos.services import money as M
from lifeos.services import tasks as T

D = dt.date(2027, 1, 13)  # a Wednesday


# ---------------------------------------------------------------- workspaces
def test_wsp01_pillars_land_in_their_workspace_but_business_asks():
    assert WS.resolve(None, "FIN") == "money" and WS.resolve(None, "EDU") == "training"
    assert WS.resolve(None, "BUS") is None              # more than one business: never guessed
    assert WS.resolve("biz_b", "BUS") == "biz_b"
    assert WS.resolve("nonsense", "REL") == "family"
    assert WS.owner_of("Deals") == "biz_b" and WS.owner_of("Today") == "today"
    assert WS.shows("work", "work") and not WS.shows("work", "biz_a")
    assert WS.shows("life", "biz_a") and WS.shows("today", None)
    assert all("Home" in w.pages for k, w in WS.WORKSPACES.items() if k != WS.HOME)


def test_wsp02_move_and_rename_are_audited_and_names_stay_in_the_db(s, mk):
    t = mk(title="Vendor tiering memo", pillar="BUS", priority=1)
    assert FA.of_task(t) is None
    FA.move_task(s, t.id, "work")
    assert FA.of_task(t) == "work"
    assert t.events[-1].to_value == "workspace=work"
    with pytest.raises(ValidationError, match="already"):
        FA.move_task(s, t.id, "work")
    with pytest.raises(ValidationError, match="Today"):
        FA.move_task(s, t.id, "today")
    assert FA.label(s, "work") == "💼 Work"
    FA.import_text(s, "workspaces:\n  work: {name: My Bank, icon: '🏦'}\n  biz_a: {name: My Brand}\n")
    assert FA.label(s, "work") == "🏦 My Bank" and FA.label(s, "biz_a") == "🏃 My Brand"
    with pytest.raises(ValidationError):
        FA.rename(s, "work", name="  ")


def test_wsp03_quick_add_lands_in_the_workspace_with_its_consequence(s):
    t = FA.add_task(s, "biz_b", title="Register the trailer", priority=2, consequence="severe", due_date=D)
    assert (t.pillar_code, FA.of_task(t), t.consequence) == ("BUS", "biz_b", "severe")
    m = FA.add_task(s, "money", title="Set up the Vault transfer", priority=1)
    assert FA.of_task(m) == "money" and m.workspace is None   # follows the FIN pillar, no extra move
    with pytest.raises(ValidationError):
        FA.add_task(s, "today", title="x")


# ---------------------------------------------------------------- tiering
def test_wsp04_rubric_is_deterministic_and_explains_itself():
    r = TR.tier(priority=2, consequence=None, due_date=None, today=D)
    assert r.tier == "moderate" and not r.consequence_set and "starts from priority P2" in r.rationale[0]
    r = TR.tier(priority=2, consequence="major", due_date=D + dt.timedelta(days=1), today=D)
    assert r.tier == "critical" and r.rationale[1] == "+1 due in 1 day(s)"
    r = TR.tier(priority=3, consequence="minor", due_date=D - dt.timedelta(days=3), today=D, blocks=2)
    assert r.tier == "critical" and "+1 overdue by 3 day(s)" in r.rationale and "+1 2 other task(s) wait on it" in r.rationale
    assert r.mismatch and "P3" in r.mismatch
    assert TR.tier(priority=1, consequence="none", due_date=None, today=D).mismatch.startswith("⚪ Low but P1")
    r = TR.tier(priority=1, consequence="severe", due_date=D, today=D)     # capped
    assert r.tier == "critical"
    # same inputs, same answer
    assert TR.tier(priority=2, consequence="major", due_date=None, today=D) == \
        TR.tier(priority=2, consequence="major", due_date=None, today=D)


def test_wsp05_override_needs_a_reason_and_quality_counts_it(s, mk):
    a = mk(title="File the tax extension", pillar="FIN", priority=3)
    b = mk(title="Clean the garage", pillar="ENV", priority=1)
    with pytest.raises(ValidationError, match="why"):
        FA.override_tier(s, a.id, "critical")
    FA.override_tier(s, a.id, "critical", "IRS penalty if missed")
    r = FA.tier_of(s, a, D)
    assert r.tier == "critical" and r.overridden and r.computed == "low" and "IRS penalty" in r.rationale[-1]
    assert a.events[-1].reason == "IRS penalty if missed"
    FA.set_consequence(s, b.id, "none")
    q = FA.quality(s, D)
    assert (q.total, q.consequence_set, q.overrides, q.mismatches) == (2, 1, 1, 2)
    FA.override_tier(s, a.id, None)
    assert a.tier_override is None and a.events[-1].reason.startswith("Override cleared")


def test_wsp06_board_bumps_what_others_wait_on(s, mk):
    first = mk(title="Get the vendor list", pillar="BUS", priority=3)
    then = mk(title="Tier the vendors", pillar="BUS", priority=3)
    s.add(TaskDependency(task_id=then.id, depends_on_id=first.id))
    s.flush()
    board = FA.board(s, [first, then], D)
    assert [t.title for t, _ in board["moderate"]] == ["Get the vendor list"]
    assert [t.title for t, _ in board["low"]] == ["Tier the vendors"]


# ---------------------------------------------------------------- lessons learned
def test_wsp07_close_an_engagement_keeps_its_lessons(s):
    v = Venture(name="Old Job", kind="job", role="Logistics", workspace="work")
    s.add(v)
    s.flush()
    from lifeos.services import ventures as VN
    VN.spot(s, v.id, "Dispatch report redesign", D)
    with pytest.raises(ValidationError, match="at least one lesson"):
        LS.close_engagement(s, v.id, D, "Overnights weren't sustainable.")
    LS.add(s, v.id, "pain", "Out-of-region routes on my screen caused attention fatigue", D, carry_forward=True)
    with pytest.raises(ValidationError):
        LS.add(s, v.id, "rant", "something", D)
    with pytest.raises(ValidationError, match="closeout"):
        LS.close_engagement(s, v.id, D, "bye")
    LS.close_engagement(s, v.id, D, "Overnights weren't sustainable; new contract starts.")
    assert not v.active and v.closed_on == D
    assert s.query(Improvement).one().hold == "deferred"
    assert FA.ventures_in(s, "work") == [] and FA.ventures_in(s, "work", include_closed=True) == [v]
    assert [r.text for r, _ in LS.playbook(s)] == ["Out-of-region routes on my screen caused attention fatigue"]
    with pytest.raises(ValidationError, match="already closed"):
        LS.close_engagement(s, v.id, D, "Again and again.")


def test_wsp08_lessons_import_is_private_and_idempotent(s):
    text = """
engagements:
  - engagement: Old Job
    kind: job
    workspace: work
    lessons:
      - {kind: pain, text: Overnight shifts drained me, carry_forward: true}
      - {kind: worked, text: Mapping the process before fixing it}
    close: {summary: Moved to a day contract that fits my goals.}
  - engagement: New Contract
    workspace: work
    lessons:
      - {kind: lesson, text: Ask for the data dictionary on day one}
"""
    out = LS.import_text(s, text, D)
    assert out == {"lessons": 3, "skipped": 0, "closed": ["Old Job"]}
    assert LS.import_text(s, text, D)["skipped"] == 3
    assert [v.name for v in FA.ventures_in(s, "work")] == ["New Contract"]


# ---------------------------------------------------------------- pay schedule (1st & 15th) and the split
def test_wsp09_paydays_on_the_1st_and_15th_move_off_weekends(s):
    K.configure(s, pay_days=[15, 1], split={"vault": 60, "essentials": 15, "obligations": 15, "fun": 10})
    days = K.paydays_between(s, dt.date(2027, 1, 1), dt.date(2027, 3, 31))
    # 2027: Jan 1 Fri, Jan 15 Fri, Feb 1 Mon, Feb 15 Mon, Mar 1 Mon, Mar 15 Mon
    assert days == [dt.date(2027, 1, 1), dt.date(2027, 1, 15), dt.date(2027, 2, 1), dt.date(2027, 2, 15),
                    dt.date(2027, 3, 1), dt.date(2027, 3, 15)]
    # May 1 2027 is a Saturday -> the Friday before (Apr 30)
    assert K.is_payday(s, dt.date(2027, 4, 30)) and not K.is_payday(s, dt.date(2027, 5, 1))
    K.configure(s, weekend="after")
    assert K.is_payday(s, dt.date(2027, 5, 3))
    assert K.pay_period(s, dt.date(2027, 1, 20)) == (dt.date(2027, 1, 15), dt.date(2027, 1, 31))
    assert K.schedule_text(s).startswith("1st & 15th")
    with pytest.raises(ValidationError):
        K.configure(s, pay_days=[0])
    K.configure(s, pay_days=[])
    assert K.is_payday(s, dt.date(2027, 1, 14))          # back to the weekly Thursday default


def test_wsp10_debt_free_rolls_obligations_into_the_vault(s):
    K.configure(s, split={"vault": 60, "essentials": 15, "obligations": 15, "fun": 10})
    p = K.split_plan(s, "3000")
    assert p == {"vault": Decimal("1800.00"), "essentials": Decimal("450.00"), "obligations": Decimal("450.00"),
                 "fun": Decimal("300.00")}
    K.configure(s, roll_obligations=True)
    assert K.split_plan(s, "3000")["obligations"] == Decimal("450.00")    # no debts recorded: unknown, nothing rolls
    f = M.create_fund(s, name="Tickets", space="owed", target="2000")
    assert K.split_plan(s, "3000")["obligations"] == Decimal("450.00")    # still owed
    M.add_entry(s, f.id, "payment", "2000", day=D, today=D)
    p = K.split_plan(s, "3000")
    assert p["vault"] == Decimal("2250.00") and p["obligations"] == 0      # paid off: Vault, not spending
    assert sum(p.values()) == Decimal("3000")


def test_wsp11_vault_habit_counts_per_pay_period(s):
    K.configure(s, pay_days=[1, 15])
    assert K.habit_status(s, "vault", dt.date(2027, 1, 20)) is None
    K.record_payday(s, "3000", dt.date(2027, 1, 15), obligation_amount="0", log_income=False)
    assert K.habit_status(s, "vault", dt.date(2027, 1, 20)) is True
    assert K.habit_status(s, "vault", dt.date(2027, 2, 3)) is None    # new period, nothing moved yet


# ---------------------------------------------------------------- salary forecast
def test_wsp12_semimonthly_salary_forecast():
    src = CE.Source("c", "Contract", "semimonthly", dt.date(2027, 1, 15), Decimal(72), amount=Decimal("4166.67"),
                    end_date=dt.date(2027, 3, 1), pay_days=(1, 15))
    pays = CE.payments([src], dt.date(2027, 1, 1), dt.date(2027, 12, 31))
    assert [p.day for p in pays] == [dt.date(2027, 1, 15), dt.date(2027, 2, 1), dt.date(2027, 2, 15), dt.date(2027, 3, 1)]
    assert pays[0].net == Decimal("3000.00")
    feb = CE.Source("f", "End of month", "semimonthly", dt.date(2027, 2, 1), Decimal(100), amount=Decimal(1),
                    pay_days=(15, 31), weekend="on")
    assert dt.date(2027, 2, 28) in [p.day for p in CE.payments([feb], dt.date(2027, 2, 1), dt.date(2027, 2, 28))]


def test_wsp13_salary_source_validation(s):
    from lifeos.services import capital as CP
    with pytest.raises(ValidationError, match="gross"):
        CP.add_source(s, name="Contract", kind="semimonthly", first_date=D)
    with pytest.raises(ValidationError, match="two days"):
        CP.add_source(s, name="Contract", kind="semimonthly", first_date=D, amount="4166.67", pay_days="1")
    src = CP.add_source(s, name="Contract", kind="semimonthly", first_date=D, amount="4166.67", pay_days="1st & 15th",
                        take_home_pct=72)
    assert src.pay_days == "1,15"


def test_wsp14_review_fixes(s):
    import datetime as dt
    from decimal import Decimal
    from lifeos.engines import capital as E
    from lifeos.errors import ValidationError
    from lifeos.services import keep as K, lessons as LS, money as M
    K.configure(s, split={"vault": 60, "essentials": 15, "obligations": 15, "fun": 10}, pay_days=[1, 15],
                roll_obligations=True)
    # no debts recorded: unknown, so nothing rolls
    assert K.debt_free(s) is None
    assert K.split_plan(s, "3000")["obligations"] == Decimal("450.00")
    M.create_fund(s, name="Tickets", space="owed", target="2000")
    assert K.debt_free(s) is False and K.split_plan(s, "3000")["obligations"] == Decimal("450.00")
    # the forecast applies Keep's weekend rule: Sat May 1 2027 -> Fri Apr 30
    src = E.Source(1, "Salary", "semimonthly", dt.date(2027, 4, 1), Decimal(72), amount=Decimal("4166.67"),
                   pay_days=(1, 15), weekend="before")
    days = [p.day for p in E.payments([src], dt.date(2027, 4, 1), dt.date(2027, 5, 31))]
    assert dt.date(2027, 4, 30) in days and dt.date(2027, 5, 1) not in days
    assert K.paydays_between(s, dt.date(2027, 4, 29), dt.date(2027, 5, 2)) == [dt.date(2027, 4, 30)]
    # a workspace typo in the lessons import is refused
    bad = "engagements:\n  - engagement: Old job\n    workspace: Work\n    lessons: []\n"
    import pytest
    with pytest.raises(ValidationError):
        LS.import_text(s, bad, dt.date(2026, 12, 26))
