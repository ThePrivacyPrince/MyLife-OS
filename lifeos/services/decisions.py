"""Decision log: catch yourself when your actions don't match your goals.

Log any decision - micro ('DoorDashed once for food') or major ('took the contract') - in one line and one tap:
toward, away or neutral. Optional: money in/out, minutes, and the better move the $200K version would have made.
Major decisions also record what you expect and a review date; later, the outcome and whether the decision was good
regardless of how it turned out (decision quality, not luck - Duke, Thinking in Bets).

Insights are counts of what you logged - alignment, money, when and where 'away' decisions happen. Nothing is
inferred about you that you didn't write down."""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.errors import NotFound, ValidationError
from lifeos.models import Decision, PlanEvent
from lifeos.services import money as M
from lifeos.services.principles import DOMAINS

DIRECTIONS = {"toward": "⬆️ Toward", "away": "⬇️ Away", "neutral": "➖ Neutral"}
PARTS = (("night", range(0, 5)), ("morning", range(5, 12)), ("afternoon", range(12, 17)), ("evening", range(17, 21)),
         ("late night", range(21, 24)))


def _log(s: Session, d: Decision, event: str, frm=None, to=None) -> None:
    s.add(PlanEvent(entity_type="decision", entity_code=f"D{d.id}", event_type=event,
                    from_value=None if frm is None else str(frm)[:200], to_value=None if to is None else str(to)[:200]))
    s.flush()


def _amt(v) -> Decimal | None:
    if v in (None, "", 0, "0"):
        return None
    a = M.money(v)
    return a if a > 0 else None


def log(s: Session, text: str, direction: str, at: dt.datetime, *, domain: str = "identity", money_in=None,
        money_out=None, minutes=None, better_move: str = "", kind: str = "micro", expected: str = "",
        review_on: dt.date | None = None) -> Decision:
    text = " ".join((text or "").split())
    if len(text) < 3:
        raise ValidationError("Write the decision in a few words.")
    if direction not in DIRECTIONS:
        raise ValidationError("Toward, away or neutral - be honest.")
    if domain not in DOMAINS:
        raise ValidationError("Unknown area.")
    if kind not in ("micro", "major"):
        raise ValidationError("Micro or major.")
    if kind == "major" and not (expected or "").strip():
        raise ValidationError("For a major decision, write what you expect to happen - you'll check it later.")
    mins = None if minutes in (None, "", 0) else int(minutes)
    if mins is not None and not 0 < mins <= 24 * 60:
        raise ValidationError("Minutes between 1 and 1440.")
    d = Decision(at=at.replace(microsecond=0), day=at.date(), text=text[:300], direction=direction, domain=domain,
                 kind=kind, money_in=_amt(money_in), money_out=_amt(money_out), minutes=mins,
                 better_move=(better_move or "").strip(), expected=(expected or "").strip(),
                 review_on=review_on if kind == "major" else None)
    s.add(d)
    s.flush()
    _log(s, d, "logged", to=f"{direction}: {d.text}")
    return d


def get(s: Session, did: int) -> Decision:
    d = s.get(Decision, did)
    if d is None:
        raise NotFound("Decision not found.")
    return d


def regrade(s: Session, did: int, direction: str, better_move: str | None = None) -> Decision:
    """The honest second look (e.g. at night). The first grade is kept for the record."""
    d = get(s, did)
    if direction not in DIRECTIONS:
        raise ValidationError("Toward, away or neutral.")
    if direction != d.direction:
        if d.regraded_from is None:
            d.regraded_from = d.direction
        _log(s, d, "regraded", frm=d.direction, to=direction)
        d.direction = direction
    if better_move is not None:
        d.better_move = better_move.strip()
    s.flush()
    return d


def review(s: Session, did: int, outcome: str, quality: str) -> Decision:
    """Major decisions: what happened, and was the DECISION good given what you knew (separate from luck)?"""
    d = get(s, did)
    if not (outcome or "").strip():
        raise ValidationError("What actually happened?")
    if quality not in ("good", "bad"):
        raise ValidationError("Was the decision good or bad given what you knew then?")
    d.outcome, d.quality = outcome.strip(), quality
    _log(s, d, "reviewed", to=quality)
    return d


def remove(s: Session, did: int) -> None:
    d = get(s, did)
    _log(s, d, "removed", frm=d.text)
    s.delete(d)
    s.flush()


def between(s: Session, lo: dt.date, hi: dt.date) -> list[Decision]:
    return list(s.scalars(select(Decision).where(Decision.day >= lo, Decision.day <= hi)
                          .order_by(Decision.at.desc(), Decision.id.desc())))


def due_reviews(s: Session, today: dt.date) -> list[Decision]:
    return list(s.scalars(select(Decision).where(Decision.kind == "major", Decision.review_on <= today,
                                                 Decision.quality.is_(None)).order_by(Decision.review_on)))


def part_of_day(t: dt.datetime) -> str:
    return next(name for name, hours in PARTS if t.hour in hours)


@dataclass
class Summary:
    total: int
    toward: int
    away: int
    neutral: int
    money_in: Decimal
    money_out: Decimal
    away_minutes: int
    away_by_part: Counter
    away_by_domain: Counter
    away_by_weekday: Counter

    @property
    def alignment(self) -> float | None:
        """Toward share of decisions that had a direction (neutral excluded)."""
        graded = self.toward + self.away
        return self.toward / graded if graded else None


def summarize(rows: list[Decision]) -> Summary:
    away = [d for d in rows if d.direction == "away"]
    return Summary(
        total=len(rows), toward=sum(d.direction == "toward" for d in rows), away=len(away),
        neutral=sum(d.direction == "neutral" for d in rows),
        money_in=sum((d.money_in or Decimal(0) for d in rows), Decimal(0)),
        money_out=sum((d.money_out or Decimal(0) for d in rows), Decimal(0)),
        away_minutes=sum(d.minutes or 0 for d in away),
        away_by_part=Counter(part_of_day(d.at) for d in away),
        away_by_domain=Counter(d.domain for d in away),
        away_by_weekday=Counter(d.at.strftime("%A") for d in away))


def toward_streak(s: Session, today: dt.date) -> int:
    """Days in a row (ending today, or yesterday if today has no log yet) where toward beat away."""
    rows = between(s, today - dt.timedelta(days=366), today)
    by_day: dict[dt.date, list] = {}
    for d in rows:
        by_day.setdefault(d.day, []).append(d)
    cur = today if today in by_day else today - dt.timedelta(days=1)
    n = 0
    while cur in by_day:
        sm = summarize(by_day[cur])
        if sm.toward <= sm.away:
            break
        n += 1
        cur -= dt.timedelta(days=1)
    return n


def rhythm(s: Session, today: dt.date):
    """Never miss twice on toward-days (toward beat away). Days with no log or a recovery day are skipped."""
    from lifeos.engines.rhythm import never_twice
    from lifeos.services import focus as FO
    lo = today - dt.timedelta(days=13)
    rows = between(s, lo, today)
    rest = FO.recovery_days(s, lo, today)
    out = []
    for i in range(14):
        d = lo + dt.timedelta(days=i)
        day_rows = [x for x in rows if x.day == d]
        if d in rest or not day_rows:
            out.append(None)
        else:
            sm = summarize(day_rows)
            out.append(sm.toward > sm.away if (sm.toward or sm.away) else None)
    return never_twice(out)
