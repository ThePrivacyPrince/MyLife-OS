"""VEN-*: ventures and the improvement pipeline - evidence enforced at each stage, write-ups from your fields only."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.errors import ValidationError
from lifeos.services import ventures as V

T = dt.date(2026, 12, 9)


def _ventures(s):
    lnd = V.add_venture(s, "Legends Never Die training", kind="coaching", role="Founder and head coach")
    dbt = V.add_venture(s, "Don Bosco Track & Field", kind="coaching", role="Coach", parent_id=lnd.id)
    jet = V.add_venture(s, "Jet Life Jet Skis", kind="business", role="Owner")
    return lnd, dbt, jet


def test_ven01_ventures_two_levels(s):
    lnd, dbt, jet = _ventures(s)
    assert [v.name for v in V.ventures(s)] == ["Legends Never Die training", "Don Bosco Track & Field", "Jet Life Jet Skis"]
    assert V.label(s, dbt) == "Legends Never Die training › Don Bosco Track & Field"
    assert V.family(s, lnd.id) == [lnd.id, dbt.id]
    with pytest.raises(ValidationError):
        V.add_venture(s, "Sprint group", parent_id=dbt.id)  # max two levels
    with pytest.raises(ValidationError):
        V.add_venture(s, "jet life jet skis")


def test_ven02_pipeline_enforces_the_evidence_trail(s):
    _, _, jet = _ventures(s)
    i = V.spot(s, jet.id, "Cash and card payments reconciled by hand", T, pain="End of each day I match payments to bookings")
    with pytest.raises(ValidationError, match="cost"):
        V.advance(s, i.id, "measured", T)
    V.update(s, i.id, T, minutes_lost=90, risk="Missed or double-counted payments; no audit trail", impact=4, effort=2)
    V.advance(s, i.id, "measured", T)
    assert V.is_quick_win(i) and V.priority(i) == 2.0
    V.update(s, i.id, T, approach="control")
    V.update(s, i.id, T, fix="Daily reconciliation report from the booking export")
    with pytest.raises(ValidationError, match="control type"):
        V.advance(s, i.id, "designed", T)
    V.update(s, i.id, T, control_type="detective")
    V.advance(s, i.id, "designed", T)
    with pytest.raises(ValidationError, match="evidence"):
        V.advance(s, i.id, "built", T)
    V.update(s, i.id, T, evidence="jetlife-ops repo: reconcile.py + 2 weeks of reports", tools="Python, CSV export")
    V.advance(s, i.id, "built", T)
    with pytest.raises(ValidationError, match="before and after"):
        V.advance(s, i.id, "proven", T)
    with pytest.raises(ValidationError):
        V.send_to_story_bank(s, i.id, T)  # not proven yet
    V.update(s, i.id, T, before_metric="90 min/week by hand, 3 mismatches found late",
             after_metric="10 min/week, mismatches flagged same day", minutes_saved=80)
    V.advance(s, i.id, "proven", T)
    text = V.write_up(s, i)
    assert "detective control" in text and "90 min/week" in text and "Jet Life Jet Skis as Owner" in text
    story = V.send_to_story_bank(s, i.id, T)
    assert i.status == "documented" and "GRC" in story.skills and "detective controls" in story.skills
    assert V.send_to_story_bank(s, i.id, T).id == story.id  # updates, never duplicates


def test_ven03_stats_and_import(s):
    lnd, dbt, jet = _ventures(s)
    a = V.spot(s, dbt.id, "Meet entries typed into three places", T)
    V.update(s, a.id, T, minutes_lost=60, cost_monthly="0", impact=3, effort=3)
    b = V.spot(s, jet.id, "Waivers on paper", T)
    V.update(s, b.id, T, minutes_lost=30, cost_monthly="25", impact=5, effort=1)
    st = V.stats(V.improvements(s))
    assert st.total == 2 and st.quick_wins == 1 and st.minutes_lost_open == 90 and st.cost_open == D(25)
    assert [i.id for i in V.improvements(s)] == [b.id, a.id]  # quick win first
    assert len(V.improvements(s, V.family(s, lnd.id))) == 1
    out = V.import_text(s, """
ventures:
  - {name: RXO, kind: job, role: Logistics (overnights)}
  - name: Jet Life Jet Skis
    pain_points:
      - {title: Waivers on paper}
      - {title: Booking source not tracked, risk: "Can't tell which marketing works"}
""", T)
    assert out == {"ventures": 1, "pain_points": 1}


# ---------------------------------------------------------------- the GRC-engineering extension
def _grc(s):
    _, _, jet = _ventures(s)
    i = V.spot(s, jet.id, "Payments reconciled by hand", T, kind="grc", pain="Booking totals matched to cash by hand")
    V.update(s, i.id, T, minutes_lost=90, impact=4, effort=2, risk="Missed payments, no audit trail")
    return jet, i


def test_ven04_requirements_scale_with_initiative_type(s):
    jet, i = _grc(s)
    with pytest.raises(ValidationError, match="risk assessment"):
        V.advance(s, i.id, "measured", T)
    V.update(s, i.id, T, risk_category="financial", likelihood=4, risk_impact=4)
    V.advance(s, i.id, "measured", T)
    V.update(s, i.id, T, approach="control", fix="Daily reconciliation report", control_type="detective")
    miss = V.missing_for(i, "designed")
    assert any("root cause" in m for m in miss) and any("control owner" in m for m in miss)
    assert any("residual" in m for m in miss) and any("existing controls" in m for m in miss)
    V.update(s, i.id, T, root_cause="No single record links bookings to payments", existing_controls="None - memory",
             control_owner="Owner (me), operator in season", residual_likelihood=2, residual_impact=3)
    V.advance(s, i.id, "designed", T)
    V.update(s, i.id, T, evidence="reconcile.py + daily report")
    V.advance(s, i.id, "built", T)
    V.update(s, i.id, T, before_metric="90 min/wk", after_metric="10 min/wk")
    with pytest.raises(ValidationError, match="effectiveness"):
        V.advance(s, i.id, "proven", T)
    V.add_test(s, i.id, T, objective="Seeded mismatch is flagged", expected="Report shows 1 exception", kind="effectiveness",
               actual="1 exception flagged same day", result="pass")
    V.add_test(s, i.id, T, objective="Refunds handled", expected="Refund nets to zero", kind="technical",
               actual="Refund counted twice", result="fail")
    with pytest.raises(ValidationError, match="remediation"):
        V.advance(s, i.id, "proven", T)
    V.record_test(s, i.id, 1, T, actual="Refund counted twice", result="fail", remediation="Fixed sign on refunds, retest Fri")
    V.advance(s, i.id, "proven", T)
    with pytest.raises(ValidationError, match="monitoring"):
        V.advance(s, i.id, "documented", T)
    # a quick fix needs none of that
    q = V.spot(s, jet.id, "Better reminder text template", T)
    V.update(s, q.id, T, minutes_lost=10, impact=2, effort=1, approach="improve", fix="Template", evidence="Saved in drafts",
             before_metric="5 min each", after_metric="30 s each")
    for st_ in ("measured", "designed", "built", "proven"):
        V.advance(s, q.id, st_, T)


def test_ven05_governed_ventures_need_approval_and_protect_sharing(s):
    rxo = V.add_venture(s, "RXO", kind="job", role="Logistics")
    assert rxo.governed
    i = V.spot(s, rxo.id, "Dispatch tracker updated by hand", T, kind="engineering")
    assert (i.data_class, i.approval, i.sharing) == ("confidential", "pending", "anonymize")
    V.update(s, i.id, T, minutes_lost=60, impact=4, effort=3, root_cause="No validation on entry", approach="improve",
             fix="Validation rules + conditional formatting", evidence="Screenshots of the template (no real data)",
             technologies="Excel, Power Query", data_flow="Dispatch export -> validated sheet -> daily summary")
    for st_ in ("measured", "designed"):
        V.advance(s, i.id, st_, T)
    with pytest.raises(ValidationError, match="approval"):
        V.advance(s, i.id, "built", T)
    V.update(s, i.id, T, approval="approved")
    V.advance(s, i.id, "built", T)
    V.update(s, i.id, T, before_metric="60 min/day", after_metric="20 min/day")
    V.add_test(s, i.id, T, objective="Bad ZIP rejected", expected="Cell turns red", actual="Red", result="pass")
    V.advance(s, i.id, "proven", T)
    out = V.outputs(s, i)
    assert "RXO" not in out["case_study"] and "an employer" in out["case_study"]  # anonymized
    assert out["resume"].startswith("Redesigned") and "60 min/day to 20 min/day" in out["resume"]
    V.update(s, i.id, T, sharing="private")
    with pytest.raises(ValidationError, match="never share"):
        V.outputs(s, i)


def test_ven06_holds_never_fake_completion(s):
    _, i = _grc(s)
    with pytest.raises(ValidationError):
        V.set_hold(s, i.id, "blocked")  # needs a reason
    V.set_hold(s, i.id, "blocked", "Waiting on the booking platform export")
    with pytest.raises(ValidationError, match="reopen"):
        V.advance(s, i.id, "measured", T)
    assert i.status == "spotted"
    V.set_hold(s, i.id, "rejected", "Platform will add this natively")
    assert V.intel(s, V.improvements(s), T).opportunities == 0
    V.set_hold(s, i.id, None)
    assert i.hold is None and V.intel(s, V.improvements(s), T).opportunities == 1
    with pytest.raises(ValidationError, match="proposal"):
        V.outputs(s, i)  # never present a proposal as an accomplishment


def test_ven07_learning_needs_value_monitoring_and_library(s):
    _, i = _grc(s)
    V.add_need(s, i.id, "Power Query merges")
    V.add_need(s, i.id, "Python CSV basics", unit="SYS101-U1")
    assert [st_ for *_, st_ in V.all_needs(s)] == ["open", "learning"]
    V.update(s, i.id, T, units=["SYS101-U1"])
    assert [st_ for *_, st_ in V.all_needs(s)] == ["open", "applied"]
    V.update(s, i.id, T, minutes_saved=80, impl_cost="50", maint_cost_annual="20", costs_avoided_annual="300",
             value_basis="validated")
    v = V.value(i, hourly=D(25))
    assert v.annual_hours == D("69.3") and v.hours_value == D("1732.50")
    assert v.annual_net == D("2012.50") and v.first_year_net == D("1962.50")
    V.update(s, i.id, T, review_every=30)
    assert not V.review_due(i, T)  # not built yet
    i.status = "built"
    assert V.review_due(i, T + dt.timedelta(days=30))
    V.validate_now(s, i.id, "healthy", T + dt.timedelta(days=30), note="Ran with 3 seeded errors - all caught")
    assert not V.review_due(i, T + dt.timedelta(days=31)) and "seeded" in i.maintenance
    with pytest.raises(ValidationError, match="own"):
        V.add_solution(s, "Client's audit workpaper", "template", T, ownership="employer")
    sol = V.add_solution(s, "Daily reconciliation engine", "script", T, ownership="owned", source_id=i.id,
                         location="github.com/me/recon", tags="reconciliation, detective control")
    V.use_solution(s, i.id, sol.id)
    V.use_solution(s, i.id, sol.id)
    assert V.reuse_count(s, sol.id) == 1
    intel = V.intel(s, V.improvements(s), T)
    # no hourly rate set in Money, so time isn't priced: 300 avoided - 20 maintenance = 280 validated a year
    assert intel.reusable == 1 and intel.controls == 1 and intel.value_validated == D(280)
    assert intel.annual_hours == D("69.3") and intel.reviews_due == 0


def test_ven08_existing_ventures_can_be_marked_governed_by_reimport(s):
    V.add_venture(s, "RXO", kind="job", governed=False)
    V.import_text(s, "ventures:\n  - {name: RXO, kind: job, governed: true, role: Logistics}\n", T)
    v = V.ventures(s)[0]
    assert v.governed and v.role == "Logistics"


def test_ven09_reimport_matches_by_code_fills_blanks_never_overwrites(s):
    V.import_text(s, """
ventures:
  - name: RXO
    kind: job
    pain_points:
      - {code: RXO-001, title: "RXO-001 Dispatch tracker updated by hand", type: grc, risk: "Old risk text"}
""", T)
    i = V.improvements(s)[0]
    V.update(s, i.id, T, root_cause="My own finding")
    out = V.import_text(s, """
ventures:
  - name: RXO
    pain_points:
      - code: RXO-001
        title: "RXO-001 Dispatch report redesign"
        risk: "New risk text"
        root_cause: "Should not overwrite"
        existing_controls: "None known"
        learning_needs: [Power Query, Power Query]
        tests:
          - {objective: "Every route dispatched today appears", expected: "Row count matches the source", kind: technical}
solutions:
  - {title: Tiered escalation engine, kind: script, ownership: owned, location: governance-automation-suite}
""", T)
    assert out["pain_points"] == 0 and len(V.improvements(s)) == 1
    assert i.title == "RXO-001 Dispatch report redesign" and i.risk == "Old risk text"
    assert i.root_cause == "My own finding" and i.existing_controls == "None known"
    assert [n["need"] for n in i.learning_needs] == ["Power Query"] and len(i.tests) == 1
    assert [x.title for x in V.solutions(s)] == ["Tiered escalation engine"]
    V.import_text(s, "solutions:\n  - {title: Tiered escalation engine, kind: script, ownership: owned}\n", T)
    assert len(V.solutions(s)) == 1
