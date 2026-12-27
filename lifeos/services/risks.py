"""Personal risk register and CAPA log.

Risks: likelihood × impact before and after controls, an owner (you), a review date, and an optional link to the KRI
that warns you early. Every change is logged in risk_events (append-only).
CAPA: a setback becomes facts, your part, the root cause and a control upgrade. The upgrade is a task in the Governance
workspace (so it gets a tier, a due date and the audit trail); 30 days after it's done you check that it held.
"""

from __future__ import annotations

import datetime as dt

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import governance as GE
from lifeos.engines import risk as E
from lifeos.enums import TaskStatus as S
from lifeos.errors import NotFound, ValidationError
from lifeos.models import Capa, LifeRisk, RiskEvent
from lifeos.services import focus_areas as FA
from lifeos.services import governance as GV

REVIEW_DAYS = 90
FIELDS = ("title", "domain", "cause", "likelihood", "impact", "controls", "residual_likelihood", "residual_impact",
          "kri", "review_on")


def _log(s: Session, r: LifeRisk, event: str, frm=None, to=None, reason: str = "") -> None:
    s.add(RiskEvent(risk_id=r.id, event=event, from_value=None if frm is None else str(frm)[:200],
                    to_value=None if to is None else str(to)[:200], reason=reason))


def _check(domain, likelihood, impact, rl, ri, kri) -> None:
    if domain not in E.DOMAINS:
        raise ValidationError(f"Domain is one of {', '.join(E.DOMAINS)}.")
    try:
        E.validate_scores(likelihood, impact, rl, ri)
    except ValueError as e:
        raise ValidationError(str(e))
    if kri is not None and kri not in GE.CONTROL_NAMES:
        raise ValidationError("Link a KRI by its key (runway, savings, sleep, family, commitments, creative, income).")
    for a, b in ((rl, likelihood), (ri, impact)):
        if a is not None and b is not None and int(a) > int(b):
            raise ValidationError("After controls can't be worse than before them - check the residual scores.")


def get(s: Session, rid: int) -> LifeRisk:
    r = s.get(LifeRisk, rid)
    if r is None:
        raise NotFound(f"Risk {rid} not found.")
    return r


def add(s: Session, *, title: str, domain: str, today: dt.date, cause: str = "", likelihood: int | None = None,
        impact: int | None = None, controls: str = "", residual_likelihood: int | None = None,
        residual_impact: int | None = None, kri: str | None = None, review_on: dt.date | None = None) -> LifeRisk:
    if not (title or "").strip():
        raise ValidationError("Name the risk.")
    _check(domain, likelihood, impact, residual_likelihood, residual_impact, kri)
    r = LifeRisk(title=title.strip()[:200], domain=domain, cause=(cause or "").strip(), likelihood=likelihood,
                 impact=impact, controls=(controls or "").strip(), residual_likelihood=residual_likelihood,
                 residual_impact=residual_impact, kri=kri, created_on=today,
                 review_on=review_on or today + dt.timedelta(days=REVIEW_DAYS))
    s.add(r)
    s.flush()
    _log(s, r, "added", to=f"{r.title} ({E.score(likelihood, impact)})")
    return r


def edit(s: Session, rid: int, reason: str = "", **changes) -> LifeRisk:
    r = get(s, rid)
    new = {k: getattr(r, k) for k in FIELDS} | {k: v for k, v in changes.items() if k in FIELDS}
    _check(new["domain"], new["likelihood"], new["impact"], new["residual_likelihood"], new["residual_impact"], new["kri"])
    changed = False
    for k in FIELDS:
        if k in changes and changes[k] != getattr(r, k):
            _log(s, r, "edited", frm=f"{k}={getattr(r, k)}", to=f"{k}={changes[k]}", reason=reason)
            setattr(r, k, changes[k])
            changed = True
    if not changed:
        raise ValidationError("Nothing changed.")
    s.flush()
    return r


def review(s: Session, rid: int, today: dt.date, note: str = "") -> LifeRisk:
    """Mark it reviewed: the next review is 90 days out."""
    r = get(s, rid)
    _log(s, r, "reviewed", frm=r.review_on, to=today + dt.timedelta(days=REVIEW_DAYS), reason=note)
    r.last_reviewed, r.review_on = today, today + dt.timedelta(days=REVIEW_DAYS)
    s.flush()
    return r


def close(s: Session, rid: int, reason: str) -> LifeRisk:
    r = get(s, rid)
    if not (reason or "").strip():
        raise ValidationError("Say why this risk no longer applies.")
    r.status = "closed"
    _log(s, r, "closed", reason=reason.strip())
    s.flush()
    return r


def register(s: Session, include_closed: bool = False) -> list[LifeRisk]:
    rows = list(s.scalars(select(LifeRisk).order_by(LifeRisk.id)))
    rows = rows if include_closed else [r for r in rows if r.status == "open"]
    return sorted(rows, key=lambda r: -(E.score(r.residual_likelihood, r.residual_impact)
                                        or E.score(r.likelihood, r.impact) or 0))


def flags(s: Session, today: dt.date) -> dict[int, list[str]]:
    """risk id -> what needs attention: review due, early warning firing, no controls, residual unknown."""
    levels = {k.key: k for k in GV.kris(s, today)}
    out: dict[int, list[str]] = {}
    for r in register(s):
        f = []
        if r.review_on and r.review_on <= today:
            f.append(f"review due ({r.review_on:%b %d})")
        k = levels.get(r.kri)
        if k is not None and k.level == "red":
            f.append(f"🚨 early warning firing - {k.name}: {k.value}")
        if not r.controls:
            f.append("no controls written")
        if E.score(r.likelihood, r.impact) is not None and E.score(r.residual_likelihood, r.residual_impact) is None:
            f.append("residual not scored")
        if f:
            out[r.id] = f
    return out


def import_text(s: Session, text: str, today: dt.date) -> dict:
    """risks: [{title, domain, cause, likelihood, impact, controls, residual_likelihood, residual_impact, kri}]
    Adds new ones; a title you already have is skipped."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    have = {r.title.lower() for r in register(s, include_closed=True)}
    n = 0
    for i, x in enumerate(data.get("risks", []), 1):
        if not x.get("title"):
            raise ValidationError(f"risk #{i}: needs a title.")
        if str(x["title"]).strip().lower() in have:
            continue
        add(s, title=str(x["title"]), domain=str(x.get("domain", "personal")), today=today, cause=x.get("cause", ""),
            likelihood=x.get("likelihood"), impact=x.get("impact"), controls=x.get("controls", ""),
            residual_likelihood=x.get("residual_likelihood"), residual_impact=x.get("residual_impact"), kri=x.get("kri"))
        n += 1
    return {"added": n}


# ---------------------------------------------------------------- CAPA
def open_capa(s: Session, *, title: str, incident: str, mine: str, root_cause: str, control_upgrade: str,
              today: dt.date, outside: str = "", article: str | None = None, due_in_days: int = 14,
              risk_id: int | None = None) -> Capa:
    """Facts, your part, the root cause and the control upgrade are all required - that's what makes it a CAPA and
    not a bad mood. The upgrade becomes a task in the Governance workspace."""
    need = {"what happened": incident, "your contribution": mine, "root cause": root_cause,
            "control upgrade": control_upgrade}
    missing = [k for k, v in need.items() if not (v or "").strip()]
    if not (title or "").strip() or missing:
        raise ValidationError("A CAPA needs a title and: " + ", ".join(missing or ["a title"]) + ".")
    if article is not None and article not in GE.ROMAN:
        raise ValidationError("Article is I to XV.")
    if risk_id is not None:
        get(s, risk_id)
    t = FA.add_task(s, "gov", title=f"CAPA: {control_upgrade.strip()[:180]}", priority=2, consequence="major",
                    due_date=today + dt.timedelta(days=due_in_days))
    c = Capa(opened_on=today, title=title.strip()[:200], incident=incident.strip(), mine=mine.strip(),
             outside=(outside or "").strip(), root_cause=root_cause.strip(), article=article,
             control_upgrade=control_upgrade.strip(), task_id=t.id, risk_id=risk_id)
    s.add(c)
    s.flush()
    return c


def capa_rows(s: Session) -> list[Capa]:
    return list(s.scalars(select(Capa).order_by(Capa.opened_on.desc(), Capa.id.desc())))


def capa_stage(c: Capa) -> str:
    return E.capa_stage(c.task is not None and c.task.status == S.COMPLETED, c.verified_on)


def verify(s: Session, cid: int, today: dt.date, held: bool, note: str) -> Capa:
    """30 days after the upgrade is in: did it hold? If not, the CAPA reopens with a new control-upgrade task."""
    c = s.get(Capa, cid)
    if c is None:
        raise NotFound(f"CAPA {cid} not found.")
    if capa_stage(c) != "implemented":
        raise ValidationError("Finish the control upgrade first - then check that it held.")
    if not (note or "").strip():
        raise ValidationError("Say what you saw - the evidence that it held, or didn't.")
    if held:
        c.verified_on, c.verify_note = today, note.strip()
    else:
        t = FA.add_task(s, "gov", title=f"CAPA (again): {c.control_upgrade[:170]}", priority=1, consequence="major",
                        due_date=today + dt.timedelta(days=7))
        c.verify_note = f"{today:%Y-%m-%d} didn't hold: {note.strip()}"
        c.task_id, c.task = t.id, t
    s.flush()
    return c


def verify_due(s: Session, today: dt.date) -> list[Capa]:
    out = []
    for c in capa_rows(s):
        done = c.task.completed_at.date() if c.task is not None and c.task.completed_at and c.task.status == S.COMPLETED else None
        if E.verify_due(done, c.verified_on, today):
            out.append(c)
    return out
