"""CAP-* (capacity & WIP limit), LEG-* (legacy), AUD-* (personal audit), CRO-* (governance partner)."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.engines import partner as PE
from lifeos.errors import ValidationError
from lifeos.services import audit as AU
from lifeos.services import capacity as CY
from lifeos.services import gate as GT
from lifeos.services import governance as GV
from lifeos.services import legacy as LG
from lifeos.services import money as M
from lifeos.services import partner as PA
from lifeos.services import planner_cal as PC
from lifeos.services import principles as PR
from lifeos.services import purchases as PU

TODAY = dt.date(2027, 3, 10)      # a Wednesday
NOON = dt.datetime(2027, 3, 10, 12)


def test_cap01_wip_limit_needs_a_swap_with_a_reason(s):
    a = CY.start(s, title="Jet ski season prep", today=TODAY, hours_week="5")
    CY.start(s, title="BOC onboarding", today=TODAY, hours_week="4")
    CY.start(s, title="Coaching offer", today=TODAY, hours_week="3")
    with pytest.raises(ValidationError, match="WIP limit"):
        CY.start(s, title="Podcast", today=TODAY)
    p = CY.start(s, title="Podcast", today=TODAY, replace_id=a.id, replace_reason="Off-season")
    assert a.status == "paused" and "Off-season" in a.history and len(CY.active(s)) == 3 and p.status == "active"
    with pytest.raises(ValidationError, match="pause or drop one first"):
        CY.set_status(s, a.id, "active", TODAY)
    with pytest.raises(ValidationError, match="Say why"):
        CY.set_status(s, p.id, "dropped", TODAY)
    CY.set_status(s, p.id, "dropped", TODAY, "No time")
    CY.set_status(s, a.id, "active", TODAY)
    assert {i.title for i in CY.active(s)} == {"Jet ski season prep", "BOC onboarding", "Coaching offer"}


def test_cap02_capacity_load_and_kri(s):
    assert CY.kri(s, TODAY).level == "unknown"          # not set - never assumed
    with pytest.raises(ValidationError):
        CY.set_cap(s, "0")
    CY.set_cap(s, "15")
    CY.start(s, title="A", today=TODAY, hours_week="6")
    assert CY.load(s, TODAY).left == D(9) and CY.kri(s, TODAY).level == "green"
    CY.start(s, title="B", today=TODAY, hours_week="7")
    assert CY.kri(s, TODAY).level == "amber"            # 13 of 15 h
    CY.start(s, title="C", today=TODAY, hours_week="4")
    assert CY.kri(s, TODAY).level == "red" and CY.load(s, TODAY).left == D(-2)
    assert "capacity" in {k.key for k in GV.kris(s, TODAY)}


def test_cap03_the_gate_holds_a_project_at_the_wip_limit(s):
    M.set_cash_on_hand(s, "12000", TODAY)
    GV.set_burn(s, "1500")
    for t in "ABC":
        CY.start(s, title=t, today=TODAY)
    g = GT.open_review(s, title="Start a podcast", kind="project", purpose="growth", emotion="calm", now=NOON,
                       hours_week="5", revenue=True)
    assert any("WIP limit" in b for b in GT.check(s, g.id, NOON).blockers)


def test_leg01_presence_provision_and_the_warning(s):
    assert LG.child_name(s) == "my son"
    LG.set_child_name(s, "J")
    assert LG.child_name(s) == "J"
    LG.add(s, kind="provision", title="529 deposit", day=TODAY, amount="100")
    b = LG.balance(s, TODAY)
    assert b.provision == D("100.00") and b.presence_hours == D(0) and "Article VII" in b.warning
    LG.add(s, kind="presence", title="Park, phones away", day=TODAY, minutes=90)
    PC.add_event(s, title="Dinner", day=TODAY - dt.timedelta(days=1), start_time=dt.time(18), end_time=dt.time(19),
                 kind="family")
    blk = GV.family_blocks(s, TODAY - dt.timedelta(days=1), TODAY - dt.timedelta(days=1))[0]
    GV.log_block(s, blk.day, GV._key(blk), "kept")
    b = LG.balance(s, TODAY)
    assert b.presence_hours == D("2.5") and b.blocks_kept == 1 and b.warning is None
    with pytest.raises(ValidationError):
        LG.add(s, kind="letter", title="On patience", day=TODAY)
    LG.add(s, kind="letter", title="On patience", day=TODAY, text="Restraint is power.")
    md = LG.letters_markdown(s)
    assert md.startswith("# Letters to J") and "Restraint is power." in md


def test_aud01_audit_verdicts_from_recorded_facts(s):
    M.set_cash_on_hand(s, "1000", TODAY)
    GV.set_burn(s, "1000")                    # red mode
    p = PU.add(s, title="Sneakers", category="fun", price="120", today=TODAY, consequence="none")
    PU.bought(s, p.id, "120", today=TODAY, override_reason="Wanted them")
    PR.add(s, "Build wealth before displaying it.", TODAY, tier="core", source="Constitution · Article VIII")
    rows = {f.article: f for f in AU.findings(s, "week", TODAY, TODAY)}
    assert len(rows) == 15
    assert rows["VIII"].verdict == "breached" and "Red mode" in rows["VIII"].evidence
    assert rows["XIV"].verdict == "no_data"   # LIFE OS can't see it - it asks you to reflect, never invents
    a = AU.run(s, "week", TODAY, TODAY, reflection="Bought on a bad day.")
    assert a.lo == dt.date(2027, 3, 8) and a.breached >= 1 and "Build wealth before displaying it." in a.report
    assert "## Reflection" in a.report and AU.history(s, "week")[0].id == a.id
    with pytest.raises(ValidationError):
        AU.run(s, "week", TODAY + dt.timedelta(days=14), TODAY)


def test_aud02_due_lists_last_week_and_last_month(s):
    assert AU.due(s, TODAY) == [("week", dt.date(2027, 3, 1)), ("month", dt.date(2027, 2, 1))]
    AU.run(s, "week", dt.date(2027, 3, 1), TODAY)
    assert AU.due(s, TODAY) == [("month", dt.date(2027, 2, 1))]


def test_cro01_bear_case_first_with_your_numbers():
    st = PE.State(mode="amber", runway_months=D("4.0"), burn=D(1500), active_initiatives=3, capacity_left=D(2))
    r = PE.review("I want to start a new business and buy a $4,500 jet ski, 6 hours a week", st)
    assert "project" in r.intents and r.amount == D(4500) and r.hours_week == D(6)
    assert "3.0 months of runway" in r.bear_case[0]
    assert any("limit 3" in b for b in r.bear_case) and any("2 h left" in b for b in r.bear_case)
    assert ("XIII" in {a for a, _ in r.articles}) and "Miami Gate" in r.next_step
    assert PE.amounts("$2k and $1,250.50") == [D(2000), D("1250.50")]


def test_cro02_detects_triggers_and_conflict():
    r = PE.review("I'm so pissed. I'm going to prove them wrong and text her tonight", PE.State())
    kinds = {k for k, _ in r.triggers}
    assert {"revenge", "anger"} <= kinds and "conflict" in r.intents
    assert {"IV", "XV"} <= {a for a, _ in r.articles} and "don't send it" in r.next_step
    assert PE.review("What should I cook tonight?", PE.State()).triggers == []


def test_cro03_partner_reads_state_and_brief_stays_honest(s):
    PR.add(s, "Never make permanent decisions based on temporary emotions.", TODAY, tier="core",
           source="Constitution · Article IV")
    r = PA.review(s, "Should I buy a $900 watch?", TODAY)
    assert "set your burn first" in r.bear_case[0]            # unknown runway stays unknown
    b = PA.brief(s, TODAY, "Should I buy a $900 watch?")
    assert "bear case FIRST" in b and "Runway: unknown" in b and "Article IV: Never make permanent" in b
    assert b.rstrip().endswith("Should I buy a $900 watch?")
