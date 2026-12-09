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
