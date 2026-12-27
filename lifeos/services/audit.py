"""Personal audit: are you living by your Constitution? A weekly or monthly report, Article by Article, built only
from what LIFE OS recorded - plus your own reflection. Saved, so you can see the trend.

Each Article gets one verdict:
    ✅ upheld · 🟠 at risk · 🔴 breached · ⚪ no data (LIFE OS can't see it - reflect on it yourself)
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import governance as GE
from lifeos.engines import purchases as PE
from lifeos.enums import TaskStatus as S
from lifeos.errors import ValidationError
from lifeos.models import AuditRun, GateReview, Purchase, TaskEvent
from lifeos.services import capacity as CY
from lifeos.services import governance as GV
from lifeos.services import purchases as PU
from lifeos.services import risks as RK

VERDICT = {"upheld": "✅ Upheld", "at_risk": "🟠 At risk", "breached": "🔴 Breached", "no_data": "⚪ No data - reflect"}
FROM_LEVEL = {"green": "upheld", "amber": "at_risk", "red": "breached", "unknown": "no_data"}
WORST = ["breached", "at_risk", "upheld", "no_data"]


@dataclass(frozen=True)
class Finding:
    article: str
    verdict: str
    evidence: str


def bounds(period: str, anchor: dt.date) -> tuple[dt.date, dt.date]:
    if period == "week":
        return PE.bounds("week", anchor)
    if period == "month":
        return PE.bounds("month", anchor)
    raise ValidationError("Audit period is week or month.")


def _worst(*v: str) -> str:
    real = [x for x in v if x != "no_data"]
    return min(real, key=WORST.index) if real else "no_data"


def findings(s: Session, period: str, anchor: dt.date, today: dt.date) -> list[Finding]:
    lo, hi = bounds(period, anchor)
    at = min(hi, today)
    k = {x.key: x for x in GV.kris(s, at)}
    cap = CY.kri(s, at)
    lv = lambda key: FROM_LEVEL[k[key].level]
    in_p = lambda d: d is not None and lo <= (d.date() if isinstance(d, dt.datetime) else d) <= hi
    gates = [g for g in s.scalars(select(GateReview)) if in_p(g.opened_at) or in_p(g.decided_at)]
    paid_tasks = {p.task_id for p in s.scalars(select(Purchase)) if in_p(p.paid_on)}
    overrides = [e for e in s.scalars(select(TaskEvent).where(TaskEvent.event_type == "gate_override"))
                 if e.task_id in paid_tasks]       # dated by the purchase day, not when it was typed in
    red_ovr = [e for e in overrides if (e.from_value or "").startswith("🔴")]
    gate_ovr = [e for e in overrides if (e.from_value or "").startswith("🧊")]
    rep = PU.report(s, "week" if period == "week" else "month", anchor, today)
    capas = [c for c in RK.capa_rows(s) if in_p(c.opened_on)]
    late_capa = [c for c in RK.capa_rows(s) if c.task is not None and c.task.status != S.COMPLETED
                 and c.task.due_date and c.task.due_date < at]
    violations = GV.violations(s, lo, hi)
    out: list[Finding] = []

    def f(n: str, verdict: str, ev: str) -> None:
        out.append(Finding(n, verdict, ev))

    f("I", FROM_LEVEL[cap.level], f"{cap.name}: {cap.value}; runway {k['runway'].value}")
    f("II", "breached" if gate_ovr else ("upheld" if gates else "no_data"),
      f"{len(gates)} decision(s) through the Miami Gate" + (f"; {len(gate_ovr)} bought before approval" if gate_ovr else ""))
    share = int(rep.unplanned * 100 / rep.spent) if rep.spent else None
    f("III", "no_data" if share is None else ("at_risk" if share >= 30 else "upheld"),
      "no spending recorded" if share is None else f"{share}% of spending wasn't on the list")
    hot = [g for g in gates if g.emotion != "calm"]
    f("IV", "upheld" if gates else "no_data",
      f"{len(hot)} decision(s) logged in an emotional state - each waited 72 h" if gates else "no gated decisions")
    f("V", "upheld" if capas else "no_data", f"{len(capas)} post-mortem(s) naming your own contribution")
    f("VI", lv("commitments"), f"{k['commitments'].value}")
    fam = FROM_LEVEL[k["family"].level]
    f("VII", "breached" if violations else fam, f"{k['family'].value}" + (f"; {len(violations)} block(s) scheduled over" if violations else ""))
    f("VIII", "breached" if red_ovr else lv("savings"),
      f"{k['savings'].value}" + (f"; {len(red_ovr)} want(s) bought in Red mode" if red_ovr else ""))
    f("IX", "at_risk" if late_capa else ("upheld" if capas else "no_data"),
      f"{len(capas)} CAPA(s) opened" + (f"; {len(late_capa)} control upgrade(s) overdue" if late_capa else ""))
    bad_int = [g for g in gates if g.integrity_ok is False]
    f("X", "at_risk" if bad_int else "no_data", f"{len(bad_int)} decision(s) failed the integrity check" if bad_int
      else "LIFE OS can't see integrity - reflect on it yourself")
    f("XI", lv("sleep"), k["sleep"].value)
    f("XII", _worst(lv("income"), lv("runway")), f"{k['income'].value}; runway {k['runway'].value}")
    f("XIII", FROM_LEVEL[cap.level], cap.value)
    f("XIV", "no_data", "Reflect: where did you forgive yourself and still learn?")
    f("XV", lv("creative"), k["creative"].value)
    return out


def markdown(s: Session, period: str, lo: dt.date, hi: dt.date, rows: list[Finding], reflection: str) -> str:
    words = {a.roman: a.text for a in GV.constitution(s, hi)}
    title = f"Personal audit - {'week of' if period == 'week' else 'month of'} {lo:%b %d, %Y}" + (
        "" if period == "month" else f" to {hi:%b %d}")
    lines = [f"# {title}", ""]
    counts = {v: sum(1 for r in rows if r.verdict == v) for v in VERDICT}
    lines.append(" · ".join(f"{VERDICT[v]}: {n}" for v, n in counts.items()))
    lines.append("")
    for r in rows:
        lines.append(f"- **Article {r.article}**" + (f" ({words[r.article]})" if words.get(r.article) else "")
                     + f" - {VERDICT[r.verdict]} - {r.evidence}")
    if reflection.strip():
        lines += ["", "## Reflection", reflection.strip()]
    return "\n".join(lines) + "\n"


def run(s: Session, period: str, anchor: dt.date, today: dt.date, reflection: str = "") -> AuditRun:
    lo, hi = bounds(period, anchor)
    if lo > today:
        raise ValidationError("That period hasn't started yet.")
    rows = findings(s, period, anchor, today)
    a = AuditRun(period=period, lo=lo, hi=hi, created_on=today, reflection=(reflection or "").strip(),
                 upheld=sum(r.verdict == "upheld" for r in rows), at_risk=sum(r.verdict == "at_risk" for r in rows),
                 breached=sum(r.verdict == "breached" for r in rows), no_data=sum(r.verdict == "no_data" for r in rows),
                 report=markdown(s, period, lo, hi, rows, reflection))
    s.add(a)
    s.flush()
    return a


def history(s: Session, period: str | None = None) -> list[AuditRun]:
    q = select(AuditRun).order_by(AuditRun.lo.desc(), AuditRun.id.desc())
    if period:
        q = q.where(AuditRun.period == period)
    return list(s.scalars(q))


def due(s: Session, today: dt.date) -> list[tuple[str, dt.date]]:
    """Last week's and last month's audits, if they haven't been run."""
    out = []
    last_week = today - dt.timedelta(days=today.weekday() + 7)
    if not any(a.lo == last_week for a in history(s, "week")):
        out.append(("week", last_week))
    last_month = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
    if not any(a.lo == last_month for a in history(s, "month")):
        out.append(("month", last_month))
    return out
