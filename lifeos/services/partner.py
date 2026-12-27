"""Governance partner: the local Chief Risk Officer (engines/partner.py), fed with your live state, and a briefing
you can hand to Claude yourself for a deeper challenge.

Nothing leaves your computer on its own. The briefing contains your numbers and your Articles - it is shown to you,
and it only goes anywhere if you copy it somewhere.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from lifeos.engines import gate as GTE
from lifeos.engines import governance as GE
from lifeos.engines import partner as E
from lifeos.engines import risk as RE
from lifeos.services import capacity as CY
from lifeos.services import gate as GT
from lifeos.services import governance as GV
from lifeos.services import money as M
from lifeos.services import risks as RK

SYSTEM_PROMPT = """You are my Chief Risk Officer - my personal second line of defense, not a cheerleader.
Rules for every answer:
1. Give the bear case FIRST: why this could fail, with numbers from my state below (runway, burn, capacity).
2. Cross-examine it against my Constitution: cite the Article(s) it touches by number and say why, given my
   current mode and KRIs.
3. Name any emotional trigger in what I wrote (anger, retaliation, FOMO, ego, desperation, proving someone wrong)
   gently, and point to the matching Lesson.
4. Only then, if it still stands, give the smallest safe, reversible next step.
5. Respect my autonomy: inform my decision, don't make it. Don't flatter me. Don't invent numbers - if something
   isn't in my state, say it's unknown."""


def state(s: Session, today: dt.date) -> E.State:
    rw = GV.runway(s, today)
    ld = CY.load(s, today)
    return E.State(mode=rw.mode, runway_months=rw.months, burn=rw.burn,
                   reds=[k.name for k in GV.kris(s, today) if k.level == "red"],
                   active_initiatives=len(CY.active(s)), wip_limit=CY.WIP_LIMIT, capacity_left=ld.left,
                   fatigue=GV.fatigue_alert(s, today),
                   articles={a.roman: a.text for a in GV.constitution(s, today) if a.text})


def review(s: Session, text: str, today: dt.date) -> E.Review:
    return E.review(text, state(s, today))


def brief(s: Session, today: dt.date, question: str = "") -> str:
    """Everything a model needs to challenge you well - your Constitution, mode, KRIs, capacity, open decisions and
    top risks - plus the CRO instructions. You decide whether to share it."""
    rw = GV.runway(s, today)
    ks = GV.kris(s, today)
    lines = [SYSTEM_PROMPT, "", f"## My state on {today:%A %B %d, %Y}",
             f"- Governance mode: {GE.MODES[rw.mode][0]} - {GE.MODES[rw.mode][1]}",
             f"- Runway: {'unknown' if rw.months is None else f'{rw.months} months'}"
             + (f" (cash {M.fmt(rw.liquid)}, bare-bones burn {M.fmt(rw.burn)}/month)" if rw.months is not None else "")]
    for k in ks:
        lines.append(f"- {GE.DOT[k.level]} {k.name}: {k.value} (thresholds {k.why}; Article {k.article})")
    if GV.fatigue_alert(s, today):
        lines.append("- 🩺 Health Infrastructure Alert is ON (under 6 h of sleep 3 days in a row)")
    act = CY.active(s)
    lines += ["", f"## Active initiatives ({len(act)} of {CY.WIP_LIMIT})"] + [
        f"- {i.title}" + (f" - {i.hours_week} h/week" if i.hours_week is not None else "") for i in act] + (
        [] if act else ["- none"])
    og = GT.open_reviews(s)
    if og:
        lines += ["", "## Decisions cooling in the Miami Gate"] + [
            f"- {g.title} ({GTE.KINDS[g.kind]}, {g.purpose}" + (f", {M.fmt(g.amount)}" if g.amount is not None else "")
            + f"; logged feeling {g.emotion})" for g in og]
    top = RK.register(s)[:5]
    if top:
        lines += ["", "## Top risks (residual, else inherent)"] + [
            f"- {r.title} - {RE.score(r.residual_likelihood, r.residual_impact) or RE.score(r.likelihood, r.impact) or 'unscored'}"
            for r in top]
    arts = [a for a in GV.constitution(s, today) if a.text]
    if arts:
        lines += ["", "## My Constitution"] + [f"- Article {a.roman}: {a.text}" for a in arts]
    lines += ["", "## What I want challenged", question.strip() or "(write your idea, decision or situation here)"]
    return "\n".join(lines) + "\n"
