"""Mission math (pure, Decimal for money): seasonal pace for earnings, floor/target/stretch lines,
KPI values from weekly check-ins, the lead-measure streak, and attention allocation."""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
CENT = Decimal("0.01")


def _c(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def week_start(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def plan_to_date(monthly: dict[int, Decimal], year: int, today: dt.date) -> Decimal:
    """Planned earnings by `today`: full months already passed + the elapsed share of this month."""
    if today.year < year:
        return ZERO
    total = ZERO
    for m, amt in monthly.items():
        if today.year > year or m < today.month:
            total += amt
        elif m == today.month:
            days = calendar.monthrange(year, m)[1]
            total += amt * Decimal(today.day) / Decimal(days)
    return _c(total)


@dataclass(frozen=True)
class Pace:
    actual: Decimal
    plan_to_date: Decimal          # the stretch path (the full blueprint)
    lines: dict                    # level -> expected by today (floor/target/stretch)
    status: str                    # above stretch | target-stretch | floor-target | below floor | not started
    projected: Decimal             # actual + the rest of the plan scaled to how you're tracking


def pace(actual: Decimal, monthly: dict[int, Decimal], year: int, today: dt.date, levels: dict[str, Decimal]) -> Pace:
    stretch_total = sum(monthly.values(), ZERO)
    ptd = plan_to_date(monthly, year, today)
    if stretch_total <= 0:
        return Pace(actual, ptd, {}, "not started", actual)
    lines = {k: _c(ptd * v / stretch_total) for k, v in levels.items()}
    if ptd == 0:
        status = "not started"
    elif actual >= lines.get("stretch", ptd):
        status = "above stretch"
    elif actual >= lines.get("target", ptd):
        status = "target-stretch"
    elif actual >= lines.get("floor", ptd):
        status = "floor-target"
    else:
        status = "below floor"
    ratio = (actual / ptd) if ptd > 0 else Decimal(1)
    projected = _c(actual + (stretch_total - ptd) * min(ratio, Decimal(2)))
    return Pace(actual, ptd, lines, status, projected)


def num(v) -> Decimal:
    if v in (None, ""):
        return ZERO
    return Decimal(str(v))


def kpi_value(kind: str, weeks: list[dict], field: str = "", num_field: str = "", den_field: str = ""):
    """sum: total over all weeks · latest: most recent non-empty value · ratio: sum(num)/sum(den)."""
    if kind == "sum":
        return sum((num(w.get(field)) for w in weeks), ZERO)
    if kind == "latest":
        for w in reversed(weeks):
            if w.get(field) not in (None, ""):
                return num(w[field])
        return None
    if kind == "ratio":
        d = sum((num(w.get(den_field)) for w in weeks), ZERO)
        return None if d == 0 else sum((num(w.get(num_field)) for w in weeks), ZERO) / d
    raise ValueError(kind)


def lead_week_hit(data: dict, leads: list[dict], day: dt.date, threshold: float = 0.8) -> bool | None:
    """A 'relentless' week: at least `threshold` of the active weekly lead targets done (in total)."""
    active = [l for l in leads if is_active(l, day)]
    target = sum(int(l["weekly"]) for l in active)
    if target == 0:
        return None
    done = sum(min(int(num(data.get(f"lead:{l['key']}"))), int(l["weekly"])) for l in active)
    return done >= threshold * target


def is_active(lead: dict, day: dt.date) -> bool:
    """Active at any point during the week (Mon-Sun) containing `day`."""
    lo, hi = lead.get("from"), lead.get("to")
    ws = week_start(day)
    return (lo is None or ws + dt.timedelta(days=6) >= lo) and (hi is None or ws <= hi)


def streak(weeks: dict[dt.date, dict], leads: list[dict], today: dt.date, start: dt.date) -> int:
    """Consecutive relentless weeks ending with the last finished week (this week counts once it's hit).
    A week with no check-in breaks the streak."""
    ws = week_start(today)
    n = 0
    cur = ws if ws in weeks and lead_week_hit(weeks[ws], leads, ws) else ws - dt.timedelta(days=7)
    while cur >= week_start(start):
        data = weeks.get(cur)
        if data is None or not lead_week_hit(data, leads, cur):
            break
        n += 1
        cur -= dt.timedelta(days=7)
    return n


def allocation(weeks: list[dict], leads: list[dict]) -> dict[str, float]:
    """Share of lead actions done per engine - where your effort actually went."""
    by: dict[str, int] = {}
    for w in weeks:
        for l in leads:
            by[l["engine"]] = by.get(l["engine"], 0) + int(num(w.get(f"lead:{l['key']}")))
    total = sum(by.values())
    return {k: v / total for k, v in by.items()} if total else {}
