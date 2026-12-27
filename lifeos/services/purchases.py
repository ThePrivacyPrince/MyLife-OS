"""Buy list: every purchase you plan, tiered like a task, checked off with what it really cost.

- Each purchase rides on a Task, so it gets a tier, a due date, a place in the Week Builder and an audit trail.
  Price, category and "bought it" changes are TaskEvents too.
- Checking one off records the amount and day you paid. It never moves money - LIFE OS tracks, you pay.
- Something you bought that wasn't on the list can be logged too, so the spending picture is complete.
- A price you don't know stays blank (None). It's counted as "no price", never guessed.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import purchases as E
from lifeos.engines import tiering as TR
from lifeos.enums import EventType, TaskStatus as S
from lifeos.errors import NotFound, ValidationError
from lifeos.models import Purchase, Task
from lifeos.services import focus_areas as FA
from lifeos.services import keep as K
from lifeos.services import money as M
from lifeos.services import tasks as T

# Where a purchase's task lives, by category. Anything not listed is a Money workspace item.
WORKSPACE_FOR = {"biz_a": "biz_a", "biz_b": "biz_b", "work": "work", "education": "training", "family": "family"}
DEFAULT_MINUTES = 15
BOUGHT_REASON = "Recording a purchase that already happened"


# ---------------------------------------------------------------- categories
def categories(s: Session) -> dict[str, str]:
    """key -> label. The business and work categories use your workspace names (kept out of Git)."""
    names = FA.names(s)
    out = {}
    for k, (icon, name) in E.CATEGORIES.items():
        if k in ("biz_a", "biz_b", "work"):
            out[k] = f"{names[k]['icon']} {names[k]['name']}"
        else:
            out[k] = f"{icon} {name}"
    return out


def _category(c: str) -> str:
    if c not in E.CATEGORIES:
        raise ValidationError(f"Pick a category ({', '.join(E.CATEGORIES)}).")
    return c


def _price(value) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return M.money(value)


# ---------------------------------------------------------------- reading
def get(s: Session, pid: int) -> Purchase:
    p = s.get(Purchase, pid)
    if p is None:
        raise NotFound(f"Purchase {pid} not found.")
    return p


def of_task(s: Session, task_id: int) -> Purchase | None:
    return s.scalar(select(Purchase).where(Purchase.task_id == task_id))


def by_task(s: Session) -> dict[int, Purchase]:
    return {p.task_id: p for p in s.scalars(select(Purchase))}


def status_of(p: Purchase) -> str:
    if p.task.status == S.COMPLETED and p.paid is not None:
        return "bought"
    if p.task.status in (S.CANCELLED, S.COMPLETED):
        return "dropped"
    return "open"                    # open, or missed - a missed purchase still has to be bought


def rows(s: Session, today: dt.date) -> list[E.Row]:
    blocks = FA._blocks(s)
    out = []
    for p in s.scalars(select(Purchase).order_by(Purchase.id)):
        st = status_of(p)
        tier = p.paid_tier if st == "bought" and p.paid_tier else FA.tier_of(s, p.task, today, blocks).tier
        out.append(E.Row(p.id, p.task.title, p.category, tier, st, p.price, p.paid, p.paid_on,
                         p.task.due_date, p.planned))
    return out


def open_list(s: Session, today: dt.date) -> dict[str, list[tuple[Purchase, TR.Tiered]]]:
    """Open purchases sorted into the four tiers; inside a tier, earliest due first."""
    tasks = [p.task for p in s.scalars(select(Purchase)) if status_of(p) == "open"]
    found = by_task(s)
    return {tier: [(found[t.id], r) for t, r in items] for tier, items in FA.board(s, tasks, today).items()}


def budgets(s: Session) -> dict[str, Decimal]:
    raw = M.get_setting(s, "buylist.budgets")
    return {k: Decimal(v) for k, v in (json.loads(raw) if raw else {}).items()}


def set_budget(s: Session, category: str, amount) -> dict[str, Decimal]:
    """A monthly budget for a category. Blank clears it (no budget = nothing is judged)."""
    cur = {k: str(v) for k, v in budgets(s).items()}
    amt = _price(amount)
    if amt is None:
        cur.pop(_category(category), None)
    else:
        cur[_category(category)] = str(amt)
    M.set_setting(s, "buylist.budgets", json.dumps(cur, sort_keys=True))
    return budgets(s)


def report(s: Session, period: str, anchor: dt.date, today: dt.date) -> E.Report:
    if period not in E.PERIODS:
        raise ValidationError(f"Period is one of {', '.join(E.PERIODS)}.")
    return E.report(rows(s, today), period, anchor, budgets(s))


def flags(s: Session, today: dt.date) -> list[E.Flag]:
    return E.flags(rows(s, today), today, budgets(s))


def wait_needed(s: Session, pid: int, today: dt.date) -> str | None:
    """Keep's waiting rule, for wants: a Moderate/Low purchase over $50 should wait before you buy it.
    Critical and High purchases are needs, so they never wait."""
    p = get(s, pid)
    if p.price is None or FA.tier_of(s, p.task, today).tier in E.NEEDS:
        return None
    span, rule = K.wait_for(p.price)
    return rule if span else None


# ---------------------------------------------------------------- writing
def add(s: Session, *, title: str, category: str, today: dt.date, price=None, consequence: str | None = None,
        due: dt.date | None = None, scheduled: dt.date | None = None, priority: int = 2, where: str = "",
        notes: str = "", minutes: int | None = DEFAULT_MINUTES, workspace: str | None = None, gate: bool = True,
        now: dt.datetime | None = None, emotion: str = "calm") -> Purchase:
    """Put something on the buy list. Its task lands in the category's workspace unless you choose another."""
    cat = _category(category)
    amt = _price(price)
    ws = workspace or WORKSPACE_FOR.get(cat, "money")
    if ws not in FA.PILLAR_FOR:
        raise ValidationError(f"Unknown workspace '{ws}'.")
    t = T.create_task(s, title=title, pillar=FA.PILLAR_FOR[ws], priority=priority, due_date=due,
                      scheduled_date=scheduled, estimated_minutes=minutes, description=notes)
    if FA.of_task(t) != ws:
        FA.move_task(s, t.id, ws)
    if consequence:
        FA.set_consequence(s, t.id, consequence)
    T.log(s, t, EventType.EDITED, frm=None, to=f"buy list: {cat}, price={amt if amt is not None else 'unknown'}")
    p = Purchase(task_id=t.id, category=cat, price=amt, where=where.strip()[:120], created_on=today)
    s.add(p)
    s.flush()
    if gate and needs_gate(s, p, today):
        open_gate(s, p.id, now or dt.datetime.combine(today, dt.time(12)), emotion=emotion)
    return p


def edit(s: Session, pid: int, *, price=..., category: str | None = None, where: str | None = None) -> Purchase:
    """Change the expected price, category or where - each change is on the task's audit trail."""
    p = get(s, pid)
    changed = False
    if price is not ...:
        amt = _price(price)
        if amt != p.price:
            T.log(s, p.task, EventType.EDITED, frm=f"price={p.price}", to=f"price={amt}")
            p.price, changed = amt, True
            if status_of(p) == "open" and needs_gate(s, p, p.created_on):
                open_gate(s, p.id, dt.datetime.now())
    if category is not None and _category(category) != p.category:
        T.log(s, p.task, EventType.EDITED, frm=f"category={p.category}", to=f"category={category}")
        p.category, changed = category, True
    if where is not None and where.strip() != p.where:
        p.where, changed = where.strip()[:120], True
    if not changed:
        raise ValidationError("Nothing changed.")
    s.flush()
    return p


def frozen(s: Session, pid: int, today: dt.date) -> str | None:
    """Why this purchase is frozen right now, or None. Red mode freezes wants (Moderate/Low); an open Miami Gate
    review must be approved first."""
    from lifeos.services import governance as GV
    from lifeos.services import gate as GT
    p = get(s, pid)
    if p.planned and GV.current_mode(s, today) == "red" and FA.tier_of(s, p.task, today).tier not in E.NEEDS:
        return "🔴 Red mode: runway under 3 months, so wants are frozen (Article VIII)"
    g = GT.for_purchase(s, pid) if p.planned else None
    if g is not None and g.status == "cooling":
        return f"🧊 Miami Gate: '{g.title}' isn't approved yet (window ends {g.wait_until:%a %b %d %H:%M})"
    return None


def needs_gate(s: Session, p: Purchase, today: dt.date) -> bool:
    """$250+ and either a want (Moderate/Low) or a business spend - the Miami Gate reviews it before you buy."""
    from lifeos.engines import gate as GE
    if p.price is None or p.price < GE.ONE_TIME_LIMIT:
        return False
    return FA.tier_of(s, p.task, today).tier not in E.NEEDS or p.category in ("biz_a", "biz_b")


def open_gate(s: Session, pid: int, now: dt.datetime, emotion: str = "calm"):
    """Send a purchase through the Miami Gate (once). Business wants are capex; everything else is a purchase."""
    from lifeos.services import gate as GT
    p = get(s, pid)
    existing = GT.for_purchase(s, pid)
    if existing is not None and existing.status in ("cooling", "approved"):
        return existing
    need = FA.tier_of(s, p.task, now.date()).tier in E.NEEDS
    biz = p.category in ("biz_a", "biz_b")
    return GT.open_review(s, title=p.task.title, kind="capex" if biz and not need else "purchase",
                          purpose="need" if need else ("growth" if biz else "want"), emotion=emotion, now=now,
                          amount=p.price, workspace=FA.of_task(p.task), purchase_id=p.id)


def bought(s: Session, pid: int, amount, *, today: dt.date, day: dt.date | None = None, note: str = "",
           override_reason: str = "") -> Purchase:
    """Check it off: what it actually cost and the day you paid. The task completes; the tier that day is kept.
    A frozen purchase (Red mode) can still be recorded - it already happened - but only with a reason, which is logged."""
    p = get(s, pid)
    if status_of(p) != "open":
        raise ValidationError("It's already closed - undo it first if this was a mistake.")
    day = day or today
    if day > today:
        raise ValidationError("You can't have paid in the future - check it off on the day you buy it.")
    amt = M.money(amount)
    why = frozen(s, pid, today)
    if why:
        if not (override_reason or "").strip():
            raise ValidationError(f"{why}. Say why you're buying it anyway - the reason is kept on its history.")
        T.log(s, p.task, EventType.GATE_OVERRIDE, frm=why, to="bought", reason=override_reason.strip())
    p.paid_tier = FA.tier_of(s, p.task, today).tier
    T.transition(s, p.task_id, S.COMPLETED, reason=note.strip() or None, override_reason=BOUGHT_REASON, today=today)
    T.log(s, p.task, EventType.EDITED, frm=f"price={p.price}", to=f"paid={amt} on {day:%Y-%m-%d}", reason=note.strip() or None)
    p.paid, p.paid_on = amt, day
    s.flush()
    return p


def log_unplanned(s: Session, *, title: str, amount, category: str, today: dt.date, day: dt.date | None = None,
                  consequence: str | None = None, where: str = "", note: str = "") -> Purchase:
    """Something you bought that wasn't on the list. Logged so the spending picture is complete - and so the
    monitoring can show how much of your spending was unplanned."""
    p = add(s, title=title, category=category, today=today, consequence=consequence, where=where, notes=note,
            minutes=None, gate=False)
    p.planned = False
    return bought(s, p.id, amount, today=today, day=day, note=note or "Not on the list")


def drop(s: Session, pid: int, reason: str, *, today: dt.date) -> Purchase:
    """Decide not to buy it. A want (Moderate/Low) with a price counts toward Kept by not buying."""
    p = get(s, pid)
    if status_of(p) != "open":
        raise ValidationError("It's already closed.")
    tier = FA.tier_of(s, p.task, today).tier
    T.transition(s, p.task_id, S.CANCELLED, reason=reason, today=today)
    if p.price is not None and tier not in E.NEEDS:
        M.impulse_check(s, item=p.task.title, price=p.price, decision="skip", today=today,
                        note="Dropped from the buy list")
    s.flush()
    return p


def undo(s: Session, pid: int, reason: str, *, today: dt.date) -> Purchase:
    """Put a bought or dropped purchase back on the list (a mistake). Needs a reason; the old record stays in the log."""
    p = get(s, pid)
    if status_of(p) == "open":
        raise ValidationError("It's still on the list.")
    T.transition(s, p.task_id, S.PENDING, reason=reason, today=today)
    if p.paid is not None:
        T.log(s, p.task, EventType.EDITED, frm=f"paid={p.paid} on {p.paid_on:%Y-%m-%d}", to="paid=None", reason=reason)
    p.paid = p.paid_on = p.paid_tier = None
    s.flush()
    return p


# ---------------------------------------------------------------- calendar
def _ics_text(t: str) -> str:
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def export_ics(s: Session, today: dt.date) -> str:
    """Every open purchase with a date, as all-day calendar events ("🛒 Buy: contacts - about $180").
    Stable UIDs, so importing again updates events instead of duplicating them. Work items stay 'Work purchase'."""
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cats = categories(s)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LIFE OS//Buy list//EN", "CALSCALE:GREGORIAN"]
    for p in s.scalars(select(Purchase).order_by(Purchase.id)):
        day = p.task.scheduled_date or p.task.due_date
        if status_of(p) != "open" or day is None:
            continue
        title = "Work purchase" if FA.of_task(p.task) == "work" else p.task.title
        cost = f" - about ${p.price:,.2f}" if p.price is not None else " - price not known yet"
        tier = TR.LABEL[FA.tier_of(s, p.task, today).tier]
        lines += ["BEGIN:VEVENT", f"UID:lifeos-buy-{p.id}@lifeos.local", f"DTSTAMP:{stamp}",
                  f"SUMMARY:{_ics_text('🛒 Buy: ' + title + cost)}",
                  f"DESCRIPTION:{_ics_text(tier + ' · ' + cats[p.category])}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


# ---------------------------------------------------------------- Week Builder
def week_label(p: Purchase) -> str:
    cost = f" (~${p.price:,.0f})" if p.price is not None else " (price?)"
    return f"🛒 {p.task.title}{cost}"
