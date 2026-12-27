"""Governance: the runway gauge, governance modes, KRIs, the daily check-in, protected family time and the
Constitution - LIFE OS as your personal second line of defense.

- Runway = the cash on hand you last reported ÷ your bare-bones monthly burn. Either one unknown = runway unknown.
- The mode (Red / Amber / Green) comes only from runway, and other features read it (the Buy list, the Miami Gate).
- Protected family time is any calendar block of kind "family". Business blocks on top of one are flagged as a
  Constitution violation (Article VII).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import governance as E
from lifeos.engines.state_machine import OPEN_STATES
from lifeos.enums import TaskKind
from lifeos.errors import ValidationError
from lifeos.models import FamilyBlockLog, IncomeEntry, IncomeSource, Principle, Task, Vitals
from lifeos.services import capacity as CY
from lifeos.services import capital as CP
from lifeos.services import focus_areas as FA
from lifeos.services import keep as K
from lifeos.services import money as M
from lifeos.services import planner_cal as PC
from lifeos.services import tasks as T

STALE_CASH_DAYS = 14
BUSINESS = ("biz_a", "biz_b")
BLOCK_STATUSES = ("kept", "rescheduled", "missed")


# ---------------------------------------------------------------- runway & mode
@dataclass(frozen=True)
class Runway:
    liquid: Decimal | None
    as_of: dt.date | None
    burn: Decimal | None
    burn_source: str          # "set here" | "Capital living expenses" | ""
    months: Decimal | None
    mode: str
    stale: bool               # the cash figure is more than 2 weeks old


def burn(s: Session) -> tuple[Decimal | None, str]:
    v = M.get_setting(s, "governance.burn")
    if v:
        return Decimal(v), "set here"
    living = CP.living_monthly(s)
    return (living, "Capital living expenses") if living > 0 else (None, "")


def set_burn(s: Session, amount) -> None:
    """Your bare-bones monthly survival burn: rent, food, minimums, insurance, child support - not wants."""
    if amount is None or (isinstance(amount, str) and not amount.strip()):
        M.set_setting(s, "governance.burn", "")
        return
    amt = M.money(amount)
    if amt <= 0:
        raise ValidationError("Monthly burn must be more than $0.")
    M.set_setting(s, "governance.burn", str(amt))


def runway(s: Session, today: dt.date) -> Runway:
    cash, as_of, _ = M.cash_check(s)
    b, src = burn(s)
    months = E.runway_months(cash, b)
    stale = as_of is not None and (today - as_of).days > STALE_CASH_DAYS
    return Runway(cash, as_of, b, src, months, E.mode(months), stale)


def current_mode(s: Session, today: dt.date) -> str:
    return runway(s, today).mode


def income_shares(s: Session, today: dt.date, days: int = 90) -> dict[str, Decimal]:
    names = {x.id: x.name for x in s.scalars(select(IncomeSource))}
    out: dict[str, Decimal] = {}
    for e in s.scalars(select(IncomeEntry).where(IncomeEntry.day > today - dt.timedelta(days=days),
                                                IncomeEntry.day <= today)):
        name = names.get(e.source_id, "Unassigned income")
        out[name] = out.get(name, M.ZERO) + e.amount
    return out


# ---------------------------------------------------------------- the 10-second check-in
def _score(v, what: str) -> int | None:
    if v is None or v == "":
        return None
    v = int(v)
    if not 1 <= v <= 5:
        raise ValidationError(f"{what} is 1 to 5.")
    return v


def check_in(s: Session, day: dt.date, *, sleep=None, energy=None, stress=None, creative_minutes=None,
             note: str = "") -> Vitals:
    """Record (or correct) a day's check-in. Anything you leave blank stays unknown."""
    sl = None if sleep is None or sleep == "" else Decimal(str(sleep)).quantize(Decimal("0.1"))
    if sl is not None and not Decimal(0) <= sl <= Decimal(24):
        raise ValidationError("Sleep is 0 to 24 hours.")
    cm = None if creative_minutes is None or creative_minutes == "" else int(creative_minutes)
    if cm is not None and not 0 <= cm <= 24 * 60:
        raise ValidationError("Creative time is 0 to 1440 minutes.")
    v = s.get(Vitals, day) or Vitals(day=day)
    v.sleep_hours, v.energy, v.stress, v.creative_minutes = sl, _score(energy, "Energy"), _score(stress, "Stress"), cm
    v.note = (note or "").strip()
    s.add(v)
    s.flush()
    return v


def vitals(s: Session, lo: dt.date, hi: dt.date) -> list[Vitals]:
    return list(s.scalars(select(Vitals).where(Vitals.day >= lo, Vitals.day <= hi).order_by(Vitals.day)))


def fatigue_alert(s: Session, today: dt.date) -> bool:
    rows = vitals(s, today - dt.timedelta(days=4), today)
    return E.fatigue_alert({v.day: v.sleep_hours for v in rows if v.sleep_hours is not None}, today)


def nonessential_business(s: Session, today: dt.date, days: int = 3) -> list[Task]:
    """Moderate/Low business tasks working in the next few days - what the health alert suggests moving."""
    out = []
    for t in s.scalars(select(Task).where(Task.kind == TaskKind.ONE_TIME, Task.status.in_([str(x) for x in OPEN_STATES]))):
        if FA.of_task(t) not in BUSINESS or FA.tier_of(s, t, today).tier not in ("moderate", "low"):
            continue
        d = t.scheduled_date or t.due_date
        if d is None or d <= today + dt.timedelta(days=days):
            out.append(t)
    return out


def defer_nonessential(s: Session, today: dt.date, task_ids: list[int], days: int = 3) -> int:
    """Move them out by a few days - each move is on the task's history with the reason."""
    for tid in task_ids:
        T.reschedule(s, tid, today + dt.timedelta(days=days), "Health Infrastructure Alert - sleep under 6 h for "
                     "3 days; non-essential business work moved (Article XI)", today=today)
    return len(task_ids)


# ---------------------------------------------------------------- protected family time
def _key(b) -> str:
    return f"e{b.event_id}" if b.event_id is not None else f"s{b.series_id}"


def family_blocks(s: Session, lo: dt.date, hi: dt.date) -> list:
    return [b for b in PC.blocks_between(s, lo, hi) if b.kind == "family"]


def log_block(s: Session, day: dt.date, block_key: str, status: str, *, title: str = "", note: str = "") -> FamilyBlockLog:
    if status not in BLOCK_STATUSES:
        raise ValidationError("A protected block was kept, rescheduled or missed.")
    if status != "kept" and not (note or "").strip():
        raise ValidationError("Say what happened - a moved or missed block needs a note (Article VI).")
    row = FamilyBlockLog(day=day, block_key=block_key, title=title[:200], status=status, note=(note or "").strip())
    s.add(row)
    s.flush()
    return row


def block_status(s: Session, day: dt.date, block_key: str) -> str | None:
    row = s.scalar(select(FamilyBlockLog).where(FamilyBlockLog.day == day, FamilyBlockLog.block_key == block_key)
                   .order_by(FamilyBlockLog.id.desc()))
    return row.status if row else None


def _mins(t: dt.time | None, default: int) -> int:
    return default if t is None else t.hour * 60 + t.minute


def violations(s: Session, lo: dt.date, hi: dt.date) -> list[tuple]:
    """(family block, the block on top of it): any non-family block that overlaps a protected family block."""
    blocks = PC.blocks_between(s, lo, hi)
    out = []
    for f in (b for b in blocks if b.kind == "family"):
        fa, fz = _mins(f.start, 0), _mins(f.end, 24 * 60)
        for o in blocks:
            if o.kind == "family" or o.day != f.day:
                continue
            oa, oz = _mins(o.start, 0), _mins(o.end, 24 * 60)
            if oa < fz and fa < oz:
                out.append((f, o))
    return out


def family_kri(s: Session, today: dt.date) -> E.KRI:
    past = [b for b in family_blocks(s, today - dt.timedelta(days=6), today)]
    statuses = [st for st in (block_status(s, b.day, _key(b)) for b in past) if st]
    return E.kri_family(statuses, len(past))


# ---------------------------------------------------------------- KRIs
def overdue_commitments(s: Session, today: dt.date) -> int:
    n = 0
    for t in s.scalars(select(Task).where(Task.status.in_([str(x) for x in OPEN_STATES]), Task.due_date < today)):
        if FA.tier_of(s, t, today).tier != "low":
            n += 1
    return n


def kris(s: Session, today: dt.date) -> list[E.KRI]:
    rw = runway(s, today)
    recent = [m for m in K.meetings(s) if m.week_start >= today - dt.timedelta(days=30)]
    week = vitals(s, today - dt.timedelta(days=6), today)
    two = vitals(s, today - dt.timedelta(days=13), today)
    creative = [v.creative_minutes for v in week if v.creative_minutes is not None]
    creative14 = [v.creative_minutes for v in two if v.creative_minutes is not None]
    return [
        E.kri_runway(rw.months),
        E.kri_savings(K.savings_rate(recent) if recent else None),
        E.kri_sleep([v.sleep_hours for v in week if v.sleep_hours is not None]),
        family_kri(s, today),
        E.kri_commitments(overdue_commitments(s, today)),
        E.kri_creative(sum(creative) if creative else None, sum(creative14) if creative14 else (0 if two else None)),
        E.kri_concentration(income_shares(s, today)),
        CY.kri(s, today),
    ]


def storm(s: Session, today: dt.date) -> bool:
    return E.storm(kris(s, today))


# ---------------------------------------------------------------- the Constitution
def constitution(s: Session, today: dt.date) -> list[E.Article]:
    """Each Article with its words (from your private Principles) and the controls that enforce it, live."""
    words = {}
    for p in s.scalars(select(Principle).where(Principle.status == "active")):
        n = E.article_number(p.source)
        if n:
            words[n] = p.text
    levels = {k.key: k.level for k in kris(s, today)}
    out = []
    for n in E.ROMAN:
        ctrls = [(E.CONTROL_NAMES[c], levels.get(c, "live")) for c in E.CONTROLS[n]]
        out.append(E.Article(n, words.get(n), ctrls))
    return out
