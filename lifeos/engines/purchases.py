"""Buy list (pure): everything you plan to buy, tiered like tasks, and where the money actually went.

Rules (deterministic; amounts are exact decimals, unknown prices stay unknown):
  - Every purchase has one category. Spending is counted on the day you paid, at what you actually paid.
  - Periods are calendar periods: day, week (Mon-Sun), month, quarter, year. Each is compared with the one before.
  - "Coming up" counts open purchases due in the period. A purchase with no price is counted, not guessed.
  - Monitoring flags work like continuous monitoring in risk management - each one says what's wrong and why:
      red    a Critical or High purchase is overdue
      amber  a Critical or High purchase has no price yet (you can't plan money for it)
      amber  a category went over its monthly budget
      amber  a purchase cost 20%+ more than expected
      info   what's due in the next 7 days, and how much of this month's spending wasn't on the list
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal("0")

# key -> (icon, name). Business names come from your workspace names (settings), so none are hard-coded here.
CATEGORIES: dict[str, tuple[str, str]] = {
    "taxes": ("🧾", "Taxes & government"),
    "debt": ("💳", "Debt payments"),
    "health": ("🩺", "Health (contacts, glasses, care)"),
    "family": ("👨‍👦", "Family"),
    "home": ("🏠", "Home & bills"),
    "transport": ("🚗", "Car & transport"),
    "work": ("💼", "Work & career"),
    "education": ("🎓", "Training & courses"),
    "biz_a": ("🏃", "Business A"),
    "biz_b": ("🌊", "Business B"),
    "personal": ("🧍", "Personal & clothes"),
    "fun": ("🎉", "Fun & gifts"),
    "other": ("📦", "Other"),
}
PERIODS = ("day", "week", "month", "quarter", "year")
TIER_ORDER = ("critical", "high", "moderate", "low")
SOON_DAYS = 7
OVER_ESTIMATE = Decimal("1.2")
NEEDS = {"critical", "high"}


@dataclass(frozen=True)
class Row:
    key: int
    title: str
    category: str
    tier: str                      # today's tier for open items; the tier on the day bought for bought ones
    status: str                    # open | bought | dropped
    price: Decimal | None = None
    paid: Decimal | None = None
    paid_on: dt.date | None = None
    due: dt.date | None = None
    planned: bool = True


@dataclass(frozen=True)
class Flag:
    level: str                     # red | amber | info
    text: str
    keys: tuple[int, ...] = ()


@dataclass
class Line:
    category: str
    spent: Decimal = ZERO
    bought: int = 0
    coming: Decimal = ZERO         # known prices of open purchases due in the period
    coming_count: int = 0
    unpriced: int = 0              # open purchases due in the period with no price
    budget: Decimal | None = None  # monthly budget scaled to the period; None = no budget set


@dataclass
class Report:
    period: str
    lo: dt.date
    hi: dt.date
    spent: Decimal = ZERO
    previous: Decimal = ZERO       # spent in the period before
    lines: list[Line] = field(default_factory=list)
    by_tier: dict[str, Decimal] = field(default_factory=dict)
    unplanned: Decimal = ZERO      # spent on things that weren't on the list
    estimated: Decimal = ZERO      # what the planned purchases bought here were expected to cost (where known)
    actual_vs: Decimal = ZERO      # what those same purchases actually cost
    bought: list[Row] = field(default_factory=list)


def bounds(period: str, anchor: dt.date) -> tuple[dt.date, dt.date]:
    if period == "day":
        return anchor, anchor
    if period == "week":
        lo = anchor - dt.timedelta(days=anchor.weekday())
        return lo, lo + dt.timedelta(days=6)
    if period == "month":
        lo = anchor.replace(day=1)
    elif period == "quarter":
        lo = anchor.replace(month=3 * ((anchor.month - 1) // 3) + 1, day=1)
    elif period == "year":
        lo = anchor.replace(month=1, day=1)
    else:
        raise ValueError(f"Period is one of {', '.join(PERIODS)}.")
    months = {"month": 1, "quarter": 3, "year": 12}[period]
    y, m = divmod(lo.month - 1 + months, 12)
    return lo, dt.date(lo.year + y, m + 1, 1) - dt.timedelta(days=1)


def previous(period: str, anchor: dt.date) -> tuple[dt.date, dt.date]:
    lo, _ = bounds(period, anchor)
    return bounds(period, lo - dt.timedelta(days=1))


def _scaled(budget: Decimal | None, period: str) -> Decimal | None:
    """Monthly budget for the period. Day and week have no fair share of a monthly budget, so none is shown."""
    if budget is None:
        return None
    return {"month": budget, "quarter": budget * 3, "year": budget * 12}.get(period)


def report(rows: list[Row], period: str, anchor: dt.date, budgets: dict[str, Decimal] | None = None) -> Report:
    budgets = budgets or {}
    lo, hi = bounds(period, anchor)
    plo, phi = previous(period, anchor)
    r = Report(period, lo, hi, by_tier={t: ZERO for t in TIER_ORDER})
    lines = {c: Line(c, budget=_scaled(budgets.get(c), period)) for c in CATEGORIES}
    for x in rows:
        line = lines.setdefault(x.category, Line(x.category))
        if x.status == "bought" and x.paid is not None and x.paid_on is not None:
            if lo <= x.paid_on <= hi:
                r.spent += x.paid
                line.spent += x.paid
                line.bought += 1
                r.by_tier[x.tier] = r.by_tier.get(x.tier, ZERO) + x.paid
                r.bought.append(x)
                if not x.planned:
                    r.unplanned += x.paid
                elif x.price is not None:
                    r.estimated += x.price
                    r.actual_vs += x.paid
            elif plo <= x.paid_on <= phi:
                r.previous += x.paid
        elif x.status == "open" and x.due is not None and lo <= x.due <= hi:
            line.coming_count += 1
            if x.price is None:
                line.unpriced += 1
            else:
                line.coming += x.price
    r.lines = [ln for ln in lines.values() if ln.spent or ln.coming_count or ln.budget is not None]
    r.lines.sort(key=lambda ln: (-ln.spent, -ln.coming, ln.category))
    r.bought.sort(key=lambda x: (x.paid_on, x.key))
    return r


def open_total(rows: list[Row]) -> tuple[Decimal, int]:
    """Known total of everything still to buy, and how many have no price yet."""
    known = sum((x.price for x in rows if x.status == "open" and x.price is not None), ZERO)
    return known, sum(1 for x in rows if x.status == "open" and x.price is None)


def flags(rows: list[Row], today: dt.date, budgets: dict[str, Decimal] | None = None) -> list[Flag]:
    budgets = budgets or {}
    out: list[Flag] = []
    open_ = [x for x in rows if x.status == "open"]
    late = [x for x in open_ if x.tier in NEEDS and x.due is not None and x.due < today]
    if late:
        out.append(Flag("red", f"{len(late)} Critical/High purchase(s) overdue: "
                               + ", ".join(f"{x.title} (due {x.due:%b %d})" for x in late[:4]),
                        tuple(x.key for x in late)))
    unpriced = [x for x in open_ if x.tier in NEEDS and x.price is None]
    if unpriced:
        out.append(Flag("amber", f"{len(unpriced)} Critical/High purchase(s) have no price - get a quote so the "
                                 "money can be planned: " + ", ".join(x.title for x in unpriced[:4]),
                        tuple(x.key for x in unpriced)))
    month = report(rows, "month", today, budgets)
    for ln in month.lines:
        if ln.budget is not None and ln.spent > ln.budget:
            out.append(Flag("amber", f"{CATEGORIES.get(ln.category, ('', ln.category))[1]} is over this month's "
                                     f"budget: ${ln.spent:,.2f} of ${ln.budget:,.2f}"))
    over = [x for x in rows if x.status == "bought" and x.planned and x.price and x.paid is not None
            and x.paid > x.price * OVER_ESTIMATE and x.paid_on and x.paid_on >= today - dt.timedelta(days=30)]
    if over:
        out.append(Flag("amber", "Cost 20%+ more than expected (last 30 days): "
                                 + ", ".join(f"{x.title} ${x.paid:,.2f} vs ${x.price:,.2f}" for x in over[:4]),
                        tuple(x.key for x in over)))
    soon = [x for x in open_ if x.due is not None and today <= x.due <= today + dt.timedelta(days=SOON_DAYS)]
    if soon:
        known = sum((x.price for x in soon if x.price is not None), ZERO)
        gap = sum(1 for x in soon if x.price is None)
        out.append(Flag("info", f"Due in the next {SOON_DAYS} days: {len(soon)} purchase(s), ${known:,.2f}"
                                + (f" + {gap} with no price" if gap else ""), tuple(x.key for x in soon)))
    if month.spent and month.unplanned:
        share = int(month.unplanned * 100 / month.spent)
        out.append(Flag("amber" if share >= 30 else "info",
                        f"{share}% of this month's spending (${month.unplanned:,.2f}) wasn't on the list"))
    return out
