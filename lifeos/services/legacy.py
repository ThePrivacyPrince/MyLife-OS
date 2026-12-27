"""Legacy: presence vs provision, and the letter vault (Article VII, Lesson IV - break the cycle).

- Presence: unplugged time, milestones, conversations - in hours. Kept protected family blocks count too.
- Provision: savings for him, financial-literacy lessons, what you put away - in dollars or as a plan.
- Letters: lessons from setbacks, wins and principles, written to him as you live them. Private, exportable.
His name is a private setting (never in Git); until you set it, LIFE OS says "my son".
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.errors import ValidationError
from lifeos.models import LegacyEntry
from lifeos.services import governance as GV
from lifeos.services import money as M

KINDS = {"presence": "🫶 Presence", "provision": "🏦 Provision", "milestone": "⭐ Milestone",
         "lesson": "📘 Lesson to teach", "letter": "✉️ Letter"}


def child_name(s: Session) -> str:
    return M.get_setting(s, "family.child_name") or "my son"


def set_child_name(s: Session, name: str) -> None:
    M.set_setting(s, "family.child_name", (name or "").strip()[:40])


def add(s: Session, *, kind: str, title: str, day: dt.date, text: str = "", minutes=None, amount=None) -> LegacyEntry:
    if kind not in KINDS:
        raise ValidationError(f"Kind is one of {', '.join(KINDS)}.")
    if not (title or "").strip():
        raise ValidationError("Give it a title.")
    if kind == "letter" and not (text or "").strip():
        raise ValidationError("Write the letter.")
    mins = None if minutes in (None, "") else int(minutes)
    if mins is not None and not 0 < mins <= 24 * 60:
        raise ValidationError("Minutes are 1 to 1440.")
    amt = None if amount is None or (isinstance(amount, str) and not amount.strip()) else M.money(amount)
    e = LegacyEntry(kind=kind, title=title.strip()[:200], day=day, text=(text or "").strip(), minutes=mins, amount=amt)
    s.add(e)
    s.flush()
    return e


def entries(s: Session, kind: str | None = None) -> list[LegacyEntry]:
    q = select(LegacyEntry).order_by(LegacyEntry.day.desc(), LegacyEntry.id.desc())
    if kind:
        q = q.where(LegacyEntry.kind == kind)
    return list(s.scalars(q))


@dataclass(frozen=True)
class Balance:
    presence_hours: Decimal
    blocks_kept: int
    provision: Decimal
    provision_items: int
    warning: str | None


def balance(s: Session, today: dt.date, days: int = 30) -> Balance:
    lo = today - dt.timedelta(days=days - 1)
    rows = [e for e in entries(s) if lo <= e.day <= today]
    mins = sum((e.minutes or 0) for e in rows if e.kind in ("presence", "milestone"))
    kept_mins, kept = 0, 0
    for b in GV.family_blocks(s, lo, today):
        if GV.block_status(s, b.day, GV._key(b)) == "kept":
            kept += 1
            if b.start and b.end:
                kept_mins += max(0, (b.end.hour * 60 + b.end.minute) - (b.start.hour * 60 + b.start.minute))
    hours = (Decimal(mins + kept_mins) / 60).quantize(Decimal("0.1"))
    prov = sum((e.amount or M.ZERO) for e in rows if e.kind == "provision")
    n_prov = sum(1 for e in rows if e.kind in ("provision", "lesson"))
    warn = None
    if (prov or n_prov) and hours == 0:
        warn = "Provision without presence this month - Article VII: he must experience your presence, not merely your provision."
    return Balance(hours, kept, prov, n_prov, warn)


def letters_markdown(s: Session) -> str:
    name = child_name(s)
    out = [f"# Letters to {name}", ""]
    for e in sorted(entries(s, "letter"), key=lambda e: e.day):
        out += [f"## {e.title}", f"*{e.day:%B %d, %Y}*", "", e.text, ""]
    return "\n".join(out)
