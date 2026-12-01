"""PRN-*: principles - sealed core wording, retirement with a reason, daily rotation, per-domain picks."""
import datetime as dt

import pytest

from lifeos.errors import ValidationError
from lifeos.services import principles as P

T = dt.date(2026, 12, 1)


def test_prn01_core_principles_are_sealed(s):
    core = P.add(s, "Selective, not scattered.", T, why="Focus compounds.", tier="core")
    with pytest.raises(ValidationError):
        P.edit(s, core.id, text="Mostly selective.")
    P.edit(s, core.id, why="Focus compounds; scattered effort doesn't.")  # the why can deepen
    with pytest.raises(ValidationError):
        P.retire(s, core.id, "meh")  # core needs a real reason
    P.retire(s, core.id, "Replaced by a sharper version after a year of practice.")
    assert core.status == "retired" and P.active(s) == []
    with pytest.raises(ValidationError):
        P.add(s, "x", T)


def test_prn02_working_principles_are_tested_then_sealed(s):
    w = P.add(s, "Never negotiate from their anchor.", T, domain="negotiation")
    P.edit(s, w.id, text="Never negotiate from their anchor - re-anchor with evidence.")
    with pytest.raises(ValidationError):
        P.seal(s, w.id, T)  # needs a why first
    P.edit(s, w.id, why="Anchors pull outcomes toward them.")
    P.seal(s, w.id, T)
    assert w.tier == "core" and w.sealed_on == T
    with pytest.raises(ValidationError):
        P.add(s, "never negotiate from their anchor - re-anchor with evidence.", T)  # duplicate, any case
    with pytest.raises(ValidationError):
        P.add(s, "Something", T, domain="astrology")


def test_prn03_daily_rotation_is_stable_and_domain_aware(s):
    a = P.add(s, "Buy equipment only when the business can afford it.", T, domain="capital", why="x", tier="core")
    P.add(s, "Protect the time with my son.", T, domain="family", why="y", tier="core")
    P.add(s, "Pace, not hope.", T)
    assert P.of_the_day(s, T).id == P.of_the_day(s, T).id
    days = {P.of_the_day(s, T + dt.timedelta(d)).id for d in range(30)}
    assert len(days) == 3  # rotates through all of them
    assert P.of_the_day(s, T, "capital").id == a.id
    assert P.of_the_day(s, T, "studio").domain == "identity"  # falls back to identity principles


def test_prn04_lived_it_today_and_import(s):
    p = P.add(s, "Pace, not hope.", T)
    P.live(s, p.id, T)
    P.live(s, p.id, T)  # once per day
    assert P.lived_today(s, p.id, T) and P.lived_count(s, p.id) == 1
    out = P.import_text(s, "principles:\n  - {text: 'Pace, not hope.'}\n  - {text: 'Ask for what you want.', "
                           "domain: negotiation}\n", T)
    assert out == {"added": 1}
    with pytest.raises(ValidationError):
        P.import_text(s, "principles: [ {text: x", T)
