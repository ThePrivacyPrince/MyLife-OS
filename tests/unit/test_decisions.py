"""DEC-*: decision log - one-line logging, honest regrades, major-decision reviews, alignment and patterns."""
import datetime as dt
from decimal import Decimal as D

import pytest

from lifeos.errors import ValidationError
from lifeos.services import decisions as DL

NOW = dt.datetime(2026, 12, 7, 13, 30)


def test_dec01_micro_decision_in_one_line(s):
    d = DL.log(s, "Hungry - did 1 DoorDash, made $16, spent it on food", "neutral", NOW, domain="money",
               money_in="16", money_out="16", minutes=40, better_move="3 more dashes, stack $50 toward Phase 1")
    assert d.day == NOW.date() and d.money_in == D(16) and d.minutes == 40
    with pytest.raises(ValidationError):
        DL.log(s, "x", "toward", NOW)
    with pytest.raises(ValidationError):
        DL.log(s, "Scrolled for an hour", "sideways", NOW)
    with pytest.raises(ValidationError):
        DL.log(s, "Took the contract", "toward", NOW, kind="major")  # needs an expectation
    with pytest.raises(ValidationError):
        DL.log(s, "Wasted the evening", "away", NOW, minutes=5000)


def test_dec02_regrade_keeps_the_first_grade(s):
    d = DL.log(s, "Watched a game instead of outreach", "neutral", NOW.replace(hour=20))
    DL.regrade(s, d.id, "away", better_move="10 outreach messages, then the game")
    DL.regrade(s, d.id, "neutral")
    assert d.direction == "neutral" and d.regraded_from == "neutral"
    DL.regrade(s, d.id, "away")
    assert d.regraded_from == "neutral" and d.better_move.startswith("10 outreach")


def test_dec03_major_decision_reviewed_on_quality_not_luck(s):
    d = DL.log(s, "Turned down the $26/hr job to chase $50/hr contracts", "toward", NOW, kind="major",
               domain="career", expected="A $50/hr contract by Jan 31", review_on=dt.date(2027, 1, 31))
    assert DL.due_reviews(s, dt.date(2027, 1, 30)) == [] and DL.due_reviews(s, dt.date(2027, 1, 31)) == [d]
    with pytest.raises(ValidationError):
        DL.review(s, d.id, "No contract yet", "lucky")
    DL.review(s, d.id, "No contract yet, but 2 interviews", "good")
    assert DL.due_reviews(s, dt.date(2027, 2, 1)) == []


def test_dec04_alignment_money_patterns_and_streak(s):
    day = NOW.date()
    DL.log(s, "Did outreach before work", "toward", NOW.replace(hour=7))
    DL.log(s, "Gym", "toward", NOW.replace(hour=18), domain="health")
    DL.log(s, "Ordered takeout", "away", NOW.replace(hour=22), domain="money", money_out="24", minutes=10)
    DL.log(s, "One dash for food", "neutral", NOW, money_in="16", money_out="16")
    sm = DL.summarize(DL.between(s, day, day))
    assert (sm.total, sm.toward, sm.away, sm.neutral) == (4, 2, 1, 1)
    assert sm.alignment == 2 / 3 and sm.money_in == D(16) and sm.money_out == D(40)
    assert sm.away_by_part["late night"] == 1 and sm.away_by_domain["money"] == 1 and sm.away_minutes == 10
    assert DL.toward_streak(s, day) == 1
    DL.log(s, "Skipped outreach", "away", dt.datetime(2026, 12, 6, 9))
    assert DL.toward_streak(s, day) == 1  # yesterday lost, so the streak is just today
    assert DL.toward_streak(s, day + dt.timedelta(days=1)) == 1  # nothing logged yet today -> counts from yesterday
    assert DL.summarize([]).alignment is None
