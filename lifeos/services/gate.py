"""The Miami Gate: consequential decisions wait out a restraint window, pass a stress test and an integrity
check, and must fit your governance mode before they can be approved. Rules in engines/gate.py.

- Opening one records how you felt; the window is fixed at that moment and can't be shortened.
- Approve, reject or withdraw - each with the mode at that moment, kept on the row. Nothing is deleted.
- A Buy list purchase of $250+ that's a want, or a business spend, opens one automatically; it can't be checked off
  until the gate approves it (or you record that you bought it anyway, with a reason).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import gate as E
from lifeos.errors import NotFound, ValidationError
from lifeos.models import GateReview
from lifeos.services import governance as GV
from lifeos.services import money as M


def _amt(v) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    return M.money(v)


def _hours(v) -> Decimal | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    h = Decimal(str(v))
    if h < 0:
        raise ValidationError("Hours a week can't be negative.")
    return h


def get(s: Session, gid: int) -> GateReview:
    g = s.get(GateReview, gid)
    if g is None:
        raise NotFound(f"Gate review {gid} not found.")
    return g


def open_review(s: Session, *, title: str, kind: str, purpose: str, emotion: str, now: dt.datetime, amount=None,
                monthly=None, hours_week=None, revenue: bool = False, workspace: str | None = None,
                purchase_id: int | None = None, answers: dict | None = None) -> GateReview:
    if not (title or "").strip():
        raise ValidationError("What's the decision?")
    if kind not in E.KINDS:
        raise ValidationError(f"Kind is one of {', '.join(E.KINDS)}.")
    if purpose not in E.PURPOSES:
        raise ValidationError(f"Purpose is one of {', '.join(E.PURPOSES)}.")
    if emotion not in E.EMOTIONS:
        raise ValidationError("How are you feeling right now? Be honest - it sets the window (Article IV).")
    amt, mon, hrs = _amt(amount), _amt(monthly), _hours(hours_week)
    hours, why = E.window_hours(kind, emotion, amt)
    g = GateReview(title=title.strip()[:200], kind=kind, purpose=purpose, emotion=emotion, amount=amt, monthly=mon,
                   hours_week=hrs, revenue=bool(revenue), workspace=workspace, purchase_id=purchase_id,
                   opened_at=now, wait_until=now + dt.timedelta(hours=hours), window_reason=why,
                   mode_at_open=GV.current_mode(s, now.date()))
    for k, v in (answers or {}).items():
        if k in E.STRESS_TEST:
            setattr(g, k, (v or "").strip())
    s.add(g)
    s.flush()
    return g


def answer(s: Session, gid: int, *, integrity_ok: bool | None = None, **answers) -> GateReview:
    g = get(s, gid)
    if g.status != "cooling":
        raise ValidationError("This decision is already closed.")
    for k, v in answers.items():
        if k not in E.STRESS_TEST:
            raise ValidationError(f"Unknown question '{k}'.")
        setattr(g, k, (v or "").strip())
    if integrity_ok is not None:
        g.integrity_ok = bool(integrity_ok)
    s.flush()
    return g


def check(s: Session, gid: int, now: dt.datetime) -> E.Check:
    from lifeos.services import capacity as CY
    g = get(s, gid)
    extra = []
    if g.kind == "project":     # a new project also has to fit the WIP limit and your capacity (Article XIII)
        n = len(CY.active(s))
        if n >= CY.WIP_LIMIT:
            extra.append(f"WIP limit: {n} initiatives are active - pause or drop one first (Article XIII)")
        ld = CY.load(s, now.date())
        if g.hours_week is not None and ld.left is not None and g.hours_week > ld.left:
            extra.append(f"Over capacity: it needs {g.hours_week} h/week and you have {ld.left} h left (Article XIII)")
    return E.check(now=now, wait_until=g.wait_until, answers={k: getattr(g, k) for k in E.STRESS_TEST},
                   integrity_ok=g.integrity_ok, mode=GV.current_mode(s, now.date()), purpose=g.purpose,
                   revenue=g.revenue, extra=extra)


def decide(s: Session, gid: int, decision: str, now: dt.datetime, reason: str = "") -> GateReview:
    """approve (only when every check passes) · reject · withdraw. Rejecting or withdrawing needs a reason."""
    g = get(s, gid)
    if g.status != "cooling":
        raise ValidationError("This decision is already closed.")
    if decision == "approve":
        c = check(s, gid, now)
        if not c.can_approve:
            raise ValidationError("Not yet: " + "; ".join(c.blockers))
    elif decision in ("reject", "withdraw"):
        if not (reason or "").strip():
            raise ValidationError("Say why - it becomes part of the record.")
    else:
        raise ValidationError("Decision is approve, reject or withdraw.")
    g.status = {"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[decision]
    g.decided_at, g.reason, g.mode_at_decision = now, (reason or "").strip(), GV.current_mode(s, now.date())
    s.flush()
    if decision != "approve" and g.purchase_id is not None:
        from lifeos.services import purchases as PU
        p = PU.get(s, g.purchase_id)
        if PU.status_of(p) == "open":
            PU.drop(s, p.id, f"Miami Gate: {g.status} - {g.reason}", today=now.date())
    return g


def open_reviews(s: Session) -> list[GateReview]:
    return list(s.scalars(select(GateReview).where(GateReview.status == "cooling").order_by(GateReview.wait_until)))


def closed_reviews(s: Session, limit: int = 50) -> list[GateReview]:
    return list(s.scalars(select(GateReview).where(GateReview.status != "cooling")
                          .order_by(GateReview.decided_at.desc()).limit(limit)))


def for_purchase(s: Session, purchase_id: int) -> GateReview | None:
    return s.scalar(select(GateReview).where(GateReview.purchase_id == purchase_id).order_by(GateReview.id.desc()))
