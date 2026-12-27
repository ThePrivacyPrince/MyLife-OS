"""Governance partner (pure): a Chief Risk Officer, not a cheerleader.

You pitch an idea or vent about a conflict. It answers in a fixed order:
  1. The bear case first - why this could fail, in numbers where it can (cost vs runway, hours vs capacity).
  2. Constitutional cross-examination - which Articles and Lessons this touches, given your state right now.
  3. Trigger check - language tied to anger, retaliation, FOMO, ego or desperation, named gently.
  4. If you still want to proceed - the safe next step (usually: put it through the Miami Gate).
Deterministic and local: nothing leaves your computer. It informs your judgment; it never replaces it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

TRIGGERS: dict[str, tuple[str, list[str]]] = {
    "revenge": ("Lesson V - do not pursue success as revenge. Would you still want this if nobody were watching?",
                [r"prove (them|her|him|everyone|people) wrong", r"show (them|her|him|everyone)", r"\brevenge\b",
                 r"get back at", r"they'?ll see", r"\bpayback\b", r"make (them|her|him) regret"]),
    "anger": ("Article IV - never make permanent decisions based on temporary emotions. Sleep on it.",
              [r"\bfurious\b", r"\bpissed\b", r"\bangry\b", r"\bhate\b", r"so done with", r"\bdisrespect", r"fed up"]),
    "fomo": ("Lesson III - true power is restraint. Real opportunities survive a 72-hour wait.",
             [r"before it'?s too late", r"now or never", r"can'?t miss", r"limited time", r"everyone (is|else)",
              r"once in a lifetime", r"\bfomo\b", r"last chance"]),
    "ego": ("Article III - freedom is more valuable than appearances; Article VIII - build wealth before displaying it.",
            [r"\bflex\b", r"look successful", r"show off", r"\bluxury\b", r"\bdesigner\b", r"\bstatus\b", r"\bimpress\b"]),
    "desperation": ("Article IV and II - desperation is a temporary emotion; protect the downside first.",
                    [r"need money fast", r"\bdesperate\b", r"all in", r"bet everything", r"\bany job\b",
                     r"whatever it takes", r"no other choice"]),
}
INTENTS: dict[str, tuple[list[str], list[str]]] = {
    "project": ([r"\bstart(ing)?\b.*\b(business|brand|channel|podcast|company|project)", r"\blaunch", r"new (business|project|venture|offer)",
                 r"side hustle", r"\bexpand", r"take on"], ["XIII", "I"]),
    "spend": ([r"\bbuy(ing)?\b", r"\bpurchase", r"\bspend", r"\$\s?\d", r"\bupgrade\b"], ["II", "VIII", "III"]),
    "debt": ([r"\bloan\b", r"\bfinanc", r"\bborrow", r"credit card", r"\bpay over time\b", r"\bleas(e|ing)\b"], ["II", "VIII"]),
    "quit": ([r"\bquit", r"\bresign", r"walk away", r"leave (my|the) job"], ["XII", "IV"]),
    "conflict": ([r"\bargu", r"\bfight\b", r"\bconfront", r"text (her|him)", r"tell (her|him) off", r"\bcustody\b", r"\bex\b"],
                 ["IV", "XV", "V"]),
}
LESSON_II = "Lesson II - never become what hurt you. Boundaries, not bitterness."


def amounts(text: str) -> list[Decimal]:
    out = []
    for m in re.finditer(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(k)?", text, re.I):
        v = Decimal(m.group(1).replace(",", ""))
        out.append(v * 1000 if m.group(2) else v)
    return out


def hours(text: str) -> Decimal | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?)\s*(?:a|per|/)\s*week", text, re.I)
    return Decimal(m.group(1)) if m else None


@dataclass
class State:
    mode: str = "unknown"
    runway_months: Decimal | None = None
    burn: Decimal | None = None
    reds: list[str] = field(default_factory=list)        # names of red KRIs
    active_initiatives: int = 0
    wip_limit: int = 3
    capacity_left: Decimal | None = None                 # hours a week
    fatigue: bool = False
    articles: dict[str, str] = field(default_factory=dict)   # roman -> your words


@dataclass
class Review:
    bear_case: list[str] = field(default_factory=list)
    articles: list[tuple[str, str]] = field(default_factory=list)   # (roman, why it applies now)
    triggers: list[tuple[str, str]] = field(default_factory=list)   # (kind, gentle prompt)
    next_step: str = ""
    intents: list[str] = field(default_factory=list)
    amount: Decimal | None = None
    hours_week: Decimal | None = None


def _hit(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def review(text: str, st: State) -> Review:
    r = Review()
    t = text or ""
    for kind, (prompt, pats) in TRIGGERS.items():
        if _hit(t, pats):
            r.triggers.append((kind, prompt))
    r.intents = [k for k, (pats, _) in INTENTS.items() if _hit(t, pats)]
    amts = amounts(t)
    r.amount = max(amts) if amts else None
    r.hours_week = hours(t)

    # 1. the bear case first
    if r.amount is not None:
        if st.burn:
            r.bear_case.append(f"If this ${r.amount:,.0f} goes to zero, it costs {r.amount / st.burn:.1f} months of runway"
                               + (f" - you have {st.runway_months} now." if st.runway_months is not None else "."))
        else:
            r.bear_case.append(f"You don't know what ${r.amount:,.0f} does to your runway yet - set your burn first.")
    if "project" in r.intents:
        r.bear_case.append("Most new ventures earn less and take longer than planned. If it makes half what you expect "
                           "and takes twice the hours, is it still worth it?")
        if r.hours_week is not None and st.capacity_left is not None and r.hours_week > st.capacity_left:
            r.bear_case.append(f"It needs {r.hours_week} h/week; you have {st.capacity_left} h left. Something you've "
                               "already committed to would be starved.")
        if st.active_initiatives >= st.wip_limit:
            r.bear_case.append(f"You already run {st.active_initiatives} initiatives (limit {st.wip_limit}). Which one "
                               "would you pause or drop to make room?")
    if "debt" in r.intents:
        r.bear_case.append("Borrowed money keeps its payment even when the plan doesn't work. What's the payment, and "
                           "can you make it with zero revenue from this?")
    if "quit" in r.intents:
        r.bear_case.append("Walking away without runway turns a choice into an emergency. How many months could you "
                           "go with no income?")
    if "conflict" in r.intents:
        r.bear_case.append("What outcome do you actually want in a month - and does this message move you toward it?")
    if st.fatigue:
        r.bear_case.append("You're under the Health Infrastructure Alert. Tired judgment is a known failure mode - "
                           "decide after real sleep.")
    if not r.bear_case:
        r.bear_case.append("What's the worst realistic outcome, and could you absorb it without touching your "
                           "reserves or your time with your son?")

    # 2. constitutional cross-examination, given your state now
    def cite(n: str, why: str) -> None:
        if n not in {a for a, _ in r.articles}:
            r.articles.append((n, why))

    if "project" in r.intents:
        cite("XIII", "A new initiative" + (f" while you run {st.active_initiatives} of {st.wip_limit}"
                                           if st.active_initiatives else "") + " - growth is not an excuse for overextension.")
        if st.mode in ("red", "amber"):
            cite("I", f"Your runway is in {st.mode} mode - ambition must not exceed infrastructure.")
    if "spend" in r.intents or r.amount is not None:
        if st.mode == "red":
            cite("VIII", "🔴 Red mode: only needs and debt payoff pass. Wealth before display.")
        elif st.mode == "amber":
            cite("II", "🟠 Amber mode: protect the downside - only needs, debt and recurring-revenue growth pass.")
        else:
            cite("II", "Protect the downside before pursuing the upside.")
    if "debt" in r.intents:
        cite("II", "New debt adds a fixed downside.")
    if "quit" in r.intents:
        cite("XII", "Keep the ability to walk away - but walk away into runway, not into a crisis.")
    if "conflict" in r.intents:
        cite("IV", "Don't settle a permanent matter in a temporary mood.")
        cite("V", "Name your own contribution first.")
    for kind, _ in r.triggers:
        if kind in ("anger", "desperation", "fomo"):
            cite("IV", "The language here is emotional - give it a cooling-off window.")
        if kind == "revenge":
            cite("XV", "Never let pain dictate your character.")
    if st.reds:
        cite("XI" if "Sleep" in st.reds else "I", "Red right now: " + ", ".join(st.reds) + ".")

    # 3. the safe next step
    if r.amount is not None or "project" in r.intents or "debt" in r.intents:
        r.next_step = ("Put it through the Miami Gate: it starts a restraint window, asks the four stress-test "
                       "questions and checks your mode before anything is approved.")
    elif "conflict" in r.intents:
        r.next_step = "Write it out, don't send it. Come back tomorrow; if it still matters, say it calmly. " + LESSON_II
    else:
        r.next_step = "If it still makes sense tomorrow, write down the downside and one small, reversible first step."
    return r
