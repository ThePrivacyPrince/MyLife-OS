"""Principles: what you stand on, organized by the areas of your life.

- Core principles are sealed: the wording can't be edited, only retired with a written reason (logged). That is
  what makes them identity rather than mood.
- Working principles are being tested: edit freely, then seal one once you've proven it.
- A principle of the day (rotating through active principles, core ones twice as often) and one per domain for
  each page. 'I lived this today' builds a quiet record of practice."""

from __future__ import annotations

import datetime as dt
import hashlib

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lifeos.errors import NotFound, ValidationError
from lifeos.models import PlanEvent, Principle, PrincipleLog

DOMAINS = {
    "identity": ("🧭", "Identity", "#2f5d50"), "capital": ("🏦", "Capital", "#7a5c1e"),
    "money": ("💵", "Money", "#3d6b35"), "family": ("👨‍👦", "Family", "#8a3b3b"),
    "career": ("💼", "Career", "#2c4a7a"), "business": ("🌊", "Business", "#1f6f7a"),
    "learning": ("🎓", "Learning", "#5b3d7a"), "negotiation": ("🤝", "Negotiation", "#7a4a1f"),
    "studio": ("🎬", "Studio", "#4a4a4a"), "health": ("💪", "Health", "#2f6b4f"),
}
TIERS = {"core": "🔒 Core", "working": "✏️ Working"}


def _log(s: Session, p: Principle, event: str, frm=None, to=None, reason=None) -> None:
    s.add(PlanEvent(entity_type="principle", entity_code=f"P{p.id}", event_type=event,
                    from_value=None if frm is None else str(frm)[:200], to_value=None if to is None else str(to)[:200],
                    reason=reason))
    s.flush()


def get(s: Session, pid: int) -> Principle:
    p = s.get(Principle, pid)
    if p is None:
        raise NotFound("Principle not found.")
    return p


def add(s: Session, text: str, today: dt.date, *, why: str = "", domain: str = "identity", tier: str = "working",
        source: str = "") -> Principle:
    text = " ".join((text or "").split())
    if len(text) < 4:
        raise ValidationError("Write the principle as one clear sentence.")
    if len(text) > 300:
        raise ValidationError("Keep it to one sentence (300 characters) - put the reasoning under 'why'.")
    if domain not in DOMAINS:
        raise ValidationError(f"Domain is one of {', '.join(DOMAINS)}.")
    if tier not in TIERS:
        raise ValidationError("Tier is core or working.")
    if s.scalar(select(Principle).where(func.lower(Principle.text) == text.lower(), Principle.status == "active")):
        raise ValidationError("You already have that principle.")
    p = Principle(text=text, why=(why or "").strip(), domain=domain, tier=tier, source=(source or "").strip(),
                  created_on=today, sealed_on=today if tier == "core" else None)
    s.add(p)
    s.flush()
    _log(s, p, "added", to=f"{tier}: {text}")
    return p


def edit(s: Session, pid: int, *, text: str | None = None, why: str | None = None, domain: str | None = None,
         source: str | None = None) -> Principle:
    p = get(s, pid)
    if p.tier == "core" and text is not None and " ".join(text.split()) != p.text:
        raise ValidationError("Core principles are sealed - the words don't change. Retire it with a reason and "
                              "write the new one, so the change is deliberate and on record.")
    if text is not None and p.tier == "working":
        new = " ".join(text.split())
        if len(new) < 4:
            raise ValidationError("Write the principle as one clear sentence.")
        if new != p.text:
            _log(s, p, "reworded", frm=p.text, to=new)
            p.text = new[:300]
    if why is not None:
        p.why = why.strip()
    if domain is not None:
        if domain not in DOMAINS:
            raise ValidationError("Unknown domain.")
        p.domain = domain
    if source is not None:
        p.source = source.strip()
    s.flush()
    return p


def seal(s: Session, pid: int, today: dt.date) -> Principle:
    """Promote a working principle to core. From now on its words are fixed."""
    p = get(s, pid)
    if p.tier == "core":
        raise ValidationError("Already sealed.")
    if not p.why.strip():
        raise ValidationError("Before sealing, write why you stand on it - you'll need that on the hard days.")
    p.tier, p.sealed_on = "core", today
    _log(s, p, "sealed", to=p.text)
    return p


def retire(s: Session, pid: int, reason: str) -> Principle:
    p = get(s, pid)
    reason = (reason or "").strip()
    need = 20 if p.tier == "core" else 3
    if len(reason) < need:
        raise ValidationError("Retiring a core principle needs a real reason (a sentence) - it's on record."
                              if p.tier == "core" else "Say why you're dropping it.")
    p.status, p.retired_reason = "retired", reason
    _log(s, p, "retired", frm=p.text, reason=reason)
    return p


def active(s: Session, domain: str | None = None) -> list[Principle]:
    q = select(Principle).where(Principle.status == "active")
    if domain:
        q = q.where(Principle.domain == domain)
    rows = list(s.scalars(q))
    return sorted(rows, key=lambda p: (p.tier != "core", list(DOMAINS).index(p.domain), p.id))


def retired(s: Session) -> list[Principle]:
    return list(s.scalars(select(Principle).where(Principle.status == "retired").order_by(Principle.id)))


def _pick(rows: list[Principle], day: dt.date, salt: str) -> Principle | None:
    """Deterministic daily rotation: the same principle all day, a different one tomorrow. Core principles get
    two slots in the rotation, working ones one."""
    if not rows:
        return None
    slots = [p for p in rows for _ in range(2 if p.tier == "core" else 1)]
    h = int(hashlib.sha256(f"{salt}:{day.isoformat()}".encode()).hexdigest(), 16)
    return slots[h % len(slots)]


def of_the_day(s: Session, day: dt.date, domain: str | None = None) -> Principle | None:
    rows = active(s, domain)
    if domain and not rows:
        rows = active(s, "identity")
    return _pick(rows, day, domain or "all")


def live(s: Session, pid: int, day: dt.date) -> None:
    p = get(s, pid)
    if p.status != "active":
        raise ValidationError("That principle is retired.")
    if not s.scalar(select(PrincipleLog).where(PrincipleLog.day == day, PrincipleLog.principle_id == pid)):
        s.add(PrincipleLog(day=day, principle_id=pid))
        s.flush()


def lived_today(s: Session, pid: int, day: dt.date) -> bool:
    return s.scalar(select(PrincipleLog).where(PrincipleLog.day == day, PrincipleLog.principle_id == pid)) is not None


def lived_count(s: Session, pid: int | None = None, since: dt.date | None = None) -> int:
    q = select(func.count(PrincipleLog.id))
    if pid is not None:
        q = q.where(PrincipleLog.principle_id == pid)
    if since:
        q = q.where(PrincipleLog.day >= since)
    return s.scalar(q) or 0


def import_text(s: Session, text: str, today: dt.date) -> dict:
    """Load principles from a private YAML file. Adds new ones; existing wording is skipped (never overwritten)."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    have = {p.text.lower() for p in active(s)}
    n = 0
    for r in data.get("principles", []):
        t = " ".join(str(r["text"]).split())
        if t.lower() in have:
            continue
        add(s, t, today, why=r.get("why", ""), domain=r.get("domain", "identity"), tier=r.get("tier", "working"),
            source=r.get("source", ""))
        have.add(t.lower())
        n += 1
    return {"added": n}
