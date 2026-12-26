"""Lessons learned: what each engagement taught you, kept after it ends.

Log pain points, what worked, observations of your own work, lessons and skills as they happen. Mark the ones
that should shape the next engagement as carry-forward: together they are your playbook. Closing an engagement
needs a summary and at least one lesson, so nothing ends without being learned from.
Keep employer and client confidential details out: patterns and counts, not names, data or documents.
"""

from __future__ import annotations

import datetime as dt

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lifeos.errors import NotFound, ValidationError
from lifeos.models import Improvement, Lesson, Venture

KINDS = {
    "pain": ("😣", "Pain point"),
    "worked": ("✅", "What worked"),
    "observation": ("👀", "Observation of my work"),
    "lesson": ("💡", "Lesson"),
    "skill": ("🧰", "Skill gained"),
}


def _venture(s: Session, vid: int) -> Venture:
    v = s.get(Venture, vid)
    if v is None:
        raise NotFound(f"No venture #{vid}.")
    return v


def add(s: Session, venture_id: int, kind: str, text: str, day: dt.date, *, carry_forward: bool = False) -> Lesson:
    _venture(s, venture_id)
    if kind not in KINDS:
        raise ValidationError("Pick a kind: pain point, what worked, observation, lesson or skill.")
    text = (text or "").strip()
    if len(text) < 5:
        raise ValidationError("Write it out - a few words at least, so future you knows what you meant.")
    row = Lesson(venture_id=venture_id, kind=kind, text=text, day=day, carry_forward=bool(carry_forward))
    s.add(row)
    s.flush()
    return row


def set_carry_forward(s: Session, lesson_id: int, value: bool) -> Lesson:
    row = s.get(Lesson, lesson_id)
    if row is None:
        raise NotFound(f"No lesson #{lesson_id}.")
    row.carry_forward = bool(value)
    s.flush()
    return row


def lessons(s: Session, venture_id: int | None = None) -> list[Lesson]:
    q = select(Lesson).order_by(Lesson.day.desc(), Lesson.id.desc())
    if venture_id is not None:
        q = q.where(Lesson.venture_id == venture_id)
    return list(s.scalars(q))


def playbook(s: Session) -> list[tuple[Lesson, Venture]]:
    """Every carry-forward lesson, across engagements, newest first."""
    rows = s.scalars(select(Lesson).where(Lesson.carry_forward.is_(True)).order_by(Lesson.day.desc(), Lesson.id.desc()))
    return [(r, s.get(Venture, r.venture_id)) for r in rows]


def counts(s: Session, venture_id: int) -> dict[str, int]:
    rows = s.execute(select(Lesson.kind, func.count()).where(Lesson.venture_id == venture_id).group_by(Lesson.kind))
    return {k: n for k, n in rows}


def close_engagement(s: Session, venture_id: int, today: dt.date, summary: str) -> Venture:
    """End an engagement: it leaves your workspaces, its open improvements are deferred, its lessons stay."""
    v = _venture(s, venture_id)
    if not v.active:
        raise ValidationError(f"{v.name} is already closed.")
    summary = (summary or "").strip()
    if len(summary) < 10:
        raise ValidationError("Write a short closeout: why it ended and what you're taking with you.")
    if not counts(s, venture_id):
        raise ValidationError("Log at least one lesson first - nothing ends without being learned from.")
    from lifeos.services import ventures as VN
    for i in s.scalars(select(Improvement).where(Improvement.venture_id == venture_id)):
        if i.hold is None and i.status != "documented":
            VN.set_hold(s, i.id, "deferred", f"Engagement ended {today:%b %d, %Y}")
    v.active, v.closed_on, v.closeout = False, today, summary
    s.flush()
    return v


def import_text(s: Session, text: str, today: dt.date) -> dict:
    """Private YAML: engagement (venture name), optional close: {summary}, lessons: [{kind, text, carry_forward}].
    Re-importing skips lessons you already have."""
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    blocks = d.get("engagements") or ([d] if d.get("engagement") else [])
    if not blocks:
        raise ValidationError("Nothing to import - expected 'engagements:' with a name and lessons.")
    out = {"lessons": 0, "skipped": 0, "closed": []}
    for b in blocks:
        name = str(b.get("engagement") or b.get("name") or "").strip()
        if not name:
            raise ValidationError("Each engagement needs a name (the venture's name).")
        v = s.scalar(select(Venture).where(func.lower(Venture.name) == name.lower()))
        if v is None:
            kind = str(b.get("kind") or "job")
            v = Venture(name=name, kind=kind, role=str(b.get("role") or ""), governed=(kind == "job"))
            s.add(v)
            s.flush()
        if b.get("workspace"):
            from lifeos.engines import workspaces as WS
            from lifeos.services import focus_areas as FA
            key = str(b["workspace"]).strip()
            if key not in WS.WORKSPACES or key == WS.HOME:
                raise ValidationError(f"{name}: workspace '{key}' isn't one of "
                                      f"{', '.join(k for k in WS.ORDER if k != WS.HOME)}.")
            if v.workspace != key:
                FA.set_venture_workspace(s, v.id, key)
        if b.get("role") and not v.role:
            v.role = str(b["role"])
        have = {r.text for r in lessons(s, v.id)}
        for row in b.get("lessons") or []:
            txt = str(row.get("text") or "").strip()
            if txt in have:
                out["skipped"] += 1
                continue
            day = row.get("day") or today
            add(s, v.id, str(row.get("kind") or "lesson"), txt, day, carry_forward=bool(row.get("carry_forward")))
            have.add(txt)
            out["lessons"] += 1
        close = b.get("close")
        if close and v.active:
            close_engagement(s, v.id, close.get("on") or today, str(close.get("summary") or ""))
            out["closed"].append(v.name)
    return out
