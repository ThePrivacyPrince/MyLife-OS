"""Capital plan math (pure, Decimal only): weekly income forecast, monthly capital, phase capital with
carryover, item progress, countdowns, the bookings it takes to close a gap, and the 'what if I saved more' table."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal(0)
WEEKS_PER_MONTH = Decimal(52) / Decimal(12)


def _c(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Source:
    key: int | str
    name: str
    kind: str                      # weekly | semimonthly | one_time
    first_date: dt.date
    take_home_pct: Decimal
    rate: Decimal | None = None
    hours_first: Decimal | None = None
    hours: Decimal | None = None
    end_date: dt.date | None = None
    amount: Decimal | None = None   # gross: the one-time payment, or each semimonthly paycheck
    pay_days: tuple[int, ...] = (1, 15)
    weekend: str = "before"        # semimonthly payday on a weekend: before (Friday) | after (Monday) | on


def shift_weekend(d: dt.date, rule: str) -> dt.date:
    """A payday that lands on a weekend: the Friday before, the Monday after, or that day."""
    if d.weekday() < 5 or rule == "on":
        return d
    if rule == "before":
        return d - dt.timedelta(days=d.weekday() - 4)
    return d + dt.timedelta(days=7 - d.weekday())


@dataclass(frozen=True)
class Payment:
    day: dt.date
    key: int | str
    gross: Decimal
    net: Decimal


def payments(sources: list[Source], lo: dt.date, hi: dt.date) -> list[Payment]:
    out: list[Payment] = []
    for src in sources:
        pct = src.take_home_pct / Decimal(100)
        if src.kind == "one_time":
            if src.amount is not None and lo <= src.first_date <= hi:
                out.append(Payment(src.first_date, src.key, src.amount, _c(src.amount * pct)))
            continue
        if src.kind == "semimonthly":
            if src.amount is None:
                continue
            last = min(hi, src.end_date or hi)
            y, m = src.first_date.year, src.first_date.month
            while dt.date(y, m, 1) <= last:
                nxt = dt.date(y + m // 12, m % 12 + 1, 1)
                for dom in src.pay_days:
                    d = shift_weekend(dt.date(y, m, min(dom, (nxt - dt.timedelta(days=1)).day)), src.weekend)
                    if src.first_date <= d <= last and d >= lo:
                        out.append(Payment(d, src.key, src.amount, _c(src.amount * pct)))
                y, m = nxt.year, nxt.month
            continue
        if src.rate is None or src.hours is None:
            continue
        d, first = src.first_date, True
        last = min(hi, src.end_date or hi)
        while d <= last:
            hrs = src.hours_first if first and src.hours_first is not None else src.hours
            gross = _c(src.rate * hrs)
            if d >= lo:
                out.append(Payment(d, src.key, gross, _c(gross * pct)))
            d += dt.timedelta(days=7)
            first = False
    return sorted(out, key=lambda p: (p.day, str(p.key)))


@dataclass(frozen=True)
class WeekRow:
    day: dt.date
    by_source: dict           # key -> net that week
    net: Decimal
    cumulative: Decimal       # after prorated living expenses


def weekly(sources: list[Source], living_monthly: Decimal, start: dt.date, end: dt.date) -> list[WeekRow]:
    """One row per week ending on the weekday of `start`; living costs prorated per week (monthly x 12 / 52)."""
    pays = payments(sources, start - dt.timedelta(days=6), end)
    living_week = living_monthly * Decimal(12) / Decimal(52)
    rows, cum, d = [], ZERO, start
    while d <= end:
        wk = [p for p in pays if d - dt.timedelta(days=6) <= p.day <= d]
        by = {}
        for p in wk:
            by[p.key] = by.get(p.key, ZERO) + p.net
        net = sum((p.net for p in wk), ZERO)
        cum += net - living_week
        rows.append(WeekRow(d, by, net, _c(cum)))
        d += dt.timedelta(days=7)
    return rows


@dataclass(frozen=True)
class MonthRow:
    month: dt.date            # first of the month
    net: Decimal
    savings: Decimal
    cumulative: Decimal


def months_between(lo: dt.date, hi: dt.date) -> list[dt.date]:
    out, d = [], lo.replace(day=1)
    while d <= hi:
        out.append(d)
        d = (d + dt.timedelta(days=32)).replace(day=1)
    return out


def monthly(sources: list[Source], living_monthly: Decimal, start: dt.date, end: dt.date) -> list[MonthRow]:
    pays = payments(sources, start, end)
    rows, cum = [], ZERO
    for m in months_between(start, end):
        net = sum((p.net for p in pays if p.day.year == m.year and p.day.month == m.month), ZERO)
        sav = net - living_monthly
        cum += sav
        rows.append(MonthRow(m, net, sav, cum))
    return rows


@dataclass(frozen=True)
class PhaseIn:
    key: int
    start: dt.date | None
    end: dt.date | None
    needs: Decimal


@dataclass(frozen=True)
class PhaseMoney:
    key: int
    forecast: Decimal         # savings forecast inside the phase window (by month)
    carry_in: Decimal
    available: Decimal
    needs: Decimal
    carry_out: Decimal        # negative = a gap to close

    @property
    def gap(self) -> Decimal:
        return max(ZERO, -self.carry_out)


def phase_money(phases: list[PhaseIn], month_rows: list[MonthRow]) -> list[PhaseMoney]:
    """Each dated phase gets the forecast savings of its months plus what the previous phase left over."""
    out, carry = [], ZERO
    for ph in phases:
        if ph.start is None or ph.end is None:
            continue
        fc = sum((r.savings for r in month_rows if ph.start.replace(day=1) <= r.month <= ph.end), ZERO)
        avail = fc + carry
        left = avail - ph.needs
        out.append(PhaseMoney(ph.key, fc, carry, avail, ph.needs, left))
        carry = max(ZERO, left)
    return out


def countdown(start: dt.date | None, end: dt.date | None, today: dt.date) -> tuple[str, float]:
    """(label, fraction of time elapsed)."""
    if not start or not end:
        return "no dates - after the plan", 0.0
    if today < start:
        return f"starts in {(start - today).days} days", 0.0
    if today > end:
        return "ended", 1.0
    span = max(1, (end - start).days)
    return f"{(end - today).days} days left", min(1.0, (today - start).days / span)


def bookings_needed(gap: Decimal, avg_booking: Decimal, margin_pct: Decimal, tax_reserve_pct: Decimal) -> tuple[int | None, Decimal]:
    """Paid bookings to close a gap from profit: booking x margin x (1 - tax reserve). Returns (count, profit each)."""
    per = _c(avg_booking * margin_pct / Decimal(100) * (Decimal(100) - tax_reserve_pct) / Decimal(100))
    if gap <= 0:
        return 0, per
    if per <= 0:
        return None, per
    return int((gap / per).to_integral_value(rounding=ROUND_CEILING)), per


def weeks_left(today: dt.date, until: dt.date) -> int:
    return max(0, (until - today).days // 7)
