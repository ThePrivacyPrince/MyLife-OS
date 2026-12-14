"""Mission: the year scorecard that keeps you accountable to the big goals.

- Your blueprint (private): earnings levels (floor / target / stretch), a monthly plan per income engine, KPIs,
  weekly lead measures, non-negotiables, a noise list and dated milestones - imported from a YAML file.
- A 2-minute weekly check-in: money that came in, lead actions done, current numbers, non-negotiables, noise.
- The scorecard: earnings vs seasonal pace on three lines, every KPI vs target, the 'relentless' streak (weeks
  hitting at least 80% of lead targets), and where your effort actually went vs where you said it would.
Amounts are Decimal. Nothing is projected from wishes: only check-ins count as actuals."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import mission as E
from lifeos.errors import NotFound, ValidationError
from lifeos.models import MissionMilestone, MissionWeek, PlanEvent
from lifeos.services import money as M

MONEY_FIELDS = [("pro_income", "Professional income (pre-tax)", "pro"), ("jet_revenue", "Jet Life revenue", None),
                ("jet_profit", "Jet Life operating profit", "jet"), ("train_revenue", "Training revenue", None),
                ("train_profit", "Training profit", "train"), ("other_income", "Other income (stipend, coaching)", "other")]
COUNT_FIELDS = [("jet_bookings", "Paid Jet Life bookings this week"),
                ("train_cycles", "Paid training memberships this week (4-week cycles)")]
STATE_FIELDS = [("train_clients", "Active training clients"), ("skis", "Operational skis"),
                ("hourly", "Best professional hourly rate ($)")]
EARNING_FIELD = {eng: f for f, _, eng in MONEY_FIELDS if eng}
STATUS_TEXT = {"above stretch": "🚀 above the $ stretch pace", "target-stretch": "🎯 between target and stretch",
               "floor-target": "🟡 between floor and target", "below floor": "🔴 below the floor pace",
               "not started": "⏳ not started yet"}


def _log(s: Session, event: str, to=None) -> None:
    s.add(PlanEvent(entity_type="mission", entity_code="mission", event_type=event,
                    to_value=None if to is None else str(to)[:200]))
    s.flush()


# ---------------------------------------------------------------- config (your private blueprint)
def config(s: Session) -> dict | None:
    raw = M.get_setting(s, "mission.config")
    if not raw:
        return None
    c = json.loads(raw)
    for k in ("start", "end"):
        c[k] = dt.date.fromisoformat(c[k])
    for l in c.get("leads", []):
        for k in ("from", "to"):
            if l.get(k):
                l[k] = dt.date.fromisoformat(l[k])
    return c


def import_text(s: Session, text: str) -> dict:
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    for k in ("name", "start", "end", "year", "levels", "engines"):
        if k not in d:
            raise ValidationError(f"The mission file needs '{k}'.")
    if not {"floor", "target", "stretch"} <= set(d["levels"]):
        raise ValidationError("levels needs floor, target and stretch.")
    alloc = sum(int(e.get("allocation", 0)) for e in d["engines"].values())
    if alloc and alloc != 100:
        raise ValidationError(f"Engine allocations add up to {alloc}%, not 100%.")
    for key in d["engines"]:
        if key not in EARNING_FIELD:
            raise ValidationError(f"Engine '{key}' must be one of {', '.join(EARNING_FIELD)}.")
    keys = set()
    for l in d.get("leads", []):
        if l["engine"] not in d["engines"] or int(l["weekly"]) < 1 or l["key"] in keys:
            raise ValidationError(f"Lead '{l.get('title')}' needs a known engine, a unique key and a weekly target ≥ 1.")
        keys.add(l["key"])
    clean = {
        "name": d["name"], "start": d["start"].isoformat(), "end": d["end"].isoformat(), "year": int(d["year"]),
        "philosophy": d.get("philosophy", []),
        "levels": {k: str(M.money(v)) for k, v in d["levels"].items()},
        "engines": {k: {"title": e["title"], "icon": e.get("icon", "•"), "allocation": int(e.get("allocation", 0)),
                        "monthly": {str(int(m)): str(M.money(v)) for m, v in (e.get("monthly") or {}).items()}}
                    for k, e in d["engines"].items()},
        "kpis": d.get("kpis", []),
        "leads": [{**l, "from": l["from"].isoformat() if l.get("from") else None,
                   "to": l["to"].isoformat() if l.get("to") else None} for l in d.get("leads", [])],
        "non_negotiables": d.get("non_negotiables", []),
        "noise": d.get("noise", []),
    }
    for kp in clean["kpis"]:
        if kp.get("by"):
            kp["by"] = kp["by"].isoformat() if hasattr(kp["by"], "isoformat") else str(kp["by"])
    M.set_setting(s, "mission.config", json.dumps(clean))
    have = {(m.due, m.title) for m in milestones(s)}
    n = 0
    for m in d.get("milestones", []):
        if (m["due"], m["title"]) not in have:
            s.add(MissionMilestone(due=m["due"], title=m["title"], engine=m.get("engine", "")))
            n += 1
    s.flush()
    _log(s, "imported", to=f"{clean['name']}: {len(clean['kpis'])} KPIs, {len(clean['leads'])} leads, {n} milestones")
    return {"kpis": len(clean["kpis"]), "leads": len(clean["leads"]), "milestones": n}


# ---------------------------------------------------------------- weekly check-in
def get_week(s: Session, ws: dt.date) -> MissionWeek | None:
    return s.get(MissionWeek, ws)


def save_week(s: Session, ws: dt.date, data: dict, today: dt.date, note: str = "") -> MissionWeek:
    if ws.weekday() != 0:
        raise ValidationError("A check-in week starts on Monday.")
    if ws > E.week_start(today):
        raise ValidationError("You can't check in for a future week.")
    c = config(s)
    if c is None:
        raise ValidationError("Import your mission file first.")
    clean = {}
    for k, v in data.items():
        if v in (None, ""):
            continue
        if isinstance(v, bool):
            clean[k] = v
            continue
        d = Decimal(str(v))
        if d < 0:
            raise ValidationError("Numbers can't be negative - a loss goes in the note.")
        clean[k] = str(M.money(d)) if k in EARNING_FIELD.values() or k.endswith("revenue") else str(d)
    if any(clean.get(f"noise:{i}") for i in range(len(c.get("noise", [])))) and not (note or "").strip():
        raise ValidationError("You spent time on noise - note what pulled you in, so you can see the pattern.")
    if any(clean.get(f"nn:{i}") is False for i in range(len(c.get("non_negotiables", [])))) and not (note or "").strip():
        raise ValidationError("A non-negotiable slipped - note what happened and what changes next week.")
    row = s.get(MissionWeek, ws) or MissionWeek(week_start=ws)
    row.data, row.note = clean, (note or "").strip()
    s.add(row)
    s.flush()
    _log(s, "check_in", to=ws.isoformat())
    return row


def weeks(s: Session) -> dict[dt.date, dict]:
    return {w.week_start: w.data or {} for w in s.scalars(select(MissionWeek).order_by(MissionWeek.week_start))}


def check_in_due(s: Session, today: dt.date) -> dt.date | None:
    """The week to check in for: last week if it was skipped, else this week from Sunday on."""
    c = config(s)
    if not c or today < c["start"]:
        return None
    ws = E.week_start(today)
    prev = ws - dt.timedelta(days=7)
    if prev >= E.week_start(c["start"]) and get_week(s, prev) is None:
        return prev
    if today.weekday() == 6 and get_week(s, ws) is None:
        return ws
    return None


# ---------------------------------------------------------------- milestones
def milestones(s: Session) -> list[MissionMilestone]:
    return list(s.scalars(select(MissionMilestone).order_by(MissionMilestone.due, MissionMilestone.id)))


def mark_milestone(s: Session, mid: int, today: dt.date, done: bool = True) -> None:
    m = s.get(MissionMilestone, mid)
    if m is None:
        raise NotFound("Milestone not found.")
    m.done_on = today if done else None
    _log(s, "milestone_done" if done else "milestone_reopened", to=m.title)


# ---------------------------------------------------------------- the scorecard
@dataclass
class KpiRow:
    title: str
    value: Decimal | None
    target: Decimal | None
    expected: Decimal | None   # by today, for cumulative KPIs
    status: str                # ahead | on pace | behind | hit | not yet | -
    unit: str
    by: dt.date | None


@dataclass
class Report:
    config: dict
    pace: E.Pace
    engines: dict              # key -> (actual, E.Pace)
    kpis: list[KpiRow]
    streak: int
    this_week: dict            # lead key -> done
    allocation: dict           # engine -> share of lead actions
    nn_kept: tuple[int, int]   # (weeks all non-negotiables kept, weeks checked)
    noise_weeks: int
    checkins: int
    milestones: list


def report(s: Session, today: dt.date) -> Report | None:
    c = config(s)
    if not c:
        return None
    ws = weeks(s)
    year = c["year"]
    yr = [d for w, d in sorted(ws.items()) if w.year == year]
    levels = {k: Decimal(v) for k, v in c["levels"].items()}
    eng = {}
    all_monthly: dict[int, Decimal] = {}
    for key, e in c["engines"].items():
        monthly = {int(m): Decimal(v) for m, v in e["monthly"].items()}
        for m, v in monthly.items():
            all_monthly[m] = all_monthly.get(m, Decimal(0)) + v
        actual = sum((E.num(d.get(EARNING_FIELD[key])) for d in yr), Decimal(0))
        eng[key] = (actual, E.pace(actual, monthly, year, today, {"stretch": sum(monthly.values(), Decimal(0))}))
    total = sum((a for a, _ in eng.values()), Decimal(0))
    p = E.pace(total, all_monthly, year, today, levels)
    rows = []
    for k in c.get("kpis", []):
        kind = k.get("kind", "latest")
        if kind == "reserves":  # read live from Money -> Reserves
            val = sum((M.balance(f) for f in M.funds_in(s, "reserves") if f.kind == "save"), Decimal(0))
        else:
            val = E.kpi_value(kind, yr if kind != "latest" else [d for _, d in sorted(ws.items())],
                              k.get("field", ""), k.get("num", ""), k.get("den", ""))
        if val is not None and k.get("scale"):
            val = val * Decimal(str(k["scale"]))
        target = Decimal(str(k["target"])) if k.get("target") is not None else None
        by = dt.date.fromisoformat(k["by"]) if k.get("by") else None
        expected, status = None, "-"
        if kind == "sum" and target is not None and k.get("engine") in c["engines"]:
            monthly = {int(m): Decimal(v) for m, v in c["engines"][k["engine"]]["monthly"].items()}
            tot = sum(monthly.values(), Decimal(0))
            if tot:
                expected = (target * E.plan_to_date(monthly, year, today) / tot).quantize(Decimal("0.1"))
                status = "not yet" if expected == 0 else ("ahead" if (val or 0) > expected * Decimal("1.05")
                                                         else "on pace" if (val or 0) >= expected * Decimal("0.95")
                                                         else "behind")
        elif target is not None and val is not None:
            hit = val >= target if k.get("direction", "up") == "up" else val <= target
            status = "hit" if hit else ("behind" if by and today > by else "not yet")
        elif target is not None:
            status = "behind" if by and today > by else "not yet"
        rows.append(KpiRow(k["title"], val, target, expected, status, k.get("unit", ""), by))
    leads = c.get("leads", [])
    cur = ws.get(E.week_start(today), {})
    this_week = {l["key"]: int(E.num(cur.get(f"lead:{l['key']}"))) for l in leads if E.is_active(l, today)}
    checked = list(ws.values())
    nn = len(c.get("non_negotiables", []))
    kept = sum(1 for d in checked if nn and all(d.get(f"nn:{i}") is not False for i in range(nn)))
    noise = sum(1 for d in checked if any(d.get(f"noise:{i}") for i in range(len(c.get("noise", [])))))
    return Report(c, p, eng, rows, E.streak(ws, leads, today, c["start"]), this_week,
                  E.allocation(checked, leads), (kept, len(checked)), noise, len(checked),
                  [m for m in milestones(s)])


def mission_rhythm(s: Session, today: dt.date):
    """Never miss twice on relentless weeks: a week without a check-in counts as missed; this week stays open."""
    from lifeos.engines.rhythm import never_twice
    c = config(s)
    if not c:
        return never_twice([])
    ws_all = weeks(s)
    first, cur = E.week_start(c["start"]), E.week_start(today)
    out, w = [], max(first, cur - dt.timedelta(days=7 * 11))
    while w <= cur:
        data = ws_all.get(w)
        hit = E.lead_week_hit(data, c.get("leads", []), w) if data is not None else None
        out.append(True if hit else (None if w == cur else False))
        w += dt.timedelta(days=7)
    return never_twice(out)
