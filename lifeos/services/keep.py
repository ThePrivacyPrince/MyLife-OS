"""Keep: a money system that works when motivation is low (built for ADHD - automate the good, add friction to
the bad, make keeping money a habit you can see).

- Four accounts (where money physically lives - LIFE OS tracks, never moves it): Operating, the Vault (separate
  bank, no debit card), Obligations, Business.
- Payday autopilot: split the real take-home by fixed percentages (default 60 Vault / 20 essentials /
  15 obligations / 5 guilt-free), record the Vault transfer and the obligation payment in one step.
- Waiting rules for wants: over $50 wait 24h, over $100 wait 72h, over $500 wait 7 days.
- The 10-minute weekly money meeting: earned, kept, wasted, what's coming. Savings rate = kept / earned.
- Habits - small and few: daily, weekly, monthly, with streaks. Most are checked automatically from what you
  already record.
- Vault levels: every $1,000 kept is a level (shown on the Capital page)."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.errors import NotFound, ValidationError
from lifeos.models import Decision, Fund, FundEntry, HabitCheck, ImpulseCheck, MoneyMeeting
from lifeos.services import money as M

BUCKETS = {
    "vault": ("🏦", "The Vault", "Separate bank, no debit card. Emergency fund and reserves - leave it alone."),
    "essentials": ("🧾", "Essentials", "Operating account: food, gas, bills, parenting needs."),
    "obligations": ("📌", "Obligations", "Obligations account: taxes, tickets, debts, commitments."),
    "fun": ("🎉", "Guilt-free", "Operating account: spend it with zero guilt."),
}
DEFAULT_SPLIT = {"vault": 60, "essentials": 20, "obligations": 15, "fun": 5}
WAIT_RULES = [(Decimal(500), dt.timedelta(days=7), "7 days"), (Decimal(100), dt.timedelta(hours=72), "72 hours"),
              (Decimal(50), dt.timedelta(hours=24), "24 hours")]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HABITS = {
    "nospend": ("daily", "No unplanned spending", "you tick it"),
    "decisions": ("daily", "Logged my decisions", "from the decision log"),
    "vault": ("weekly", "Paid the Vault on payday", "from Vault entries"),
    "meeting": ("weekly", "10-minute money meeting", "from the meeting"),
    "rate": ("monthly", "Savings rate at target", "from meetings"),
    "nodebt": ("monthly", "No new consumer debt", "from Money I owe"),
}


# ---------------------------------------------------------------- settings
def settings(s: Session) -> dict:
    raw = M.get_setting(s, "keep.settings")
    base = {"split": DEFAULT_SPLIT, "payday": 3, "goal": "25000", "level": "1000", "rate_target": 40, "jobs": []}
    return {**base, **(json.loads(raw) if raw else {})}


def configure(s: Session, *, split: dict | None = None, payday: int | None = None, goal=None, level=None,
              rate_target: int | None = None, jobs: list | None = None) -> dict:
    cfg = settings(s)
    if split is not None:
        sp = {k: int(split.get(k, 0)) for k in BUCKETS}
        if sum(sp.values()) != 100 or any(v < 0 for v in sp.values()):
            raise ValidationError(f"The split must add up to 100% (it's {sum(sp.values())}%).")
        cfg["split"] = sp
    if payday is not None:
        if not 0 <= int(payday) <= 6:
            raise ValidationError("Payday is a weekday.")
        cfg["payday"] = int(payday)
    if goal not in (None, ""):
        cfg["goal"] = str(M.money(goal))
    if level not in (None, ""):
        lv = M.money(level)
        if lv <= 0:
            raise ValidationError("A level is a positive amount, e.g. $1,000.")
        cfg["level"] = str(lv)
    if rate_target is not None:
        if not 1 <= int(rate_target) <= 100:
            raise ValidationError("Savings-rate target is 1-100%.")
        cfg["rate_target"] = int(rate_target)
    if jobs is not None:
        cfg["jobs"] = [{"source": str(j.get("source", "")).strip(), "job": str(j.get("job", "")).strip()}
                       for j in jobs if str(j.get("source", "")).strip()]
    M.set_setting(s, "keep.settings", json.dumps(cfg))
    return cfg


def import_text(s: Session, text: str) -> dict:
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    payday = d.get("payday")
    if isinstance(payday, str):
        payday = WEEKDAYS.index(payday.capitalize())
    return configure(s, split=d.get("split"), payday=payday, goal=d.get("vault_goal"), level=d.get("level"),
                     rate_target=d.get("savings_rate_target"), jobs=d.get("income_jobs"))


# ---------------------------------------------------------------- the Vault
def vault(s: Session):
    fid = M.get_setting(s, "keep.vault_fund")
    if fid:
        try:
            f = M.get_fund(s, int(fid))
            if f.status == "active":
                return f
        except NotFound:
            pass
    return None


def ensure_vault(s: Session, today: dt.date):
    f = vault(s)
    if f is None:
        f = M.create_fund(s, name="The Vault", space="reserves", target=Decimal(settings(s)["goal"]), today=today,
                          kept_where="High-yield savings at a separate bank - no debit card",
                          notes="Emergency fund and reserves. Taking money out needs a reason.")
        M.set_setting(s, "keep.vault_fund", str(f.id))
    return f


@dataclass(frozen=True)
class Level:
    balance: Decimal
    level: int            # completed $1k levels
    max_level: int
    into_level: Decimal   # progress inside the current level
    size: Decimal

    @property
    def fraction(self) -> float:
        return float(self.into_level / self.size) if self.size else 0.0


def vault_level(s: Session) -> Level:
    cfg = settings(s)
    size, goal = Decimal(cfg["level"]), Decimal(cfg["goal"])
    f = vault(s)
    bal = M.balance(f) if f else M.ZERO
    lvl = int((bal / size).to_integral_value(rounding=ROUND_DOWN)) if size else 0
    return Level(bal, lvl, int(goal / size) if size else 0, bal - size * lvl, size)


# ---------------------------------------------------------------- payday autopilot
def split_plan(s: Session, amount) -> dict[str, Decimal]:
    """Exact to the cent: rounding leftovers go to the Vault."""
    amt = M.money(amount)
    sp = settings(s)["split"]
    out = {k: (amt * Decimal(v) / Decimal(100)).quantize(M.CENT, rounding=ROUND_DOWN) for k, v in sp.items()}
    out["vault"] += amt - sum(out.values())
    return out


def record_payday(s: Session, amount, today: dt.date, *, vault_amount=None, obligation_amount=None,
                  obligation_fund_id: int | None = None, log_income: bool = True, note: str = "") -> dict:
    """Record what you actually moved: the Vault deposit and the obligation payment (to a debt in Money I owe).
    Also logs the take-home in the Capital Plan, so income vs forecast stays real."""
    amt = M.money(amount)
    if amt <= 0:
        raise ValidationError("How much was the paycheck (take-home)?")
    plan = split_plan(s, amt)
    va = plan["vault"] if vault_amount in (None, "") else M.money(vault_amount)
    ob = plan["obligations"] if obligation_amount in (None, "") else M.money(obligation_amount)
    if va + ob > amt:
        raise ValidationError("Vault + obligations can't be more than the paycheck.")
    if ob > 0 and obligation_fund_id is None:  # validate everything before recording anything
        raise ValidationError("Which obligation gets this week's payment? (Pick a debt, or set it to $0.)")
    f = ensure_vault(s, today)
    done = {}
    if va > 0:
        M.add_entry(s, f.id, "add", va, day=today, note=note or "Payday autopilot", today=today)
        done["vault"] = va
    if ob > 0:
        M.add_entry(s, obligation_fund_id, "payment", ob, day=today, note="Payday autopilot", today=today)
        done["obligations"] = ob
    if log_income:
        from lifeos.services import capital as CP
        CP.log_income(s, amt, today, today, note="Payday (Keep)")
        done["income"] = amt
    return done


# ---------------------------------------------------------------- waiting rules
def wait_for(price) -> tuple[dt.timedelta | None, str]:
    amt = M.money(price)
    for limit, span, label in WAIT_RULES:
        if amt > limit:
            return span, label
    return None, ""


def start_wait(s: Session, item: str, price, now: dt.datetime) -> ImpulseCheck:
    if not (item or "").strip():
        raise ValidationError("What is it?")
    span, label = wait_for(price)
    if span is None:
        raise ValidationError("Under $50 - no waiting rule. Decide now (or use your guilt-free money).")
    row = ImpulseCheck(day=now.date(), item=item.strip(), price=M.money(price), decision="waiting",
                       note=f"Waiting rule: {label}", wait_until=now + span)
    s.add(row)
    s.flush()
    return row


def waiting(s: Session) -> list[ImpulseCheck]:
    return list(s.scalars(select(ImpulseCheck).where(ImpulseCheck.decision == "waiting")
                          .order_by(ImpulseCheck.wait_until)))


def resolve_wait(s: Session, wid: int, decision: str, now: dt.datetime) -> ImpulseCheck:
    row = s.get(ImpulseCheck, wid)
    if row is None or row.decision != "waiting":
        raise NotFound("Not on the waiting list.")
    if decision not in ("skip", "buy"):
        raise ValidationError("Skip it or buy it.")
    if decision == "buy" and row.wait_until and now < row.wait_until:
        left = row.wait_until - now
        hrs = int(left.total_seconds() // 3600)
        raise ValidationError(f"The wait isn't over - {hrs // 24}d {hrs % 24}h left. If you still want it then, it's yours.")
    row.decision, row.day = decision, now.date()
    row.note = (row.note + f" · decided after waiting").strip(" ·")
    s.flush()
    return row


# ---------------------------------------------------------------- the weekly money meeting
def week_start(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def vault_in(s: Session, lo: dt.date, hi: dt.date) -> Decimal:
    f = vault(s)
    if not f:
        return M.ZERO
    return sum((e.amount for e in f.entries if e.kind == "add" and lo <= e.day <= hi), M.ZERO) - \
        sum((e.amount for e in f.entries if e.kind == "withdraw" and lo <= e.day <= hi), M.ZERO)


def meeting_prefill(s: Session, today: dt.date) -> dict:
    """Numbers you already recorded this week, so the meeting takes 10 minutes."""
    from lifeos.services import capital as CP
    from lifeos.services import debt_plan as DP
    lo, hi = week_start(today), week_start(today) + dt.timedelta(days=6)
    earned = sum((e.amount for e in CP.income_entries(s) if lo <= e.day <= hi), M.ZERO)
    upcoming = [f"{d.fund.name}: minimum due {d.due:%b %d}" for d in DP.due_status(s, today, within=14)]
    rep = CP.report(s, today)
    upcoming += [f"{lab} - {d0:%b %d}" for d0, lab in rep.milestones if d0 <= today + dt.timedelta(days=14)][:5]
    wasted = sum((d.money_out or M.ZERO for d in s.scalars(select(Decision).where(
        Decision.day >= lo, Decision.day <= hi, Decision.direction == "away"))), M.ZERO)
    cash, _cash_day, _aside = M.cash_check(s)
    debt_paid = sum((e.amount for f in M.funds_in(s, "owed", include_closed=True) for e in f.entries
                     if e.kind == "payment" and lo <= e.day <= hi and not e.note.startswith("Statement")), M.ZERO)
    return {"earned": earned, "kept": vault_in(s, lo, hi), "wasted": wasted, "upcoming": upcoming,
            "cash": cash, "debt_paid": debt_paid}


def hold_meeting(s: Session, today: dt.date, *, earned, kept, wasted=0, wasted_on: str = "", upcoming: str = "",
                 cash_available=None, debt_paid=None) -> MoneyMeeting:
    e, k, w = M.money(earned or 0), M.money(kept or 0), M.money(wasted or 0)
    if k > e and e > 0:
        raise ValidationError("You kept more than you earned this week? Check the numbers (savings from before don't count).")
    ws = week_start(today)
    row = s.get(MoneyMeeting, ws) or MoneyMeeting(week_start=ws)
    row.held_on, row.earned, row.kept, row.wasted = today, e, k, w
    row.wasted_on, row.upcoming = (wasted_on or "").strip(), (upcoming or "").strip()
    row.cash_available = None if cash_available in (None, "") else M.money(cash_available)
    row.debt_paid = None if debt_paid in (None, "") else M.money(debt_paid)
    s.add(row)
    s.flush()
    return row


def meetings(s: Session) -> list[MoneyMeeting]:
    return list(s.scalars(select(MoneyMeeting).order_by(MoneyMeeting.week_start)))


def savings_rate(rows: list[MoneyMeeting]) -> float | None:
    earned = sum((r.earned for r in rows), M.ZERO)
    return float(sum((r.kept for r in rows), M.ZERO) / earned) if earned else None


# ---------------------------------------------------------------- habits
def tick(s: Session, key: str, day: dt.date, kept: bool) -> None:
    if key not in HABITS or HABITS[key][2] != "you tick it":
        raise ValidationError("That habit is checked automatically.")
    row = s.scalar(select(HabitCheck).where(HabitCheck.day == day, HabitCheck.key == key)) or HabitCheck(day=day, key=key)
    row.kept = bool(kept)
    s.add(row)
    s.flush()


def _ticked(s: Session, key: str, day: dt.date) -> bool | None:
    row = s.scalar(select(HabitCheck).where(HabitCheck.day == day, HabitCheck.key == key))
    return None if row is None else row.kept


def _month(d: dt.date) -> tuple[dt.date, dt.date]:
    return M.month_bounds(d)


def habit_status(s: Session, key: str, day: dt.date) -> bool | None:
    """True kept · False missed · None not yet decided (period still open, nothing recorded)."""
    if key == "nospend":
        return _ticked(s, key, day)
    if key == "decisions":
        got = s.scalar(select(Decision.id).where(Decision.day == day)) is not None
        return True if got else None
    if key == "vault":
        lo = week_start(day)
        return True if vault_in(s, lo, lo + dt.timedelta(days=6)) > 0 else None
    if key == "meeting":
        return True if s.get(MoneyMeeting, week_start(day)) else None
    lo, hi = _month(day)
    if key == "rate":
        rate = savings_rate([m for m in meetings(s) if lo <= m.week_start <= hi])
        return None if rate is None else rate * 100 >= settings(s)["rate_target"]
    if key == "nodebt":
        charged = s.scalar(select(FundEntry.id).join(FundEntry.fund).where(
            Fund.space == "owed", FundEntry.kind == "charge", FundEntry.day >= lo, FundEntry.day <= hi,
            FundEntry.note != "Interest & fees (statement)")) is not None
        return False if charged else (True if day >= hi else None)
    raise ValidationError("Unknown habit.")


def streak(s: Session, key: str, today: dt.date) -> int:
    """Kept periods in a row, ending with the current one if kept, else the last finished one."""
    period = HABITS[key][0]
    step = {"daily": lambda d: d - dt.timedelta(days=1), "weekly": lambda d: d - dt.timedelta(days=7),
            "monthly": lambda d: (d.replace(day=1) - dt.timedelta(days=1))}[period]
    cur = today
    if habit_status(s, key, cur) is not True:
        cur = step(cur)
    from sqlalchemy import func
    started = min(x for x in (s.scalar(select(func.min(FundEntry.day))), s.scalar(select(func.min(HabitCheck.day))),
                              s.scalar(select(func.min(Decision.day))), today) if x is not None)
    n = 0
    for _ in range(400):
        if cur < (started.replace(day=1) if period == "monthly" else started - dt.timedelta(days=6)):
            break  # nothing recorded that far back - no free streak days
        st = habit_status(s, key, cur)
        if key == "nodebt" and st is None:
            st = True
        if st is not True:
            break
        n += 1
        cur = step(cur)
    return n


def habit_rhythm(s: Session, key: str, today: dt.date):
    """Never miss twice, over the last 14 days / 8 weeks / 6 months since you started. Recovery days are skipped
    for daily habits; the current period stays open until it's kept."""
    from sqlalchemy import func
    from lifeos.engines.rhythm import never_twice
    from lifeos.services import focus as FO
    period = HABITS[key][0]
    started = min(x for x in (s.scalar(select(func.min(FundEntry.day))), s.scalar(select(func.min(HabitCheck.day))),
                              s.scalar(select(func.min(Decision.day))), today) if x is not None)
    if period == "daily":
        points = [today - dt.timedelta(days=i) for i in range(13, -1, -1)]
        start_ok = started
    elif period == "weekly":
        points = [week_start(today) - dt.timedelta(days=7 * i) for i in range(7, -1, -1)]
        start_ok = week_start(started)
    else:
        points, cur = [], today
        for _ in range(6):
            points.insert(0, cur)
            cur = cur.replace(day=1) - dt.timedelta(days=1)
        start_ok = started.replace(day=1)
    rest = FO.recovery_days(s, points[0], today) if period == "daily" else set()
    current = {"daily": today, "weekly": week_start(today), "monthly": today}[period]
    out = []
    for p in points:
        if p < start_ok or p in rest:
            out.append(None)
            continue
        st_ = habit_status(s, key, p)
        if st_ is None:
            is_current = (p == current) if period != "monthly" else (p.year, p.month) == (today.year, today.month)
            st_ = None if (is_current or key == "nospend") else False
        out.append(st_)
    return never_twice(out)
