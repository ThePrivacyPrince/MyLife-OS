"""FAM-*: parenting calendar math, append-only case records, action plan as P1 tasks, private import."""
import datetime as dt

import pytest

from lifeos.engines import family as E
from lifeos.errors import ValidationError
from lifeos.models import Task
from lifeos.services import family as F

T = dt.date(2026, 11, 29)
DEC = (dt.date(2026, 12, 1), dt.date(2026, 12, 31))


def test_fam01_parenting_time_stats_and_proposal_impact(s):
    n = F.set_range(s, *DEC, weekdays=[0, 1, 2], field="scheduled", who="me")       # Mon-Wed with me
    F.set_range(s, *DEC, weekdays=[3, 4, 5, 6], field="scheduled", who="other")
    assert n == 14
    F.set_day(s, dt.date(2026, 12, 1), actual="me")
    F.set_day(s, dt.date(2026, 12, 2), actual="other", note="Asked to swap - not made up yet")
    F.set_day(s, dt.date(2026, 12, 21), proposed="other", proposal_note="Trip request")  # a Monday of mine
    F.set_day(s, dt.date(2026, 12, 24), proposed="me", proposal_note="Christmas Eve")    # a Thursday of hers
    st = F.time_stats(s, *DEC)
    assert st.scheduled_days == 31 and st.scheduled_mine == 14 and round(st.scheduled_pct, 3) == 0.452
    assert st.actual_days == 2 and st.actual_pct == 0.5 and [d.day.day for d in st.deviations] == [2]
    assert st.proposal_change == 0.0 and len(st.proposal_days) == 2
    with pytest.raises(ValidationError):
        F.set_day(s, T, scheduled="grandma")


def test_fam02_chronology_and_comms_are_append_only_with_corrections(s):
    e = F.add_entry(s, "chronology", "Halfway exchange agreed", day=dt.date(2026, 11, 2), category="fact",
                    evidence_ref="03 Communications/2026-11-02 texts.png")
    with pytest.raises(ValidationError):
        F.update_entry(s, e.id, details="changed my mind")
    c = F.correct(s, e.id, "It was Nov 3, not Nov 2 - see screenshot timestamp", T)
    assert c.extra["corrects"] == e.id and e.details == ""
    with pytest.raises(ValidationError):
        F.add_entry(s, "comms", "Call about pickup")  # needs a date
    with pytest.raises(ValidationError):
        F.add_entry(s, "chronology", "x", day=T, category="rumor")


def test_fam03_issues_questions_provisions_have_status_flows(s):
    i = F.add_entry(s, "issue", "Unilateral schedule changes", extra={"risk": "Lost parenting time",
                                                                      "control": "Mutual written approval"})
    F.update_entry(s, i.id, status="in mediation")
    with pytest.raises(ValidationError):
        F.update_entry(s, i.id, status="won")
    p = F.add_entry(s, "provision", "Physical custody", extra={"preferred": "50/50", "fallback": "Equal-time alternative"})
    assert p.status == "draft"
    F.update_entry(s, p.id, status="proposed")
    q = F.add_entry(s, "question", "Can I request a temporary schedule before Dec 19?")
    F.update_entry(s, q.id, status="answered", details="Attorney: yes - ask for an expedited temporary order")
    assert q.status == "answered"


def test_fam04_action_plan_is_p1_tasks_on_today(s):
    a = F.add_action(s, "Call free legal help line", dt.date(2026, 11, 30), T, tier=1)
    b = F.add_action(s, "Draft proposed parenting plan", dt.date(2026, 12, 2), T, tier=2)
    ta = s.get(Task, a.extra["task_id"])
    assert ta.priority == 1 and ta.pillar_code == "REL" and ta.due_date == dt.date(2026, 11, 30)
    assert s.get(Task, b.extra["task_id"]).priority == 2
    assert not F.action_done(s, a)
    ta.status = "completed"
    assert F.action_done(s, a)
    assert [d for d, _ in F.next_dates(s, T)] == [dt.date(2026, 12, 2)]


def test_fam05_private_import_adds_and_never_duplicates(s):
    text = """
order_status: none
actions:
  - {title: Preserve relevant communications, due: 2026-11-29, tier: 1}
issues:
  - {title: No custody order, risk: Uncertain enforceability, control: Court-approved parenting arrangement}
questions:
  - {title: "Am I eligible for court-appointed counsel?"}
provisions:
  - {title: Christmas, preferred: Alternate Christmas Day annually, fallback: "Split the day, rotate yearly"}
evidences:
  - {title: Birth certificate, category: 01 Legal & parentage}
days:
  - {day: 2026-12-19, proposed: other, note: Proposed trip - dates to confirm}
"""
    out = F.import_text(s, text, T)
    assert out == {"actions": 1, "issues": 1, "questions": 1, "provisions": 1, "evidences": 1, "days": 1}
    assert F.import_text(s, text, T).get("actions") is None  # second import adds nothing new
    assert F.entries(s, "provision")[0].extra["preferred"].startswith("Alternate")
    with pytest.raises(ValidationError):
        F.import_text(s, "actions: [ {title: x", T)


def test_fam06_month_grid_sunday_first():
    g = E.month_grid(2026, 12)
    assert g[0][:2] == [None, None] and g[0][2] == dt.date(2026, 12, 1)  # Dec 1, 2026 is a Tuesday


# ---------------------------------------------------------------- GRC layer
from urllib.parse import urlparse  # noqa: E402

import yaml  # noqa: E402

OFFICIAL = {"www.nysenate.gov", "www.ecfr.gov", "www.nycourts.gov", "travel.state.gov"}


def test_fam07_framework_file_is_general_cited_and_official():
    data = yaml.safe_load(F.FRAMEWORK.read_text())
    keys = {f["key"] for f in data["factors"]}
    for a in data["authorities"]:
        assert a["citation"] and a["principle"] and a["type"] in ("statute", "regulation", "case")
        if a["type"] == "case":
            assert "url" not in a, "cases are cited, never linked to guessed URLs"
        else:
            assert urlparse(a["url"]).hostname in OFFICIAL
        assert set(a["factors"]) <= keys
    assert "$" not in F.FRAMEWORK.read_text()


def test_fam08_load_framework_links_laws_to_factors_and_is_idempotent(s):
    n = F.load_framework(s)
    assert n["factors"] == 12 and n["authorities"] == 13 and n["conduct"] == 7
    assert F.load_framework(s) == {"factors": 0, "authorities": 0, "conduct": 0}
    coop = next(f for f in F.entries(s, "factor") if f.extra["key"] == "cooperation")
    assert {a.extra["key"] for a in F.linked(s, coop.id, "authority")} == {"BRAIMAN", "BLISS"}
    assert all(not a.extra["verified"] for a in F.entries(s, "authority"))
    braiman = next(a for a in F.entries(s, "authority") if a.extra["key"] == "BRAIMAN")
    with pytest.raises(ValidationError):
        F.verify_authority(s, braiman.id, "", T)
    F.verify_authority(s, braiman.id, "Attorney consult Nov 30", T)
    assert braiman.extra["verified"] and braiman.extra["verified_by"].startswith("Attorney")
    with pytest.raises(ValidationError):
        F.add_authority(s, title="Some case", kind="case", citation="", principle="x")


def test_fam09_facts_link_to_evidence_factors_and_coverage_shows_gaps(s):
    F.load_framework(s)
    stab = next(f for f in F.entries(s, "factor") if f.extra["key"] == "stability")
    fact = F.add_entry(s, "chronology", "Overnights every Mon-Wed since September", day=dt.date(2026, 9, 1),
                       category="fact")
    claim = F.add_entry(s, "chronology", "Exchange time changed without notice", day=dt.date(2026, 11, 10),
                        category="claim")
    ev = F.add_entry(s, "evidence", "Calendar screenshots Sep-Nov", category="02 Parenting history")
    F.set_links(s, fact.id, "factor", [stab.id])
    assert {c["factor"].extra["key"]: c["status"] for c in F.factor_coverage(s)}["stability"] == "weak"
    F.set_links(s, fact.id, "evidence", [ev.id])
    cov = {c["factor"].extra["key"]: c for c in F.factor_coverage(s)}
    assert cov["stability"]["status"] == "supported" and cov["stability"]["laws"] >= 3
    g = F.gaps(s)
    assert any("Exchange time changed" in x and "claim" in x for x in g)
    assert any("Factor with no facts" in x for x in g)
    with pytest.raises(ValidationError):
        F.set_links(s, fact.id, "evidence", [stab.id])  # wrong kind
    F.set_links(s, fact.id, "evidence", [])
    assert not F.linked(s, fact.id, "evidence") and claim.id


def test_fam10_risks_scored_controls_linked_and_residual_ranking(s):
    assert E.risk_score(4, 5) == 20 and E.rating(20) == "critical" and E.rating(None) == "not rated"
    assert E.rating(E.risk_score(2, 2)) == "low"
    hi = F.add_risk(s, "Court finds conflict too high for joint custody", likelihood=4, impact=5)
    lo = F.add_risk(s, "Holiday dispute escalates", likelihood=3, impact=3)
    unr = F.add_risk(s, "Unknown risk")
    with pytest.raises(ValidationError):
        F.add_risk(s, "x", likelihood=7, impact=1)
    ctl = F.add_control(s, "Written, child-focused messages only", ctype="preventive", frequency="every message")
    F.link(s, hi.id, ctl.id)
    F.update_entry(s, ctl.id, status="operating")
    F.rate_risk(s, hi.id, likelihood=4, impact=5, residual_likelihood=2, residual_impact=5)
    assert F.risk_scores(hi) == (20, 10)
    assert [r.id for r in F.risk_register(s)] == [hi.id, lo.id, unr.id]
    g = F.gaps(s)
    assert any("not rated: Unknown risk" in x for x in g) and any("no control: Holiday" in x for x in g)
    assert E.heatmap([(4, 5), (4, 5), (None, 3)]) == {(4, 5): 2}


def test_fam11_weekly_conduct_check(s):
    F.load_framework(s)
    rules = F.entries(s, "conduct")
    with pytest.raises(ValidationError):
        F.attest(s, T, {rules[0].id: True})  # every rule answered
    res = {r.id: True for r in rules}
    res[rules[1].id] = False
    with pytest.raises(ValidationError):
        F.attest(s, T, res)  # a miss needs a note
    F.attest(s, T, res, note="Replied too fast on Thursday; waiting an hour next time")
    with pytest.raises(ValidationError):
        F.attest(s, T, res, note="again")  # one per week
    pct, n = F.compliance(s)
    assert n == 1 and round(pct, 3) == round(6 / 7, 3)


def test_fam12_import_risks_with_controls_factors_and_laws(s):
    text = """
load_framework: true
risks:
  - title: Court finds conflict too high for joint custody
    likelihood: 4
    impact: 5
    factors: [cooperation]
    laws: [BRAIMAN]
    controls: [Written child-focused communication, Propose mediation]
"""
    assert F.import_text(s, text, T)["risks"] == 1
    r = F.entries(s, "risk")[0]
    assert len(F.linked(s, r.id, "control")) == 2 and F.linked(s, r.id, "authority")[0].extra["key"] == "BRAIMAN"
    assert F.linked(s, r.id, "factor")[0].extra["key"] == "cooperation"
