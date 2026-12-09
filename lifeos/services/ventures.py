"""Ventures: improve the places you work and run, the GRC-engineer way - and turn every fix into portfolio proof.

Pipeline for each pain point: spotted → measured → designed → built → proven → documented.
- Measured needs the cost (minutes/week or $/month) or the risk, plus impact and effort (1-5).
- Designed needs an approach (automate / improve / control / eliminate) and the fix; a control needs its type.
- Built needs evidence (where the proof lives). Proven needs before → after. Documented = a portfolio write-up,
  generated from your fields in GRC language, sent to the Story bank for interviews.
Nothing is invented: the write-up only uses what you entered."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.errors import NotFound, ValidationError
from lifeos.models import Improvement, PlanEvent, Story, Venture
from lifeos.services import money as M

KINDS = {"job": "💼 Job", "business": "🌊 Business", "coaching": "🏃 Coaching"}
STAGES = ["spotted", "measured", "designed", "built", "proven", "documented"]
STAGE_ICON = {"spotted": "🔍", "measured": "📏", "designed": "🛠️", "built": "⚙️", "proven": "📈", "documented": "🧾"}
APPROACHES = {"automate": "🤖 Automate", "improve": "🔧 Improve the process", "control": "🛡️ Add a control",
              "eliminate": "✂️ Eliminate the step"}
CONTROL_TYPES = ("preventive", "detective", "corrective")
FREQUENCY = ("daily", "weekly", "monthly", "per event", "seasonal")
# Questions that find pain points anywhere (the GRC-engineer's walk-through).
DISCOVERY = [
    "What do you do by hand that follows the same steps every time?",
    "Where does information get copied from one place to another (texts → sheet, paper → app)?",
    "What breaks when one specific person is out (single point of failure)?",
    "What do you only find out about after it went wrong (no detective control)?",
    "Where do approvals, payments or handoffs stall because nobody owns the next step?",
    "What could get you in trouble if someone audited it tomorrow (waivers, safety, money, privacy)?",
    "Which questions do customers, athletes or teammates ask over and over?",
    "What report or count do you assemble manually every week?",
]


def _log(s: Session, i: Improvement, event: str, frm=None, to=None) -> None:
    s.add(PlanEvent(entity_type="improvement", entity_code=f"I{i.id}", event_type=event,
                    from_value=None if frm is None else str(frm)[:200], to_value=None if to is None else str(to)[:200]))
    s.flush()


# ---------------------------------------------------------------- ventures
def add_venture(s: Session, name: str, *, kind: str = "business", role: str = "", parent_id: int | None = None,
                description: str = "") -> Venture:
    name = (name or "").strip()
    if not name:
        raise ValidationError("Name the venture.")
    if kind not in KINDS:
        raise ValidationError(f"Kind is one of {', '.join(KINDS)}.")
    if parent_id is not None:
        parent = get_venture(s, parent_id)
        if parent.parent_id is not None:
            raise ValidationError("Keep it to two levels (a brand and its programs).")
    if s.scalar(select(Venture).where(Venture.name.ilike(name), Venture.active.is_(True))):
        raise ValidationError(f"{name} already exists.")
    v = Venture(name=name[:120], kind=kind, role=(role or "").strip(), parent_id=parent_id,
                description=(description or "").strip())
    s.add(v)
    s.flush()
    return v


def get_venture(s: Session, vid: int) -> Venture:
    v = s.get(Venture, vid)
    if v is None:
        raise NotFound("Venture not found.")
    return v


def ventures(s: Session) -> list[Venture]:
    """Parents first, each followed by its programs."""
    rows = list(s.scalars(select(Venture).where(Venture.active.is_(True)).order_by(Venture.id)))
    out = []
    for p in [v for v in rows if v.parent_id is None]:
        out.append(p)
        out += [c for c in rows if c.parent_id == p.id]
    return out


def family(s: Session, vid: int) -> list[int]:
    """A venture and its programs."""
    return [vid] + [v.id for v in ventures(s) if v.parent_id == vid]


def label(s: Session, v: Venture) -> str:
    if v.parent_id:
        return f"{get_venture(s, v.parent_id).name} › {v.name}"
    return v.name


# ---------------------------------------------------------------- improvements
def _rate(v) -> int | None:
    if v in (None, "", "-"):
        return None
    i = int(v)
    if not 1 <= i <= 5:
        raise ValidationError("Impact and effort are 1 (low) to 5 (high).")
    return i


def spot(s: Session, venture_id: int, title: str, today: dt.date, *, pain: str = "", frequency: str = "weekly") -> Improvement:
    get_venture(s, venture_id)
    title = (title or "").strip()
    if len(title) < 4:
        raise ValidationError("Name the pain point in a few words.")
    if frequency not in FREQUENCY:
        raise ValidationError(f"Frequency is one of {', '.join(FREQUENCY)}.")
    i = Improvement(venture_id=venture_id, title=title[:200], pain=(pain or "").strip(), frequency=frequency,
                    created_on=today, updated_on=today, units=[])
    s.add(i)
    s.flush()
    _log(s, i, "spotted", to=i.title)
    return i


def get(s: Session, iid: int) -> Improvement:
    i = s.get(Improvement, iid)
    if i is None:
        raise NotFound("Pain point not found.")
    return i


def update(s: Session, iid: int, today: dt.date, **f) -> Improvement:
    i = get(s, iid)
    for k in ("title", "pain", "risk", "fix", "tools", "evidence", "before_metric", "after_metric"):
        if f.get(k) is not None:
            setattr(i, k, str(f[k]).strip())
    if f.get("frequency") is not None:
        if f["frequency"] not in FREQUENCY:
            raise ValidationError("Unknown frequency.")
        i.frequency = f["frequency"]
    for k in ("impact", "effort"):
        if k in f:
            setattr(i, k, _rate(f[k]))
    for k in ("minutes_lost", "minutes_saved"):
        if k in f:
            v = f[k]
            setattr(i, k, None if v in (None, "", 0) else int(v))
    if "cost_monthly" in f:
        i.cost_monthly = None if f["cost_monthly"] in (None, "", 0, "0") else M.money(f["cost_monthly"])
    if f.get("approach") is not None:
        if f["approach"] and f["approach"] not in APPROACHES:
            raise ValidationError("Unknown approach.")
        i.approach = f["approach"]
    if f.get("control_type") is not None:
        if f["control_type"] and f["control_type"] not in CONTROL_TYPES:
            raise ValidationError("Control type is preventive, detective or corrective.")
        i.control_type = f["control_type"]
    if f.get("units") is not None:
        i.units = list(dict.fromkeys(f["units"]))
    i.updated_on = today
    s.flush()
    return i


def missing_for(i: Improvement, stage: str) -> list[str]:
    """What has to be filled in before a pain point can move to `stage` - the evidence trail, enforced."""
    need = []
    if STAGES.index(stage) >= STAGES.index("measured"):
        if not (i.minutes_lost or i.cost_monthly or i.risk):
            need.append("its cost (minutes/week or $/month) or the risk")
        if i.impact is None or i.effort is None:
            need.append("impact and effort (1-5)")
    if STAGES.index(stage) >= STAGES.index("designed"):
        if not i.approach:
            need.append("an approach (automate / improve / control / eliminate)")
        if not i.fix:
            need.append("the fix")
        if i.approach == "control" and not i.control_type:
            need.append("the control type")
    if STAGES.index(stage) >= STAGES.index("built") and not i.evidence:
        need.append("evidence (where the proof is)")
    if STAGES.index(stage) >= STAGES.index("proven") and not (i.before_metric and i.after_metric):
        need.append("before and after metrics")
    return need


def advance(s: Session, iid: int, stage: str, today: dt.date) -> Improvement:
    i = get(s, iid)
    if stage not in STAGES:
        raise ValidationError("Unknown stage.")
    miss = missing_for(i, stage)
    if miss:
        raise ValidationError(f"Before '{stage}': add " + "; ".join(miss) + ".")
    if stage != i.status:
        _log(s, i, "stage", frm=i.status, to=stage)
        i.status, i.updated_on = stage, today
    return i


def priority(i: Improvement) -> float | None:
    """Impact over effort - quick wins (high impact, low effort) first."""
    if i.impact is None or i.effort is None:
        return None
    return i.impact / i.effort


def is_quick_win(i: Improvement) -> bool:
    return (i.impact or 0) >= 4 and (i.effort or 9) <= 2


def improvements(s: Session, venture_ids: list[int] | None = None) -> list[Improvement]:
    q = select(Improvement)
    if venture_ids:
        q = q.where(Improvement.venture_id.in_(venture_ids))
    rows = list(s.scalars(q))
    return sorted(rows, key=lambda i: (STAGES.index(i.status) == len(STAGES) - 1, -(priority(i) or 0), i.id))


# ---------------------------------------------------------------- portfolio write-up (from your fields only)
def write_up(s: Session, i: Improvement) -> str:
    v = get_venture(s, i.venture_id)
    role = f" as {v.role}" if v.role else ""
    cost = []
    if i.minutes_lost:
        cost.append(f"about {i.minutes_lost} minutes a week")
    if i.cost_monthly:
        cost.append(f"{M.fmt(i.cost_monthly)} a month")
    lines = [f"**Situation.** At {label(s, v)}{role}, {i.pain or i.title.lower()}"
             + (f" - costing {' and '.join(cost)}" if cost else "") + "."]
    if i.risk:
        lines.append(f"**Risk.** If it continued: {i.risk}")
    act = {"automate": "automated it", "improve": "redesigned the process", "eliminate": "eliminated the step",
           "control": f"designed a {i.control_type or ''} control".replace("  ", " ")}.get(i.approach, "fixed it")
    lines.append(f"**Action.** I {act}: {i.fix}" + (f" (using {i.tools})" if i.tools else "") + ".")
    if i.before_metric or i.after_metric:
        lines.append(f"**Result.** {i.before_metric or '?'} → {i.after_metric or '?'}"
                     + (f"; about {i.minutes_saved} minutes a week back" if i.minutes_saved else "") + ".")
    if i.evidence:
        lines.append(f"**Evidence.** {i.evidence}")
    lines.append("**GRC lens.** Identified the risk, designed a "
                 + (f"{i.control_type} control" if i.control_type else "fix")
                 + ", documented evidence, and measured the result - the same loop as a control lifecycle.")
    return "\n\n".join(lines)


def send_to_story_bank(s: Session, iid: int, today: dt.date) -> Story:
    """Turn a proven improvement into a STAR interview story (Jobs → Story bank) and mark it documented."""
    from lifeos.services import jobs as JB
    i = get(s, iid)
    if STAGES.index(i.status) < STAGES.index("proven"):
        raise ValidationError("Prove it first (before → after) - a story without a result is just a plan.")
    v = get_venture(s, i.venture_id)
    skills = ["GRC", "process improvement"] + (["automation"] if i.approach == "automate" else []) + \
             ([f"{i.control_type} controls"] if i.control_type else [])
    st = i.story_id and s.get(Story, i.story_id)
    fields = dict(situation=f"{label(s, v)}{' - ' + v.role if v.role else ''}: {i.pain or i.title}",
                  task=f"Reduce the cost/risk: {i.risk or i.title}",
                  action=f"{APPROACHES.get(i.approach, '')}: {i.fix}" + (f" (tools: {i.tools})" if i.tools else ""),
                  result=f"{i.before_metric} → {i.after_metric}" + (f"; evidence: {i.evidence}" if i.evidence else ""))
    if st:
        JB.update_story(s, st.id, title=i.title, skills=skills, **fields)
    else:
        st = JB.add_story(s, f"{i.title} ({v.name})", today, skills=skills, **fields)
        i.story_id = st.id
    advance(s, i.id, "documented", today)
    return st


# ---------------------------------------------------------------- dashboard numbers
@dataclass
class Stats:
    total: int
    by_stage: dict
    quick_wins: int
    minutes_saved: int
    minutes_lost_open: int
    cost_open: Decimal
    portfolio: int


def stats(rows: list[Improvement]) -> Stats:
    open_ = [i for i in rows if STAGES.index(i.status) < STAGES.index("proven")]
    return Stats(len(rows), {st: sum(i.status == st for i in rows) for st in STAGES},
                 sum(is_quick_win(i) for i in open_), sum(i.minutes_saved or 0 for i in rows),
                 sum(i.minutes_lost or 0 for i in open_), sum((i.cost_monthly or Decimal(0) for i in open_), Decimal(0)),
                 sum(i.status == "documented" for i in rows))


# ---------------------------------------------------------------- import
def import_text(s: Session, text: str, today: dt.date) -> dict:
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    have = {v.name.lower(): v for v in ventures(s)}
    nv = ni = 0
    for v in d.get("ventures", []):
        parent = have.get(str(v.get("under", "")).lower()) if v.get("under") else None
        if v["name"].lower() not in have:
            have[v["name"].lower()] = add_venture(s, v["name"], kind=v.get("kind", "business"), role=v.get("role", ""),
                                                  parent_id=parent.id if parent else None,
                                                  description=v.get("description", ""))
            nv += 1
        cur = {i.title.lower() for i in improvements(s, [have[v["name"].lower()].id])}
        for p in v.get("pain_points", []):
            if p["title"].lower() in cur:
                continue
            i = spot(s, have[v["name"].lower()].id, p["title"], today, pain=p.get("pain", ""),
                     frequency=p.get("frequency", "weekly"))
            update(s, i.id, today, risk=p.get("risk"))
            ni += 1
    return {"ventures": nv, "pain_points": ni}
