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
from lifeos.engines.family import rating, risk_score
from lifeos.models import Improvement, PlanEvent, Solution, Story, Venture
from lifeos.services import money as M

KINDS = {"job": "💼 Job", "business": "🌊 Business", "coaching": "🏃 Coaching"}
STAGES = ["spotted", "measured", "designed", "built", "proven", "documented"]
STAGE_ICON = {"spotted": "🔍", "measured": "📏", "designed": "🛠️", "built": "⚙️", "proven": "📈", "documented": "🧾"}
APPROACHES = {"automate": "🤖 Automate", "improve": "🔧 Improve the process", "control": "🛡️ Add a control",
              "eliminate": "✂️ Eliminate the step"}
CONTROL_TYPES = ("preventive", "detective", "corrective")
FREQUENCY = ("daily", "weekly", "monthly", "per event", "seasonal")
TYPES = {"quick": "⚡ Quick fix", "engineering": "🔩 Engineering project", "grc": "🛡️ GRC engineering project"}
HOLDS = {"blocked": "⛔ Blocked", "deferred": "⏸️ Deferred", "rejected": "🚫 Rejected"}
RISK_CATEGORIES = ("operational", "financial", "safety", "compliance", "privacy", "security", "reputational", "people")
TEST_KINDS = {"implementation": "It was built as designed", "technical": "It works correctly",
              "effectiveness": "The control actually reduces the risk"}
HEALTH = {"healthy": "🟢 healthy", "degraded": "🟡 degraded", "failing": "🔴 failing", "unknown": "⚪ unknown"}
DATA_CLASSES = ("public", "internal", "confidential")
APPROVALS = ("not needed", "pending", "approved", "denied")
SHARING = {"shareable": "Shareable", "anonymize": "Share without names", "private": "Never share"}
SOLUTION_KINDS = ("script", "control design", "SOP", "workflow", "methodology", "template", "report")
TEXT_FIELDS = ("title", "pain", "risk", "fix", "tools", "evidence", "before_metric", "after_metric", "current_workflow",
               "root_cause", "contributing", "existing_controls", "control_owner", "requirements", "technologies",
               "architecture", "integrations", "data_flow", "decisions", "challenges", "repo", "errors_before",
               "errors_after", "maintenance", "hold_reason")
RATE_FIELDS = ("impact", "effort", "likelihood", "risk_impact", "residual_likelihood", "residual_impact")
MONEY_FIELDS = ("cost_monthly", "impl_cost", "maint_cost_annual", "revenue_annual", "costs_avoided_annual", "impl_hours")
CHOICE_FIELDS = {"kind": tuple(TYPES), "risk_category": ("",) + RISK_CATEGORIES, "value_basis": ("estimated", "validated"),
                 "control_health": tuple(HEALTH), "data_class": DATA_CLASSES, "approval": APPROVALS,
                 "sharing": tuple(SHARING), "frequency": FREQUENCY}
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
                description: str = "", governed: bool | None = None, workspace: str | None = None) -> Venture:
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
                description=(description or "").strip(), governed=(kind == "job") if governed is None else bool(governed),
                workspace=workspace or (get_venture(s, parent_id).workspace if parent_id else None))
    s.add(v)
    s.flush()
    return v


def update_venture(s: Session, vid: int, *, role: str | None = None, governed: bool | None = None,
                   description: str | None = None) -> Venture:
    v = get_venture(s, vid)
    if role is not None:
        v.role = role.strip()
    if governed is not None:
        v.governed = bool(governed)
    if description is not None:
        v.description = description.strip()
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


def spot(s: Session, venture_id: int, title: str, today: dt.date, *, pain: str = "", frequency: str = "weekly",
         kind: str = "quick") -> Improvement:
    v = get_venture(s, venture_id)
    if kind not in TYPES:
        raise ValidationError("Type is quick, engineering or grc.")
    title = (title or "").strip()
    if len(title) < 4:
        raise ValidationError("Name the pain point in a few words.")
    if frequency not in FREQUENCY:
        raise ValidationError(f"Frequency is one of {', '.join(FREQUENCY)}.")
    i = Improvement(venture_id=venture_id, title=title[:200], pain=(pain or "").strip(), frequency=frequency,
                    created_on=today, updated_on=today, units=[], kind=kind, tests=[], learning_needs=[], solutions=[],
                    data_class="confidential" if v.governed else "internal",
                    approval="pending" if v.governed else "not needed",
                    sharing="anonymize" if v.governed else "shareable")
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
    for k in TEXT_FIELDS:
        if f.get(k) is not None:
            setattr(i, k, str(f[k]).strip())
    if f.get("title") is not None and len(i.title) < 4:
        raise ValidationError("Name the pain point in a few words.")
    for k, allowed in CHOICE_FIELDS.items():
        if f.get(k) is not None:
            if f[k] not in allowed:
                raise ValidationError(f"{k.replace('_', ' ')} must be one of: {', '.join(x for x in allowed if x)}.")
            setattr(i, k, f[k])
    for k in RATE_FIELDS:
        if k in f:
            setattr(i, k, _rate(f[k]))
    for k in ("minutes_lost", "minutes_saved", "review_every"):
        if k in f:
            v = f[k]
            setattr(i, k, None if v in (None, "", 0) else int(v))
    for k in MONEY_FIELDS:
        if k in f:
            setattr(i, k, None if f[k] in (None, "", 0, "0") else M.money(f[k]))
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


def _passed(i: Improvement, kinds: tuple[str, ...]) -> bool:
    return any(x.get("result") == "pass" and x.get("kind") in kinds for x in (i.tests or []))


def _open_failures(i: Improvement) -> list[dict]:
    return [x for x in (i.tests or []) if x.get("result") == "fail" and not x.get("remediation")]


def missing_for(i: Improvement, stage: str) -> list[str]:
    """What has to be filled in before moving to `stage`. Requirements scale with the initiative type:
    a quick fix needs the basics; an engineering project adds root cause, technical docs and a technical test;
    a GRC engineering project adds the risk assessment, control design, an effectiveness test and monitoring."""
    k = i.kind or "quick"
    at = lambda st: STAGES.index(stage) >= STAGES.index(st)
    need = []
    if at("measured"):
        if not (i.minutes_lost or i.cost_monthly or i.risk):
            need.append("its cost (minutes/week or $/month) or the risk")
        if i.impact is None or i.effort is None:
            need.append("impact and effort (1-5)")
        if k == "grc" and not (i.risk_category and i.likelihood and i.risk_impact):
            need.append("the risk assessment (category, likelihood, impact)")
    if at("designed"):
        if k in ("engineering", "grc") and not i.root_cause:
            need.append("the root cause (why it happens)")
        if not i.approach:
            need.append("an approach (automate / improve / control / eliminate)")
        if not i.fix:
            need.append("the fix")
        if (i.approach == "control" or k == "grc") and not i.control_type:
            need.append("the control type")
        if k == "grc":
            if not i.existing_controls:
                need.append("existing controls and why they aren't enough")
            if not i.control_owner:
                need.append("a control owner")
            if not (i.residual_likelihood and i.residual_impact):
                need.append("the target residual risk")
    if at("built"):
        if not i.evidence:
            need.append("implementation evidence (where the proof is)")
        if k == "engineering" and not (i.technologies and (i.architecture or i.data_flow)):
            need.append("technical documentation (technologies + architecture or data flow)")
        if i.approval != "approved" and i.approval != "not needed":
            need.append("approval to deploy (employer/school environment)")
    if at("proven"):
        if not (i.before_metric and i.after_metric):
            need.append("before and after metrics")
        if k == "engineering" and not _passed(i, ("technical", "effectiveness")):
            need.append("a passed technical test")
        if k == "grc" and not _passed(i, ("effectiveness",)):
            need.append("a passed control-effectiveness test")
        if _open_failures(i):
            need.append("remediation for the failed test(s)")
    if at("documented"):
        if i.sharing == "private":
            need.append("sharing permission (it's marked 'never share')")
        if k == "grc" and not i.review_every:
            need.append("a monitoring cadence (review every N days)")
    return need


def advance(s: Session, iid: int, stage: str, today: dt.date) -> Improvement:
    i = get(s, iid)
    if stage not in STAGES:
        raise ValidationError("Unknown stage.")
    if i.hold:
        raise ValidationError(f"It's {i.hold} - reopen it first.")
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
    return sorted(rows, key=lambda i: (i.hold == "rejected", STAGES.index(i.status) == len(STAGES) - 1,
                                       -(priority(i) or 0), i.id))


# ---------------------------------------------------------------- portfolio outputs (from your fields only)
GENERIC = {"job": "an employer", "coaching": "a coaching program", "business": "a small business"}


def _where(s: Session, i: Improvement) -> str:
    v = get_venture(s, i.venture_id)
    if i.sharing == "anonymize":
        return GENERIC.get(v.kind, "an organization") + (f", as {v.role}" if v.role else "")
    return label(s, v) + (f" as {v.role}" if v.role else "")


def _verb(i: Improvement) -> str:
    return {"automate": "automated it", "improve": "redesigned the process", "eliminate": "eliminated the step",
            "control": f"designed a {i.control_type or ''} control".replace("  ", " ")}.get(i.approach, "fixed it")


def _check_shareable(s: Session, i: Improvement) -> None:
    if STAGES.index(i.status) < STAGES.index("proven"):
        raise ValidationError("Portfolio material needs a proven result - a proposal isn't an accomplishment.")
    if i.sharing == "private":
        raise ValidationError("This initiative is marked 'never share'.")


def write_up(s: Session, i: Improvement) -> str:
    """GRC case study. Only uses what you entered; nothing is estimated or embellished."""
    cost = [x for x in (f"about {i.minutes_lost} minutes a week" if i.minutes_lost else "",
                        f"{M.fmt(i.cost_monthly)} a month" if i.cost_monthly else "") if x]
    lines = [f"**Situation.** At {_where(s, i)}, {i.pain or i.title.lower()}"
             + (f" - costing {' and '.join(cost)}" if cost else "") + "."]
    if i.root_cause:
        lines.append(f"**Root cause.** {i.root_cause}" + (f" Contributing: {i.contributing}" if i.contributing else ""))
    inh = risk_score(i.likelihood, i.risk_impact)
    res = risk_score(i.residual_likelihood, i.residual_impact)
    if i.risk or inh:
        lines.append("**Risk.** " + (i.risk or "") + (f" Assessed {rating(inh)} ({inh})" if inh else "")
                     + (f" → residual {rating(res)} ({res})" if res else "") + ".")
    if i.existing_controls:
        lines.append(f"**Existing controls.** {i.existing_controls}")
    lines.append(f"**Action.** I {_verb(i)}: {i.fix}" + (f" (using {i.tools or i.technologies})" if (i.tools or i.technologies) else "")
                 + (f"; owner: {i.control_owner}" if i.control_owner else "") + ".")
    if i.before_metric or i.after_metric:
        lines.append(f"**Result.** {i.before_metric or '?'} → {i.after_metric or '?'}"
                     + (f"; about {i.minutes_saved} minutes a week back" if i.minutes_saved else "")
                     + (f"; errors {i.errors_before} → {i.errors_after}" if i.errors_before and i.errors_after else "") + ".")
    tests = [x for x in (i.tests or []) if x.get("result") in ("pass", "fail")]
    if tests:
        passed = sum(x["result"] == "pass" for x in tests)
        lines.append(f"**Testing.** {passed} of {len(tests)} test(s) passed"
                     + (" (control effectiveness tested)" if _passed(i, ("effectiveness",)) else "") + ".")
    if i.evidence:
        lines.append(f"**Evidence.** {i.evidence}")
    lines.append("**GRC lens.** Identified the risk, designed a "
                 + (f"{i.control_type} control" if i.control_type else "fix")
                 + ", documented evidence, and measured the result - the same loop as a control lifecycle.")
    return "\n\n".join(lines)


def outputs(s: Session, i: Improvement) -> dict[str, str]:
    """STAR answer, résumé bullet, GRC case study and technical summary - only for proven, shareable work."""
    _check_shareable(s, i)
    star = (f"S: At {_where(s, i)}, {i.pain or i.title.lower()}.\n"
            f"T: Reduce {'the risk: ' + i.risk if i.risk else 'the time and errors it caused'}.\n"
            f"A: I {_verb(i)} - {i.fix}" + (f" (root cause: {i.root_cause})" if i.root_cause else "") + ".\n"
            f"R: {i.before_metric} → {i.after_metric}" + (f"; validated by testing" if _passed(i, ("technical", "effectiveness")) else "") + ".")
    verb = {"automate": "Automated", "improve": "Redesigned", "eliminate": "Eliminated",
            "control": f"Designed and implemented a {i.control_type or ''} control for".replace("  ", " ")}.get(i.approach, "Improved")
    bullet = f"{verb} {i.title[0].lower() + i.title[1:]} at {_where(s, i).split(' as ')[0]}, taking it from {i.before_metric} to {i.after_metric}"
    if i.value_basis == "validated":
        v = value(i)
        if v.annual_net:
            bullet += f" (about {M.fmt(v.annual_net)} a year in validated value)"
    tech = []
    for lab, f in (("Technologies", i.technologies or i.tools), ("Architecture", i.architecture),
                   ("Integrations", i.integrations), ("Data flow", i.data_flow), ("Key decisions", i.decisions),
                   ("Challenges", i.challenges), ("Repository", i.repo)):
        if f:
            tech.append(f"**{lab}.** {f}")
    if i.tests:
        tech.append("**Tests.** " + "; ".join(f"{x.get('objective')} - {x.get('result', 'not run')}" for x in i.tests))
    return {"star": star, "resume": bullet + ".", "case_study": write_up(s, i),
            "technical": "\n\n".join(tech) if tech else "Add technologies, architecture or data flow to generate this."}


def send_to_story_bank(s: Session, iid: int, today: dt.date) -> Story:
    """Turn a proven improvement into a STAR interview story (Jobs → Story bank) and mark it documented."""
    from lifeos.services import jobs as JB
    i = get(s, iid)
    _check_shareable(s, i)
    skills = ["GRC", "process improvement"] + (["automation"] if i.approach == "automate" else []) + \
             ([f"{i.control_type} controls"] if i.control_type else []) + (["control testing"] if i.tests else [])
    st = i.story_id and s.get(Story, i.story_id)
    fields = dict(situation=f"{_where(s, i)}: {i.pain or i.title}",
                  task=f"Reduce the cost/risk: {i.risk or i.title}",
                  action=f"{APPROACHES.get(i.approach, '')}: {i.fix}" + (f" (tools: {i.tools or i.technologies})" if (i.tools or i.technologies) else ""),
                  result=f"{i.before_metric} → {i.after_metric}" + (f"; evidence: {i.evidence}" if i.evidence else ""))
    name = i.title if i.sharing == "anonymize" else f"{i.title} ({get_venture(s, i.venture_id).name})"
    if st:
        JB.update_story(s, st.id, title=name, skills=skills, **fields)
    else:
        st = JB.add_story(s, name, today, skills=skills, **fields)
        i.story_id = st.id
    advance(s, i.id, "documented", today)
    return st


# ---------------------------------------------------------------- holds (blocked / deferred / rejected / reopened)
def set_hold(s: Session, iid: int, state: str | None, reason: str = "") -> Improvement:
    i = get(s, iid)
    if state is not None:
        if state not in HOLDS:
            raise ValidationError("Blocked, deferred or rejected.")
        if not (reason or "").strip():
            raise ValidationError("Say why - it's how you'll know when to pick it back up.")
        _log(s, i, "hold", frm=i.hold, to=f"{state}: {reason.strip()}")
        i.hold, i.hold_reason = state, reason.strip()
    else:
        _log(s, i, "reopened", frm=i.hold)
        i.hold, i.hold_reason = None, ""
    s.flush()
    return i


# ---------------------------------------------------------------- testing
def add_test(s: Session, iid: int, today: dt.date, *, objective: str, expected: str, kind: str = "technical",
             actual: str = "", result: str = "", exceptions: str = "", remediation: str = "") -> Improvement:
    i = get(s, iid)
    if not (objective or "").strip() or not (expected or "").strip():
        raise ValidationError("A test needs an objective and an expected result.")
    if kind not in TEST_KINDS:
        raise ValidationError(f"Test kind is one of {', '.join(TEST_KINDS)}.")
    if result not in ("", "pass", "fail"):
        raise ValidationError("Result is pass or fail (or leave it blank until run).")
    if result and not (actual or "").strip():
        raise ValidationError("Record the actual result before marking pass or fail.")
    i.tests = list(i.tests or []) + [{"objective": objective.strip(), "expected": expected.strip(), "kind": kind,
                                     "actual": (actual or "").strip(), "result": result,
                                     "exceptions": (exceptions or "").strip(), "remediation": (remediation or "").strip(),
                                     "tested_on": today.isoformat() if result else ""}]
    _log(s, i, "test", to=f"{kind}: {objective.strip()} - {result or 'planned'}")
    s.flush()
    return i


def record_test(s: Session, iid: int, idx: int, today: dt.date, *, actual: str, result: str, exceptions: str = "",
                remediation: str = "") -> Improvement:
    i = get(s, iid)
    tests = list(i.tests or [])
    if not 0 <= idx < len(tests):
        raise NotFound("Test not found.")
    if result not in ("pass", "fail") or not (actual or "").strip():
        raise ValidationError("Record the actual result and pass or fail.")
    tests[idx] = {**tests[idx], "actual": actual.strip(), "result": result, "exceptions": (exceptions or "").strip(),
                  "remediation": (remediation or "").strip(), "tested_on": today.isoformat()}
    i.tests = tests
    _log(s, i, "test_result", to=f"{tests[idx]['objective']} - {result}")
    s.flush()
    return i


# ---------------------------------------------------------------- learning needs (work drives the curriculum)
def add_need(s: Session, iid: int, need: str, unit: str | None = None) -> Improvement:
    i = get(s, iid)
    if len((need or "").strip()) < 3:
        raise ValidationError("What do you need to learn?")
    i.learning_needs = list(i.learning_needs or []) + [{"need": need.strip(), "unit": unit}]
    s.flush()
    return i


def link_need(s: Session, iid: int, idx: int, unit: str | None) -> Improvement:
    i = get(s, iid)
    needs = list(i.learning_needs or [])
    if not 0 <= idx < len(needs):
        raise NotFound("Learning need not found.")
    needs[idx] = {**needs[idx], "unit": unit}
    i.learning_needs = needs
    s.flush()
    return i


def need_status(i: Improvement, n: dict) -> str:
    if n.get("unit") and n["unit"] in (i.units or []):
        return "applied"
    return "learning" if n.get("unit") else "open"


def all_needs(s: Session) -> list[tuple[Improvement, int, dict, str]]:
    out = []
    for i in improvements(s):
        if i.hold == "rejected":
            continue
        for idx, n in enumerate(i.learning_needs or []):
            out.append((i, idx, n, need_status(i, n)))
    return out


# ---------------------------------------------------------------- business value
@dataclass(frozen=True)
class Value:
    annual_hours: Decimal
    hours_value: Decimal
    revenue: Decimal
    avoided: Decimal
    maint: Decimal
    impl_cost: Decimal
    annual_net: Decimal
    first_year_net: Decimal
    basis: str


def value(i: Improvement, hourly: Decimal | None = None) -> Value:
    z = Decimal(0)
    hours = (Decimal(i.minutes_saved or 0) * 52 / 60).quantize(Decimal("0.1"))
    hv = (hours * hourly).quantize(M.CENT) if hourly else z
    rev, av, mt, ic = (i.revenue_annual or z), (i.costs_avoided_annual or z), (i.maint_cost_annual or z), (i.impl_cost or z)
    net = hv + rev + av - mt
    return Value(hours, hv, rev, av, mt, ic, net, net - ic, i.value_basis or "estimated")


# ---------------------------------------------------------------- continuous monitoring
def validate_now(s: Session, iid: int, health: str, today: dt.date, note: str = "") -> Improvement:
    i = get(s, iid)
    if health not in HEALTH or health == "unknown":
        raise ValidationError("Health is healthy, degraded or failing.")
    i.last_validated, i.control_health = today, health
    if note:
        i.maintenance = (i.maintenance + f"\n{today:%b %d}: {note.strip()}").strip()
    _log(s, i, "validated", to=health)
    s.flush()
    return i


def review_due(i: Improvement, today: dt.date) -> bool:
    if not i.review_every or STAGES.index(i.status) < STAGES.index("built") or i.hold == "rejected":
        return False
    last = i.last_validated or i.updated_on
    return today >= last + dt.timedelta(days=i.review_every)


# ---------------------------------------------------------------- reusable solution library
def add_solution(s: Session, title: str, kind: str, today: dt.date, *, ownership: str, description: str = "",
                 location: str = "", source_id: int | None = None, tags: str = "") -> Solution:
    if not (title or "").strip():
        raise ValidationError("Name the solution.")
    if kind not in SOLUTION_KINDS:
        raise ValidationError(f"Kind is one of {', '.join(SOLUTION_KINDS)}.")
    if ownership not in ("owned", "permission"):
        raise ValidationError("Only save what you own or have permission to reuse - never an employer's confidential work.")
    if source_id is not None:
        get(s, source_id)
    sol = Solution(title=title.strip()[:200], kind=kind, ownership=ownership, description=(description or "").strip(),
                   location=(location or "").strip(), source_id=source_id, tags=(tags or "").strip(), created_on=today)
    s.add(sol)
    s.flush()
    return sol


def solutions(s: Session) -> list[Solution]:
    return list(s.scalars(select(Solution).order_by(Solution.kind, Solution.title)))


def use_solution(s: Session, iid: int, sid: int) -> Improvement:
    i = get(s, iid)
    if s.get(Solution, sid) is None:
        raise NotFound("Solution not found.")
    i.solutions = list(dict.fromkeys(list(i.solutions or []) + [sid]))
    s.flush()
    return i


def reuse_count(s: Session, sid: int) -> int:
    return sum(sid in (i.solutions or []) for i in improvements(s))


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


@dataclass
class Intel:
    opportunities: int
    implemented: int
    annual_hours: Decimal
    value_validated: Decimal
    value_estimated: Decimal
    controls: int
    test_pass_rate: float | None
    portfolio: int
    skills: int
    reusable: int
    reviews_due: int
    by_venture: dict


def intel(s: Session, rows: list[Improvement], today: dt.date) -> Intel:
    hourly = M.hourly_rate(s)
    live = [i for i in rows if i.hold != "rejected"]
    built = [i for i in live if STAGES.index(i.status) >= STAGES.index("built")]
    tests = [x for i in live for x in (i.tests or []) if x.get("result") in ("pass", "fail")]
    skills = {t_.strip().lower() for i in built for t_ in (i.technologies or i.tools or "").split(",") if t_.strip()}
    skills |= {u for i in built for u in (i.units or [])}
    vv = ve = Decimal(0)
    by: dict[str, Decimal] = {}
    for i in built:
        v = value(i, hourly)
        if v.basis == "validated":
            vv += v.annual_net
        else:
            ve += v.annual_net
        top = get_venture(s, i.venture_id)
        top = get_venture(s, top.parent_id) if top.parent_id else top
        by[top.name] = by.get(top.name, Decimal(0)) + v.annual_net
    return Intel(len(live), len(built), sum((value(i).annual_hours for i in built), Decimal(0)), vv, ve,
                 sum(1 for i in built if i.approach == "control" or i.kind == "grc"),
                 (sum(x["result"] == "pass" for x in tests) / len(tests)) if tests else None,
                 sum(i.status == "documented" for i in live), len(skills), len(solutions(s)),
                 sum(review_due(i, today) for i in live), by)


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
                                                  description=v.get("description", ""), governed=v.get("governed"))
            nv += 1
        else:  # update what the file says about an existing venture (never deletes)
            update_venture(s, have[v["name"].lower()].id, role=v.get("role"), governed=v.get("governed"),
                           description=v.get("description"))
        vid = have[v["name"].lower()].id
        for p in v.get("pain_points", []):
            existing = improvements(s, [vid])
            code = str(p.get("code", "")).strip()
            match = next((i for i in existing if (code and i.title.lower().startswith(code.lower()))
                          or i.title.lower() == p["title"].lower()), None)
            if match is None:
                i = spot(s, vid, p["title"], today, pain=p.get("pain", ""), frequency=p.get("frequency", "weekly"),
                         kind=p.get("type", "quick"))
                ni += 1
            else:  # refresh: the title, and only fields that are still blank - never overwrite what you wrote
                i = match
                if p["title"] != i.title:
                    update(s, i.id, today, title=p["title"])
                if p.get("type") and i.kind == "quick" and i.status == "spotted":
                    update(s, i.id, today, kind=p["type"])
            blanks = {f: p.get(f) for f in ("pain", "risk", "current_workflow", "contributing", "existing_controls",
                                            "requirements", "fix", "control_owner", "risk_category")
                      if p.get(f) and not getattr(i, f)}
            if p.get("approach") and not i.approach:
                blanks["approach"] = p["approach"]
            if p.get("control_type") and not i.control_type:
                blanks["control_type"] = p["control_type"]
            for f in ("data_class", "approval", "sharing"):
                if p.get(f):
                    blanks[f] = p[f]
            if p.get("frequency") and match is not None:
                blanks["frequency"] = p["frequency"]
            if blanks:
                update(s, i.id, today, **blanks)
            have_needs = {n["need"].lower() for n in (i.learning_needs or [])}
            for need in p.get("learning_needs", []):
                if need.lower() not in have_needs:
                    add_need(s, i.id, need)
                    have_needs.add(need.lower())
            have_tests = {x["objective"].lower() for x in (i.tests or [])}
            for tst in p.get("tests", []):
                if tst["objective"].lower() not in have_tests:
                    add_test(s, i.id, today, objective=tst["objective"], expected=tst["expected"],
                             kind=tst.get("kind", "technical"))
                    have_tests.add(tst["objective"].lower())
    have_sol = {x.title.lower() for x in solutions(s)}
    for sol in d.get("solutions", []):
        if sol["title"].lower() not in have_sol:
            add_solution(s, sol["title"], sol.get("kind", "script"), today, ownership=sol["ownership"],
                         description=sol.get("description", ""), location=sol.get("location", ""), tags=sol.get("tags", ""))
    return {"ventures": nv, "pain_points": ni}
