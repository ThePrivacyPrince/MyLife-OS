"""Capital plan: where money goes, phase by phase, based on expected income.

- Income sources (forecast) and income that actually arrived (log).
- Phases with dated windows and items (what the money is for). An item linked to a Money fund fills its bar from
  that fund: money set aside (savings) or paid (debts). Unlinked items take a manual 'funded' amount.
- Checks the plan against reality: forecast vs actual income, phase gaps, debts that aren't in any phase.

LIFE OS tracks money; it never moves it. All amounts are Decimal."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import capital as E
from lifeos.errors import NotFound, ValidationError
from lifeos.models import CapitalPhase, IncomeEntry, IncomeSource, PhaseItem, PlanEvent
from lifeos.services import money as M

CATEGORIES = {"buy": "🛒 Buy", "debt": "💳 Debt", "reserve": "🛡️ Reserve", "move": "🚚 Move", "want": "🎁 Want"}
# Where 'Create a fund' puts each category in Money
FUND_SPACE = {"buy": "business", "debt": "owed", "reserve": "reserves", "move": "reserves", "want": "wants"}


def _log(s: Session, code: str, event: str, to=None, frm=None) -> None:
    s.add(PlanEvent(entity_type="capital", entity_code=code[:56], event_type=event,
                    from_value=None if frm is None else str(frm)[:200], to_value=None if to is None else str(to)[:200]))
    s.flush()


def _d(v) -> Decimal | None:
    return None if v in (None, "") else M.money(v)


# ---------------------------------------------------------------- settings
def living_monthly(s: Session) -> Decimal:
    v = M.get_setting(s, "capital.living_monthly")
    return Decimal(v) if v else M.ZERO


def set_living_monthly(s: Session, amount) -> None:
    M.set_setting(s, "capital.living_monthly", str(M.money(amount)))
    _log(s, "settings", "living_monthly", to=amount)


def booking_assumptions(s: Session) -> tuple[Decimal | None, Decimal, Decimal]:
    """(average booking $, operating margin %, tax reserve %). Average booking unknown until you set it."""
    g = lambda k, d: M.get_setting(s, f"capital.{k}") or d
    avg = g("avg_booking", "")
    return (Decimal(avg) if avg else None, Decimal(g("margin_pct", "55")), Decimal(g("tax_pct", "25")))


def set_booking_assumptions(s: Session, avg_booking=None, margin_pct=None, tax_pct=None) -> None:
    for k, v in (("avg_booking", avg_booking), ("margin_pct", margin_pct), ("tax_pct", tax_pct)):
        if v not in (None, ""):
            d = Decimal(str(v))
            if d < 0 or (k != "avg_booking" and d > 100):
                raise ValidationError("Booking value is positive; margin and tax reserve are 0-100%.")
            M.set_setting(s, f"capital.{k}", str(d))


# ---------------------------------------------------------------- income
def add_source(s: Session, *, name: str, kind: str, first_date: dt.date, take_home_pct=80, rate=None, hours_first=None,
               hours=None, end_date: dt.date | None = None, amount=None, pay_days=None) -> IncomeSource:
    if not (name or "").strip():
        raise ValidationError("Name the income source.")
    if kind not in ("weekly", "semimonthly", "one_time"):
        raise ValidationError("Kind is weekly, semimonthly or one_time.")
    days = _pay_days(pay_days) if kind == "semimonthly" else ""
    pct = Decimal(str(take_home_pct))
    if not 0 < pct <= 100:
        raise ValidationError("Take-home is a percent of gross, 1-100.")
    if kind == "weekly" and (rate in (None, "") or hours in (None, "")):
        raise ValidationError("A weekly paycheck needs an hourly rate and hours.")
    if kind == "one_time" and amount in (None, ""):
        raise ValidationError("A one-time payment needs its gross amount.")
    if kind == "semimonthly" and amount in (None, ""):
        raise ValidationError("A twice-a-month paycheck needs its gross amount per paycheck (salary / 24).")
    if end_date and end_date < first_date:
        raise ValidationError("The last payday is before the first.")
    src = IncomeSource(name=name.strip()[:120], kind=kind, first_date=first_date, take_home_pct=pct, rate=_d(rate),
                       hours_first=None if hours_first in (None, "") else Decimal(str(hours_first)),
                       hours=None if hours in (None, "") else Decimal(str(hours)), end_date=end_date, amount=_d(amount),
                       pay_days=days)
    s.add(src)
    s.flush()
    _log(s, f"income:{src.id}", "source_added", to=src.name)
    return src


def _pay_days(v) -> str:
    raw = v if v not in (None, "") else [1, 15]
    if isinstance(raw, str):
        raw = [x for x in raw.replace("&", ",").split(",") if x.strip()]
    try:
        days = sorted({int(str(x).strip().rstrip("stndrdth")) for x in raw})
    except ValueError:
        raise ValidationError("Pay days are days of the month, e.g. 1, 15.")
    if len(days) != 2 or any(not 1 <= d <= 31 for d in days):
        raise ValidationError("Twice a month means two days of the month, e.g. 1 and 15.")
    return ",".join(map(str, days))


def sources(s: Session, active_only: bool = True) -> list[IncomeSource]:
    rows = list(s.scalars(select(IncomeSource).order_by(IncomeSource.first_date, IncomeSource.id)))
    return [r for r in rows if r.active or not active_only]


def set_source_active(s: Session, source_id: int, active: bool) -> None:
    src = s.get(IncomeSource, source_id)
    if src is None:
        raise NotFound("Income source not found.")
    src.active = active
    _log(s, f"income:{src.id}", "source_active", to=active)


def _engine_sources(s: Session) -> list[E.Source]:
    from lifeos.services import keep as K  # one weekend rule for Keep and the forecast
    rule = K.settings(s)["weekend"]
    return [E.Source(x.id, x.name, x.kind, x.first_date, x.take_home_pct, x.rate, x.hours_first, x.hours,
                     x.end_date, x.amount, tuple(int(d) for d in x.pay_days.split(",")) if x.pay_days else (1, 15),
                     rule)
            for x in sources(s)]


def pay_days_mismatch(s: Session) -> str | None:
    """Salary pay days on an income source that differ from Keep's pay days - they should be the same paycheck."""
    from lifeos.services import keep as K
    keep_days = K.settings(s)["pay_days"]
    for x in sources(s):
        if x.kind == "semimonthly" and x.active and keep_days and [int(d) for d in x.pay_days.split(",")] != keep_days:
            return (f"{x.name} is paid on days {x.pay_days.replace(',', ' & ')}, but Keep's pay days are "
                    f"{' & '.join(map(str, keep_days))} - make them match.")
    return None


def log_income(s: Session, amount, day: dt.date, today: dt.date, source_id: int | None = None, note: str = "") -> IncomeEntry:
    amt = M.money(amount)
    if amt <= 0:
        raise ValidationError("How much arrived (take-home)?")
    if day > today:
        raise ValidationError("Log income on the day it arrived, not ahead of time.")
    if source_id is not None and s.get(IncomeSource, source_id) is None:
        raise NotFound("Income source not found.")
    e = IncomeEntry(source_id=source_id, day=day, amount=amt, note=(note or "").strip())
    s.add(e)
    s.flush()
    return e


def income_entries(s: Session) -> list[IncomeEntry]:
    return list(s.scalars(select(IncomeEntry).order_by(IncomeEntry.day.desc(), IncomeEntry.id.desc())))


def plan_window(s: Session) -> tuple[dt.date, dt.date] | None:
    ph = [p for p in phases(s) if p.start and p.end]
    srcs = sources(s)
    starts = [p.start for p in ph] + [x.first_date for x in srcs]
    ends = [p.end for p in ph] + [x.end_date or x.first_date for x in srcs]
    return (min(starts), max(ends)) if starts else None


def forecast_vs_actual(s: Session, today: dt.date) -> tuple[Decimal, Decimal]:
    """(forecast take-home through today, actual take-home logged through today), from the plan start."""
    win = plan_window(s)
    if not win:
        return M.ZERO, M.ZERO
    fc = sum((p.net for p in E.payments(_engine_sources(s), win[0], today)), M.ZERO)
    act = sum((e.amount for e in income_entries(s) if win[0] <= e.day <= today), M.ZERO)
    return fc, act


# ---------------------------------------------------------------- phases and items
def add_phase(s: Session, *, number: int, name: str, start: dt.date | None = None, end: dt.date | None = None,
              focus: str = "", exit_position: str = "") -> CapitalPhase:
    if not (name or "").strip():
        raise ValidationError("Name the phase.")
    if (start is None) != (end is None):
        raise ValidationError("Give a phase both dates, or neither (for 'later / discretionary').")
    if start and end and end < start:
        raise ValidationError("The phase ends before it starts.")
    ph = CapitalPhase(number=number, name=name.strip()[:120], start=start, end=end, focus=(focus or "").strip(),
                      exit_position=(exit_position or "").strip())
    s.add(ph)
    s.flush()
    _log(s, f"phase:{ph.number}", "phase_added", to=ph.name)
    return ph


def phases(s: Session) -> list[CapitalPhase]:
    return list(s.scalars(select(CapitalPhase).order_by(CapitalPhase.number, CapitalPhase.id)))


def get_phase(s: Session, phase_id: int) -> CapitalPhase:
    ph = s.get(CapitalPhase, phase_id)
    if ph is None:
        raise NotFound("Phase not found.")
    return ph


def update_phase(s: Session, phase_id: int, *, start: dt.date | None | str = "keep", end: dt.date | None | str = "keep",
                 focus: str | None = None, exit_position: str | None = None, reason: str = "") -> CapitalPhase:
    ph = get_phase(s, phase_id)
    new_end = ph.end if end == "keep" else end
    if ph.end and new_end != ph.end and not (reason or "").strip():
        raise ValidationError("Moving a phase deadline needs a reason - it's how you'll learn what slips.")
    if start != "keep":
        ph.start = start
    old_end, ph.end = ph.end, new_end
    if ph.start and ph.end and ph.end < ph.start:
        raise ValidationError("The phase ends before it starts.")
    if focus is not None:
        ph.focus = focus.strip()
    if exit_position is not None:
        ph.exit_position = exit_position.strip()
    if old_end != ph.end:
        s.add(PlanEvent(entity_type="capital", entity_code=f"phase:{ph.number}", event_type="deadline_moved",
                        from_value=str(old_end), to_value=str(ph.end), reason=reason.strip()))
    s.flush()
    return ph


def add_item(s: Session, phase_id: int, *, title: str, amount, category: str = "buy", due: dt.date | None = None,
             fund_id: int | None = None) -> PhaseItem:
    ph = get_phase(s, phase_id)
    if not (title or "").strip():
        raise ValidationError("What is this money for?")
    if category not in CATEGORIES:
        raise ValidationError(f"Category is one of {', '.join(CATEGORIES)}.")
    amt = M.money(amount)
    if amt <= 0:
        raise ValidationError("Amount must be more than zero.")
    if fund_id is not None:
        M.get_fund(s, fund_id)
    it = PhaseItem(phase_id=ph.id, title=title.strip()[:160], amount=amt, category=category, due=due, fund_id=fund_id,
                   position=len(ph.items), funded=M.ZERO)
    s.add(it)
    s.flush()
    s.expire(ph, ["items"])
    _log(s, f"phase:{ph.number}", "item_added", to=f"{it.title} {M.fmt(amt)}")
    return it


def get_item(s: Session, item_id: int) -> PhaseItem:
    it = s.get(PhaseItem, item_id)
    if it is None:
        raise NotFound("Item not found.")
    return it


def update_item(s: Session, item_id: int, *, amount=None, due: dt.date | None | str = "keep", phase_id: int | None = None,
                title: str | None = None) -> PhaseItem:
    it = get_item(s, item_id)
    if amount not in (None, ""):
        new = M.money(amount)
        if new != it.amount:
            _log(s, f"item:{it.id}", "amount", frm=it.amount, to=new)
            it.amount = new
    if due != "keep":
        it.due = due
    if title is not None and title.strip():
        it.title = title.strip()[:160]
    if phase_id is not None and phase_id != it.phase_id:
        old = it.phase
        new_ph = get_phase(s, phase_id)
        _log(s, f"item:{it.id}", "moved_phase", frm=old.number, to=new_ph.number)
        it.phase_id = new_ph.id
        s.flush()
        s.expire(old, ["items"])
        s.expire(new_ph, ["items"])
    s.flush()
    return it


def remove_item(s: Session, item_id: int) -> None:
    it = get_item(s, item_id)
    ph = it.phase
    _log(s, f"phase:{ph.number}", "item_removed", frm=f"{it.title} {M.fmt(it.amount)}")
    s.delete(it)
    s.flush()
    s.expire(ph, ["items"])


def set_funded(s: Session, item_id: int, amount) -> None:
    """Manual progress for an item without a linked fund."""
    it = get_item(s, item_id)
    if it.fund_id:
        raise ValidationError("This item follows its Money fund - record money there.")
    new = M.money(amount)
    _log(s, f"item:{it.id}", "funded", frm=it.funded, to=new)
    it.funded = new
    s.flush()


def link_fund(s: Session, item_id: int, fund_id: int | None) -> None:
    it = get_item(s, item_id)
    if fund_id is not None:
        M.get_fund(s, fund_id)
    it.fund_id = fund_id
    _log(s, f"item:{it.id}", "linked_fund", to=fund_id)
    s.flush()


def create_fund_for(s: Session, item_id: int, today: dt.date):
    """Make the Money fund this item needs (a savings goal or a debt) and link it."""
    it = get_item(s, item_id)
    if it.fund_id:
        raise ValidationError("Already linked to a fund.")
    space = FUND_SPACE[it.category]
    f = M.create_fund(s, name=it.title, space=space, target=it.amount, deadline=it.due or it.phase.end, today=today,
                      notes=f"Capital plan: Phase {it.phase.number} - {it.phase.name}")
    it.fund_id = f.id
    _log(s, f"item:{it.id}", "linked_fund", to=f.id)
    s.flush()
    return f


def item_progress(it: PhaseItem) -> Decimal:
    """Money that has actually gone to this item, capped at its amount."""
    if it.fund_id is None:
        return min(it.funded or M.ZERO, it.amount)
    f = it.fund
    if f is None:
        return M.ZERO
    if f.status == "done":
        return it.amount
    if f.kind == "debt":
        done = M.paid(f) + M._sum(f, "forgiven")
    elif f.kind == "save":
        done = M.balance(f)
    else:
        done = M.ZERO
    return min(done, it.amount)


# ---------------------------------------------------------------- the report
@dataclass
class PhaseView:
    phase: CapitalPhase
    needs: Decimal
    done: Decimal
    complete: int
    countdown: str
    time_used: float
    money: E.PhaseMoney | None

    @property
    def fraction(self) -> float:
        return float(self.done / self.needs) if self.needs else 0.0


@dataclass
class Report:
    phases: list[PhaseView]
    total: Decimal
    done: Decimal
    complete: int
    count: int
    month_rows: list
    unplanned_debts: list         # debts in Money that no phase item covers
    forecast_to_date: Decimal
    actual_to_date: Decimal
    milestones: list              # (date, label)


def report(s: Session, today: dt.date) -> Report:
    phs = phases(s)
    win = plan_window(s)
    living = living_monthly(s)
    month_rows = E.monthly(_engine_sources(s), living, win[0], win[1]) if win else []
    money = {m.key: m for m in E.phase_money(
        [E.PhaseIn(p.id, p.start, p.end, sum((i.amount for i in p.items), M.ZERO)) for p in phs], month_rows)}
    views, total, done, complete, count = [], M.ZERO, M.ZERO, 0, 0
    milestones = []
    for p in phs:
        needs = sum((i.amount for i in p.items), M.ZERO)
        got = sum((item_progress(i) for i in p.items), M.ZERO)
        n_done = sum(1 for i in p.items if item_progress(i) >= i.amount)
        label, used = E.countdown(p.start, p.end, today)
        views.append(PhaseView(p, needs, got, n_done, label, used, money.get(p.id)))
        total += needs
        done += got
        complete += n_done
        count += len(p.items)
        if p.end:
            milestones.append((p.end, f"Phase {p.number} ends - {p.name}"))
        for i in p.items:
            if i.due:
                milestones.append((i.due, f"{i.title} ({M.fmt(i.amount)})"))
    linked = {i.fund_id for p in phs for i in p.items if i.fund_id}
    unplanned = [f for f in M.funds_in(s, "owed") if f.kind == "debt" and f.id not in linked]
    fc, act = forecast_vs_actual(s, today)
    return Report(views, total, done, complete, count, month_rows, unplanned, fc, act,
                  sorted(m for m in milestones if m[0] >= today))


def deployment(v: "PhaseView") -> list[tuple[PhaseItem, Decimal]]:
    """Walk the phase's items in order with the money available: how much each one is still short.
    Returns [(item, shortfall)] - the first items get funded first."""
    if not v.money:
        return []
    left = max(M.ZERO, v.money.available)
    out = []
    for it in v.phase.items:
        need = it.amount - item_progress(it)
        give = min(left, need)
        left -= give
        out.append((it, need - give))
    return out


def accelerate(s: Session, today: dt.date, extra_weekly_options=(100, 200, 300, 500, 1000)) -> list[tuple[Decimal, Decimal]]:
    """'What if I saved more each week?' - from today to the end of the last dated phase."""
    win = plan_window(s)
    if not win:
        return []
    weeks = E.weeks_left(today, win[1])
    return [(Decimal(x), Decimal(x) * weeks) for x in extra_weekly_options]


# ---------------------------------------------------------------- import a plan file (kept out of Git)
def import_plan(s: Session, path: Path | str, today: dt.date) -> dict:
    """Load a capital plan YAML (income, living costs, booking assumptions, phases and items).
    Replaces existing phases and income sources; logged income and Money funds are never touched."""
    from lifeos.config import REPO_ROOT
    f = Path(path).expanduser()
    if not f.is_absolute():
        f = REPO_ROOT / f  # relative paths are from the LIFE OS folder, wherever the app was started
    if not f.is_file():
        raise ValidationError(f"No plan file at {f}. Use the upload button instead, or check the file name "
                              "(Downloads sometimes adds ' (1)' or '.txt').")
    return import_plan_text(s, f.read_text(), today)


def import_plan_text(s: Session, text: str, today: dt.date) -> dict:
    """Same as import_plan, from the file's contents (e.g. an upload)."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ValidationError(f"The plan file isn't valid YAML: {str(e).splitlines()[0]}. Titles with # need quotes.")
    if not isinstance(data, dict) or "phases" not in data:
        raise ValidationError("A capital plan file needs a 'phases' list.")
    for p in phases(s):
        s.delete(p)
    for x in sources(s, active_only=False):
        if not s.scalar(select(IncomeEntry.id).where(IncomeEntry.source_id == x.id)):
            s.delete(x)
        else:
            x.active = False
    s.flush()
    if data.get("living_monthly") is not None:
        set_living_monthly(s, data["living_monthly"])
    b = data.get("bookings") or {}
    set_booking_assumptions(s, b.get("avg_booking"), b.get("margin_pct"), b.get("tax_reserve_pct"))
    for src in data.get("income", []):
        add_source(s, name=src["name"], kind=src["kind"], first_date=src["first_date"],
                   take_home_pct=src.get("take_home_pct", 80), rate=src.get("rate"), hours_first=src.get("hours_first"),
                   hours=src.get("hours"), end_date=src.get("end_date"), amount=src.get("amount"),
                   pay_days=src.get("pay_days"))
    by_name = {f.name.lower(): f.id for sp in M.SPACES for f in M.funds_in(s, sp)}
    n_items = 0
    for ph in data["phases"]:
        p = add_phase(s, number=ph["number"], name=ph["name"], start=ph.get("start"), end=ph.get("end"),
                      focus=ph.get("focus", ""), exit_position=ph.get("exit", ""))
        for it in ph.get("items", []):
            fid = by_name.get(str(it.get("fund", "")).lower()) if it.get("fund") else None
            add_item(s, p.id, title=it["title"], amount=it["amount"], category=it.get("category", "buy"),
                     due=it.get("due"), fund_id=fid)
            n_items += 1
    _log(s, "plan", "imported", to=f"{len(data['phases'])} phases, {n_items} items")
    return {"phases": len(data["phases"]), "items": n_items, "income": len(data.get("income", []))}
