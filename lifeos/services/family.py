"""Family: custody & co-parenting case management (private - lives only in your local database).

- Parenting calendar: scheduled vs actual overnights, pending proposals and what they would change.
- Case records: chronology, evidence index, issue register, communication log, attorney questions, parenting-plan
  provisions (preferred / fallback / agreed), contacts. Chronology and communication entries are append-only:
  a correction is a new entry, so the record stays credible.
- Action plan: loads as real P1 tasks (Relationships pillar), so they show on Today above everything else.

Deliberately NOT here: messages sent to the other parent, scores or labels about the other parent, AI guesses
about anyone's intentions. Facts, dates and evidence only. This is organization, not legal advice."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import family as E
from lifeos.errors import NotFound, ValidationError
from lifeos.models import FamilyEntry, FamilyLink, ParentingDay, PlanEvent, Task
from lifeos.services import money as M
from lifeos.services import tasks as T

KINDS = {"chronology": "🕓 Chronology", "evidence": "🗂️ Evidence", "issue": "⚖️ Issue", "comms": "💬 Communication",
         "question": "❓ Attorney question", "provision": "📜 Plan provision", "contact": "📇 Contact",
         "action": "✅ Action", "authority": "📚 Law / case", "factor": "🎯 Best-interests factor",
         "risk": "⚠️ Risk", "control": "🛡️ Control", "conduct": "📏 Conduct rule", "attest": "🧾 Weekly check"}
APPEND_ONLY = ("chronology", "comms")
EVIDENCE_FOLDERS = ["01 Legal & parentage", "02 Parenting history", "03 Communications", "04 Custody & scheduling",
                    "05 Transportation", "06 Travel & relocation", "07 Housing & employment", "08 Childcare & medical",
                    "09 Legal consultations", "10 Proposed agreements"]
FACT_TYPES = {"fact": "Verified fact", "claim": "Claim / allegation", "view": "My interpretation"}
ISSUE_STATUS = ("open", "proposed", "in mediation", "resolved")
PROVISION_STATUS = ("draft", "proposed", "agreed", "disputed")
ORDER_STATUS = {"none": "No order", "filed": "Petition filed", "temporary": "Temporary order", "final": "Final order",
                "agreement": "Written agreement (not yet an order)"}
RISK_STATUS = ("open", "treating", "accepted", "closed")
TREATMENTS = ("mitigate", "accept", "avoid", "transfer")
CONTROL_STATUS = ("designed", "operating", "not operating")
CONTROL_TYPES = ("preventive", "detective", "corrective")
FRAMEWORK = Path(__file__).resolve().parents[2] / "knowledge" / "ny_custody.yaml"
WHO_LABEL = {"me": "🟢 Me", "other": "🔵 Other parent", "split": "🟣 Split"}


def _log(s: Session, code: str, event: str, to=None, frm=None) -> None:
    s.add(PlanEvent(entity_type="family", entity_code=code[:56], event_type=event,
                    from_value=None if frm is None else str(frm)[:200], to_value=None if to is None else str(to)[:200]))
    s.flush()


# ---------------------------------------------------------------- settings
def order_status(s: Session) -> str:
    return M.get_setting(s, "family.order") or "none"


def set_order_status(s: Session, status: str) -> None:
    if status not in ORDER_STATUS:
        raise ValidationError("Unknown order status.")
    old = order_status(s)
    M.set_setting(s, "family.order", status)
    _log(s, "order", "status", to=status, frm=old)


def target_pct(s: Session) -> int:
    return int(M.get_setting(s, "family.target_pct") or 50)


# ---------------------------------------------------------------- parenting calendar
def set_day(s: Session, day: dt.date, *, scheduled: str | None | bool = False, actual: str | None | bool = False,
            proposed: str | None | bool = False, proposal_note: str | None = None, note: str | None = None,
            on_time: bool | None | str = "keep") -> ParentingDay:
    """False = leave as is; None = clear."""
    for v in (scheduled, actual, proposed):
        if v not in (False, None) and v not in E.WHO:
            raise ValidationError("Overnight is 'me', 'other' or 'split'.")
    row = s.get(ParentingDay, day) or ParentingDay(day=day)
    s.add(row)
    before = (row.scheduled, row.actual, row.proposed)
    if scheduled is not False:
        row.scheduled = scheduled
    if actual is not False:
        row.actual = actual
    if proposed is not False:
        row.proposed = proposed
    if proposal_note is not None:
        row.proposal_note = proposal_note.strip()
    if note is not None:
        row.note = note.strip()
    if on_time != "keep":
        row.on_time = on_time
    s.flush()
    after = (row.scheduled, row.actual, row.proposed)
    if after != before:
        _log(s, f"day:{day.isoformat()}", "parenting_day", frm=before, to=after)
    return row


def set_range(s: Session, start: dt.date, end: dt.date, weekdays: list[int], field: str, who: str | None) -> int:
    """Fill a pattern, e.g. every Mon/Tue in December scheduled with me. weekdays: 0=Mon..6=Sun."""
    if field not in ("scheduled", "actual", "proposed"):
        raise ValidationError("Field is scheduled, actual or proposed.")
    if end < start:
        raise ValidationError("The range ends before it starts.")
    if (end - start).days > 400:
        raise ValidationError("Set at most about a year at a time.")
    n, d = 0, start
    while d <= end:
        if d.weekday() in weekdays:
            set_day(s, d, **{field: who})
            n += 1
        d += dt.timedelta(days=1)
    return n


def days_between(s: Session, lo: dt.date, hi: dt.date) -> list[ParentingDay]:
    return list(s.scalars(select(ParentingDay).where(ParentingDay.day >= lo, ParentingDay.day <= hi)
                          .order_by(ParentingDay.day)))


def time_stats(s: Session, lo: dt.date, hi: dt.date) -> E.TimeStats:
    return E.stats([E.DayIn(d.day, d.scheduled, d.actual, d.proposed) for d in days_between(s, lo, hi)])


# ---------------------------------------------------------------- case records
def add_entry(s: Session, kind: str, title: str, *, day: dt.date | None = None, details: str = "", category: str = "",
              status: str | None = None, evidence_ref: str = "", extra: dict | None = None) -> FamilyEntry:
    if kind not in KINDS:
        raise ValidationError(f"Kind is one of {', '.join(KINDS)}.")
    if not (title or "").strip():
        raise ValidationError("Write what it is - one line.")
    if kind in ("chronology", "comms") and day is None:
        raise ValidationError("Chronology and communication entries need the date it happened.")
    if kind == "chronology" and category and category not in FACT_TYPES:
        raise ValidationError("Mark it as a verified fact, a claim, or your interpretation.")
    if kind == "evidence" and category and category not in EVIDENCE_FOLDERS:
        raise ValidationError("Pick one of the evidence folders.")
    e = FamilyEntry(kind=kind, title=title.strip()[:300], day=day, details=(details or "").strip(),
                    category=category or "", evidence_ref=(evidence_ref or "").strip(), extra=extra or {},
                    status=status or ("open" if kind in ("issue", "question", "action") else
                                      "draft" if kind == "provision" else "recorded"))
    s.add(e)
    s.flush()
    _log(s, f"{kind}:{e.id}", "added", to=e.title)
    return e


def get_entry(s: Session, entry_id: int) -> FamilyEntry:
    e = s.get(FamilyEntry, entry_id)
    if e is None:
        raise NotFound("Record not found.")
    return e


def update_entry(s: Session, entry_id: int, *, status: str | None = None, details: str | None = None,
                 evidence_ref: str | None = None, extra: dict | None = None) -> FamilyEntry:
    e = get_entry(s, entry_id)
    if e.kind in APPEND_ONLY and (details is not None or status is not None):
        raise ValidationError("Chronology and communication records don't change once saved - add a correction "
                              "entry instead, so the record stays credible.")
    if status is not None:
        allowed = {"issue": ISSUE_STATUS, "provision": PROVISION_STATUS, "question": ("open", "answered"),
                   "action": ("open", "done"), "risk": RISK_STATUS, "control": CONTROL_STATUS}.get(e.kind)
        if allowed and status not in allowed:
            raise ValidationError(f"Status is one of {', '.join(allowed)}.")
        if status != e.status:
            _log(s, f"{e.kind}:{e.id}", "status", frm=e.status, to=status)
        e.status = status
    if details is not None:
        e.details = details.strip()
    if evidence_ref is not None:
        e.evidence_ref = evidence_ref.strip()
    if extra is not None:
        e.extra = {**(e.extra or {}), **extra}
    s.flush()
    return e


def correct(s: Session, entry_id: int, correction: str, day: dt.date) -> FamilyEntry:
    """Append a correction to a chronology/communication entry - the original stays as it was."""
    e = get_entry(s, entry_id)
    if not (correction or "").strip():
        raise ValidationError("Write the correction.")
    return add_entry(s, e.kind, f"Correction to: {e.title}"[:300], day=day, details=correction,
                     category=e.category, extra={"corrects": e.id})


def entries(s: Session, kind: str | None = None) -> list[FamilyEntry]:
    q = select(FamilyEntry)
    if kind:
        q = q.where(FamilyEntry.kind == kind)
    rows = list(s.scalars(q))
    return sorted(rows, key=lambda e: (e.day or dt.date.max, e.id))


# ---------------------------------------------------------------- the action plan (real P1 tasks)
def add_action(s: Session, title: str, due: dt.date, today: dt.date, *, tier: int = 1, notes: str = "") -> FamilyEntry:
    """A custody action becomes a LIFE OS task (Relationships pillar; tier 1 = P1) so it shows on Today."""
    pr = {1: 1, 2: 2}.get(tier, 3)
    task = T.create_task(s, title=title[:200], pillar="REL", priority=pr, due_date=due, scheduled_date=min(today, due),
                         description=(notes + "\n\n" if notes else "") + "Family → Action plan")
    return add_entry(s, "action", title, day=due, details=notes, extra={"task_id": task.id, "tier": tier})


def action_done(s: Session, e: FamilyEntry) -> bool:
    tid = (e.extra or {}).get("task_id")
    t = s.get(Task, tid) if tid else None
    return bool(t and t.status == "completed") or e.status == "done"


def actions(s: Session) -> list[tuple[FamilyEntry, Task | None]]:
    out = []
    for e in entries(s, "action"):
        tid = (e.extra or {}).get("task_id")
        out.append((e, s.get(Task, tid) if tid else None))
    return out


# ---------------------------------------------------------------- overview
def next_dates(s: Session, today: dt.date, within: int = 30) -> list[tuple[dt.date, str]]:
    out = [(e.day, e.title) for e in entries(s) if e.kind in ("chronology", "action", "issue") and e.day
           and today <= e.day <= today + dt.timedelta(days=within) and not (e.kind == "action" and action_done(s, e))]
    out += [(d.day, f"Proposed change: {d.proposal_note or 'pending'}") for d in
            days_between(s, today, today + dt.timedelta(days=within)) if d.proposed and d.proposed != d.scheduled]
    return sorted(out)


# ---------------------------------------------------------------- private import
def import_text(s: Session, text: str, today: dt.date) -> dict:
    """Load a private family plan (YAML): order status, actions, issues, questions, provisions, chronology,
    evidence, contacts, key days. Adds to what's there; never deletes."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    if not isinstance(data, dict):
        raise ValidationError("The family plan file should be a set of sections (actions, issues, ...).")
    counts = {}
    if data.get("order_status"):
        set_order_status(s, data["order_status"])
    if data.get("target_pct"):
        M.set_setting(s, "family.target_pct", str(int(data["target_pct"])))
    if data.get("load_framework"):
        load_framework(s)
    existing = {(e.kind, e.title) for e in entries(s)}
    for a in data.get("actions", []):
        if ("action", a["title"]) not in existing:
            add_action(s, a["title"], a["due"], today, tier=a.get("tier", 1), notes=a.get("notes", ""))
            counts["actions"] = counts.get("actions", 0) + 1
    for kind in ("issue", "question", "provision", "chronology", "evidence", "contact"):
        for r in data.get(kind + "s", []):
            if (kind, r["title"]) in existing:
                continue
            extra = {k: r[k] for k in ("preferred", "fallback", "interest", "risk", "control", "next") if k in r}
            add_entry(s, kind, r["title"], day=r.get("day"), details=r.get("details", ""),
                      category=r.get("category", ""), status=r.get("status"), evidence_ref=r.get("evidence", ""),
                      extra=extra)
            counts[kind + "s"] = counts.get(kind + "s", 0) + 1
    for r in data.get("risks", []):
        if ("risk", r["title"]) in existing:
            continue
        risk = add_risk(s, r["title"], likelihood=r.get("likelihood"), impact=r.get("impact"),
                        treatment=r.get("treatment", "mitigate"), details=r.get("details", ""))
        for ctitle in r.get("controls", []):
            ctrl = next((c for c in entries(s, "control") if c.title == ctitle), None) or add_control(s, ctitle)
            link(s, risk.id, ctrl.id)
        fkeys = r.get("factors", [])
        for f in entries(s, "factor"):
            if (f.extra or {}).get("key") in fkeys:
                link(s, risk.id, f.id)
        for a in entries(s, "authority"):
            if (a.extra or {}).get("key") in r.get("laws", []):
                link(s, risk.id, a.id)
        counts["risks"] = counts.get("risks", 0) + 1
    for d in data.get("days", []):
        has_prop = d.get("proposed") is not None
        set_day(s, d["day"], scheduled=d.get("scheduled", False), proposed=d.get("proposed", False),
                proposal_note=d.get("note") if has_prop else None, note=None if has_prop else d.get("note"))
        counts["days"] = counts.get("days", 0) + 1
    _log(s, "plan", "imported", to=counts)
    return counts


def import_file(s: Session, path, today: dt.date) -> dict:
    from lifeos.config import REPO_ROOT
    f = Path(path).expanduser()
    f = f if f.is_absolute() else REPO_ROOT / f
    if not f.is_file():
        raise ValidationError(f"No file at {f}. Use the upload button instead.")
    return import_text(s, f.read_text(), today)


# ---------------------------------------------------------------- GRC: links, framework, risks, controls, compliance
def link(s: Session, a_id: int, b_id: int) -> None:
    if a_id == b_id:
        raise ValidationError("A record can't link to itself.")
    a, b = get_entry(s, a_id), get_entry(s, b_id)
    lo, hi = sorted((a.id, b.id))
    if not s.scalar(select(FamilyLink).where(FamilyLink.a_id == lo, FamilyLink.b_id == hi)):
        s.add(FamilyLink(a_id=lo, b_id=hi))
        s.flush()
        _log(s, f"{a.kind}:{a.id}", "linked", to=f"{b.kind}:{b.id}")


def unlink(s: Session, a_id: int, b_id: int) -> None:
    lo, hi = sorted((a_id, b_id))
    row = s.scalar(select(FamilyLink).where(FamilyLink.a_id == lo, FamilyLink.b_id == hi))
    if row:
        s.delete(row)
        s.flush()
        _log(s, f"entry:{a_id}", "unlinked", to=f"entry:{b_id}")


def linked(s: Session, entry_id: int, kind: str | None = None) -> list[FamilyEntry]:
    rows = s.scalars(select(FamilyLink).where((FamilyLink.a_id == entry_id) | (FamilyLink.b_id == entry_id)))
    ids = [r.b_id if r.a_id == entry_id else r.a_id for r in rows]
    out = [get_entry(s, i) for i in ids]
    return sorted([e for e in out if kind is None or e.kind == kind], key=lambda e: (e.day or dt.date.max, e.id))


def set_links(s: Session, entry_id: int, kind: str, ids: list[int]) -> None:
    """Make entry_id's links of one kind exactly `ids`."""
    have = {e.id for e in linked(s, entry_id, kind)}
    want = set(ids or [])
    for i in want - have:
        if get_entry(s, i).kind != kind:
            raise ValidationError(f"Record {i} isn't a {kind}.")
        link(s, entry_id, i)
    for i in have - want:
        unlink(s, entry_id, i)


def load_framework(s: Session, path: Path | None = None) -> dict:
    """Load the NY custody framework: authorities (laws, cases), best-interests factors, conduct rules.
    Idempotent - records already loaded (by key) are skipped."""
    data = yaml.safe_load((path or FRAMEWORK).read_text())
    have = {(e.kind, (e.extra or {}).get("key") or e.title) for e in entries(s)}
    n = {"factors": 0, "authorities": 0, "conduct": 0}
    for f in data.get("factors", []):
        if ("factor", f["key"]) not in have:
            add_entry(s, "factor", f["title"], details=f.get("question", ""), extra={"key": f["key"]})
            n["factors"] += 1
    by_key = {(e.extra or {}).get("key"): e for e in entries(s, "factor")}
    for a in data.get("authorities", []):
        if ("authority", a["key"]) in have:
            continue
        e = add_entry(s, "authority", a["title"], details=a.get("principle", "").strip(), category=a["type"],
                      extra={"key": a["key"], "citation": a.get("citation", ""), "url": a.get("url", ""),
                             "verified": False, "jurisdiction": data.get("jurisdiction", "")})
        for fk in a.get("factors", []):
            if fk in by_key:
                link(s, e.id, by_key[fk].id)
        n["authorities"] += 1
    for rule in data.get("conduct", []):
        if ("conduct", rule) not in have:
            add_entry(s, "conduct", rule)
            n["conduct"] += 1
    return n


def add_authority(s: Session, *, title: str, kind: str, citation: str, principle: str, url: str = "") -> FamilyEntry:
    """Your own law or case. Starts unverified; cases are cited, not linked to guessed URLs."""
    if kind not in ("statute", "regulation", "case", "court rule", "order", "agreement", "guide"):
        raise ValidationError("Type is statute, regulation, case, court rule, order, agreement or guide.")
    if not (citation or "").strip():
        raise ValidationError("Add the citation (e.g. 56 N.Y.2d 167 (1982)) so it can be checked.")
    if url and not url.startswith("https://"):
        raise ValidationError("Links must be https.")
    return add_entry(s, "authority", title, details=principle, category=kind,
                     extra={"citation": citation.strip(), "url": url.strip(), "verified": False})


def verify_authority(s: Session, entry_id: int, by: str, today: dt.date) -> FamilyEntry:
    e = get_entry(s, entry_id)
    if e.kind != "authority":
        raise ValidationError("Only laws and cases get verified.")
    if not (by or "").strip():
        raise ValidationError("Who or what confirmed it (attorney name, official site)?")
    return update_entry(s, e.id, extra={"verified": True, "verified_by": by.strip(), "verified_on": today.isoformat()})


def _rate(v) -> int | None:
    if v in (None, "", "-"):
        return None
    i = int(v)
    if not 1 <= i <= 5:
        raise ValidationError("Likelihood and impact are 1 (low) to 5 (high).")
    return i


def add_risk(s: Session, title: str, *, likelihood=None, impact=None, treatment: str = "mitigate",
             details: str = "") -> FamilyEntry:
    if treatment not in TREATMENTS:
        raise ValidationError(f"Treatment is one of {', '.join(TREATMENTS)}.")
    return add_entry(s, "risk", title, details=details, extra={"likelihood": _rate(likelihood), "impact": _rate(impact),
                                                               "treatment": treatment})


def rate_risk(s: Session, entry_id: int, *, likelihood=None, impact=None, residual_likelihood=None,
              residual_impact=None, treatment: str | None = None) -> FamilyEntry:
    e = get_entry(s, entry_id)
    if e.kind != "risk":
        raise ValidationError("Only risks are rated.")
    ex = {"likelihood": _rate(likelihood), "impact": _rate(impact),
          "residual_likelihood": _rate(residual_likelihood), "residual_impact": _rate(residual_impact)}
    if treatment is not None:
        if treatment not in TREATMENTS:
            raise ValidationError(f"Treatment is one of {', '.join(TREATMENTS)}.")
        ex["treatment"] = treatment
    old = E.risk_score((e.extra or {}).get("likelihood"), (e.extra or {}).get("impact"))
    update_entry(s, e.id, extra=ex)
    _log(s, f"risk:{e.id}", "rated", frm=old, to=E.risk_score(ex["likelihood"], ex["impact"]))
    return e


def risk_scores(e: FamilyEntry) -> tuple[int | None, int | None]:
    x = e.extra or {}
    return (E.risk_score(x.get("likelihood"), x.get("impact")),
            E.risk_score(x.get("residual_likelihood"), x.get("residual_impact")))


def add_control(s: Session, title: str, *, ctype: str = "preventive", frequency: str = "", details: str = "") -> FamilyEntry:
    if ctype not in CONTROL_TYPES:
        raise ValidationError(f"Control type is one of {', '.join(CONTROL_TYPES)}.")
    return add_entry(s, "control", title, details=details, status="designed",
                     extra={"type": ctype, "frequency": frequency})


def week_start(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def attest(s: Session, day: dt.date, results: dict[int, bool], note: str = "") -> FamilyEntry:
    """Weekly self-check against your conduct rules. One per week; a missed rule needs a note."""
    rules = entries(s, "conduct")
    if not rules:
        raise ValidationError("Load the framework (or add conduct rules) first.")
    missing = [r for r in rules if r.id not in results]
    if missing:
        raise ValidationError("Answer every rule - yes or no.")
    if not all(results.values()) and not (note or "").strip():
        raise ValidationError("A rule was missed - note what happened and what you'll do differently.")
    ws = week_start(day)
    if any((e.extra or {}).get("week") == ws.isoformat() for e in entries(s, "attest")):
        raise ValidationError("This week's check is already recorded.")
    kept = sum(1 for v in results.values() if v)
    return add_entry(s, "attest", f"Week of {ws:%b %d}: {kept}/{len(rules)} rules kept", day=day, details=note,
                     extra={"week": ws.isoformat(), "results": {str(k): bool(v) for k, v in results.items()}})


def compliance(s: Session, weeks: int = 4, today: dt.date | None = None) -> tuple[float | None, int]:
    """(share of rules kept over the last N recorded weeks, weeks recorded)."""
    rows = sorted(entries(s, "attest"), key=lambda e: e.extra.get("week", ""), reverse=True)[:weeks]
    vals = [v for e in rows for v in e.extra.get("results", {}).values()]
    return (sum(vals) / len(vals) if vals else None), len(rows)


def _has_evidence(s: Session, fact: FamilyEntry) -> bool:
    return bool(fact.evidence_ref) or bool(linked(s, fact.id, "evidence"))


def factor_coverage(s: Session) -> list[dict]:
    out = []
    for f in entries(s, "factor"):
        facts = linked(s, f.id, "chronology")
        ver = sum(1 for x in facts if x.category == "fact")
        ev = sum(1 for x in facts if _has_evidence(s, x))
        out.append({"factor": f, "facts": len(facts), "verified": ver, "with_evidence": ev,
                    "laws": len(linked(s, f.id, "authority")), "status": E.coverage(ver, ev, len(facts))})
    return out


def gaps(s: Session) -> list[str]:
    """What weakens the record: unsupported claims, facts without evidence, unrated risks, risks with no control,
    unverified law, factors with nothing behind them."""
    out = []
    for x in entries(s, "chronology"):
        if not _has_evidence(s, x):
            out.append(f"No evidence for: {x.title} ({x.day:%b %d, %Y})" + (" - a claim with no proof carries little "
                                                                          "weight" if x.category == "claim" else ""))
    for r in entries(s, "risk"):
        if r.status == "closed":
            continue
        if risk_scores(r)[0] is None:
            out.append(f"Risk not rated: {r.title}")
        if not linked(s, r.id, "control") and (r.extra or {}).get("treatment") == "mitigate":
            out.append(f"Risk with no control: {r.title}")
    for c in factor_coverage(s):
        if c["status"] == "gap":
            out.append(f"Factor with no facts behind it: {c['factor'].title}")
    n_unver = sum(1 for a in entries(s, "authority") if not (a.extra or {}).get("verified"))
    if n_unver:
        out.append(f"{n_unver} law(s)/case(s) not yet verified with your attorney or an official source")
    return out


def risk_register(s: Session) -> list[FamilyEntry]:
    rows = [r for r in entries(s, "risk")]
    return sorted(rows, key=lambda r: (r.status == "closed", -(risk_scores(r)[1] or risk_scores(r)[0] or 0), r.id))
