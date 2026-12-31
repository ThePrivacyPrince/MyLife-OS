"""LIFE OS - Daily Command Center (Streamlit).

Run:  lifeos dashboard   (or: streamlit run lifeos/dashboard/app.py)

All writes happen in button callbacks through the service layer, so every rule and audit entry
applies exactly as it does in tests. The UI holds no business logic.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import streamlit as st
from sqlalchemy import select

from lifeos.config import get_settings
from lifeos.db import init_db, make_engine, session_factory, unit_of_work
from lifeos.engines.state_machine import OPEN_STATES, TRANSITIONS
from lifeos.enums import MissedPolicy, Priority, TaskStatus as S
from lifeos.errors import GateViolation, LifeOSError
from lifeos.engines.cascade import TIER_LABELS
from lifeos.models import Goal, KeyResult, Objective, Pillar, RecurringTemplate, Task, Vision
from lifeos.models import UnitProgress as UnitProgressModel
from lifeos.services import cascade as C
from lifeos.services import planner_cal as P
from lifeos.services import task_edit as E
from lifeos.services import daily_check as D
from lifeos.services import outcomes as O
from lifeos.services import money as M
from lifeos.services import debt_plan as DP
from decimal import Decimal as D_
from lifeos.services import acquisitions as Q
from lifeos.services import university as UNI
from lifeos.services import notes as NT
from lifeos.services import jobs as JB
from lifeos.services import studio as ST
from lifeos.services import capital as CP
from lifeos.services import family as F
from lifeos.services import mission as MS
from lifeos.services import principles as PR
from lifeos.services import decisions as DL
from lifeos.services import keep as K
from lifeos.services import ventures as VN
from lifeos.services import focus as FO
from lifeos.services import focus_areas as FA
from lifeos.services import lessons as LS
from lifeos.engines import tiering as TR
from lifeos.engines import workspaces as WSE
from lifeos.models import MoneyMeeting as MoneyMeetingModel
from lifeos.models import Vitals as VitalsModel
from lifeos.engines import jobprep as JP
from lifeos.engines import learning as LRN
from lifeos.engines import acquisition as AQ
from lifeos.services import weekly as W
from lifeos.services import weekbuilder as WB
from lifeos.services import purchases as PU
from lifeos.services import governance as GV
from lifeos.services import gate as GT
from lifeos.services import risks as RK
from lifeos.services import capacity as CY
from lifeos.services import legacy as LG
from lifeos.services import audit as AU
from lifeos.services import partner as PA
from lifeos.services import calendar_view as CV
from lifeos.engines import gate as GTE
from lifeos.engines import risk as RKE
from lifeos.engines import governance as GVE
from lifeos.engines import purchases as PUE
from lifeos.services import recurring as R
from lifeos.services import tasks as T
from lifeos.services.planner import detect_patterns, plan_day, recurring_adherence, review_day, save_review

st.set_page_config(page_title="LIFE OS", page_icon="◎", layout="wide")
SS = st.session_state
st.html("<style>" + (Path(__file__).with_name("style.css")).read_text(encoding="utf-8") + "</style>")
ICON = {"BUS": "💼", "REL": "🤝", "ENV": "🏠", "FIN": "💵", "EDU": "🎓"}
PRIORITY_COLOR = {1: "red", 2: "orange", 3: "gray"}


@st.cache_resource
def _factory_for(url: str):
    engine = make_engine(url)
    init_db(engine)
    return session_factory(engine)


def _factory():
    """One engine per database location, so switching LIFEOS_DB never reads the wrong file."""
    return _factory_for(get_settings().database_url)


def flash(kind: str, msg: str) -> None:
    SS["flash"] = (kind, msg)


def act_warn(fn, ok: str) -> None:
    """Like act(), for service calls that return (row, warnings): show horizon warnings with the success."""
    def run(s):
        _, warnings = fn(s)
        SS["plan_warnings"] = warnings
    act(run, ok)


def act(fn, ok: str) -> None:
    """Run a write through the service layer; surface rule violations instead of hiding them."""
    try:
        with unit_of_work(_factory()) as s:
            fn(s)
        flash("success", ok)
    except GateViolation as e:
        flash("warning", f"🔒 {e.decision.reason}  \nOpen **More → Override** to proceed with a recorded reason.")
    except LifeOSError as e:
        flash("error", str(e))
    except ValueError as e:
        flash("error", f"Invalid input: {e}")
    except OSError as e:
        flash("error", f"Couldn't read the file: {e.strerror or e}" + (f" ({e.filename})" if getattr(e, "filename", None) else ""))


def val(key: str, default=None):
    return SS.get(key, default)


# ------------------------------------------------------------------ sidebar
# One workspace at a time: only its pages, only its tasks. Critical items from elsewhere still break through.
s = _factory()()
_WS_NAMES = FA.names(s)
st.sidebar.title("◎ LIFE OS")
ws: str = st.sidebar.selectbox("Workspace", WSE.ORDER, key="ws",
                               format_func=lambda k: f"{_WS_NAMES[k]['icon']} {_WS_NAMES[k]['name']}")
WS_PAGES = list(WSE.WORKSPACES[ws].pages)
page = st.sidebar.radio("View", WS_PAGES, label_visibility="collapsed", key=f"nav_{ws}",
                        format_func=lambda p: "🏠 Home" if p == "Home" else p)
day: dt.date = st.sidebar.date_input("Planning date", value=get_settings().today())
pillar_filter: list[str] = []
kind_filter = "All"
if ws == WSE.LIFE:
    with st.sidebar.expander("Filters"):
        pillar_filter = st.multiselect("Pillars", list(ICON), format_func=lambda c: f"{ICON[c]} {c}")
        kind_filter = st.radio("Task type", ["All", "One-time", "Recurring"], horizontal=True)
_BUYS = PU.by_task(s)   # task id -> purchase, so a purchase's price shows on its task card everywhere
st.sidebar.caption(WSE.WORKSPACES[ws].blurb)
st.sidebar.caption("Automate the repetitive. Systematize the important. Measure the meaningful.")


def in_scope(t: Task) -> bool:
    """Does this task belong on the page of the current workspace?"""
    return WSE.shows(ws, FA.of_task(t))


def visible(t: Task) -> bool:
    if not in_scope(t):
        return False
    if pillar_filter and t.pillar_code not in pillar_filter:
        return False
    if kind_filter == "One-time" and t.is_recurring:
        return False
    return not (kind_filter == "Recurring" and not t.is_recurring)


def go_to(workspace: str, target: str = "Home") -> None:
    SS["ws"], SS[f"nav_{workspace}"] = workspace, target


if "flash" in SS:
    kind, msg = SS.pop("flash")
    getattr(st, kind)(msg)
    for w in SS.pop("plan_warnings", []) if kind == "success" else []:
        st.info(w, icon="🧭")



# ------------------------------------------------------------------ task card
def meta_line(t: Task, overdue: bool = False) -> str:
    bits = [f"{ICON.get(t.pillar_code, '')} {t.pillar_code}", "↻ recurring" if t.is_recurring else "one-time"]
    if overdue:
        bits.append(f":red[**overdue** since {t.due_date:%b %d}]")
    elif t.due_date:
        bits.append(f"due {t.due_date:%a %b %d}")
    if t.estimated_minutes:
        bits.append(f"~{t.estimated_minutes} min")
    _p = _BUYS.get(t.id)
    if _p is not None:
        bits.append(f"🛒 {M.fmt(_p.price) if _p.price is not None else 'price not known'}")
    if t.status != S.PENDING:
        bits.append(f"**{t.status.replace('_', ' ')}**")
    if t.evidence_required:
        bits.append("📎 evidence required")
    if t.goal:
        bits.append(t.goal.code)
    return " · ".join(bits)


WS_BADGE = {"gov": "gray", "work": "blue", "biz_a": "violet", "biz_b": "orange", "training": "green",
            "money": "green", "family": "red", "life": "gray"}


def ws_badge(key: str | None) -> str:
    """A small coloured tag with the workspace name, like 'Work' or 'Health' on a task."""
    if not key:
        return ""
    name = FA.label(s, key).replace("[", "(").replace("]", ")")
    return f":{WS_BADGE.get(key, 'gray')}-badge[{name}]"


def task_card(t: Task, gate=None, overdue: bool = False, prefix: str = "", tiered: TR.Tiered | None = None,
              show_ws: bool = False) -> None:
    k = f"{prefix}{t.id}"
    gated = gate is not None and not gate.allowed
    with st.container(border=True, key=f"tcard_{k}"):
        left, b1, b2 = st.columns([7, 1.3, 1.3])
        left.markdown(f"{'🔒 ' if gated else ''}**{t.title}**")
        left.caption((ws_badge(FA.of_task(t)) + " " if show_ws else "") + meta_line(t, overdue))
        if tiered is not None:
            left.caption(f"{TR.LABEL[tiered.tier]} · " + " · ".join(tiered.rationale))
            if tiered.mismatch:
                left.caption(f":orange[⚖️ {tiered.mismatch}]")
        chain = C.lineage(t)
        if chain:
            left.caption("↑ serves: " + " → ".join(f"{l.title}" for l in chain))
        if gated:
            left.caption(gate.reason)
        open_workable = t.status in (S.PENDING, S.IN_PROGRESS)
        if t.status == S.PENDING:
            b1.button("Start", key=f"start{k}", disabled=gated, use_container_width=True,
                      on_click=act, args=(lambda s, i=t.id: T.transition(s, i, S.IN_PROGRESS, today=day), "Started"))
        if open_workable or t.status in (S.WAITING, S.MISSED):
            b2.button("Done ✓", key=f"done{k}", type="primary", disabled=gated, use_container_width=True,
                      on_click=act, args=(lambda s, i=t.id: T.transition(s, i, S.COMPLETED, today=day), "Completed ✓"))
        if t.status in (S.BLOCKED, S.WAITING, S.DEFERRED):
            b1.button("Unblock", key=f"unb{k}", use_container_width=True,
                      on_click=act, args=(lambda s, i=t.id: T.transition(s, i, S.PENDING, today=day), "Back to pending"))
        with st.expander("More"):
            task_actions(t, k, gated)


def tier_form(t: Task, k: str) -> None:
    """Where the task lives and how much it matters - each change is on the task's history."""
    r = FA.tier_of(s, t, day)
    st.markdown(f"**{TR.LABEL[r.tier]}**" + (f" (rubric says {TR.LABEL[r.computed]})" if r.overridden else ""))
    st.caption(" · ".join(r.rationale))
    wss = [w for w in WSE.ORDER if w != WSE.HOME]
    cur = t.workspace if t.workspace in wss else None
    c = st.columns([3, 1])
    c[0].selectbox("Workspace", [None] + wss, index=([None] + wss).index(cur), key=f"tw{k}",
                   format_func=lambda w: f"Follow the pillar ({FA.label(s, WSE.default_for_pillar(t.pillar_code))})"
                   if w is None else FA.label(s, w))
    c[1].button("Move", key=f"twb{k}", on_click=act, args=(lambda s, i=t.id: FA.move_task(s, i, val(f"tw{k}")), "Moved"))
    c = st.columns([3, 1])
    cons = [None] + list(TR.CONSEQUENCES)
    c[0].selectbox("Consequence if it's missed", cons, index=cons.index(t.consequence) if t.consequence in cons else 0,
                   key=f"tc{k}", format_func=lambda x: "Not set (tier follows the priority)" if x is None
                   else TR.CONSEQUENCES[x][1])
    c[1].button("Set", key=f"tcb{k}", on_click=act, args=(lambda s, i=t.id: FA.set_consequence(s, i, val(f"tc{k}")),
                "Consequence set"))
    c = st.columns([1.4, 2.6, 1])
    tiers = [None] + list(TR.TIERS)
    c[0].selectbox("Override tier", tiers, index=tiers.index(t.tier_override) if t.tier_override in tiers else 0,
                   key=f"to{k}", format_func=lambda x: "No override" if x is None else TR.LABEL[x])
    c[1].text_input("Why the rubric is wrong here", key=f"tor{k}", value=t.tier_reason or "")
    c[2].button("Apply", key=f"tob{k}", on_click=act, args=(
        lambda s, i=t.id: FA.override_tier(s, i, val(f"to{k}"), val(f"tor{k}", "")), "Tier updated"))


def edit_form(t: Task, k: str) -> None:
    """One form to edit everything about a task. Audit rules still apply; nothing saves if any part is refused."""
    v = E.task_values(t)
    with st.form(f"edit{k}"):
        st.text_input("Title", value=v["title"], key=f"e_t{k}")
        st.text_area("Notes", value=v["description"], key=f"e_n{k}", height=80)
        c = st.columns(3)
        pills = _pillar_options()
        c[0].selectbox("Pillar", pills, index=pills.index(v["pillar"]), key=f"e_p{k}",
                       format_func=lambda x: f"{ICON[x]} {x}")
        c[1].radio("Priority", [1, 2, 3], index=v["priority"] - 1, key=f"e_pr{k}", horizontal=True,
                   format_func=lambda p: f"P{p}")
        c[2].number_input("Estimate (min, 0 = none)", min_value=0, max_value=1440, step=5,
                          value=v["estimated_minutes"] or 0, key=f"e_m{k}")
        c = st.columns(2)
        c[0].date_input("Work on it on", value=v["scheduled_date"] or day, key=f"e_s{k}")
        c[0].checkbox("No work day yet", value=v["scheduled_date"] is None, key=f"e_sn{k}")
        c[1].date_input("Due date", value=v["due_date"] or day, key=f"e_d{k}")
        c[1].checkbox("No due date", value=v["due_date"] is None, key=f"e_dn{k}")
        c = st.columns(2)
        goals = _goal_options()
        c[0].selectbox("Goal", goals, index=goals.index(v["goal_code"]) if v["goal_code"] in goals else 0,
                       key=f"e_g{k}", format_func=_goal_label)
        krs = _kr_options()
        c[1].selectbox("Drives key result ↑", krs, key=f"e_k{k}", format_func=_kr_label,
                       index=krs.index(v["key_result_code"]) if v["key_result_code"] in krs else 0)
        c = st.columns(2)
        c[0].checkbox("Requires evidence to complete", value=v["evidence_required"], key=f"e_ev{k}")
        c[1].checkbox("Protected (never gated)", value=v["protected"], key=f"e_pt{k}")
        st.text_input("Reason (only needed to change priority, move a due date, or push back work that was due)",
                      key=f"e_r{k}")
        st.form_submit_button("Save changes", type="primary", on_click=act, args=(
            lambda s, i=t.id: E.update_task(
                s, i, title=val(f"e_t{k}", ""), description=val(f"e_n{k}", ""), pillar=val(f"e_p{k}"),
                priority=val(f"e_pr{k}"), estimated_minutes=val(f"e_m{k}") or None,
                scheduled_date=None if val(f"e_sn{k}") else val(f"e_s{k}"),
                due_date=None if val(f"e_dn{k}") else val(f"e_d{k}"),
                goal_code=val(f"e_g{k}"), key_result_code=val(f"e_k{k}"),
                evidence_required=val(f"e_ev{k}"), protected=val(f"e_pt{k}"),
                reason=val(f"e_r{k}", ""), today=day), "Task updated ✏️"))


def _rule_parts(rule: str) -> tuple[list[str], int]:
    parts = dict(p.split("=", 1) for p in rule.split(";") if "=" in p)
    days = parts.get("BYDAY", "").split(",") if parts.get("BYDAY") else []
    return days, int(parts.get("BYMONTHDAY", 0) or 0)


def routine_edit_form(tpl: RecurringTemplate) -> None:
    k = f"r{tpl.id}"
    freq_now = tpl.frequency_label.split(" (")[0] or "daily"
    days_now, mday_now = _rule_parts(tpl.rule)
    freqs = ["daily", "weekdays", "weekly", "biweekly", "monthly", "custom"]
    with st.form(f"redit{k}"):
        st.text_input("Routine", value=tpl.title, key=f"re_t{k}")
        c = st.columns(3)
        pills = _pillar_options()
        c[0].selectbox("Pillar", pills, index=pills.index(tpl.pillar_code), key=f"re_p{k}",
                       format_func=lambda x: f"{ICON[x]} {x}")
        c[1].radio("Priority", [1, 2, 3], index=tpl.priority - 1, key=f"re_pr{k}", horizontal=True,
                   format_func=lambda p: f"P{p}")
        c[2].number_input("Estimate (min, 0 = none)", min_value=0, max_value=1440, step=5,
                          value=tpl.estimated_minutes or 0, key=f"re_m{k}")
        c = st.columns(3)
        c[0].selectbox("Repeats", freqs, index=freqs.index(freq_now) if freq_now in freqs else 0, key=f"re_f{k}")
        c[1].multiselect("On days", ["MO", "TU", "WE", "TH", "FR", "SA", "SU"], default=days_now, key=f"re_d{k}")
        c[2].number_input("Day of month (0 = start day)", min_value=0, max_value=31, value=mday_now, key=f"re_md{k}")
        st.text_input("Custom RRULE", value=tpl.rule if freq_now == "custom" else "", key=f"re_c{k}")
        c = st.columns(3)
        c[0].selectbox("If a day is missed", ["mark_missed", "carry_over"],
                       index=0 if tpl.missed_policy == "mark_missed" else 1, key=f"re_mp{k}",
                       format_func=lambda m: {"mark_missed": "Record as missed", "carry_over": "Carry over"}[m])
        c[1].date_input("Ends", value=tpl.end_date or day + dt.timedelta(days=90), key=f"re_e{k}")
        c[1].checkbox("No end date", value=tpl.end_date is None, key=f"re_en{k}")
        c[2].checkbox("Protected (never gated)", value=tpl.protected, key=f"re_pt{k}")
        st.text_input("Reason (needed to change priority)", key=f"re_r{k}")
        st.caption("Changes apply to today's open occurrence and every future one. Past days stay as they happened.")
        st.form_submit_button("Save routine", type="primary", on_click=act, args=(
            lambda s, i=tpl.id: E.update_template(
                s, i, title=val(f"re_t{k}"), pillar=val(f"re_p{k}"), priority=val(f"re_pr{k}"),
                estimated_minutes=val(f"re_m{k}") or None, missed_policy=val(f"re_mp{k}"),
                protected=val(f"re_pt{k}"), end_date=None if val(f"re_en{k}") else val(f"re_e{k}"),
                frequency=val(f"re_f{k}"), weekdays=val(f"re_d{k}") or None, month_day=val(f"re_md{k}") or None,
                custom_rule=val(f"re_c{k}") or None, reason=val(f"re_r{k}", ""), today=day), "Routine updated ✏️"))


def task_actions(t: Task, k: str, gated: bool) -> None:
    allowed = TRANSITIONS[S(t.status)]
    edit_tab, tier_tab, *tabs = st.tabs(["✏️ Edit", "🎚️ Tier & workspace", "Block / wait", "Defer / cancel", "Priority",
                                         "Reschedule", "Evidence", "History", "Link ↑"] + (["Override"] if gated else []))
    with edit_tab:
        edit_form(t, k)
    with tier_tab:
        tier_form(t, k)
    with tabs[0]:
        st.text_input("Reason", key=f"br{k}", placeholder="What is it waiting on?")
        st.date_input("Follow up on", key=f"bf{k}", value=day + dt.timedelta(days=2))
        c1, c2 = st.columns(2)
        c1.button("Block", key=f"blk{k}", disabled=S.BLOCKED not in allowed, on_click=act, args=(
            lambda s, i=t.id: T.transition(s, i, S.BLOCKED, reason=val(f"br{k}"), follow_up_date=val(f"bf{k}"),
                                           today=day), "Blocked - follow-up scheduled"))
        c2.button("Waiting on someone", key=f"wt{k}", disabled=S.WAITING not in allowed, on_click=act, args=(
            lambda s, i=t.id: T.transition(s, i, S.WAITING, reason=val(f"br{k}"), today=day), "Marked waiting"))
    with tabs[1]:
        st.text_input("Reason (required)", key=f"dr{k}")
        st.date_input("Bring back on", key=f"du{k}", value=day + dt.timedelta(days=7))
        c1, c2 = st.columns(2)
        c1.button("Defer", key=f"def{k}", disabled=S.DEFERRED not in allowed, on_click=act, args=(
            lambda s, i=t.id: T.transition(s, i, S.DEFERRED, reason=val(f"dr{k}"), defer_until=val(f"du{k}"),
                                           today=day), "Deferred"))
        c2.button("Cancel task", key=f"can{k}", disabled=S.CANCELLED not in allowed, on_click=act, args=(
            lambda s, i=t.id: T.transition(s, i, S.CANCELLED, reason=val(f"dr{k}"), today=day), "Cancelled"))
        if t.status in (S.COMPLETED, S.CANCELLED, S.MISSED):
            st.button("Reopen", key=f"reo{k}", on_click=act, args=(
                lambda s, i=t.id: T.transition(s, i, S.PENDING, reason=val(f"dr{k}"), today=day), "Reopened"))
    with tabs[2]:
        st.radio("New priority", [1, 2, 3], index=t.priority - 1, key=f"np{k}", horizontal=True,
                 format_func=lambda p: Priority(p).label)
        st.text_input("Why the change?", key=f"pr{k}")
        st.button("Change priority", key=f"chp{k}", on_click=act, args=(
            lambda s, i=t.id: T.change_priority(s, i, val(f"np{k}"), val(f"pr{k}")), "Priority changed"))
    with tabs[3]:
        st.date_input("Work on it on", key=f"rd{k}", value=day + dt.timedelta(days=1))
        st.text_input("Reason", key=f"rr{k}")
        st.button("Reschedule", key=f"rs{k}", on_click=act, args=(
            lambda s, i=t.id: T.reschedule(s, i, val(f"rd{k}"), val(f"rr{k}"), today=day), "Rescheduled"))
        st.caption("Due dates never move silently - rescheduling past the due date is flagged.")
    with tabs[4]:
        for ev in t.evidence:
            st.markdown(f"- {ev.description}" + (f" ({ev.uri})" if ev.uri else ""))
        st.text_input("Evidence (what proves it?)", key=f"ed{k}")
        st.text_input("Link / file path (optional)", key=f"eu{k}")
        st.button("Attach evidence", key=f"ea{k}", on_click=act, args=(
            lambda s, i=t.id: T.add_evidence(s, i, val(f"ed{k}"), val(f"eu{k}")), "Evidence attached"))
    with tabs[5]:
        st.dataframe([{"when (UTC)": e.at.strftime("%Y-%m-%d %H:%M"), "event": e.event_type, "from": e.from_value,
                       "to": e.to_value, "reason": e.reason, "by": e.actor} for e in t.events],
                     hide_index=True, use_container_width=True)
    with tabs[6]:
        krs = _kr_options()
        current = t.key_result.code if t.key_result else None
        st.selectbox("Which key result does this drive?", krs, index=krs.index(current) if current in krs else 0,
                     key=f"lk{k}", format_func=_kr_label)
        st.button("Save link", key=f"lkb{k}", on_click=act, args=(
            lambda s, i=t.id: C.link_task(s, i, val(f"lk{k}")), "Linked"))
    if gated:
        with tabs[7]:
            st.caption("Doing this ahead of higher-priority work is allowed, but it is recorded, never silent.")
            st.text_input("Override reason", key=f"or{k}")
            c1, c2 = st.columns(2)
            if t.status == S.PENDING:
                c1.button("Start anyway", key=f"os{k}", on_click=act, args=(
                    lambda s, i=t.id: T.transition(s, i, S.IN_PROGRESS, override_reason=val(f"or{k}"), today=day),
                    "Started (override recorded)"))
            c2.button("Done anyway", key=f"od{k}", on_click=act, args=(
                lambda s, i=t.id: T.transition(s, i, S.COMPLETED, override_reason=val(f"or{k}"), today=day),
                "Completed (override recorded)"))



# ================================================================== Outcomes + daily check
OUT_ICON = {"open": "🎯", "waiting": "⏳", "achieved": "✅", "partial": "◐", "missed": "✗", "dropped": "—",
            "carried": "↪️"}
AREA_TEXT = {"price": "💲 price", "timing": "🕒 timing", "terms": "📄 terms", "scope": "📐 scope"}


def _open_task_options(include: int | None = None) -> list[int]:
    rows = s.scalars(select(Task).where(Task.status.in_(["pending", "in_progress", "waiting", "blocked"]),
                                        Task.protected.is_(False)))
    ids = [x.id for x in sorted(rows, key=lambda x: (x.priority, x.due_date or dt.date.max, x.id))]
    if include and include not in ids:
        ids.insert(0, include)
    return ids


def _task_label(i: int | None) -> str:
    if i is None:
        return "-"
    x = s.get(Task, i)
    return f"#{x.id} {x.title} · P{x.priority}" if x else f"#{i}"


def outcome_line(o) -> str:
    nt = o.next_task
    nxt = ""
    if nt:
        nxt = f" · next: {'✅ ' if nt.status == S.COMPLETED else ''}{nt.title}"
        if nt.scheduled_date and nt.status != S.COMPLETED:
            nxt += f" ({nt.scheduled_date:%a})"
    wait = f" · ⏳ follow up {o.follow_up_date:%a %b} {o.follow_up_date.day}" if o.status == "waiting" else ""
    streak = O.carry_streak(s, o)
    carried = f" · :orange[carried {streak}×]" if streak else ""
    return f"{OUT_ICON[o.status]} **{o.title}**:gray[{nxt}{wait}]{carried}"


def outcomes_strip(where: str) -> None:
    outs = O.outcomes_for_week(s, day)
    if not outs:
        st.caption("🎯 No outcomes for this week yet - set up to three finish lines in **Planner → This week's outcomes**.")
        return
    st.markdown("**🎯 This week's outcomes**")
    for o in outs:
        st.markdown(outcome_line(o))
        if O.carry_streak(s, o) >= 2 and where == "today":
            st.caption("Carried 2+ weeks - is the finish line too big, or blocked by something not written down?")


def outcome_manager() -> None:
    week = P.week_start(_pl_anchor())
    outs = O.outcomes_for_week(s, week)
    live = [o for o in outs if o.status in O.OPEN]
    with st.expander(f"🎯 This week's outcomes ({len(live)}/{O.MAX_OUTCOMES})", expanded=not outs):
        st.caption("Finish lines for the week: something visibly different by Sunday. Habits belong in Recurring.")
        for o in outs:
            r = st.columns([0.8, 0.2])
            r[0].markdown(outcome_line(o))
            if o.status not in O.OPEN:
                if o.close_note or o.evidence:
                    r[0].caption(o.evidence or o.close_note)
                continue
            k = f"oc{o.id}"
            with r[1].popover("Manage"):
                with st.form(f"of{k}"):
                    st.text_input("Finish line", value=o.title, key=f"ot{k}")
                    opts = [None] + _open_task_options(o.next_task_id)
                    st.selectbox("Next task", opts, index=opts.index(o.next_task_id) if o.next_task_id in opts else 0,
                                 key=f"on{k}", format_func=_task_label)
                    st.text_area("Evidence (what proves it's done?)", value=o.evidence or "", key=f"oe{k}", height=70)
                    st.checkbox("Waiting on someone", value=o.status == "waiting", key=f"ow{k}")
                    st.date_input("Follow up on", value=o.follow_up_date or day + dt.timedelta(days=2), key=f"of{k}d")
                    st.form_submit_button("Save", type="primary", on_click=act, args=(
                        lambda s, i=o.id: O.update_outcome(
                            s, i, title=val(f"ot{k}"), next_task_id=val(f"on{k}"), evidence=val(f"oe{k}", ""),
                            waiting_until=val(f"of{k}d") if val(f"ow{k}") else None, today=day), "Outcome updated"))
                st.markdown("**Close it**")
                st.selectbox("As", ["achieved", "partial", "missed", "dropped"], key=f"os{k}")
                st.text_input("Note (evidence if achieved; what happened otherwise)", key=f"oz{k}")
                c = st.columns(2)
                c[0].button("Close", key=f"oc{k}b", on_click=act, args=(
                    lambda s, i=o.id: O.close_outcome(s, i, val(f"os{k}"), val(f"oz{k}", "")), "Outcome closed"))
                c[1].button("Carry to next week", key=f"ocr{k}", on_click=act, args=(
                    lambda s, i=o.id: O.carry_outcome(s, i, val(f"oz{k}", "")), "Carried to next week"))
        if len(live) < O.MAX_OUTCOMES:
            with st.form(f"oadd{week}", clear_on_submit=True):
                c = st.columns([3, 1, 2])
                c[0].text_input("New finish line", key="oa_t",
                                placeholder="e.g. First RXO pay date confirmed in writing")
                c[1].selectbox("Pillar", [None] + _pillar_options(), key="oa_p",
                               format_func=lambda x: "-" if x is None else f"{ICON[x]} {x}")
                opts = [None] + _open_task_options()
                c[2].selectbox("Next task", opts, key="oa_n", format_func=_task_label)
                st.form_submit_button("Add outcome", on_click=act, args=(lambda s: O.add_outcome(
                    s, any_day=week, title=val("oa_t", ""), pillar=val("oa_p"), next_task_id=val("oa_n")),
                    "Outcome added"))


def yesterday_card(plan) -> None:
    c = D.get_check(s, day)
    if c is None:
        if D.missed_twice(s, day):
            st.info("🌙 Two days without the evening check - never miss twice. It takes 3 minutes (below).")
        return
    with st.container(border=True):
        st.markdown("**🧭 Yesterday-you decided**")
        if c.progress_task:
            tk = c.progress_task
            done = "✅ " if tk.status == S.COMPLETED else ""
            out = f" · ↑ moves: _{c.progress_outcome.title}_" if c.progress_outcome else ""
            st.markdown(f"**1. Progress:** {done}{tk.title}{out}")
        else:
            st.markdown("**1. Progress:** :gray[no action picked]")
        if c.no_ask or not c.ask_what:
            st.markdown("**2. Ask:** :gray[nothing worth asking today]")
        else:
            st.markdown(f"**2. Ask {c.ask_who}** for better {AREA_TEXT.get(c.ask_area, c.ask_area)}: {c.ask_what}")
            with st.expander("What you'll say"):
                st.markdown(c.ask_script)
            if c.ask_result:
                res = {"got": "✅ got it", "partial": "◐ partly", "no": "✗ no", "not_asked": "— didn't ask"}[c.ask_result]
                st.caption(f"Result: {res}" + (f" · {c.ask_gain}" if c.ask_gain else ""))
            else:
                r = st.columns([2.2, 0.8, 0.8, 0.8, 1])
                r[0].text_input("What you got", key=f"ag{day}", label_visibility="collapsed",
                                placeholder="What did you get? e.g. $300 off")
                for col, (res, label) in zip(r[1:], [("got", "Got it"), ("partial", "Partly"), ("no", "No"),
                                                     ("not_asked", "Didn't ask")]):
                    col.button(label, key=f"ar{res}{day}", on_click=act, args=(
                        lambda s, rr=res: D.record_ask(s, day, rr, val(f"ag{day}", "")), "Ask recorded"))
        cap = P.capacity_for(s, day)
        prot = f" · protect: {c.protect_note}" if c.protect_note else ""
        st.markdown(f"**3. Capacity:** about {cap.available} min for P1/P2 "
                    f":gray[(awake {cap.awake / 60:.0f}h - calendar {cap.booked / 60:.1f}h - buffer {cap.buffer // 60}h)]{prot}")
        if c.bump_task_ids:
            names = [s.get(Task, i).title for i in c.bump_task_ids if s.get(Task, i)]
            st.caption("Moves first if the day is full: " + " · ".join(names))
            if plan.overcommitted:
                st.warning("The day is full - move the tasks you pre-decided?")
                st.button("Move them to tomorrow", key="bumpgo", on_click=act, args=(
                    lambda s: D.move_bumped(s, day, today=day), "Moved as pre-decided"))


def daily_check_form() -> None:
    choice = st.radio("Plan for", ["Tomorrow", "Today"], horizontal=True, key="dck_for",
                      help="With overnights, 'today' may be the right day if you're planning after waking up.")
    for_date = day + dt.timedelta(days=1) if choice == "Tomorrow" else day
    ex = D.get_check(s, for_date)
    outs = [o for o in O.outcomes_for_week(s, for_date) if o.status in O.OPEN]
    k = f"{for_date}"
    with st.form(f"dck{k}"):
        st.markdown(f"**1. Progress** - What's one action {choice.lower()} that moves a weekly outcome?")
        if outs:
            ids = [o.id for o in outs]
            cur_o = ex.progress_outcome_id if ex and ex.progress_outcome_id in ids else ids[0]
            c = st.columns(2)
            c[0].selectbox("Outcome", ids, index=ids.index(cur_o), key=f"d_o{k}",
                           format_func=lambda i: next(o.title for o in outs if o.id == i))
            topts = [None] + _open_task_options(ex.progress_task_id if ex else None)
            cur_t = ex.progress_task_id if ex and ex.progress_task_id in topts else None
            c[1].selectbox("Existing task", topts, index=topts.index(cur_t), key=f"d_t{k}", format_func=_task_label)
            st.text_input("…or a new task", key=f"d_n{k}", placeholder="e.g. Email Don Bosco AD about winter stipend")
        else:
            st.caption("No open outcomes this week - add them under **Planner → This week's outcomes**.")
        st.markdown("**2. Negotiation** - What's one thing I can ask for that would improve the price, timing, terms "
                    "or scope? Who will I ask, and what exactly will I say?")
        st.checkbox("Nothing worth asking", value=bool(ex and ex.no_ask), key=f"d_x{k}")
        c = st.columns([2, 1])
        c[0].text_input("Who", value=ex.ask_who if ex else "", key=f"d_w{k}", placeholder="e.g. VX seller on Marketplace")
        areas = list(D.ASK_AREAS)
        c[1].selectbox("Improves", areas, index=areas.index(ex.ask_area) if ex and ex.ask_area in areas else 0,
                       key=f"d_a{k}", format_func=lambda a: AREA_TEXT[a])
        st.text_input("What you're asking for", value=ex.ask_what if ex else "", key=f"d_q{k}",
                      placeholder="e.g. $4,200 with the trailer instead of $4,800")
        st.text_area("Exactly what you'll say", value=ex.ask_script if ex else "", key=f"d_s{k}", height=80,
                     placeholder="e.g. I can pick it up Saturday morning with cash. Would you take $4,200 with the trailer?")
        st.markdown("**3. Capacity** - What do I need to protect, and what moves if the day is full?")
        blocks = [b for b in P.blocks_between(s, for_date - dt.timedelta(days=1), for_date)
                  if b.day == for_date or (b.overnight and b.day == for_date - dt.timedelta(days=1))]
        if blocks:
            st.caption("On the calendar: " + " · ".join(
                f"{P.KINDS.get(b.kind, '•')} {b.time_label} {b.title}" + (" (from the night before)" if b.day != for_date else "")
                for b in blocks))
        cap = P.capacity_for(s, for_date)
        c = st.columns([1, 3])
        c[0].number_input("Awake hours", min_value=0.0, max_value=24.0, step=0.5, value=round(cap.awake / 60, 1),
                          key=f"d_h{k}", help="Overnights and practice days vary - set it for that day.")
        c[1].text_input("Protect", value=ex.protect_note if ex else "", key=f"d_p{k}",
                        placeholder="e.g. Sleep 8a-3p after the overnight · time with Amari 5-7 · track 3:30-5:30")
        cands = D.tasks_on(s, for_date)
        st.multiselect("Moves first if the day is full", [x.id for x in cands],
                       default=[i for i in (ex.bump_task_ids if ex else []) if i in {x.id for x in cands}],
                       key=f"d_b{k}", format_func=_task_label)
        st.form_submit_button("Save the plan", type="primary", on_click=act, args=(lambda s: D.save_check(
            s, for_date=for_date, today=day,
            outcome_id=val(f"d_o{k}") if outs and (val(f"d_t{k}") or (val(f"d_n{k}") or "").strip()) else None,
            task_id=val(f"d_t{k}"), new_task_title=val(f"d_n{k}", "") or "",
            no_ask=val(f"d_x{k}", False), ask_who=val(f"d_w{k}", ""),
            ask_area=val(f"d_a{k}") if (val(f"d_w{k}") or val(f"d_q{k}") or val(f"d_s{k}")) else "",
            ask_what=val(f"d_q{k}", ""), ask_script=val(f"d_s{k}", ""), protect_note=val(f"d_p{k}", ""),
            awake_hours=val(f"d_h{k}"), bump_task_ids=val(f"d_b{k}", [])), f"{choice}'s plan saved 🌙"))
    if ex:
        st.caption("Saved already - saving again updates it.")


# ================================================================== Money
PACE_TEXT = {"on_track": "🟢 on track", "behind": "🟠 behind pace", "done": "✅ done", "no_deadline": "",
             "over_budget": "🟠 over budget", "under_budget": "🟢 within budget", "no_budget": ""}


def fund_card(f) -> None:
    p = M.progress(f, day)
    k = f"fd{f.id}"
    with st.container(border=True):
        head = f"**{f.name}**"
        if f.kind == "debt" and f.counterparty:
            head += f" :gray[· to {f.counterparty}]"
        st.markdown(head)
        if f.kind == "save":
            text = f"{M.fmt(p.done)} of {M.fmt(p.goal)} saved · {p.fraction:.0%}"
        elif f.kind == "debt":
            text = f"Paid {M.fmt(p.done)} of {M.fmt(p.goal)} · {M.fmt(M.remaining(f))} left"
        else:
            text = (f"This month: {M.fmt(p.done)} of {M.fmt(p.goal)} budget" if p.goal
                    else f"This month: {M.fmt(p.done)} spent")
        st.progress(p.fraction, text=text)
        bits = []
        if f.deadline:
            bits.append(f"by {f.deadline:%b} {f.deadline.day}, {f.deadline.year}")
        if p.weekly_needed and p.pace != "done":
            bits.append(f"{M.fmt(p.weekly_needed)}/week gets you there")
        if p.pace == "done":
            bits.append("✅ paid off" if f.kind == "debt" else "✅ fully saved")
        elif PACE_TEXT.get(p.pace):
            bits.append(PACE_TEXT[p.pace])
        if p.eta and p.pace != "done":
            bits.append(f"at your recent pace: ~{p.eta:%b} {p.eta.day}")
        if f.kept_where:
            bits.append(f"kept in: {f.kept_where}")
        if bits:
            st.caption(" · ".join(bits))
        unlock = M.cooloff_ends(f)
        if f.space == "wants":
            if unlock is None:
                st.caption(f"🧊 Once it's fully saved, a {get_settings().money.cooloff_days}-day cool-off starts. "
                           "Still want it after? Then buy it.")
            elif day < unlock:
                st.caption(f"🧊 Fully saved. Cool-off ends {unlock:%a %b} {unlock.day} - "
                           f"{(unlock - day).days} day(s) to be sure.")
            else:
                st.caption("🔓 Cool-off done. Still want it? **More → Bought it**, or drop it and keep the money.")
        if f.kind == "spend" and f.entries:
            recent = sorted(f.entries, key=lambda e: (e.day, e.id))[-3:]
            st.caption("Recent: " + " · ".join(f"{e.day:%b} {e.day.day} {M.fmt(e.amount)} {e.note}".strip() for e in recent))
        r = st.columns([1.1, 2.2, 1, 1, 0.9])
        r[0].text_input("Amount", key=f"amt{k}", label_visibility="collapsed", placeholder="$")
        r[1].text_input("Note", key=f"note{k}", label_visibility="collapsed",
                        placeholder={"spend": "what it was for", "debt": "e.g. Zelle, Nov 30"}.get(f.kind, "note (optional)"))
        actions = {"save": [("add", "Set aside"), ("withdraw", "Take out")],
                   "debt": [("payment", "Paid"), ("charge", "New charge")],
                   "spend": [("spend", "Log spending")]}[f.kind]
        for col, (kind, label) in zip(r[2:4], actions):
            col.button(label, key=f"{kind}{k}", use_container_width=True, type="primary" if kind in ("add", "payment", "spend") else "secondary",
                       on_click=act, args=(lambda s, i=f.id, kk=kind: M.add_entry(
                           s, i, kk, val(f"amt{k}", ""), note=val(f"note{k}", ""), today=day), f"{label} ✓"))
        with r[4].popover("More", use_container_width=True):
            fund_more(f, k)


def fund_more(f, k: str) -> None:
    hist = sorted(f.entries, key=lambda e: (e.day, e.id), reverse=True)[:12]
    if hist:
        st.markdown("**History**")
        st.dataframe([{"day": e.day, "what": e.kind, "amount": M.fmt(e.amount), "note": e.note} for e in hist],
                     hide_index=True, use_container_width=True)
    with st.form(f"fe{k}"):
        st.markdown("**Edit**")
        st.text_input("Name", value=f.name, key=f"fn{k}")
        c = st.columns(2)
        c[0].text_input("Monthly budget" if f.kind == "spend" else ("Amount owed" if f.kind == "debt" else "Target"),
                        value=str(f.target or ""), key=f"ft{k}")
        c[1].date_input("Deadline", value=f.deadline or day + dt.timedelta(days=60), key=f"fdl{k}")
        c[1].checkbox("No deadline", value=f.deadline is None, key=f"fdn{k}")
        st.text_input("Kept where", value=f.kept_where, key=f"fk{k}")
        if f.kind == "debt":
            st.text_input("Owed to", value=f.counterparty, key=f"fc{k}")
        st.text_input("Reason (needed to move a deadline)", key=f"fr{k}")
        st.form_submit_button("Save", on_click=act, args=(lambda s, i=f.id: M.update_fund(
            s, i, name=val(f"fn{k}"), target=val(f"ft{k}", ""),
            deadline=None if val(f"fdn{k}") else val(f"fdl{k}"), kept_where=val(f"fk{k}", ""),
            counterparty=val(f"fc{k}") if f.kind == "debt" else None, reason=val(f"fr{k}", "")), "Updated"))
    if f.kind == "save":
        st.markdown("**Bought it**")
        st.text_input("What it actually cost", key=f"bp{k}", placeholder="$")
        unlock = M.cooloff_ends(f)
        early = f.space == "wants" and (unlock is None or day < unlock)
        if early:
            st.text_input("Buying before the cool-off ends? Why", key=f"bo{k}")
        st.button("Bought it ✓", key=f"bb{k}", on_click=act, args=(lambda s, i=f.id: M.mark_bought(
            s, i, val(f"bp{k}", ""), today=day, override_reason=val(f"bo{k}", "") if early else ""), "Recorded 🎉"))
    if f.kind != "debt":
        st.markdown("**Drop it**" + (" - what you'd saved counts as kept" if f.space == "wants" else ""))
        st.text_input("Why", key=f"dr{k}")
        st.button("Drop", key=f"dd{k}", on_click=act, args=(lambda s, i=f.id: M.drop_fund(
            s, i, val(f"dr{k}", ""), today=day), "Dropped"))


def add_fund_form(space: str) -> None:
    kinds = ["debt"] if space == "owed" else ["save", "spend"]
    label = {"save": "Saving up for something", "spend": "Tracking spending", "debt": "Money I owe"}
    with st.expander(f"➕ Add to {M.SPACES[space].split(' ', 1)[1]}"):
        with st.form(f"af{space}", clear_on_submit=True):
            if len(kinds) > 1:
                st.radio("Type", kinds, index=kinds.index(M.DEFAULT_KIND[space]), key=f"afk{space}", horizontal=True,
                         format_func=label.get)
            st.text_input("Name", key=f"afn{space}", placeholder={
                "family": "e.g. My son - clothes & school", "holiday": "e.g. Christmas 2026",
                "wants": "e.g. Meta glasses", "reserves": "e.g. Jet Life opening cushion",
                "business": "e.g. Ski purchase fund", "owed": "e.g. Parents"}[space])
            c = st.columns(3)
            c[0].text_input("Target / amount owed / monthly budget", key=f"aft{space}", placeholder="$")
            c[1].date_input("Deadline", value=day + dt.timedelta(days=30), key=f"afd{space}")
            c[1].checkbox("No deadline", value=space in ("family", "wants", "business"), key=f"afdn{space}")
            if space == "owed":
                c[2].text_input("Owed to", key=f"afc{space}")
            else:
                c[2].text_input("Kept where", key=f"afw{space}", placeholder="e.g. savings account")
            st.form_submit_button("Add", type="primary", on_click=act, args=(lambda s: M.create_fund(
                s, name=val(f"afn{space}", ""), space=space,
                kind=val(f"afk{space}") if len(kinds) > 1 else "debt", target=val(f"aft{space}", ""),
                deadline=None if val(f"afdn{space}") else val(f"afd{space}"),
                counterparty=val(f"afc{space}", "") if space == "owed" else "",
                kept_where=val(f"afw{space}", "") if space != "owed" else "", today=day), "Added"))


def before_you_buy() -> None:
    st.caption("Thinking of buying something? Check it first.")
    with st.form("byb", clear_on_submit=False):
        c = st.columns([2, 1])
        c[0].text_input("What", key="byb_i", placeholder="e.g. Meta glasses")
        c[1].text_input("Price", key="byb_p", placeholder="$")
        st.form_submit_button("Check it")
    item, price = val("byb_i", ""), val("byb_p", "")
    if item and price:
        try:
            amt = M.money(price)
        except Exception:
            st.error("Price isn't a number.")
            return
        hrs = M.hours_of_work(s, amt)
        if hrs is not None:
            st.markdown(f"**{M.fmt(amt)} = about {hrs} hours of work** at your take-home rate.")
        else:
            st.caption("Set your take-home hourly rate under ⚙️ Settings to see this in hours of work.")
        behind = M.behind_protected(s, day)
        if behind:
            st.warning("Behind pace first: " + ", ".join(f.name for f in behind))
        span, label = K.wait_for(amt)
        if span is not None:
            st.info(f"⏳ Waiting rule: a nonessential {M.fmt(amt)} purchase waits **{label}**. If you still want it "
                    "then, it's a real decision, not an impulse.")
            st.button(f"Start the {label} wait", key="byb_wait", type="primary", on_click=act, args=(
                lambda s: K.start_wait(s, item, amt, _now_local()), f"On the waiting list - decide after {label}"))
        c = st.columns(3)
        c[0].button("Skip it - keep the money", key="byb_s", type="primary", on_click=act, args=(lambda s: M.impulse_check(
            s, item=item, price=amt, decision="skip", today=day), f"Kept {M.fmt(amt)} 💪"))
        c[1].button(f"Wish list ({get_settings().money.cooloff_days}-day cool-off)", key="byb_w", on_click=act,
                    args=(lambda s: M.impulse_check(s, item=item, price=amt, decision="wishlist", today=day),
                          "Added to Wants - save for it, then cool off"))
        c[2].button("Buying it", key="byb_b", on_click=act, args=(lambda s: M.impulse_check(
            s, item=item, price=amt, decision="buy", today=day), "Logged"))


def got_paid() -> None:
    st.caption("Split money as it comes in: what you owe first, then reserves, family, holidays, and wants last.")
    st.text_input("Amount that came in", key="gp_amt", placeholder="$")
    raw = val("gp_amt", "")
    if not raw:
        return
    try:
        splits, left = M.suggest_split(s, raw, day)
    except Exception as exc:
        st.error(str(exc))
        return
    if not splits:
        st.caption("Add a fund with a target first.")
        return
    with st.form("gp_form"):
        for x in splits:
            c = st.columns([3, 1.2])
            c[0].markdown(f"{M.SPACES[x.fund.space].split(' ')[0]} **{x.fund.name}**  \n:gray[{x.why}]")
            c[1].text_input("Amount", value=str(x.suggested) if x.suggested else "", key=f"gp{x.fund.id}",
                            label_visibility="collapsed")
        st.caption(f"Unassigned after suggestions: {M.fmt(left)} - leave it as a buffer or assign it above.")
        st.form_submit_button("Record this split", type="primary", on_click=act, args=(lambda s: M.apply_split(
            s, {x.fund.id: val(f"gp{x.fund.id}", "") for x in splits}, day), "Split recorded 💵"))


def money_settings() -> None:
    rate = M.hourly_rate(s)
    c = st.columns(2)
    c[0].text_input("Take-home pay per hour", value=str(rate or ""), key="ms_rate", placeholder="$ after taxes",
                    help="Stored only in your local database. Used to show prices as hours of work.")
    c[0].button("Save rate", key="ms_rate_b", on_click=act, args=(lambda s: M.set_hourly_rate(s, val("ms_rate", "")),
                                                                  "Saved"))
    c[1].text_input("Cash you actually have right now", key="ms_cash", placeholder="$",
                    help="Optional. Lets LIFE OS warn you if your funds add up to more than you really have.")
    c[1].button("Save cash", key="ms_cash_b", on_click=act, args=(lambda s: M.set_cash_on_hand(
        s, val("ms_cash", ""), day), "Saved"))


PLAY_ICON = {"done": "✅", "todo": "⬜", "warn": "⚠️"}


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def debt_row(f, pv) -> None:
    k = f"dt{f.id}"
    settle = f.debt_status in DP.SETTLE
    with st.container(border=True):
        head = f"**{f.name}** · {M.fmt(M.remaining(f))} owed · {DP.OWNERS.get(f.owner or 'personal')}"
        head += f" · {DP.STATUSES.get(f.debt_status or 'active')}"
        if f.holder:
            head += f" · held by {f.holder}"
        if not settle:
            if f.apr is not None:
                head += f" · {f.apr}% APR"
            if f.min_payment is not None:
                head += f" · min {M.fmt(f.min_payment)}"
            if f.due_day:
                head += f" · due the {_ordinal(f.due_day)}"
            head += " · autopay ✅" if f.autopay else ""
            if pv.target and f.id == pv.target.id:
                head += " · 🎯 **target**"
            miss = DP.missing_terms(f)
            st.markdown(head + (f"  \n:orange[Missing: {', '.join(miss)}]" if miss else ""))
        else:
            off = DP.report_age_off(f)
            st.markdown(head + (f"  \n:gray[Should leave your credit report around {off:%b %Y} (7 years from the first "
                                f"missed payment).]" if off else "  \n:orange[Add the first missed-payment date.]"))
        with st.popover("Status, owner, holder"):
            st.selectbox("Status", list(DP.STATUSES), index=list(DP.STATUSES).index(f.debt_status or "active"),
                         key=f"{k}st", format_func=lambda x: DP.STATUSES[x])
            st.selectbox("Whose debt", list(DP.OWNERS), index=list(DP.OWNERS).index(f.owner or "personal"),
                         key=f"{k}ow", format_func=lambda x: DP.OWNERS[x])
            st.text_input("Held by now (bank, collection agency, school)", value=f.holder or "", key=f"{k}ho")
            st.date_input("First missed payment (if any)", value=f.first_delinquency, key=f"{k}fd")
            st.checkbox("Collector proved the debt in writing (validation)", value=f.validated, key=f"{k}va")
            st.button("Save", key=f"{k}ps", on_click=act, args=(lambda s, i=f.id, k=k: DP.set_profile(
                s, i, debt_status=val(f"{k}st"), owner=val(f"{k}ow"), holder=val(f"{k}ho", ""),
                first_delinquency=val(f"{k}fd"), validated=val(f"{k}va")), "Debt updated"))
        if not settle:
            cc = st.columns([1, 1, 1, 1, 1])
            cc[0].text_input("APR %", value="" if f.apr is None else str(f.apr), key=f"{k}a", placeholder="0 if none")
            cc[1].text_input("Minimum $", value="" if f.min_payment is None else str(f.min_payment), key=f"{k}m")
            cc[2].number_input("Due day", min_value=1, max_value=31, value=f.due_day, key=f"{k}d", placeholder="1-31")
            cc[3].checkbox("Autopay on", value=f.autopay, key=f"{k}p")
            cc[4].button("Save terms", key=f"{k}s", on_click=act, args=(lambda s, i=f.id, k=k: DP.set_terms(
                s, i, apr=val(f"{k}a"), min_payment=val(f"{k}m"), due_day=val(f"{k}d"), autopay=val(f"{k}p")),
                "Terms saved"))
            cc = st.columns([2, 1, 2])
            cc[0].text_input("Statement balance", key=f"{k}b", label_visibility="collapsed",
                             placeholder="Balance on your latest statement")
            cc[1].button("Match statement", key=f"{k}bs", on_click=act, args=(lambda s, i=f.id, k=k: DP.sync_statement(
                s, i, val(f"{k}b", ""), day), "Matched to the statement (interest & fees logged)"))
            if f.apr is not None and f.apr >= DP.HIGH_APR and not M.get_setting(s, f"debt.asked.{f.id}"):
                cc[2].button("📞 Plan the lower-APR call", key=f"{k}ask", on_click=act, args=(
                    lambda s, i=f.id: DP.ask_for_lower_apr(s, i, day), "Task added for the call - script is in the task"))
        else:
            bal = M.remaining(f)
            cc = st.columns([2, 1, 2])
            cc[0].text_input("Current balance", key=f"{k}b", label_visibility="collapsed",
                             placeholder="Current balance (from a letter or your report)")
            cc[1].button("Update balance", key=f"{k}bs", on_click=act, args=(lambda s, i=f.id, k=k: DP.sync_statement(
                s, i, val(f"{k}b", ""), day), "Balance updated (difference logged)"))
            st.caption("Settlement plan - offer low, know your limit, and only pay once the agreement is in writing. "
                       "Percentages are of the current balance.")
            cc = st.columns(4)
            for col, label, attr, key in ((cc[0], "Opening offer $", "settle_open", "so"), (cc[1], "Target $", "settle_target", "sg"),
                                          (cc[2], "Walk-away (most you'll pay) $", "settle_walkaway", "sw")):
                v = getattr(f, attr)
                col.text_input(label, value="" if v is None else str(v), key=f"{k}{key}",
                               help=None if v is None or not bal else f"{v / bal:.0%} of the balance")
            cc[3].markdown("&nbsp;")
            cc[3].button("Save offers", key=f"{k}sv", on_click=act, args=(lambda s, i=f.id, k=k: DP.set_settlement(
                s, i, opening=val(f"{k}so"), target=val(f"{k}sg"), walkaway=val(f"{k}sw")), "Settlement plan saved"))
            with st.expander("✍️ Record a settlement"):
                st.text_input("Amount you're paying $", key=f"{k}rp")
                st.text_input("Agreed with", value=f.holder or "", key=f"{k}rw")
                st.checkbox("I have it in writing: this amount settles the debt in full", key=f"{k}rw2")
                st.button("Record settlement", key=f"{k}rs", type="primary", on_click=act, args=(
                    lambda s, i=f.id, k=k: DP.record_settlement(s, i, val(f"{k}rp", ""), day,
                                                                in_writing=bool(val(f"{k}rw2")), who=val(f"{k}rw", "")),
                    "Settled - the rest is marked forgiven (check the tax task if $600+)"))


def credit_report_check(fs) -> None:
    with st.expander("🔍 Credit report check - for accuracy"):
        st.caption("Get your free reports from all three bureaus at AnnualCreditReport.com (the official free site). "
                   "Enter each account you see, link it to a debt, and LIFE OS flags what doesn't match - fix it here "
                   "or dispute it with the bureau. Last 4 digits only, never full account numbers. Nothing leaves your "
                   "computer.")
        for fd in DP.reconcile(s, day):
            st.warning(fd.message)
        names = {f.id: f.name for f in fs}
        cc = st.columns(3)
        cc[0].selectbox("Bureau", DP.BUREAUS, key="cr_bureau")
        cc[1].text_input("Creditor as listed", key="cr_cred", placeholder="e.g. AMERICAN EXPRESS")
        cc[2].text_input("Last 4", key="cr_last4", max_chars=4)
        cc = st.columns(4)
        cc[0].selectbox("Status on report", DP.REPORT_STATUSES, key="cr_status",
                        format_func=lambda x: x.replace("_", " "))
        cc[1].text_input("Balance shown $", key="cr_bal")
        cc[2].date_input("First missed payment shown", value=None, key="cr_fd")
        cc[3].date_input("Report date", value=day, key="cr_pulled")
        cc = st.columns([3, 1])
        cc[0].selectbox("Matches which debt?", [None] + list(names), key="cr_fund", index=0,
                        format_func=lambda i: "- not in LIFE OS yet" if i is None else names[i])
        cc[1].markdown("&nbsp;")
        cc[1].button("Add line", key="cr_add", type="primary", on_click=act, args=(lambda s: DP.add_report_item(
            s, bureau=val("cr_bureau"), creditor=val("cr_cred", ""), status=val("cr_status"), pulled_on=val("cr_pulled"),
            last4=val("cr_last4", ""), balance=val("cr_bal"), first_delinquency=val("cr_fd"), fund_id=val("cr_fund")),
            "Report line added"))
        items = DP.report_items(s)
        if items:
            st.dataframe([{"Pulled": f"{i.pulled_on:%b %d, %Y}", "Bureau": i.bureau,
                           "Account": i.creditor + (f" ••{i.last4}" if i.last4 else ""),
                           "Status": i.status.replace("_", " "), "Balance": M.fmt(i.balance),
                           "Debt in LIFE OS": names.get(i.fund_id, "-")} for i in items],
                         hide_index=True, use_container_width=True)


def debt_playbook() -> None:
    from lifeos.engines import debt as DE
    pv = DP.plan(s)
    fs = DP.debts(s)
    owed = sum((M.remaining(f) for f in fs), M.ZERO)
    chosen = pv.chosen
    paid_m, budget = DP.month_progress(s, day)
    c = st.columns(4)
    in_plan = sum((M.remaining(f) for f in DP.debts(s, "plan")), M.ZERO)
    biz = sum((M.remaining(f) for f in fs if f.owner == "business"), M.ZERO)
    c[0].metric("Still owed", M.fmt(owed), help=f"In the monthly plan {M.fmt(in_plan)} · settle later "
                f"{M.fmt(owed - in_plan)} · business {M.fmt(biz)} · personal {M.fmt(owed - biz)}")
    free = chosen.debt_free(day) if chosen else None
    c[1].metric("Debt-free" + (" (planned debts)" if pv.incomplete else ""),
                f"{free:%b %Y}" if free else ("never at this pace" if chosen else "-"),
                help="On your chosen plan: every minimum, plus your extra, micro-payments rolled into one monthly budget."
                     + (f" Not counted until you add their terms: {', '.join(f.name for f in pv.incomplete)}."
                        if pv.incomplete else ""))
    saved = pv.interest_saved()
    c[2].metric("Interest saved vs minimums", M.fmt(saved) if saved is not None else "-")
    c[3].metric("Paid this month", f"{M.fmt(paid_m)} / {M.fmt(budget)}" if budget else M.fmt(paid_m),
                help="Payments logged this month vs your plan's monthly budget.")
    if DP.micro_due(s, day) and pv.target:
        st.button(f"☕ Micro-pay {M.fmt(D_(DP.setting(s, 'micro_amount')))} → {pv.target.name}", type="primary",
                  key="dp_micro", on_click=act, args=(lambda s: DP.micro_pay(s, day), "Micro-payment logged ☕"))
    for d in DP.due_status(s, day):
        if d.missed:
            st.error(f"**{d.fund.name}**: no payment logged for the last due date. Pay the minimum now and call about the late fee.")
        else:
            st.warning(f"**{d.fund.name}** minimum {M.fmt(d.fund.min_payment)} due "
                       f"{'today' if d.days == 0 else f'in {d.days} day(s)'} ({d.due:%a %b} {d.due.day}).")
    st.markdown("#### The playbook")
    for p in DP.plays(s, day):
        st.markdown(f"{PLAY_ICON[p.status]} **{p.title}** - {p.detail}")
    st.markdown("#### Your debts")
    if not fs:
        st.caption("Add debts on the 💳 Money I owe tab first.")
    plan_fs, settle_fs = DP.debts(s, "plan"), DP.debts(s, "settle")
    if plan_fs:
        st.markdown("**In the monthly plan**")
    for f in plan_fs:
        debt_row(f, pv)
    if settle_fs:
        st.markdown("**🤝 Settle later** - charged off or in collections. Kept out of the monthly plan. Don't pay or "
                    "promise anything until the dates, proof and your walk-away are set.")
    for f in settle_fs:
        debt_row(f, pv)
    credit_report_check(fs)
    st.markdown("#### The plan")
    cc = st.columns(4)
    cc[0].selectbox("Strategy", DE.ORDERS, index=DE.ORDERS.index(pv.strategy), key="dp_strat",
                    format_func=lambda o: "🏔️ Avalanche - highest APR first" if o == "avalanche" else "⛄ Snowball - smallest first")
    cc[1].text_input("Extra per month $", value=DP.setting(s, "extra"), key="dp_extra",
                     help="On top of every minimum - what you commit to, not what you hope for.")
    cc[2].text_input("☕ Micro-payment $", value=DP.setting(s, "micro_amount"), key="dp_micro_amt", placeholder="e.g. 8")
    cc[3].number_input("every N days", min_value=1, max_value=14, value=int(DP.setting(s, "micro_every")), key="dp_micro_every")
    cc = st.columns([1, 3])
    cc[0].text_input("💵 Payday rule %", value=DP.setting(s, "payday_pct"), key="dp_pct", placeholder="e.g. 25",
                     help="Share of every paycheck or windfall suggested for your target debt in 'Got paid? Split it'.")
    cc[1].markdown("&nbsp;")
    cc[1].button("Save plan", type="primary", key="dp_save", on_click=act, args=(lambda s: DP.configure(
        s, strategy=val("dp_strat"), extra=val("dp_extra"), micro_amount=val("dp_micro_amt", ""),
        micro_every=val("dp_micro_every"), payday_pct=val("dp_pct", ""), today=day), "Plan saved"))
    if pv.incomplete:
        st.info("Not in the plan yet (add APR and minimum): " + ", ".join(f.name for f in pv.incomplete))
    if pv.plans:
        names = {f.id: f.name for f in pv.complete}
        rows = []
        for label, p in (("🏔️ Avalanche", pv.plans["avalanche"]), ("⛄ Snowball", pv.plans["snowball"]),
                         ("Minimums only", pv.baseline)):
            d_ = p.debt_free(day)
            first = (names[p.sequence[0]] + f" (month {p.payoff_month[p.sequence[0]]})") if p.sequence else "-"
            rows.append({"Plan": label, "Debt-free": f"{d_:%b %Y}" if d_ else "never", "Months": p.months or "-",
                         "Total interest": M.fmt(p.total_interest), "First payoff": first})
        st.dataframe(rows, hide_index=True, use_container_width=True)
        if chosen and chosen.sequence:
            st.markdown("**Payoff order:** " + " → ".join(
                f"{names[k]} ({DE.add_months(day, chosen.payoff_month[k]):%b %Y})" for k in chosen.sequence))
        st.caption(f"Monthly budget {M.fmt(pv.budget)} = minimums + {M.fmt(pv.extra)} extra (micro-payments included). "
                   "Assumes no new charges and that you keep paying at least today's minimum. Interest monthly at APR/12.")
        micro = DP.setting(s, "micro_amount")
        if micro and pv.target and pv.target.apr is not None:
            r = DE.micro_compare(M.remaining(pv.target), pv.target.apr, pv.target.min_payment, D_(micro),
                                 int(DP.setting(s, "micro_every")))
            with st.expander(f"☕ Honest micro-payment math on {pv.target.name}"):
                st.markdown(
                    f"- Minimums only: **{r.minimum_only[0] or 'never'} months**, {M.fmt(r.minimum_only[1])} interest\n"
                    f"- Same {M.fmt(r.extra_per_month)}/month extra, paid once a month: **{r.monthly_lump[0]} months**, "
                    f"{M.fmt(r.monthly_lump[1])} interest\n"
                    f"- Paid as {M.fmt(D_(micro))} every {DP.setting(s, 'micro_every')} days: **{r.micro[0]} months**, "
                    f"{M.fmt(r.micro[1])} interest\n\n"
                    f"Paying **more** saves {M.fmt(r.saved_by_paying_more)}. Paying **more often** saves another "
                    f"{M.fmt(r.saved_by_paying_often)} (lower average daily balance). The habit is what makes the extra happen.")
        code = M.get_setting(s, "debt.goal_code")
        if code:
            st.caption(f"🎯 Goal **{code} Debt-free** is on your Plan and Timeline.")
        elif chosen and chosen.months:
            st.button(f"🎯 Make 'Debt-free by {chosen.debt_free(day):%b %Y}' a goal", key="dp_goal", on_click=act_warn,
                      args=(lambda s: DP.make_goal(s, day), "Goal created - it now counts down on Plan and Timeline"))
    with st.expander("📚 Why these plays"):
        st.markdown("- **Avalanche** pays the least interest. **Snowball** gives faster first wins, and research shows "
                    "many people stick with it better (Amar et al., 2011; Gathergood et al., 2019 - both in the "
                    "University library, OWN101 unit 2).\n"
                    "- **Autopay the minimum** so a busy week never becomes a late fee or a penalty APR.\n"
                    "- **Micro-payments** turn spare change into a habit; the extra money is what shortens the payoff.\n"
                    "- **Payday rule** decides before the money arrives, when willpower isn't needed.\n"
                    "- **Statement check** keeps the balance real - interest is included, not guessed.")


def page_money() -> None:
    st.title("💰 Money")
    page_principle("money")
    keep_panel()
    st.divider()
    st.caption("Track what you set aside, pay down and spend. LIFE OS tracks money - it never moves it, so record "
               "what you actually did. Each area has its own tab, so nothing gets mixed together.")
    from sqlalchemy import select as _sel
    from lifeos.models import Fund
    active = list(s.scalars(_sel(Fund).where(Fund.status == "active")))
    aside = sum((M.balance(f) for f in active if f.kind == "save"), M.ZERO)
    owed = sum((M.remaining(f) for f in active if f.kind == "debt"), M.ZERO)
    lo, hi = M.month_bounds(day)
    c = st.columns(3)
    c[0].metric("Set aside", M.fmt(aside))
    c[1].metric("Still owed", M.fmt(owed))
    c[2].metric("Kept by not buying", M.fmt(M.kept_total(s)), help=f"This month: {M.fmt(M.kept_total(s, lo, hi))}")
    cash, cash_day, set_aside = M.cash_check(s)
    if cash is not None and set_aside > cash:
        st.warning(f"Your funds say {M.fmt(set_aside)} is set aside, but you reported {M.fmt(cash)} on "
                   f"{cash_day:%b} {cash_day.day}. Some of that money may be counted twice or already spent.")
    t1, t2, t3 = st.columns(3)
    with t1.expander("🧠 Before you buy"):
        before_you_buy()
    with t2.expander("💵 Got paid? Split it"):
        got_paid()
    with t3.expander("⚙️ Settings"):
        money_settings()
    tabs = st.tabs(list(M.SPACES.values()) + ["🎯 Debt playbook"])
    with tabs[-1]:
        debt_playbook()
    for tab, space in zip(tabs, M.SPACES):
        with tab:
            funds = M.funds_in(s, space)
            if space == "wants":
                behind = M.behind_protected(s, day)
                if behind:
                    st.info("⏸️ Before wants: " + ", ".join(f"**{f.name}**" for f in behind) +
                            " " + ("is" if len(behind) == 1 else "are") + " behind pace. Fill those first?")
            if not funds:
                st.caption("Nothing here yet.")
            for f in funds:
                fund_card(f)
            add_fund_form(space)
            closed = [f for f in M.funds_in(s, space, include_closed=True) if f.status != "active"]
            if closed:
                with st.expander(f"Done & dropped ({len(closed)})"):
                    for f in closed:
                        extra = f" · paid {M.fmt(f.paid_price)}" if f.paid_price is not None else ""
                        st.markdown(f"{'✅' if f.status == 'done' else '—'} {f.name}{extra}")


# ================================================================== Governance (your second line of defense)
LEVEL_BOX = {"red": st.error, "amber": st.warning, "green": st.success, "unknown": st.info}


def check_in_form(prefix: str) -> None:
    """The 10-second check-in. Blank stays unknown."""
    v = s.get(VitalsModel, day)
    c = st.columns([1.2, 1, 1, 1.3, 1])
    c[0].number_input("Sleep (h)", 0.0, 24.0, step=0.5, key=f"{prefix}_sl",
                      value=None if v is None or v.sleep_hours is None else float(v.sleep_hours))
    c[1].selectbox("Energy", [None, 1, 2, 3, 4, 5], key=f"{prefix}_en", format_func=lambda x: "-" if x is None else str(x),
                   index=0 if v is None or v.energy is None else v.energy)
    c[2].selectbox("Stress", [None, 1, 2, 3, 4, 5], key=f"{prefix}_st", format_func=lambda x: "-" if x is None else str(x),
                   index=0 if v is None or v.stress is None else v.stress)
    c[3].number_input("Creative / coaching (min)", 0, 1440, step=15, key=f"{prefix}_cr",
                      value=None if v is None or v.creative_minutes is None else v.creative_minutes)
    c[4].button("Save", key=f"{prefix}_ok", type="primary", on_click=act, args=(lambda s: GV.check_in(
        s, day, sleep=val(f"{prefix}_sl"), energy=val(f"{prefix}_en"), stress=val(f"{prefix}_st"),
        creative_minutes=val(f"{prefix}_cr")), "Checked in ✅"))


def health_alert(prefix: str) -> None:
    if not GV.fatigue_alert(s, day):
        return
    st.error("🩺 **Health Infrastructure Alert** - under 6 hours of sleep 3 days in a row. Health is critical "
             "infrastructure (Article XI): protect sleep before business work.")
    nb = GV.nonessential_business(s, day)
    if nb:
        st.caption("Non-essential business work in the next 3 days: " + ", ".join(f"**{t.title}**" for t in nb))
        st.button(f"Move these {len(nb)} out 3 days", key=f"{prefix}_defer", on_click=act,
                  args=(lambda s, ids=[t.id for t in nb]: GV.defer_nonessential(s, day, ids), "Moved - go rest 🛌"))


def governance_strip() -> None:
    """Top of Today: the mode, anything red, the health alert and the check-in - nothing else."""
    rw = GV.runway(s, day)
    ks = GV.kris(s, day)
    reds = [k for k in ks if k.level == "red"]
    label, what = GVE.MODES[rw.mode]
    line = f"**{label}** · runway " + ("unknown" if rw.months is None else f"{rw.months} months")
    if GVE.storm(ks):
        st.error(f"🌩️ **Storm forming** - {len(reds)} red, {sum(k.level == 'amber' for k in ks)} amber. "
                 "Shrink to the essentials today. " + line)
    elif reds:
        st.warning(line + " · 🔴 " + ", ".join(f"{k.name}: {k.value}" for k in reds))
    else:
        st.caption(line + " · " + what)
    health_alert("td_h")
    if s.get(VitalsModel, day) is None:
        with st.expander("⏱️ 10-second check-in"):
            check_in_form("td_ci")


def protected_blocks() -> None:
    """Family home: protected blocks this week - mark each one, and see anything scheduled on top of them."""
    lo = day - dt.timedelta(days=6)
    for f, o in GV.violations(s, lo, day + dt.timedelta(days=7)):
        st.error(f"⚖️ **Constitution violation (Article VII):** {o.title} is on top of protected time "
                 f"\"{f.title}\" ({f.day:%a %b %d}). Move it.")
    past = [b for b in GV.family_blocks(s, lo, day)]
    if not past and not GV.family_blocks(s, day, day + dt.timedelta(days=7)):
        st.caption("🔒 No protected family time on the calendar. Add a block of kind **family** in the Planner - "
                   "it's locked: Build my week never schedules over it, and anything you put on top is flagged.")
        return
    k = GV.family_kri(s, day)
    st.markdown(f"{GVE.DOT[k.level]} **Protected family time (last 7 days):** {k.value}")
    for b in past:
        key = GV._key(b)
        stt = GV.block_status(s, b.day, key)
        c = st.columns([4, 1, 1, 1, 3])
        c[0].markdown(f"{b.day:%a %b %d} · {b.title}" + (f" · **{stt}**" if stt else ""))
        for col, (lab, status) in zip(c[1:4], [("Kept", "kept"), ("Moved", "rescheduled"), ("Missed", "missed")]):
            col.button(lab, key=f"fb_{key}_{b.day:%Y%m%d}_{status}", disabled=stt == status, on_click=act,
                       args=(lambda s, b=b, key=key, status=status: GV.log_block(
                           s, b.day, key, status, title=b.title, note=val(f"fb_{key}_{b.day:%Y%m%d}_n", "")), "Logged"))
        c[4].text_input("Note", key=f"fb_{key}_{b.day:%Y%m%d}_n", label_visibility="collapsed",
                        placeholder="What happened (needed if moved/missed)")


def runway_panel() -> None:
    rw = GV.runway(s, day)
    label, what = GVE.MODES[rw.mode]
    LEVEL_BOX[rw.mode](f"**{label}** - {what}")
    c = st.columns(3)
    c[0].metric("Runway", "unknown" if rw.months is None else f"{rw.months} months",
                help="Cash on hand ÷ bare-bones monthly burn. 🟢 ≥6 · 🟠 3-6 · 🔴 <3")
    c[1].metric("Cash on hand", M.fmt(rw.liquid) if rw.liquid is not None else "not reported",
                help=f"Reported {rw.as_of:%b %d}" if rw.as_of else None)
    c[2].metric("Monthly burn", M.fmt(rw.burn) if rw.burn is not None else "not set",
                help=f"From: {rw.burn_source}" if rw.burn_source else "Rent, food, minimums, insurance - not wants")
    if rw.stale:
        st.warning(f"Your cash figure is from {rw.as_of:%b %d} - update it so the mode is real.")
    with st.expander("Update cash on hand and burn"):
        a, b, c2 = st.columns(3)
        a.text_input("Cash on hand today ($)", key="gv_cash", help="Every account you can spend from today")
        b.text_input("Bare-bones monthly burn ($)", key="gv_burn", value="" if rw.burn_source != "set here" else f"{rw.burn}")
        c2.write("")
        c2.button("Save", key="gv_save", type="primary", on_click=act, args=(lambda s: (
            M.set_cash_on_hand(s, val("gv_cash"), day) if (val("gv_cash") or "").strip() else None,
            GV.set_burn(s, val("gv_burn"))), "Runway updated"))
    sh = GV.income_shares(s, day)
    tot = sum(sh.values(), M.ZERO)
    if tot:
        st.markdown("**Income concentration (90 days):** " + " · ".join(
            f"{n} {v * 100 / tot:.0f}%" for n, v in sorted(sh.items(), key=lambda kv: -kv[1])))


def page_governance() -> None:
    st.title("🛡️ Executive dashboard")
    st.caption("Your personal second line of defense. Every indicator says what it reads, the threshold, and the "
               "Article it protects. Unknown stays grey - never green.")
    ks = GV.kris(s, day)
    if GVE.storm(ks):
        st.error("🌩️ **Storm forming** - several indicators are red or amber at once. Act now, while it's small: "
                 "protect sleep, cash and family first.")
    runway_panel()
    health_alert("gv_h")
    _now = _now_local()
    _open = GT.open_reviews(s)
    if _open:
        _ready = [g for g in _open if GT.check(s, g.id, _now).can_approve]
        st.info(f"🧊 Miami Gate: {len(_open)} decision(s) cooling" + (f", **{len(_ready)} ready to decide**" if _ready else "")
                + " - Miami Gate page")
    _rf = RK.flags(s, day)
    _fire = sum(1 for f in _rf.values() if any("early warning" in x for x in f))
    if _rf:
        st.caption(f"⚠️ Risk register: {len(_rf)} risk(s) need attention" + (f" · 🚨 {_fire} early warning(s) firing" if _fire else ""))
    _ad = AU.due(s, day)
    if _ad:
        st.caption("📋 Personal audit due: " + " and ".join(f"last {p}" for p, _ in _ad) + " - Audit page")
    _vd = RK.verify_due(s, day)
    if _vd:
        st.caption(f"🔁 {len(_vd)} CAPA(s) ready to verify - did the control hold? - CAPA page")
    st.subheader("Key risk indicators")
    cols = st.columns(2)
    for i, k in enumerate(ks):
        with cols[i % 2].container(border=True):
            st.markdown(f"{GVE.DOT[k.level]} **{k.name}** · {k.value}")
            st.caption(f"{k.why} · Article {k.article}")
    with st.expander("⏱️ Today's check-in"):
        check_in_form("gv_ci")


def page_constitution() -> None:
    st.title("📜 Constitution")
    st.caption("Your 15 Articles and the control that enforces each one, live. The words are yours and stay in your "
               "private database - load them as principles with source \"Constitution · Article N\".")
    arts = GV.constitution(s, day)
    missing = [a.roman for a in arts if a.text is None]
    if missing:
        st.info(f"{len(missing)} Article(s) not loaded yet: {', '.join(missing)}. Import your private file below.")
    for a in arts:
        with st.container(border=True):
            st.markdown(f"**Article {a.roman}** - " + (a.text or ":grey[not loaded]"))
            st.caption(" · ".join(f"{GVE.DOT.get(lv, '✅')} {name}" for name, lv in a.controls))
    with st.expander("📥 Load your Constitution (private .yaml)"):
        up = st.file_uploader("Constitution file (.yaml)", type=["yaml", "yml", "txt"], key="con_up")
        if up is not None:
            text = up.getvalue().decode("utf-8")
            st.button("Import", key="con_imp", type="primary", on_click=act, args=(
                lambda s, t_=text: PR.import_text(s, t_, day), "Constitution loaded - core Articles are sealed"))


def _opt_amt(x) -> str:
    return "-" if x is None else M.fmt(x)


def gate_card(g) -> None:
    now = _now_local()
    c = GT.check(s, g.id, now)
    k = f"gt{g.id}"
    bits = [GTE.KINDS[g.kind], GTE.PURPOSES[g.purpose].split(" (")[0]]
    if g.amount is not None:
        bits.append(M.fmt(g.amount))
    if g.monthly is not None:
        bits.append(f"{M.fmt(g.monthly)}/month")
    if g.hours_week is not None:
        bits.append(f"{g.hours_week} h/week")
    st.markdown(f"**{g.title}** · " + " · ".join(bits))
    st.caption(f"Logged {g.opened_at:%a %b %d %H:%M} feeling {GTE.EMOTIONS[g.emotion]} · window: {g.window_reason} · "
               f"ends {g.wait_until:%a %b %d %H:%M} · mode then: {GVE.MODES[g.mode_at_open][0]}")
    for b in c.blockers:
        st.markdown(f"- {b}")
    with st.expander("Stress test & integrity"):
        for q, label in GTE.STRESS_TEST.items():
            st.text_area(label, value=getattr(g, q), key=f"{k}_{q}", height=68)
        st.checkbox("Integrity: nothing about this cuts a corner on my character (Article X)",
                    value=bool(g.integrity_ok), key=f"{k}_int")
        st.button("Save answers", key=f"{k}_save", on_click=act, args=(lambda s: GT.answer(
            s, g.id, integrity_ok=val(f"{k}_int"), **{q: val(f"{k}_{q}", "") for q in GTE.STRESS_TEST}), "Saved"))
    a, b, c2 = st.columns([1, 2, 1])
    a.button("✅ Approve", key=f"{k}_ok", type="primary", disabled=not c.can_approve, on_click=act,
             args=(lambda s: GT.decide(s, g.id, "approve", _now_local()), "Approved - with eyes open"))
    b.text_input("Reason (to reject or withdraw)", key=f"{k}_why", label_visibility="collapsed",
                 placeholder="Why not (needed to reject or withdraw)")
    with c2:
        st.button("Reject", key=f"{k}_no", on_click=act,
                  args=(lambda s: GT.decide(s, g.id, "reject", _now_local(), val(f"{k}_why", "")), "Rejected - restraint is power"))
        st.button("Withdraw", key=f"{k}_wd", on_click=act,
                  args=(lambda s: GT.decide(s, g.id, "withdraw", _now_local(), val(f"{k}_why", "")), "Withdrawn"))


def page_gate() -> None:
    st.title("🧊 Miami Gate")
    st.caption("Friction in front of irreversible decisions. Anything $250+, $50+/month, or a project over 3 h/week "
               "waits out a restraint window (24 h, or 72 h if you're not calm, it's $1,000+, or it's a project or "
               "business spend), passes a stress test and an integrity check, and must fit your mode. There's no "
               "override for the window - true power is restraint.")
    rw = GV.runway(s, day)
    st.markdown(f"**{GVE.MODES[rw.mode][0]}** - {GVE.MODES[rw.mode][1]}")
    with st.expander("➕ Put a decision through the gate", expanded=not GT.open_reviews(s)):
        c = st.columns([3, 2, 2])
        c[0].text_input("The decision", key="gtn_t", placeholder="e.g. Buy a second jet ski")
        c[1].selectbox("Kind", list(GTE.KINDS), format_func=GTE.KINDS.get, key="gtn_k")
        c[2].selectbox("Purpose", list(GTE.PURPOSES), format_func=GTE.PURPOSES.get, key="gtn_p")
        d = st.columns(4)
        d[0].text_input("One-time ($)", key="gtn_a")
        d[1].text_input("Per month ($)", key="gtn_m")
        d[2].text_input("Hours a week", key="gtn_h")
        d[3].checkbox("Brings recurring revenue", key="gtn_r")
        st.selectbox("How do I feel right now? (honest - it sets the window)", list(GTE.EMOTIONS), index=None,
                     format_func=GTE.EMOTIONS.get, key="gtn_e", placeholder="Choose one")
        if not GTE.needs_gate(*(GT._amt(val(x)) if (val(x) or "").strip() else None for x in ("gtn_a", "gtn_m")),
                              GT._hours(val("gtn_h")) if (val("gtn_h") or "").strip() else None):
            st.caption("Below every threshold - the gate is optional, but you can still use it.")
        st.button("Start the restraint window", key="gtn_ok", type="primary", on_click=act, args=(lambda s: GT.open_review(
            s, title=val("gtn_t", ""), kind=val("gtn_k"), purpose=val("gtn_p"), emotion=val("gtn_e") or "",
            now=_now_local(), amount=val("gtn_a"), monthly=val("gtn_m"), hours_week=val("gtn_h"),
            revenue=bool(val("gtn_r"))), "In the gate 🧊 - come back when the window ends"))
    for g in GT.open_reviews(s):
        with st.container(border=True):
            gate_card(g)
    closed = GT.closed_reviews(s)
    if closed:
        with st.expander(f"Decided ({len(closed)})"):
            for g in closed:
                icon = {"approved": "✅", "rejected": "⛔", "withdrawn": "↩️"}[g.status]
                st.markdown(f"{icon} **{g.title}** · {g.status} {g.decided_at:%b %d} in {GVE.MODES[g.mode_at_decision or 'unknown'][0]}"
                            + (f" - {g.reason}" if g.reason else ""))


def page_risks() -> None:
    st.title("⚠️ Personal risk register")
    st.caption("Likelihood × impact (1-5 each), before and after your controls. 🔴 15+ · 🟠 8-14 · 🟢 under 8. Tie a risk "
               "to a KRI and it lights up when that early warning fires. Each risk is reviewed every 90 days.")
    fl = RK.flags(s, day)
    rows = RK.register(s)
    if rows:
        table = []
        for r in rows:
            inh, res = RKE.score(r.likelihood, r.impact), RKE.score(r.residual_likelihood, r.residual_impact)
            table.append({"Risk": r.title, "Domain": RKE.DOMAINS[r.domain],
                          "Inherent": "-" if inh is None else f"{GVE.DOT[RKE.rating(inh)]} {inh}",
                          "Residual": "-" if res is None else f"{GVE.DOT[RKE.rating(res)]} {res}",
                          "Early warning": GVE.CONTROL_NAMES.get(r.kri, "-") if r.kri else "-",
                          "Review": f"{r.review_on:%b %d}" if r.review_on else "-",
                          "Needs attention": "; ".join(fl.get(r.id, [])) or "-"})
        st.dataframe(table, hide_index=True, width="stretch")
    else:
        st.caption("No risks yet. Add one below, or import your private list.")
    kris = [None, "runway", "savings", "sleep", "family", "commitments", "creative", "income"]
    for r in rows:
        k = f"rk{r.id}"
        with st.expander(f"{r.title}"):
            if r.cause:
                st.caption(f"Cause / trigger: {r.cause}")
            a = st.columns(4)
            sc = [None, 1, 2, 3, 4, 5]
            fmt = lambda x: "-" if x is None else str(x)
            a[0].selectbox("Likelihood", sc, index=sc.index(r.likelihood), key=f"{k}_l", format_func=fmt)
            a[1].selectbox("Impact", sc, index=sc.index(r.impact), key=f"{k}_i", format_func=fmt)
            a[2].selectbox("After controls: likelihood", sc, index=sc.index(r.residual_likelihood), key=f"{k}_rl", format_func=fmt)
            a[3].selectbox("After controls: impact", sc, index=sc.index(r.residual_impact), key=f"{k}_ri", format_func=fmt)
            st.text_area("Controls", value=r.controls, key=f"{k}_c", height=68)
            st.selectbox("Early-warning KRI", kris, index=kris.index(r.kri) if r.kri in kris else 0, key=f"{k}_k",
                         format_func=lambda x: "none" if x is None else GVE.CONTROL_NAMES[x])
            b = st.columns(3)
            b[0].button("Save", key=f"{k}_s", on_click=act, args=(lambda s, r=r, k=k: RK.edit(
                s, r.id, likelihood=val(f"{k}_l"), impact=val(f"{k}_i"), residual_likelihood=val(f"{k}_rl"),
                residual_impact=val(f"{k}_ri"), controls=val(f"{k}_c", ""), kri=val(f"{k}_k")), "Risk updated"))
            b[1].button("✔ Reviewed", key=f"{k}_rv", on_click=act,
                        args=(lambda s, r=r: RK.review(s, r.id, day), "Reviewed - next review in 90 days"))
            b[2].text_input("Close: why", key=f"{k}_why", label_visibility="collapsed", placeholder="Close it: why?")
            st.button("Close this risk", key=f"{k}_x", on_click=act,
                      args=(lambda s, r=r, k=k: RK.close(s, r.id, val(f"{k}_why", "")), "Closed"))
    with st.expander("➕ Add a risk"):
        c = st.columns([3, 2])
        c[0].text_input("Risk", key="rkn_t", placeholder="e.g. Runway collapses after a contract ends")
        c[1].selectbox("Domain", list(RKE.DOMAINS), format_func=RKE.DOMAINS.get, key="rkn_d")
        st.text_input("Cause / trigger", key="rkn_c")
        d = st.columns(3)
        d[0].selectbox("Likelihood", [None, 1, 2, 3, 4, 5], key="rkn_l", format_func=lambda x: "-" if x is None else str(x))
        d[1].selectbox("Impact", [None, 1, 2, 3, 4, 5], key="rkn_i", format_func=lambda x: "-" if x is None else str(x))
        d[2].selectbox("Early-warning KRI", kris, key="rkn_k", format_func=lambda x: "none" if x is None else GVE.CONTROL_NAMES[x])
        st.button("Add risk", key="rkn_ok", type="primary", on_click=act, args=(lambda s: RK.add(
            s, title=val("rkn_t", ""), domain=val("rkn_d"), today=day, cause=val("rkn_c", ""), likelihood=val("rkn_l"),
            impact=val("rkn_i"), kri=val("rkn_k")), "Risk added"))
    with st.expander("📥 Import risks (private .yaml)"):
        up = st.file_uploader("Risk file (.yaml)", type=["yaml", "yml", "txt"], key="rk_up")
        if up is not None:
            text = up.getvalue().decode("utf-8")
            st.button("Import", key="rk_imp", type="primary", on_click=act,
                      args=(lambda s, t_=text: RK.import_text(s, t_, day), "Risks imported"))


def page_capa() -> None:
    st.title("🔧 Post-mortem & CAPA")
    st.caption("When something goes wrong, turn it into a control - facts first, no shame (Article XIV). Your part, "
               "the root cause and the upgrade are required (Articles V and IX). The upgrade becomes a task here; 30 "
               "days after it's done you check that it held.")
    with st.expander("➕ Run a post-mortem", expanded=not RK.capa_rows(s)):
        st.text_input("What to call it", key="ca_t", placeholder="e.g. Impulse buy after a bad day")
        st.text_area("1. What happened - facts only", key="ca_i", height=68)
        c = st.columns(2)
        c[0].text_area("2a. My contribution - inside my control", key="ca_m", height=68)
        c[1].text_area("2b. Outside my control", key="ca_o", height=68)
        st.text_area("3. Root cause - which principle or boundary failed?", key="ca_r", height=68)
        st.text_area("4. Control upgrade - the rule, automation or threshold that changes", key="ca_u", height=68)
        d = st.columns(2)
        d[0].selectbox("Article it touches", [None] + GVE.ROMAN, key="ca_a",
                       format_func=lambda x: "-" if x is None else f"Article {x}")
        risks = RK.register(s)
        d[1].selectbox("Risk it relates to", [None] + [r.id for r in risks], key="ca_k",
                       format_func=lambda i: "-" if i is None else next(r.title for r in risks if r.id == i))
        st.button("Open the CAPA", key="ca_ok", type="primary", on_click=act, args=(lambda s: RK.open_capa(
            s, title=val("ca_t", ""), incident=val("ca_i", ""), mine=val("ca_m", ""), outside=val("ca_o", ""),
            root_cause=val("ca_r", ""), control_upgrade=val("ca_u", ""), article=val("ca_a"), risk_id=val("ca_k"),
            today=day), "CAPA opened - the control upgrade is a task in Governance"))
    due = {c.id for c in RK.verify_due(s, day)}
    for c in RK.capa_rows(s):
        stage = RK.capa_stage(c)
        icon = {"open": "🔧", "implemented": "🛠️", "verified": "✅"}[stage]
        with st.container(border=True):
            st.markdown(f"{icon} **{c.title}** · {stage} · opened {c.opened_on:%b %d}"
                        + (f" · Article {c.article}" if c.article else ""))
            st.caption(f"Root cause: {c.root_cause} · Upgrade: {c.control_upgrade}")
            if c.verify_note:
                st.caption(c.verify_note)
            if c.id in due:
                k = f"cav{c.id}"
                st.text_input("Did it hold? What did you see?", key=f"{k}_n")
                a, b = st.columns(2)
                a.button("✅ It held", key=f"{k}_y", on_click=act,
                         args=(lambda s, c=c, k=k: RK.verify(s, c.id, day, True, val(f"{k}_n", "")), "Verified ✅"))
                b.button("It didn't - reopen", key=f"{k}_x", on_click=act,
                         args=(lambda s, c=c, k=k: RK.verify(s, c.id, day, False, val(f"{k}_n", "")),
                               "Reopened with a new upgrade task"))


def page_capacity() -> None:
    st.title("⚡ Capacity & WIP limit")
    st.caption(f"Ambition must never exceed infrastructure (Articles I and XIII). At most {CY.WIP_LIMIT} strategic "
               "initiatives at once - starting another means pausing or dropping one, on the record.")
    ld = CY.load(s, day)
    c = st.columns(4)
    c[0].metric("Capacity", "not set" if ld.cap is None else f"{ld.cap} h/week")
    c[1].metric("Initiatives need", f"{ld.committed} h/week")
    c[2].metric("This week's plan", f"{ld.planned} h")
    c[3].metric("Left", "-" if ld.left is None else f"{ld.left} h")
    k = CY.kri(s, day)
    (st.error if k.level == "red" else st.warning if k.level == "amber" else st.caption)(f"{GVE.DOT[k.level]} {k.value}")
    with st.expander("Set weekly capacity"):
        st.caption("Hours you really have each week after sleep, your job and the basics - be honest, not heroic.")
        st.text_input("Hours a week", value="" if ld.cap is None else str(ld.cap), key="cy_cap")
        st.button("Save", key="cy_cap_ok", on_click=act, args=(lambda s: CY.set_cap(s, val("cy_cap", "")), "Capacity saved"))
    act_ = CY.active(s)
    st.markdown(f"#### Active ({len(act_)} of {CY.WIP_LIMIT})")
    for i in act_:
        k_ = f"cy{i.id}"
        with st.container(border=True):
            st.markdown(f"**{i.title}**" + (f" · {i.hours_week} h/week" if i.hours_week is not None else "")
                        + (f" · {FA.label(s, i.workspace)}" if i.workspace else ""))
            if i.why:
                st.caption(i.why)
            a, b, c2, d = st.columns([3, 1, 1, 1])
            a.text_input("Why (to pause or drop)", key=f"{k_}_why", label_visibility="collapsed",
                         placeholder="Why pause or drop it?")
            b.button("Pause", key=f"{k_}_p", on_click=act, args=(lambda s, i=i, k_=k_: CY.set_status(
                s, i.id, "paused", day, val(f"{k_}_why", "")), "Paused"))
            c2.button("Drop", key=f"{k_}_d", on_click=act, args=(lambda s, i=i, k_=k_: CY.set_status(
                s, i.id, "dropped", day, val(f"{k_}_why", "")), "Dropped"))
            d.button("Done ✅", key=f"{k_}_x", on_click=act, args=(lambda s, i=i: CY.set_status(s, i.id, "done", day), "Finished 🎉"))
    full = len(act_) >= CY.WIP_LIMIT
    with st.expander("➕ Start an initiative", expanded=not act_):
        st.text_input("Initiative", key="cyn_t", placeholder="e.g. Launch the coaching offer")
        c = st.columns(2)
        c[0].selectbox("Workspace", [None] + list(WSE.WORKSPACES), key="cyn_w",
                       format_func=lambda k: "-" if k is None else FA.label(s, k))
        c[1].text_input("Hours a week it needs", key="cyn_h")
        st.text_input("Why it matters now", key="cyn_y")
        if full:
            st.warning(f"You're at the limit of {CY.WIP_LIMIT}. Choose one to make room for it (Article XIII).")
            st.selectbox("Make room by", [i.id for i in act_], key="cyn_r", format_func=lambda x: next(i.title for i in act_ if i.id == x))
            st.radio("…and", ["paused", "dropped", "done"], horizontal=True, key="cyn_rs")
            st.text_input("Why", key="cyn_rw")
        st.button("Start", key="cyn_ok", type="primary", on_click=act, args=(lambda s: CY.start(
            s, title=val("cyn_t", ""), today=day, workspace=val("cyn_w"), hours_week=val("cyn_h", "") or None,
            why=val("cyn_y", ""), replace_id=val("cyn_r") if full else None, replace_status=val("cyn_rs", "paused"),
            replace_reason=val("cyn_rw", "")), "Started"))
    rest = [i for i in CY.all_rows(s) if i.status != "active"]
    if rest:
        with st.expander(f"Paused, dropped and done ({len(rest)})"):
            for i in rest:
                st.markdown(f"**{i.title}** · {i.status}")
                st.caption(i.history.strip().replace("\n", " · "))
                if i.status == "paused":
                    st.button("Resume", key=f"cy{i.id}_r", disabled=full, on_click=act,
                              args=(lambda s, i=i: CY.set_status(s, i.id, "active", day), "Resumed"))


def page_audit() -> None:
    st.title("📋 Personal audit")
    st.caption("Are you living by your Constitution? Each Article gets a verdict from what LIFE OS recorded - "
               "✅ upheld · 🟠 at risk · 🔴 breached · ⚪ no data (reflect on it yourself). Saved, so you see the trend.")
    c = st.columns([1, 2])
    period = c[0].segmented_control("Period", ["week", "month"], default="week", key="au_p") or "week"
    default = day - dt.timedelta(days=7) if period == "week" else (day.replace(day=1) - dt.timedelta(days=1))
    anchor = c[1].date_input("Any day in the period", value=default, key="au_d", max_value=day)
    lo, hi = AU.bounds(period, anchor)
    rows = AU.findings(s, period, anchor, day)
    st.markdown(f"#### {lo:%b %d} - {hi:%b %d, %Y}")
    words = {a.roman: a.text for a in GV.constitution(s, day)}
    for f in rows:
        st.markdown(f"{AU.VERDICT[f.verdict]} **Article {f.article}**" + (f" - *{words[f.article]}*" if words.get(f.article) else "")
                    + f"  \n{f.evidence}")
    st.text_area("Reflection - what went right, what you'd change, which control to upgrade", key="au_r", height=100)
    st.button("Save this audit", key="au_ok", type="primary", on_click=act,
              args=(lambda s: AU.run(s, period, anchor, day, val("au_r", "")), "Audit saved 📋"))
    hist = AU.history(s)
    if hist:
        st.markdown("#### History")
        st.dataframe([{"Period": f"{a.period} of {a.lo:%b %d, %Y}", "✅": a.upheld, "🟠": a.at_risk, "🔴": a.breached,
                       "⚪": a.no_data} for a in hist], hide_index=True, width="stretch")
        st.download_button("Download the latest audit (.md)", hist[0].report, file_name=f"audit-{hist[0].period}-{hist[0].lo}.md",
                           key="au_dl")


def page_partner() -> None:
    st.title("🧑‍⚖️ Governance partner")
    st.caption("Your Chief Risk Officer, not a cheerleader. Pitch an idea or vent about a situation: you get the bear "
               "case first, the Articles it touches given your state right now, any emotional trigger in your words, "
               "then the safe next step. It runs on this computer - nothing is sent anywhere.")
    st.text_area("What are you thinking about doing?", key="pa_q", height=110,
                 placeholder="e.g. I want to buy a second jet ski for $6,500 and run a weekend promo")
    q = val("pa_q", "") or ""
    if q.strip():
        r = PA.review(s, q, day)
        st.markdown("#### 🐻 The bear case")
        for b in r.bear_case:
            st.markdown(f"- {b}")
        if r.articles:
            st.markdown("#### 📜 Cross-examination")
            words = {a.roman: a.text for a in GV.constitution(s, day)}
            for n, why in r.articles:
                st.markdown(f"- **Article {n}**" + (f" (*{words[n]}*)" if words.get(n) else "") + f" - {why}")
        if r.triggers:
            st.markdown("#### 🌡️ Check the feeling")
            for kind, prompt in r.triggers:
                st.warning(f"{kind.title()}: {prompt}")
        st.markdown("#### ➡️ If it still stands")
        st.info(r.next_step)
        if r.amount is not None or "project" in r.intents:
            st.button("Put it through the Miami Gate", key="pa_gate", on_click=go_to, args=("gov", "Miami Gate"))
    with st.expander("🤖 Go deeper with Claude (you copy it - nothing is sent)"):
        st.caption("This briefing holds your mode, KRIs, initiatives, open decisions, top risks and your Constitution, "
                   "plus instructions to challenge you bear-case-first. Copy it into Claude yourself if you want a "
                   "deeper cross-examination. Only share what you're comfortable sharing.")
        st.code(PA.brief(s, day, q), language="markdown")


def page_legacy() -> None:
    name = LG.child_name(s)
    st.title("🌱 Legacy")
    st.caption(f"Article VII: {name} must experience your presence, not merely your provision. Track both - and "
               "write down what you're learning, for him.")
    b = LG.balance(s, day)
    c = st.columns(3)
    c[0].metric("Presence (30 days)", f"{b.presence_hours} h", help="Logged presence + kept protected family blocks")
    c[1].metric("Family blocks kept", b.blocks_kept)
    c[2].metric("Provision (30 days)", M.fmt(b.provision), help=f"{b.provision_items} provision or lesson entries")
    if b.warning:
        st.warning(b.warning)
    t1, t2, t3 = st.tabs(["➕ Log", "✉️ Letters", "⚙️ Settings"])
    with t1:
        kinds = [k for k in LG.KINDS if k != "letter"]
        st.selectbox("What", kinds, format_func=LG.KINDS.get, key="lg_k")
        st.text_input("Title", key="lg_t", placeholder="e.g. Fishing, phones away")
        c = st.columns(3)
        c[0].date_input("Day", value=day, key="lg_d", max_value=day)
        c[1].text_input("Minutes (presence)", key="lg_m")
        c[2].text_input("Amount $ (provision)", key="lg_a")
        st.text_input("Note", key="lg_n")
        st.button("Log it", key="lg_ok", type="primary", on_click=act, args=(lambda s: LG.add(
            s, kind=val("lg_k"), title=val("lg_t", ""), day=val("lg_d", day), text=val("lg_n", ""),
            minutes=val("lg_m", "") or None, amount=val("lg_a", "")), "Logged 🌱"))
        rows = [e for e in LG.entries(s) if e.kind != "letter"][:20]
        for e in rows:
            st.caption(f"{LG.KINDS[e.kind]} · {e.day:%b %d} · {e.title}"
                       + (f" · {e.minutes} min" if e.minutes else "") + (f" · {M.fmt(e.amount)}" if e.amount is not None else ""))
    with t2:
        st.text_input("Title", key="lt_t", placeholder="e.g. What Miami taught me about restraint")
        st.text_area(f"Dear {name},", key="lt_x", height=180)
        st.button("Seal it in the vault", key="lt_ok", type="primary", on_click=act, args=(lambda s: LG.add(
            s, kind="letter", title=val("lt_t", ""), day=day, text=val("lt_x", "")), "Saved to the vault ✉️"))
        letters = LG.entries(s, "letter")
        for e in letters:
            with st.expander(f"{e.day:%b %d, %Y} · {e.title}"):
                st.markdown(e.text)
        if letters:
            st.download_button("Download all letters (.md)", LG.letters_markdown(s), file_name="letters.md", key="lt_dl")
    with t3:
        st.caption("His name stays on this computer - it's a private setting, never in code.")
        st.text_input("His name", value="" if name == "my son" else name, key="lg_name")
        st.button("Save", key="lg_name_ok", on_click=act, args=(lambda s: LG.set_child_name(s, val("lg_name", "")), "Saved"))


def page_ws_goals() -> None:
    """One workspace's goals: each goal's phases, key results and countdown, then its dated steps month by month."""
    here = ws
    st.title(f"🎯 Goals & timeline · {FA.label(s, here)}")
    goals = FA.goals_in(s, here)
    if not goals:
        st.caption("No goals in this workspace yet. Import a plan file with `workspace:` set (🧭 Life admin → Plan), "
                   "or bring an existing goal here below.")
    phases = [(g, o) for g in goals for o in g.objectives if o.status != "dropped"]
    if phases:
        st.markdown("#### 🗺️ Roadmap")
        st.altair_chart(phase_chart(phases), width="stretch")
    for g in goals:
        with st.container(border=True):
            goal_block(g)
    steps = FA.dated_steps(s, here, day)
    if steps:
        st.markdown("#### 🗓️ Steps by month")
        for month, rows in steps.items():
            late = month < day.replace(day=1)
            with st.expander(("⚠️ Overdue" if late else f"{month:%B %Y}") + f" ({len(rows)})",
                             expanded=late or month == day.replace(day=1)):
                for t_ in rows:
                    d = t_.due_date or t_.scheduled_date
                    st.markdown(f"{TR.LABEL[FA.tier_of(s, t_, day).tier].split()[0]} **{t_.title}** · "
                                + (f"due {t_.due_date:%a %b %d}" if t_.due_date else f"from {d:%a %b %d}"))
    others = [g for g in s.scalars(select(Goal).where(Goal.status == "active")) if g.workspace != here]
    if others:
        with st.expander("Bring an existing goal into this workspace"):
            st.selectbox("Goal", [g.code for g in others], key=f"wsg_{here}",
                         format_func=lambda c: next(f"{g.code} · {g.title}" for g in others if g.code == c))
            st.button("Show it here", key=f"wsg_ok_{here}", on_click=act, args=(lambda s: FA.set_goal_workspace(
                s, val(f"wsg_{here}"), here, "Moved on the Goals page"), "It's here now"))


def phase_chart(phases):
    """Every phase of this workspace's goals on one shared calendar, colored by goal; the grey line is today."""
    import altair as alt
    import pandas as pd
    goal_order = list(dict.fromkeys(_short(g.title, 80) for g, _ in phases))
    rows = [{"Phase": _short(o.title, 52), "Goal": _short(g.title, 80), "start": pd.Timestamp(o.start_date),
             "end": pd.Timestamp(o.end_date + dt.timedelta(days=1)),
             "When": f"{o.start_date:%b %d} - {o.end_date:%b %d, %Y}"} for g, o in sorted(phases, key=lambda x: x[1].start_date)]
    df = pd.DataFrame(rows)
    palette = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
    bars = alt.Chart(df).mark_bar(cornerRadius=4, stroke="white", strokeWidth=2).encode(
        x=alt.X("start:T", title=None, axis=alt.Axis(format="%b", tickCount="month", grid=True, gridColor="#eeeeee",
                                                    labelColor="#191919")),
        x2="end:T",
        y=alt.Y("Phase:N", sort=list(df["Phase"]), title=None, scale=alt.Scale(paddingInner=0.35),
                axis=alt.Axis(labelLimit=360, labelColor="#191919")),
        color=alt.Color("Goal:N", sort=goal_order, scale=alt.Scale(domain=goal_order, range=palette[:len(goal_order)]),
                        legend=alt.Legend(orient="bottom", direction="vertical", title=None, labelLimit=420,
                                          labelColor="#191919")),
        tooltip=["Goal", "Phase", "When"])
    rule = alt.Chart(pd.DataFrame({"d": [pd.Timestamp(day)], "t": [f"Today, {day:%b %d}"]})).mark_rule(
        color="#6b6b6b", strokeDash=[4, 3], strokeWidth=1.5).encode(x="d:T", tooltip=alt.Tooltip("t:N", title=None))
    return alt.layer(bars, rule).properties(height=alt.Step(34))


CAL_DOT = {"work": "#257de0", "family": "#ee7fac", "training": "#00b894", "class": "#6a4ce2", "study": "#6a4ce2",
           "appointment": "#f47230", "exam": "#e5533d", "deadline": "#e5533d", "personal": "#f2a600", "other": "#9c9c9c"}
TAG_COLOR = {"blue": ("#e8f1fd", "#1f5fae"), "violet": ("#efeafd", "#5236b8"), "orange": ("#fdeee6", "#a9481a"),
             "green": ("#e6f6ee", "#17734a"), "red": ("#fdeaea", "#b3261e"), "gray": ("#efefee", "#55555a")}
HOUR_PX = 46


def _esc(x: str) -> str:
    import html
    return html.escape(x or "")


def calendar_html(cols, hours, today: dt.date, chips: int = 5) -> str:
    """The time grid, drawn as static HTML: hours down the side, one column per day."""
    lo, hi = hours
    n = len(cols)
    names = FA.names(s)
    css = """<style>
    .lo-cal{font-family:Inter,-apple-system,sans-serif;color:#191919}
    .lo-head{display:grid;grid-template-columns:52px repeat(var(--n),minmax(0,1fr));gap:8px;margin-bottom:6px}
    .lo-dh{font-weight:650;font-size:14px;display:flex;align-items:baseline;gap:6px;padding:4px 2px;border-bottom:1px solid #eee}
    .lo-dh small{color:#9a9aa0;font-weight:500;font-size:11px}
    .lo-dh.now{color:#e5533d}
    .lo-allday{display:grid;grid-template-columns:52px repeat(var(--n),minmax(0,1fr));gap:8px;margin-bottom:8px}
    .lo-allday .lab{font-size:10px;color:#9a9aa0;padding-top:6px;text-align:right}
    .lo-ad{display:flex;flex-direction:column;gap:4px;min-width:0}
    .lo-grid{display:grid;grid-template-columns:52px repeat(var(--n),minmax(0,1fr));gap:8px;position:relative}
    .lo-hours div{height:var(--h);font-size:11px;color:#9a9aa0;text-align:right;transform:translateY(-6px)}
    .lo-col{position:relative;height:calc(var(--h) * var(--rows));
      background:repeating-linear-gradient(to bottom,#f1f1f0 0,#f1f1f0 1px,transparent 1px,transparent var(--h))}
    .lo-ev{position:absolute;box-sizing:border-box;background:#f2f2f1;border-radius:9px;padding:5px 8px;
      overflow:hidden;font-size:12px;line-height:1.3}
    .lo-ev b{font-weight:600;display:flex;gap:6px;align-items:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .lo-ev span{color:#8a8a90;font-size:11px}
    .lo-dot{width:7px;height:7px;border-radius:50%;flex:none;display:inline-block}
    .lo-chip{background:#f2f2f1;border-radius:9px;padding:6px 8px;font-size:12px;font-weight:600;display:flex;gap:7px;align-items:flex-start;overflow:hidden}
    .lo-chip .body{min-width:0;flex:1}
    .lo-chip .txt{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .lo-chip .sub{display:flex;gap:6px;align-items:center;margin-top:2px}
    .lo-chip .lo-ring,.lo-chip .lo-dot{margin-top:3px}
    .lo-ring{width:11px;height:11px;border:1.6px solid #b9b9be;border-radius:50%;flex:none;box-sizing:border-box}
    .lo-chip.late .lo-ring{border-color:#e5533d}
    .lo-chip.late .when{color:#e5533d}
    .lo-chip.done{color:#a0a0a5;text-decoration:line-through}
    .lo-chip.done .lo-ring{background:#b9b9be}
    .lo-chip .when{font-weight:500;color:#8a8a90;font-size:11px;flex:none}
    .lo-tag{font-size:10px;font-weight:600;border-radius:6px;padding:1px 6px;flex:none}
    .lo-now{position:absolute;left:0;right:0;height:0;border-top:2px solid #e5533d}
    .lo-now:before{content:"";position:absolute;left:-4px;top:-5px;width:8px;height:8px;border-radius:50%;background:#e5533d}
    .lo-empty{font-size:11px;color:#b3b3b8;padding:4px 2px}
    </style>"""
    out = [css, f'<div class="lo-cal" style="--n:{n};--h:{HOUR_PX}px;--rows:{hi - lo}">']
    out.append('<div class="lo-head"><div></div>')
    for c in cols:
        label = "Today" if c.day == today else f"{c.day:%a}"
        out.append(f'<div class="lo-dh{" now" if c.day == today else ""}">{label} <small>{c.day:%b %-d}</small></div>')
    out.append("</div>")
    if any(c.untimed for c in cols):
        out.append('<div class="lo-allday"><div class="lab">tasks</div>')
        for c in cols:
            out.append('<div class="lo-ad">')
            for it in c.untimed[:chips]:
                cls = "lo-chip" + (" late" if it.late and not it.done else "") + (" done" if it.done else "")
                lead = '<span class="lo-ring"></span>' if it.kind == "task" else \
                    f'<span class="lo-dot" style="background:{CAL_DOT.get(it.kind, "#9c9c9c")}"></span>'
                tag = ""
                if it.tag and it.kind == "task":
                    bg, fg = TAG_COLOR[WS_BADGE.get(it.tag, "gray")]
                    tag = f'<span class="lo-tag" style="background:{bg};color:{fg}">{_esc(names[it.tag]["name"])}</span>'
                when = f'<span class="when">{_esc(it.time)}</span>' if it.time else ""
                sub = f'<div class="sub">{when}{tag}</div>' if (when or tag) else ""
                out.append(f'<div class="{cls}" title="{_esc(it.title)}">{lead}<div class="body"><div class="txt">{_esc(it.title)}</div>{sub}</div></div>')
            if len(c.untimed) > chips:
                out.append(f'<div class="lo-empty">+{len(c.untimed) - chips} more</div>')
            out.append("</div>")
        out.append("</div>")
    out.append('<div class="lo-grid"><div class="lo-hours">')
    for h in range(lo, hi):
        out.append(f"<div>{h}:00</div>")
    out.append("</div>")
    now = _now_local()
    for c in cols:
        out.append('<div class="lo-col">')
        for it in c.timed:
            top = (it.start - lo * 60) * HOUR_PX / 60
            height = max(22, (it.end - it.start) * HOUR_PX / 60 - 3)
            w = 100 / it.lanes
            dot = CAL_DOT.get(it.kind, "#9c9c9c")
            out.append(f'<div class="lo-ev" title="{_esc(it.title)} · {it.time}" style="top:{top:.0f}px;height:{height:.0f}px;left:calc({w * it.lane:.2f}% + 1px);'
                       f'width:calc({w:.2f}% - 3px)"><b><span class="lo-dot" style="background:{dot}"></span>{_esc(it.title)}'
                       + (f' <span>{it.time}</span></b>' if height < 36 else f'</b><span>{it.time}</span>') + '</div>')
        if c.day == today and lo * 60 <= now.hour * 60 + now.minute < hi * 60:
            out.append(f'<div class="lo-now" style="top:{(now.hour * 60 + now.minute - lo * 60) * HOUR_PX / 60:.0f}px"></div>')
        out.append("</div>")
    out.append("</div></div>")
    return "".join(out)


def month_html(cols, first: dt.date, today: dt.date) -> str:
    """A month grid, Monday first: each day shows its first few items and how many more there are."""
    css = """<style>
    .lo-mon{font-family:Inter,-apple-system,sans-serif;color:#191919}
    .lo-mh,.lo-mg{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px}
    .lo-mh div{font-size:11px;color:#9a9aa0;font-weight:600;padding:2px 6px}
    .lo-md{min-height:104px;border-radius:10px;background:#fafaf9;padding:6px;display:flex;flex-direction:column;gap:3px;min-width:0}
    .lo-md.out{opacity:.38}
    .lo-md .n{font-size:12px;font-weight:600;color:#55555a}
    .lo-md.now{background:#fff4f1;box-shadow:inset 0 0 0 1.5px #e5533d}
    .lo-md.now .n{color:#e5533d}
    .lo-mi{font-size:11px;font-weight:500;display:flex;gap:5px;align-items:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;background:#f0f0ef;border-radius:6px;padding:2px 5px}
    .lo-mi.late{color:#e5533d}
    .lo-mi.done{color:#a0a0a5;text-decoration:line-through}
    .lo-mi .t{overflow:hidden;text-overflow:ellipsis}
    .lo-mi .h{color:#8a8a90;flex:none}
    .lo-ring{width:9px;height:9px;border:1.5px solid #b9b9be;border-radius:50%;flex:none;box-sizing:border-box}
    .lo-mi.late .lo-ring{border-color:#e5533d}
    .lo-dot{width:6px;height:6px;border-radius:50%;flex:none;display:inline-block}
    .lo-more{font-size:10px;color:#9a9aa0;padding-left:4px}
    </style>"""
    out = [css, '<div class="lo-mon"><div class="lo-mh">']
    out += [f"<div>{d}</div>" for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")]
    out.append('</div><div class="lo-mg">')
    for c in cols:
        cls = "lo-md" + (" out" if c.day.month != first.month else "") + (" now" if c.day == today else "")
        items = sorted(c.timed, key=lambda i: i.start or 0) + c.untimed
        out.append(f'<div class="{cls}"><div class="n">{c.day.day}</div>')
        for it in items[:3]:
            if it.kind == "task":
                ic = '<span class="lo-ring"></span>'
            else:
                ic = f'<span class="lo-dot" style="background:{CAL_DOT.get(it.kind, "#9c9c9c")}"></span>'
            k = "lo-mi" + (" late" if it.late and not it.done else "") + (" done" if it.done else "")
            h = f'<span class="h">{it.time}</span>' if it.start is not None else ""
            out.append(f'<div class="{k}" title="{_esc(it.title)}">{ic}{h}<span class="t">{_esc(it.title)}</span></div>')
        if len(items) > 3:
            out.append(f'<div class="lo-more">+{len(items) - 3} more</div>')
        out.append("</div>")
    out.append("</div></div>")
    return "".join(out)


def _add_months(d: dt.date, n: int) -> dt.date:
    m = d.month - 1 + n
    return dt.date(d.year + m // 12, m % 12 + 1, 1)


def _cal_month(n: int | None) -> None:
    SS["cal_start"] = day if n is None else _add_months(SS.get("cal_start", day), n)


def _cal_shift(days_: int | None) -> None:
    SS["cal_start"] = day if days_ is None else SS.get("cal_start", day) + dt.timedelta(days=days_)


def _inbox_done(tid: int) -> None:
    """Tick = complete. The P1-first gate still applies; if it stops this, the box unticks and says why."""
    act(lambda s: T.transition(s, tid, S.COMPLETED, today=day), "Done ✓")
    SS[f"ib_{tid}"] = False


def page_calendar() -> None:
    SS.setdefault("cal_start", day)
    view = SS.get("cal_n") or "3 days"
    monthly = view == "Month"
    if monthly:
        first = SS["cal_start"].replace(day=1)
        last = _add_months(first, 1) - dt.timedelta(days=1)
        start = first - dt.timedelta(days=first.weekday())
        n = (last + dt.timedelta(days=6 - last.weekday()) - start).days + 1
    else:
        n = {"1 day": 1, "3 days": 3, "7 days": 7}[view]
        start = SS["cal_start"]
    end = start + dt.timedelta(days=n - 1)
    left, right = st.columns([2.5 if n <= 3 else 3.6, 1], gap="medium")
    with left:
        with st.container(border=True, key="calpanel"):
            h, c1, c2, c3, c4 = st.columns([4.2, 1.5, 1, 0.55, 0.55], vertical_alignment="center")
            if monthly:
                span, year = f"{first:%B}", f"{first:%Y}"
            else:
                span = f"{start:%b %-d}" + ("" if n == 1 else (f" – {end:%-d}" if end.month == start.month else f" – {end:%b %-d}"))
                year = f"{start:%Y}"
            h.markdown(f"<div style='font-size:2rem;font-weight:700;letter-spacing:-.02em;line-height:1.1'>{span}</div>"
                       f"<div style='color:#9a9aa0;font-size:.8rem'>{year}</div>", unsafe_allow_html=True)
            c1.selectbox("Range", ["1 day", "3 days", "7 days", "Month"], index=1, key="cal_n", label_visibility="collapsed")
            move = (_cal_month, 1) if monthly else (_cal_shift, n)
            c2.button("Today", key="cal_today", on_click=move[0], args=(None,), width="stretch")
            c3.button("‹", key="cal_prev", on_click=move[0], args=(-move[1],), width="stretch")
            c4.button("›", key="cal_next", on_click=move[0], args=(move[1],), width="stretch")
            cols, hours = CV.days(s, start, n, day)
            st.html(month_html(cols, first, day) if monthly else calendar_html(cols, hours, day, 5 if n <= 3 else 3))
    with right:
        with st.container(border=True, key="inbox"):
            st.markdown("<div style='font-size:1.45rem;font-weight:700;letter-spacing:-.01em'>Inbox</div>", unsafe_allow_html=True)
            st.text_input("New task", key="ib_new", placeholder="New task", label_visibility="collapsed",
                          on_change=lambda: act(lambda s: T.create_task(s, title=val("ib_new", ""), pillar="ENV", priority=2),
                                                "Added to the inbox") if (val("ib_new") or "").strip() else None)
            box = CV.inbox(s, day)
            for section, rows in box.items():
                if not rows:
                    continue
                st.caption(f"**{section}** · {len(rows)}")
                for t_ in rows:
                    meta = []
                    d = t_.due_date or t_.scheduled_date
                    if d:
                        meta.append((":red[" if section == "Overdue" else "") + f"{d:%a %b %-d}" + ("]" if section == "Overdue" else ""))
                    badge = ws_badge(FA.of_task(t_))
                    st.checkbox(f"**{t_.title}**  \n" + " ".join(meta + ([badge] if badge else [])), key=f"ib_{t_.id}",
                                value=False, on_change=_inbox_done, args=(t_.id,))
            if not any(box.values()):
                st.caption("Nothing open. 🎉")


# ================================================================== Buy list
BL_PERIODS = {"day": "Day", "week": "Week", "month": "Month", "quarter": "Quarter", "year": "Year"}


def _bl_bought(pid: int, amount, when: dt.date, note: str = "", override: str = "") -> None:
    act(lambda s: PU.bought(s, pid, amount, today=day, day=when, note=note, override_reason=override),
        "Checked off ✅ - spending recorded")


def buy_item(p, r: TR.Tiered, cats: dict) -> None:
    t = p.task
    k = f"bl{p.id}"
    price = M.fmt(p.price) if p.price is not None else ":orange[no price yet]"
    due = ""
    if t.due_date:
        due = (f" · :red[**overdue** since {t.due_date:%b %d}]" if t.due_date < day else f" · due {t.due_date:%a %b %d}")
    c = st.columns([7, 2])
    c[0].markdown(f"**{t.title}** · {price}{due}  \n{cats[p.category]}" + (f" · {p.where}" if p.where else ""))
    frozen = PU.frozen(s, p.id, day)
    if frozen:
        c[0].caption(frozen + " - see 🛡️ Governance")
    c[1].button("✅ Bought", key=f"{k}_quick", disabled=p.price is None or bool(frozen), width="stretch",
                help="Bought at the expected price, today. Different amount or day? Use More.",
                on_click=_bl_bought, args=(p.id, p.price, day))
    rule = PU.wait_needed(s, p.id, day)
    if rule:
        w = next((x for x in K.waiting(s) if x.item == t.title), None)
        if w:
            c[0].caption(f"⏳ Waiting until {w.wait_until:%a %b %d %H:%M} - a want, so it waits ({rule}).")
        else:
            c[0].caption(f"⏳ A want over $50: {rule}. Start the wait before you buy it.")
            c[0].button("Start the wait", key=f"{k}_wait", on_click=act,
                        args=(lambda s: K.start_wait(s, t.title, p.price, _now_local()), "Wait started ⏳"))
    with st.expander("More: amount, day, edit, drop"):
        a, b = st.columns(2)
        amt = a.text_input("What it cost ($)", value="" if p.price is None else f"{p.price}", key=f"{k}_amt")
        when = b.date_input("Day you paid", value=day, max_value=day, key=f"{k}_day")
        note = st.text_input("Note (optional)", key=f"{k}_note")
        ovr = st.text_input("Bought it anyway? Why (needed while it's frozen)", key=f"{k}_ovr") if frozen else ""
        st.button("✅ Check it off", key=f"{k}_ok", type="primary", on_click=_bl_bought,
                  args=(p.id, amt, when, note, ovr))
        st.divider()
        e1, e2, e3 = st.columns(3)
        nprice = e1.text_input("Expected price ($, blank = not known)", value="" if p.price is None else f"{p.price}",
                               key=f"{k}_np")
        ncat = e2.selectbox("Category", list(cats), index=list(cats).index(p.category), format_func=cats.get,
                            key=f"{k}_nc")
        nwhere = e3.text_input("Where", value=p.where, key=f"{k}_nw")
        st.button("Save changes", key=f"{k}_save", on_click=act,
                  args=(lambda s: PU.edit(s, p.id, price=val(f"{k}_np"), category=val(f"{k}_nc"), where=val(f"{k}_nw")),
                        "Saved"))
        tier_form(t, f"{k}_t")
        why = st.text_input("Not buying it? Why", key=f"{k}_why")
        st.button("Drop it", key=f"{k}_drop", on_click=act,
                  args=(lambda s: PU.drop(s, p.id, val(f"{k}_why", ""), today=day),
                        "Dropped - a want with a price counts toward Kept by not buying"))


def buy_add_form(cats: dict) -> None:
    unplanned = st.toggle("I already bought it (it wasn't on the list)", key="bla_unpl",
                          help="Log it anyway, so you see where all your money went.")
    with st.form("bl_add", clear_on_submit=True):
        a, b = st.columns([3, 1])
        title = a.text_input("What is it?", placeholder="e.g. Contacts")
        price = b.text_input("Cost ($)" if unplanned else "Expected price ($)",
                             help="Leave blank if you don't know yet - it stays unknown, never guessed.")
        c1, c2 = st.columns(2)
        cat = c1.selectbox("Category", list(cats), format_func=cats.get)
        cons = c2.selectbox("If I don't buy it…", list(TR.CONSEQUENCES), index=1,
                            format_func=lambda c: TR.CONSEQUENCES[c][1])
        d1, d2 = st.columns(2)
        has_due = d1.checkbox("It has a deadline", value=not unplanned)
        due = d2.date_input("Buy by" if not unplanned else "Day you paid", value=day if unplanned else day + dt.timedelta(days=7))
        where = st.text_input("Where (optional)")
        if st.form_submit_button("Log it" if unplanned else "Add to the buy list", type="primary"):
            if unplanned:
                act(lambda s: PU.log_unplanned(s, title=title, amount=price, category=cat, today=day, day=due,
                                               consequence=cons, where=where), "Logged 🧾")
            else:
                act(lambda s: PU.add(s, title=title, category=cat, price=price, consequence=cons, today=day,
                                     due=due if has_due else None, where=where), "On the buy list 🛒")
            st.rerun()


def buy_spending(cats: dict) -> None:
    period = st.segmented_control("Period", list(BL_PERIODS), format_func=BL_PERIODS.get, key="bl_period",
                                  default="month") or "month"
    r = PU.report(s, period, day, day)
    st.caption(f"{r.lo:%a %b %d, %Y}" + ("" if r.lo == r.hi else f" - {r.hi:%a %b %d, %Y}")
               + " · counted on the day you paid, at what you actually paid")
    m = st.columns(4)
    delta = r.spent - r.previous
    m[0].metric("Spent", M.fmt(r.spent), delta=f"{'+' if delta >= 0 else '-'}{M.fmt(abs(delta))} vs last {period}",
                delta_color="inverse")
    m[1].metric("Not on the list", M.fmt(r.unplanned))
    m[2].metric("Critical + High", M.fmt(r.by_tier.get("critical", M.ZERO) + r.by_tier.get("high", M.ZERO)),
                help="Spent on needs (by their tier the day you bought them)")
    if r.estimated:
        m[3].metric("Estimates vs actual", M.fmt(r.actual_vs), delta=f"expected {M.fmt(r.estimated)}",
                    delta_color="off")
    else:
        m[3].metric("Estimates vs actual", "-", help="Check off planned purchases that had a price to see this")
    if not r.lines:
        st.caption("Nothing bought or due in this period yet.")
        return
    table = []
    for ln in r.lines:
        table.append({"Category": cats.get(ln.category, ln.category), "Spent": M.fmt(ln.spent), "Bought": ln.bought,
                      "Share": f"{(ln.spent * 100 / r.spent):.0f}%" if r.spent else "-",
                      "Budget": "-" if ln.budget is None else (M.fmt(ln.budget) + (" ⚠️ over" if ln.spent > ln.budget else "")),
                      "Coming up": M.fmt(ln.coming) + (f" + {ln.unpriced} no price" if ln.unpriced else "")})
    st.dataframe(table, hide_index=True, width="stretch")
    spend_charts(r, cats)
    st.markdown("**By tier:** " + " · ".join(f"{TR.LABEL[t_]} {M.fmt(r.by_tier.get(t_, M.ZERO))}" for t_ in TR.TIERS))
    if r.bought:
        with st.expander(f"What you bought ({len(r.bought)})"):
            for x in r.bought:
                st.markdown(f"{x.paid_on:%a %b %d} · **{x.title}** · {M.fmt(x.paid)} · {cats.get(x.category, x.category)}"
                            + ("" if x.planned else " · not on the list"))


# Categorical slots in fixed order (validated for colorblind separation); the 8th place is always "Other".
CHART_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
OTHER_COLOR = "#9c9c9c"


def spend_charts(r, cats: dict) -> None:
    """Where the money went, two ways: a column per category (how much) and a donut (what share).
    Display only - the exact decimal totals are in the table above. Biggest seven categories, then Other."""
    import altair as alt
    spent = sorted([ln for ln in r.lines if ln.spent], key=lambda ln: -ln.spent)
    if not spent:
        return
    top, rest = spent[:7], spent[7:]
    rows = [{"Category": cats.get(ln.category, ln.category), "Spent": float(ln.spent), "Amount": M.fmt(ln.spent),
             "Share": f"{ln.spent * 100 / r.spent:.0f}%", "Color": CHART_COLORS[i]} for i, ln in enumerate(top)]
    if rest:
        other = sum((ln.spent for ln in rest), M.ZERO)
        rows.append({"Category": f"Other ({len(rest)})", "Spent": float(other), "Amount": M.fmt(other),
                     "Share": f"{other * 100 / r.spent:.0f}%", "Color": OTHER_COLOR})
    for row in rows:
        row["Label"] = f"{row['Amount']} · {row['Share']}"
    order = [row["Category"] for row in rows]
    color = alt.Color("Category:N", sort=order, legend=None,
                      scale=alt.Scale(domain=order, range=[row["Color"] for row in rows]))
    tip = [alt.Tooltip("Category:N"), alt.Tooltip("Amount:N", title="Spent"), alt.Tooltip("Share:N")]
    data = alt.Data(values=rows)
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("**How much, by category**")
        base = alt.Chart(data).encode(
            x=alt.X("Category:N", sort=order, title=None, axis=alt.Axis(labelAngle=-30, labelLimit=140)),
            y=alt.Y("Spent:Q", title=None, axis=alt.Axis(format="$,.0f", grid=True, gridOpacity=0.3)))
        bars = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=34).encode(color=color, tooltip=tip)
        text = base.mark_text(dy=-8, fontSize=12, color="#191919").encode(text="Label:N")
        st.altair_chart((bars + text).properties(height=320), width="stretch")
    with c2:
        st.markdown("**What share, by category**")
        ring = alt.Chart(data).mark_arc(innerRadius=60, outerRadius=115, stroke="#ffffff", strokeWidth=2).encode(
            theta=alt.Theta("Spent:Q", stack=True), color=color, order=alt.Order("Spent:Q", sort="descending"),
            tooltip=tip)
        middle = alt.Chart(alt.Data(values=[{"t": M.fmt(r.spent)}])).mark_text(fontSize=18, fontWeight="bold",
                                                                                  color="#191919").encode(text="t:N")
        st.altair_chart((ring + middle).properties(height=260), width="stretch")
        # the legend doubles as the labels: colour swatch, name, amount and percentage
        for row in rows:
            st.markdown(f"<span style='color:{row['Color']}'>■</span> {row['Category']} · **{row['Amount']}** · "
                        f"{row['Share']}", unsafe_allow_html=True)


def buy_budgets(cats: dict) -> None:
    st.caption("A monthly budget per category (optional). Quarter and year use 3× and 12×. A category with no "
               "budget is tracked, never judged.")
    cur = PU.budgets(s)
    for k_ in cats:
        a, b = st.columns([3, 2])
        a.markdown(cats[k_])
        b.text_input("Monthly budget ($)", value="" if k_ not in cur else f"{cur[k_]}", key=f"blb_{k_}",
                     label_visibility="collapsed", placeholder="no budget",
                     on_change=act, args=(lambda s, k_=k_: PU.set_budget(s, k_, val(f"blb_{k_}")), "Budget saved"))


def page_buy_list() -> None:
    st.title("🛒 Buy list")
    st.caption("Everything you plan to buy, tiered by what happens if you don't. Check it off when you buy it, at "
               "what it really cost, and see where your money goes by day, week, month, quarter and year. "
               "Purchases are tasks, so they show up in Build my week (on payday) and in your calendar.")
    cats = PU.categories(s)
    rows = PU.rows(s, day)
    known, gap = PUE.open_total(rows)
    month = PU.report(s, "month", day, day)
    soon = [x for x in rows if x.status == "open" and x.due and day <= x.due <= day + dt.timedelta(days=7)]
    m = st.columns(4)
    m[0].metric("Still to buy", M.fmt(known), help=f"{gap} item(s) with no price aren't in this total" if gap else None)
    m[1].metric("Due in 7 days", M.fmt(sum((x.price for x in soon if x.price is not None), M.ZERO)),
                help=f"{len(soon)} item(s)")
    m[2].metric("Spent this month", M.fmt(month.spent))
    m[3].metric("Open needs", sum(1 for x in rows if x.status == "open" and x.tier in PUE.NEEDS),
                help="Critical + High purchases still open")
    fl = PU.flags(s, day)
    if fl:
        with st.container(border=True):
            st.markdown("**🛰️ Monitoring**")
            for f in fl:
                {"red": st.error, "amber": st.warning}.get(f.level, st.info)(f.text)
    tab_list, tab_spend, tab_add, tab_set = st.tabs(["🛒 To buy", "📊 Where the money went", "➕ Add", "⚙️ Budgets & calendar"])
    with tab_list:
        board = PU.open_list(s, day)
        if not any(board.values()):
            st.caption("Nothing on the list. Add what you need to buy - taxes, contacts, gear - under ➕ Add.")
        for tier in TR.TIERS:
            items = board.get(tier, [])
            if not items:
                continue
            total = sum((p.price for p, _ in items if p.price is not None), M.ZERO)
            st.markdown(f"#### {TR.LABEL[tier]} · {len(items)} · {M.fmt(total)}")
            for p, r in items:
                with st.container(border=True):
                    buy_item(p, r, cats)
        closed = [x for x in rows if x.status != "open"]
        if closed and st.toggle(f"Show bought & dropped ({len(closed)})", key="bl_closed"):
            for x in sorted(closed, key=lambda x: (x.paid_on or dt.date.min), reverse=True)[:50]:
                with st.expander(("✅ " if x.status == "bought" else "— ") + x.title
                                 + (f" · {M.fmt(x.paid)} on {x.paid_on:%b %d}" if x.status == "bought" else " · dropped")
                                 + f" · {cats.get(x.category, x.category)}"):
                    st.text_input("Mistake? Why", key=f"blu_{x.key}")
                    st.button("Put it back on the list", key=f"blu_ok_{x.key}", on_click=act,
                              args=(lambda s, i=x.key: PU.undo(s, i, val(f"blu_{i}", ""), today=day), "Back on the list"))
    with tab_spend:
        buy_spending(cats)
    with tab_add:
        buy_add_form(cats)
    with tab_set:
        buy_budgets(cats)
        st.divider()
        st.download_button("📅 Download the buy list for my calendar (.ics)", PU.export_ics(s, day),
                           file_name="lifeos-buy-list.ics", mime="text/calendar", key="bl_ics",
                           help="Every open purchase with a date, as an all-day event. Import it again any time - "
                                "events update instead of duplicating.")


# ================================================================== Deals (acquisitions)
FLAG_ICON = {"risk": "🔴", "caution": "🟠", "leverage": "💲"}
COND = list(AQ.CONDITIONS)


def _dollars(d) -> str:
    return "unknown" if d is None else f"${d:,.0f}"


def candidate_summary(ev, rank: int | None = None) -> None:
    c = ev.candidate
    head = f"**{'#' + str(rank) + ' · ' if rank else ''}{c.title}**"
    st.markdown(head + (f" :gray[· {c.source}]" if c.source else "") + (f" · [listing]({c.url})" if c.url else ""))
    facts = [f"asking {_dollars(c.asking_price)}"]
    if c.offer:
        facts.append(f"offer {_dollars(c.offer)}")
    facts += [f"{c.engine_hours} hrs" if c.engine_hours is not None else "hours unknown",
              f"title {c.title_status}", f"trailer {c.trailer_included}", c.location or "location unknown"]
    st.caption(" · ".join(facts))
    c1, c2, c3 = st.columns(3)
    c1.metric("Ready to rent", ev.cost.label)
    c2.metric("Gates passed", f"{ev.gates_passed}/7")
    c3.metric("Facts known", f"{ev.facts_known}/{ev.facts_total}")
    for f in ev.flags:
        st.caption(f"{FLAG_ICON[f.level]} {f.text}")
    plan = Q.offer_plan(s, c, day)
    if plan.dealbreakers:
        st.markdown("🚫 **Walk away - don't negotiate.** " + " ".join(plan.dealbreakers))
    elif plan.ready:
        pre = " :gray[(preliminary - before inspection)]" if plan.preliminary else ""
        st.markdown(f"💲 **Offers:** 🔥 great **${plan.great:,.0f}** · 🤝 fair **${plan.fair:,.0f}** · "
                    f"🚫 walk away above **${plan.walk_away:,.0f}**{pre}")
    st.info(f"**Next step:** {ev.next_step}", icon="👉")


def candidate_detail(ev) -> None:
    c = ev.candidate
    k = f"cd{c.id}"
    t1, t2, tn, t3, t4 = st.tabs(["Facts & costs", "🔧 Inspection", "💲 Negotiate", "Gates & decision", "History"])
    with t1, st.form(f"cf{k}"):
        r = st.columns(3)
        r[0].text_input("Listing name", value=c.title, key=f"c_t{k}")
        r[1].text_input("Source", value=c.source, key=f"c_src{k}")
        r[2].text_input("Link", value=c.url, key=f"c_url{k}")
        r = st.columns(4)
        r[0].text_input("Make", value=c.manufacturer, key=f"c_mk{k}")
        r[1].text_input("Model", value=c.model, key=f"c_md{k}")
        r[2].number_input("Year (0 = unknown)", 0, 2100, value=c.year or 0, key=f"c_y{k}")
        r[3].number_input("Engine hours (0 = unknown)", 0, 5000, value=c.engine_hours or 0, key=f"c_h{k}")
        r = st.columns(4)
        r[0].text_input("Asking price", value=str(c.asking_price or ""), key=f"c_p{k}")
        r[1].text_input("Your offer", value=str(c.offer or ""), key=f"c_o{k}")
        r[2].text_input("Agreed price", value=str(c.agreed_price or ""), key=f"c_ag{k}")
        r[3].text_input("Location", value=c.location, key=f"c_l{k}")
        r = st.columns(5)
        r[0].selectbox("Hull", COND, index=COND.index(c.hull_condition), key=f"c_hu{k}")
        r[1].selectbox("Mechanical (as stated)", COND, index=COND.index(c.mechanical_condition), key=f"c_me{k}")
        r[2].selectbox("Title", list(AQ.TITLE_STATUSES), index=AQ.TITLE_STATUSES.index(c.title_status), key=f"c_ti{k}")
        r[3].selectbox("Trailer", list(AQ.YES_NO), index=AQ.YES_NO.index(c.trailer_included), key=f"c_tr{k}")
        r[4].selectbox("Suits rentals", list(AQ.YES_NO), index=AQ.YES_NO.index(c.rental_suitable), key=f"c_rs{k}")
        st.checkbox("Title verified in person (name matches seller's ID, HIN matches hull)", value=c.title_verified,
                    key=f"c_tv{k}")
        r = st.columns(3)
        r[0].text_input("Estimated repairs", value=str(c.est_repairs if c.est_repairs is not None else ""), key=f"c_rp{k}",
                        help="Leave blank if unknown - enter 0 if you know there are none.")
        r[1].text_input("Transport", value=str(c.transport_cost if c.transport_cost is not None else ""), key=f"c_tc{k}")
        r[2].text_input("Prep (registration, gear, rental-ready)", value=str(c.prep_cost if c.prep_cost is not None else ""),
                        key=f"c_pc{k}")
        r = st.columns(2)
        r[0].text_input("What similar units really sell for (your research, optional)",
                        value=str(c.market_value if c.market_value is not None else ""), key=f"c_mv{k}")
        r[1].checkbox("I can pay cash and pick it up quickly", value=c.cash_ready, key=f"c_cash{k}")
        st.text_area("What the seller said (word for word helps)", value=c.seller_statements, key=f"c_ss{k}", height=70)
        st.text_input("Why it does / doesn't suit rentals", value=c.rental_note, key=f"c_rn{k}")
        st.form_submit_button("Save facts", type="primary", on_click=act, args=(lambda s, i=c.id: Q.update_candidate(
            s, i, today=day, title=val(f"c_t{k}"), source=val(f"c_src{k}", ""), url=val(f"c_url{k}", ""),
            manufacturer=val(f"c_mk{k}", ""), model=val(f"c_md{k}", ""), year=val(f"c_y{k}") or None,
            engine_hours=val(f"c_h{k}") or None, asking_price=val(f"c_p{k}", ""), offer=val(f"c_o{k}", ""),
            agreed_price=val(f"c_ag{k}", ""), location=val(f"c_l{k}", ""), hull_condition=val(f"c_hu{k}"),
            mechanical_condition=val(f"c_me{k}"), title_status=val(f"c_ti{k}"), trailer_included=val(f"c_tr{k}"),
            rental_suitable=val(f"c_rs{k}"), title_verified=val(f"c_tv{k}"), est_repairs=val(f"c_rp{k}", ""),
            transport_cost=val(f"c_tc{k}", ""), prep_cost=val(f"c_pc{k}", ""), seller_statements=val(f"c_ss{k}", ""),
            market_value=val(f"c_mv{k}", ""), cash_ready=val(f"c_cash{k}", False),
            rental_note=val(f"c_rn{k}", "")), "Facts saved"))
    with t2:
        st.caption(f"Pre-purchase protocol: **{AQ.inspection_state(c).replace('_', ' ')}**. ⭐ items must pass. "
                   "For anything that fails, add a fix-cost estimate - it feeds the offer. Mark 🚫 if it's a deal-breaker.")
        labels = {"": "—", "pass": "✅ pass", "fail": "🔧 fail - fixable", "dealbreaker": "🚫 walk away", "na": "n/a"}
        section = None
        for key, sec, text, crit in AQ.PROTOCOL:
            if sec != section:
                section = sec
                st.markdown(f"**{sec}**")
            cur = (c.inspection or {}).get(key, {})
            r = st.columns([3.6, 1.6, 1, 1.8])
            r[0].markdown(f"{'⭐ ' if crit else ''}{text}")
            opts = ["", "pass", "fail", "dealbreaker"] + ([] if crit else ["na"])
            r[1].selectbox("Result", opts, index=opts.index(cur.get("result", "")) if cur.get("result", "") in opts else 0,
                           key=f"in{k}{key}", label_visibility="collapsed", format_func=labels.get)
            r[2].text_input("Fix cost", value=cur.get("cost", ""), key=f"inc{k}{key}", label_visibility="collapsed",
                            placeholder="$ fix")
            r[3].text_input("Note", value=cur.get("note", ""), key=f"inn{k}{key}", label_visibility="collapsed",
                            placeholder="readings / notes")

        def _save_inspection(s, cid=c.id, prev=dict(c.inspection or {})):
            for key, _, _, _ in AQ.PROTOCOL:
                res, note, cost = val(f"in{k}{key}", ""), val(f"inn{k}{key}", ""), val(f"inc{k}{key}", "")
                old = prev.get(key, {})
                if (res, note, cost) != (old.get("result", ""), old.get("note", ""), old.get("cost", "")):
                    Q.set_inspection(s, cid, key, res, note, cost if res == "fail" else None)
        st.button("Save inspection", key=f"insv{k}", type="primary", on_click=act, args=(_save_inspection,
                                                                                         "Inspection saved"))
    with tn:
        negotiate_tab(c, k)
    with t3:
        for g in ev.gates:
            st.markdown(f"{'✅' if g.passed else '⬜'} **{g.name}** :gray[· {g.detail}]")
        funds = [f for f in M.funds_in(s, "business") + M.funds_in(s, "reserves") if f.kind == "save"]
        opts = [None] + [f.id for f in funds]
        r = st.columns([3, 1])
        r[0].selectbox("Paid from fund", opts, index=opts.index(c.funding_fund_id) if c.funding_fund_id in opts else 0,
                       key=f"cfund{k}", format_func=lambda i: "- choose -" if i is None else next(
                           f"{M.SPACES[f.space].split(' ')[0]} {f.name} ({M.fmt(M.balance(f))})" for f in funds if f.id == i))
        r[1].button("Set fund", key=f"cfb{k}", on_click=act, args=(lambda s, i=c.id: Q.set_funding(
            s, i, val(f"cfund{k}")), "Fund set"))
        if not M.funds_in(s, "business"):
            st.caption("Tip: add a **Ski purchases** fund on **💰 Money → 💼 Business** so buying never touches reserves.")
        if c.stage != "approved":
            st.text_input("Override reason (only if approving with gates still open)", key=f"cov{k}")
            st.button("Approve purchase", key=f"cap{k}", type="primary", on_click=act, args=(lambda s, i=c.id: Q.approve(
                s, i, day, override_reason=val(f"cov{k}", "")), "Approved ✅"))
        else:
            r = st.columns([1.5, 3, 1.3])
            r[0].text_input("Price paid", key=f"cbp{k}", placeholder="$")
            r[1].text_input("Note", key=f"cbn{k}", placeholder="e.g. Cash, picked up Sat, trailer included")
            r[2].button("Mark bought 🛥️", key=f"cbb{k}", type="primary", on_click=act, args=(lambda s, i=c.id: Q.mark_bought(
                s, i, val(f"cbp{k}", ""), day, val(f"cbn{k}", "")), "Welcome to the fleet 🛥️"))
        st.divider()
        r = st.columns([1.5, 3, 1])
        r[0].selectbox("Move to", ["contacted", "inspecting", "negotiating", "passed"], key=f"cst{k}")
        r[1].text_input("Reason (required to pass)", key=f"csr{k}")
        r[2].button("Update", key=f"csb{k}", on_click=act, args=(lambda s, i=c.id: Q.set_stage(
            s, i, val(f"cst{k}"), val(f"csr{k}", "")), "Stage updated"))
    with t4:
        st.caption(f"First seen {c.first_seen:%b} {c.first_seen.day} · last verified "
                   f"{c.last_verified:%b} {c.last_verified.day}" if c.last_verified else f"First seen {c.first_seen}")
        if c.price_history:
            st.dataframe([{"day": p.day, "price": f"${p.price:,.0f}", "note": p.note} for p in c.price_history],
                         hide_index=True, use_container_width=True)


def negotiate_tab(c, k: str) -> None:
    plan = Q.offer_plan(s, c, day)
    from lifeos.engines.negotiation import talk_track
    if plan.dealbreakers:
        st.error("🚫 **Walk away - don't negotiate.**  \n" + "  \n".join(f"• {d}" for d in plan.dealbreakers))
    elif plan.incomplete:
        st.warning("To work out your offers, first:  \n" + "  \n".join(f"• {d}" for d in plan.incomplete))
    elif plan.walk_away is not None and plan.great is None:
        st.warning("  \n".join(plan.notes))
    else:
        if plan.preliminary:
            st.info("**Preliminary numbers** - the inspection isn't done yet. Use them to decide if it's worth a "
                    "visit, but don't commit to a price until you've checked it in person.", icon="🔎")
        m = st.columns(3)
        m[0].metric("🔥 Great offer", f"${plan.great:,.0f}", help="Your opening number.")
        m[1].metric("🤝 Fair offer", f"${plan.fair:,.0f}", help="Where you'd like to land.")
        m[2].metric("🚫 Walk-away", f"${plan.walk_away:,.0f}", help="The most you'll pay. Don't say this out loud.")
        for n in plan.notes:
            st.caption(f"ℹ️ {n}")
        with st.expander("How these numbers were worked out"):
            st.markdown(f"**Starting point:** ${plan.reference:,.0f} - {plan.reference_basis}.")
            if plan.deductions:
                st.markdown("**Minus fixes from your inspection:**  \n" +
                            "  \n".join(f"• {t}: −${d:,.0f}" for t, d in plan.deductions))
            st.markdown(f"**What it's worth to you:** ${plan.value_to_you:,.0f}")
            st.markdown("**Walk-away = the lowest of:**  \n" +
                        "  \n".join(f"• {label}: ${v:,.0f}" for label, v in plan.caps))
            sig = "  \n".join(f"• {label}: +{pct * 100:.0f}%" for label, pct in plan.signals) or "• none"
            st.markdown(f"**Negotiating margin:** {plan.margin * 100:.0f}% (8% base + leverage, max 20%)  \n{sig}")
            st.caption("Great offer = walk-away minus the full margin · fair offer = minus half · rounded down to $25.")
        script = talk_track(c, plan)
        st.markdown("**What to say**")
        st.text_area("Talk track", value=script, key=f"tt{k}", height=230, label_visibility="collapsed")
        st.button("📨 Use as tomorrow's ask", key=f"ask{k}", on_click=act, args=(lambda s, i=c.id: DC_set_ask(
            s, c, plan, val(f"tt{k}", script)), "Saved as tomorrow's ask - it's on Today's evening check"))
    st.divider()
    st.markdown("**Offer log**")
    for e in Q.negotiation_log(s, c):
        st.caption(f"{e.at:%b %d}: {e.from_value} → {e.to_value}" + (f" · {e.reason}" if e.reason else ""))
    r = st.columns([1.2, 1.4, 1.2, 2.4, 1])
    r[0].text_input("Offered", key=f"of{k}", placeholder="$")
    r[1].selectbox("Their answer", list(Q.RESPONSES), key=f"or{k}",
                   format_func=lambda x: {"accepted": "✅ accepted", "countered": "↩️ countered", "declined": "✗ declined",
                                          "no_reply": "… no reply"}[x])
    r[2].text_input("Counter", key=f"oc{k}", placeholder="$")
    r[3].text_input("Note", key=f"on{k}", placeholder="what they said")
    r[4].button("Record", key=f"orb{k}", on_click=act, args=(lambda s, i=c.id: Q.record_offer(
        s, i, val(f"of{k}", ""), val(f"or{k}"), val(f"oc{k}", ""), val(f"on{k}", "")), "Offer recorded"))


def DC_set_ask(s_, c, plan, script: str):
    return D.set_ask(s_, for_date=day + dt.timedelta(days=1), today=day, who=f"Seller · {c.title}", area="price",
                     what=f"${plan.great:,.0f} (fallback ${plan.fair:,.0f}; walk away above ${plan.walk_away:,.0f})",
                     script=script)


def page_deals() -> None:
    st.title("🛥️ Deals")
    page_principle("business")
    st.caption("Find, check and compare used equipment before you buy. Facts you don't know stay unknown, and a "
               "seller saying 'it runs' is never treated as proof.")
    cfg = Q.settings(s)
    owned = Q.fleet(s)
    evs = Q.ranked(s, day)
    c = st.columns(4)
    c[0].metric("Fleet", f"{len(owned)}/{cfg['fleet_target']}" if cfg["fleet_target"] else str(len(owned)))
    c[1].metric("Candidates", len(evs))
    c[2].metric("Ready to approve", sum(1 for e in evs if e.ready_for_approval and e.candidate.stage != "approved"))
    c[3].metric("Price ceiling", _dollars(cfg["max_price"]) if cfg["max_price"] else "not set")
    with st.expander("⚙️ Deal settings", expanded=cfg["max_price"] is None):
        st.caption("Stored only in your local database.")
        r = st.columns(3)
        r[0].text_input("Max purchase price per unit", value=str(cfg["max_price"] or ""), key="dq_max", placeholder="$")
        r[1].number_input("Fleet target", 0, 100, value=cfg["fleet_target"] or 0, key="dq_fleet")
        r[2].number_input("'High hours' warning above", 0, 5000, value=cfg["high_hours"], key="dq_hours")
        st.button("Save settings", key="dq_save", on_click=act, args=(lambda s: Q.save_settings(
            s, max_price=val("dq_max", ""), fleet_target=val("dq_fleet") or None, high_hours=val("dq_hours")), "Saved"))
    SS.setdefault("dq_view", "Best candidates")
    view = st.segmented_control("View", ["Best candidates", "Compare", "Fleet", "Passed"], key="dq_view",
                                label_visibility="collapsed") or "Best candidates"
    if view == "Best candidates":
        if not evs:
            st.caption("No candidates yet - add a listing below.")
        for i, ev in enumerate(evs, 1):
            with st.container(border=True):
                candidate_summary(ev, i)
                with st.expander("Open"):
                    candidate_detail(ev)
    elif view == "Compare":
        if evs:
            st.dataframe([{
                "rank": i, "listing": e.candidate.title, "stage": e.candidate.stage,
                "price": _dollars(AQ.working_price(e.candidate)), "year": str(e.candidate.year or "?"),
                "hours": str(e.candidate.engine_hours) if e.candidate.engine_hours is not None else "?",
                "ready to rent": e.cost.label, "gates": f"{e.gates_passed}/7",
                "risks": sum(f.level == "risk" for f in e.flags), "cautions": sum(f.level == "caution" for f in e.flags),
                "facts known": f"{e.facts_known}/{e.facts_total}", "next step": e.next_step,
            } for i, e in enumerate(evs, 1)], hide_index=True, use_container_width=True)
            st.caption("Ranked by red-flag risks first (fewest wins), then gates passed, then lowest ready-to-rent cost.")
        else:
            st.caption("Nothing to compare yet.")
    elif view == "Fleet":
        for u in owned:
            paid = f" · paid {_dollars(u.agreed_price)}" if u.agreed_price else ""
            st.markdown(f"🛥️ **{u.title}**{paid}")
        if not owned:
            st.caption("No units recorded - add the skis you already own so the count is right.")
        with st.form("own_add", clear_on_submit=True):
            r = st.columns([3, 1])
            r[0].text_input("Ski you already own", key="own_t", placeholder="e.g. 2017 Yamaha VX - unit 1")
            r[1].form_submit_button("Add to fleet", on_click=act, args=(lambda s: Q.add_owned(
                s, title=val("own_t", ""), today=day), "Added to fleet"))
    else:
        from lifeos.models import AcquisitionCandidate as _AC
        passed = list(s.scalars(select(_AC).where(_AC.stage == "passed")))
        for p_ in passed:
            st.markdown(f"— {p_.title} :gray[· asking {_dollars(p_.asking_price)}]")
        if not passed:
            st.caption("Nothing passed on yet.")
    with st.expander("➕ Add a listing"):
        with st.form("cand_add", clear_on_submit=True):
            r = st.columns([3, 1.2, 1.2])
            r[0].text_input("Listing", key="na_t", placeholder="e.g. 2019 Yamaha VX Cruiser - Kingston")
            r[1].text_input("Asking price", key="na_p", placeholder="$")
            r[2].text_input("Source", key="na_s", placeholder="Marketplace")
            r = st.columns([3, 1, 1])
            r[0].text_input("Link", key="na_u")
            r[1].text_input("Model", key="na_m", placeholder="VX Cruiser")
            r[2].number_input("Year (0 = unknown)", 0, 2100, value=0, key="na_y")
            st.text_area("What the seller said", key="na_ss", height=60)
            st.form_submit_button("Add listing", type="primary", on_click=act, args=(lambda s: Q.add_candidate(
                s, today=day, title=val("na_t", ""), asking_price=val("na_p", ""), source=val("na_s", ""),
                url=val("na_u", ""), model=val("na_m", ""), year=val("na_y") or None,
                seller_statements=val("na_ss", "")), "Listing added"))


# ================================================================== University
SRC_ICON = {"paper": "📄", "book": "📕", "guide": "🧭", "course": "🎬", "standard": "📐"}
LEVEL_TEXT = {"none": "not started", "introduced": "introduced", "practiced": "practiced", "recalled": "recalled",
              "applied": "applied", "mastered": "mastered"}


def source_line(key: str, checked: set, k: str) -> None:
    sr = UNI.source(key)
    cite = sr["title"]
    if sr.get("authors"):
        cite = f"{sr['authors']}{' (' + str(sr['year']) + ')' if sr.get('year') else ''}. *{sr['title']}*"
    if sr.get("venue"):
        cite += f". {sr['venue']}"
    link = f" · [open]({sr['url']})" if sr.get("url") else (" · find it on Google Scholar" if sr["type"] == "paper" else "")
    r = st.columns([0.9, 0.1])
    r[0].markdown(f"{SRC_ICON.get(sr['type'], '•')} {cite}{link}  \n:gray[{sr['level']} · {sr['why']}]")
    if key in checked:
        r[1].caption("✔ checked")
    else:
        r[1].button("✔", key=f"chk{k}{key}", help="I opened it and it's what it says", on_click=act,
                    args=(lambda s, kk=key: UNI.check_source(s, kk, day), "Marked as checked"))


def unit_panel(u: dict, checked: set) -> None:
    key = u["key"]
    k = key.replace("-", "")
    lvl = UNI.unit_level(s, key)
    prog = s.get(UnitProgressModel, key)
    if not prog or not prog.started_on:
        st.button("Start this unit", key=f"us{k}", type="primary", on_click=act, args=(
            lambda s: UNI.start_unit(s, key, day), "Unit started - its flashcards join your reviews"))
    t1, t2, t3, t4, t5, t6 = st.tabs(["📖 Learn", "🧠 Recall", "✅ Test", "🔨 Apply", "🃏 Cards", "📝 Notes"])
    with t1:
        st.markdown("**You'll be able to:**  \n" + "  \n".join(f"• {o}" for o in u["objectives"]))
        st.markdown(u["learn"])
        st.markdown("**Sources**")
        for sk in u["sources"]:
            source_line(sk, checked, k)
    with t2:
        st.caption("Close the sources. Write everything you remember in your own words - then check it against the key points.")
        st.text_area("What I remember", value=prog.recall_text if prog else "", key=f"rc{k}", height=120)
        st.markdown("**Key points - tick the ones you actually got:**")
        for i, kp in enumerate(u["key_points"]):
            st.checkbox(kp, value=bool(prog and kp in (prog.recall_hits or [])), key=f"rk{k}{i}")
        st.button("Save recall", key=f"rcs{k}", on_click=act, args=(lambda s: UNI.save_recall(
            s, key, val(f"rc{k}", ""), [kp for i, kp in enumerate(u["key_points"]) if val(f"rk{k}{i}")], day),
            "Recall saved"))
        if prog and prog.recall_on:
            st.caption(f"Last recall {prog.recall_on:%b %d}: {len(prog.recall_hits or [])}/{len(u['key_points'])} key points.")
    with t3:
        for qi, q in enumerate(u.get("quiz", [])):
            st.markdown(f"**Q{qi + 1}.** {q['q']}")
            if q.get("type") == "short":
                st.text_area("Your answer", key=f"qa{k}{qi}", height=80, label_visibility="collapsed")
                with st.expander("Check against the key points"):
                    for j, kp in enumerate(q["key_points"]):
                        st.checkbox(kp, key=f"qk{k}{qi}{j}")
                st.button("Submit", key=f"qs{k}{qi}", on_click=act, args=(lambda s, qi=qi, q=q: UNI.answer_quiz(
                    s, key, qi, day, text=val(f"qa{k}{qi}", ""),
                    hits=[kp for j, kp in enumerate(q["key_points"]) if val(f"qk{k}{qi}{j}")]), "Answer recorded"))
            else:
                st.radio("Answer", list(range(len(q["choices"]))), key=f"qr{k}{qi}", index=None,
                         format_func=lambda i, q=q: q["choices"][i], label_visibility="collapsed")
                st.button("Submit", key=f"qs{k}{qi}", on_click=quiz_submit, args=(key, qi, q, f"qr{k}{qi}"))
            fb = SS.get(f"fb{key}{qi}")
            if fb:
                (st.success if fb[0] else st.error)(fb[1])
    with t4:
        st.markdown(f"**Assignment:** {u['apply']}")
        st.markdown(f"**Done when:** {u.get('deliverable', '')}")
        if u.get("control"):
            st.caption(f"🛡️ Control it builds: {u['control']}")
        st.text_area("Evidence - what you did and where the proof is", value=prog.evidence if prog else "",
                     key=f"ev{k}", height=90)
        if u["mode"] == "studio":
            st.checkbox("It runs - tests pass / I used it for real", value=bool(prog and prog.evidence_runs), key=f"evr{k}")
        st.button("Save evidence", key=f"evs{k}", type="primary", on_click=act, args=(lambda s: UNI.save_evidence(
            s, key, val(f"ev{k}", ""), bool(val(f"evr{k}", u["mode"] != "studio")), day), "Evidence saved"))
    with t5:
        for c in UNI.cards_for(key):
            st.markdown(f"**{c['term']}** {'🔤' if c['kind'] == 'acronym' else ''} — {c['definition']}")
    with t6:
        st.text_area("Today's note on this unit", key=f"un{k}", height=90, label_visibility="collapsed",
                     placeholder="What clicked, what confused you, where you'd use it. #tags work.")
        st.button("Save note", key=f"uns{k}", on_click=act, args=(lambda s: NT.add_note(
            s, day, val(f"un{k}", ""), unit_key=key), "Note saved"))
        for n in NT.find(s, unit_keys=[key]):
            note_card(n, f"u{k}")


def note_label(n) -> str:
    bits = [f"{n.day:%a %b} {n.day.day}"]
    if n.unit_key:
        bits.append(f"{n.unit_key} · {UNI.unit(n.unit_key)['title'][:48]}")
    elif n.course_code:
        bits.append(n.course_code)
    if n.role_id:
        r = s.get(JB.JobRole, n.role_id)
        if r:
            bits.append(f"💼 {r.title} @ {r.company}")
    return " · ".join(bits)


def note_card(n, prefix: str) -> None:
    """One note, with edit and delete tucked into a popover."""
    with st.container(border=True):
        head = st.columns([6, 1])
        head[0].caption(note_label(n) + (" · " + " ".join(f"`#{x}`" for x in n.tags) if n.tags else ""))
        if n.title:
            head[0].markdown(f"**{n.title}**")
        head[0].markdown(n.body)
        with head[1].popover("✏️", use_container_width=True):
            st.text_area("Edit", value=n.body, key=f"ne{prefix}{n.id}", height=140)
            st.button("Save", key=f"nes{prefix}{n.id}", on_click=act, args=(
                lambda s, i=n.id: NT.edit_note(s, i, val(f"ne{prefix}{i}", "")), "Note updated"))
            st.button("Delete", key=f"ned{prefix}{n.id}", on_click=act, args=(
                lambda s, i=n.id: NT.delete_note(s, i), "Note deleted"))


def notes_view() -> None:
    """The University journal: today's notes first, then everything, searchable."""
    c = st.columns([3, 1])
    with c[0]:
        st.markdown(f"**📝 Notes for {day:%A, %b} {day.day}**")
        st.text_input("Title (optional)", key="nt_title", placeholder="e.g. DPA sub-processor terms")
        st.text_area("Notes", key="nt_body", height=160, label_visibility="collapsed",
                     placeholder="What you learned today, in your own words. Questions, examples, where you'd use it. "
                                 "#tags make it findable.")
        active = UNI.active_courses(day)
        cc = st.columns(3)
        course = cc[0].selectbox("Course", [None] + [co["code"] for co in UNI.courses()], key="nt_course",
                                 index=None, placeholder="Course (optional)",
                                 format_func=lambda x: "-" if x is None else f"{x} · {UNI.course(x)['title']}")
        units = UNI.units(course) if course else []
        cc[1].selectbox("Unit", [None] + [u["key"] for u in units], key="nt_unit", index=None,
                        placeholder="Unit (optional)", disabled=not units,
                        format_func=lambda x: "-" if x is None else f"{x} · {UNI.unit(x)['title'][:40]}")
        open_roles = JB.roles(s)
        cc[2].selectbox("Useful for a role", [None] + [r.id for r in open_roles], key="nt_role", index=None,
                        placeholder="Job role (optional)",
                        format_func=lambda i: "-" if i is None else next(f"💼 {r.title} @ {r.company}"
                                                                         for r in open_roles if r.id == i))
        st.button("Save note", type="primary", key="nt_save", on_click=act, args=(lambda s: NT.add_note(
            s, day, val("nt_body", ""), title=val("nt_title", ""), course_code=val("nt_course"),
            unit_key=val("nt_unit"), role_id=val("nt_role")), "Note saved"))
        if active and not course:
            st.caption("Tip: pick the course and unit - the note then shows up inside that unit too, and on any job "
                       "role linked to it.")
    with c[1]:
        st.metric("Days in a row", NT.streak(s, day))
        st.metric("Notes today", len(NT.find(s, day=day)))
        tags = NT.all_tags(s)
        if tags:
            st.caption("Tags: " + " · ".join(f"#{t} ({n})" for t, n in tags[:15]))
    st.divider()
    f = st.columns([2, 1, 1])
    q = f[0].text_input("Search notes", key="nt_q", placeholder="Search notes", label_visibility="collapsed")
    tag = f[1].selectbox("Tag", [None] + [t for t, _ in NT.all_tags(s)], key="nt_tag", index=None,
                         placeholder="Any tag", label_visibility="collapsed")
    only = f[2].selectbox("Course filter", [None] + [co["code"] for co in UNI.courses()], key="nt_fc", index=None,
                          placeholder="Any course", label_visibility="collapsed")
    rows = NT.find(s, query=q or "", tag=tag, course_code=only)
    if not rows:
        st.caption("No notes yet." if not (q or tag or only) else "No notes match.")
    last = None
    for n in rows[:100]:
        if n.day != last:
            st.markdown(f"##### {n.day:%A, %b} {n.day.day}" + (" · today" if n.day == day else ""))
            last = n.day
        note_card(n, "j")


def quiz_submit(unit_key: str, qi: int, q: dict, widget: str) -> None:
    choice = val(widget)
    try:
        with unit_of_work(_factory()) as s_:
            ok = UNI.answer_quiz(s_, unit_key, qi, day, choice=choice)
        SS[f"fb{unit_key}{qi}"] = (ok, ("✅ Correct. " if ok else f"❌ Not quite - answer: {q['choices'][q['answer']]}. ")
                                    + q["why"])
    except Exception as exc:  # validation errors shown inline
        SS[f"fb{unit_key}{qi}"] = (False, str(exc))


def review_session() -> None:
    minutes, low = UNI.review_budget(s, day)
    queue = UNI.due_cards(s, day, minutes, low)
    all_due = len(UNI.due_cards(s, day))
    if not queue:
        st.success("No cards due. Start a unit to add its cards, or come back tomorrow.")
        return
    st.caption(f"{len(queue)} card(s) today (~{max(1, len(queue) * LRN.SECONDS_PER_CARD // 60)} min)"
               + (f" · {all_due - len(queue)} more waiting - tight day, so only the most overdue" if all_due > len(queue) else ""))
    cur = queue[0]
    c = UNI.card(cur.card_key)
    with st.container(border=True):
        st.caption(f"{UNI.course(c['course'])['title']} · box {cur.box} · {'acronym' if c['kind'] == 'acronym' else 'definition'}")
        st.header(c["term"], anchor=False)
        if SS.get("uni_reveal") == cur.card_key:
            st.subheader(c["definition"], anchor=False)
            r = st.columns(2)
            r[0].button("✅ Knew it", key="rv_ok", type="primary", use_container_width=True, on_click=card_answer,
                        args=(cur.card_key, True))
            r[1].button("❌ Missed it", key="rv_no", use_container_width=True, on_click=card_answer,
                        args=(cur.card_key, False))
        else:
            st.caption("Say the answer out loud first.")
            st.button("Show answer", key="rv_show", on_click=lambda ck=cur.card_key: SS.__setitem__("uni_reveal", ck))


def card_answer(card_key: str, correct: bool) -> None:
    act(lambda s_: UNI.review_card(s_, card_key, correct, day), "✓" if correct else "Back to box 0 - see it tomorrow")
    SS.pop("uni_reveal", None)


def page_university() -> None:
    st.title("🎓 The Personal University")
    page_principle("learning")
    sem = UNI.current_semester(day)
    checked = UNI.checked_sources(s)
    minutes, low = UNI.review_budget(s, day)
    due_today = len(UNI.due_cards(s, day, minutes, low))
    c = st.columns(4)
    if sem:
        started = sem["start"] <= day
        c[0].metric(sem["code"], f"{max(0, (sem['end'] - day).days) // 7} wks left" if started else
                    f"starts {sem['start']:%b} {sem['start'].day}")
    c[1].metric("Cards due today", due_today)
    s1 = UNI.active_courses(day)
    reports = [UNI.course_report(s, co["code"], day) for co in s1]
    total_units = sum(len(r.levels) for r in reports)
    c[2].metric("Units applied", f"{sum(r.applied for r in reports)}/{total_units}" if total_units else "-")
    c[3].metric("Units mastered", f"{sum(r.mastered for r in reports)}/{total_units}" if total_units else "-")
    SS.setdefault("uni_view", "This semester")
    view = st.segmented_control("View", ["This semester", "Review", "Notes", "From work", "Catalog", "Library", "History", "Exams",
                                         "Hands-on", "Report card"], key="uni_view", label_visibility="collapsed") \
        or "This semester"
    if view == "This semester":
        if not s1:
            st.caption("No semester planned.")
            return
        if sem:
            st.caption(f"**{sem['name']}** · {sem['start']:%b %d} – {sem['end']:%b %d, %Y} · about {sem['weekly_hours']} "
                       f"hrs/week + {sem['daily_review_minutes']} min of cards a day. Rule of One: a hard skill, a human "
                       "skill, an anchor. Career sprints run alongside, for a set number of weeks.")
        for co, rep in zip(s1, reports):
            dept = next(d for d in UNI.departments() if d["code"] == co["dept"])
            with st.container(border=True):
                st.markdown(f"### {dept['icon']} {co['code']} · {co['title']}")
                if co.get("sprint"):
                    sp = co["sprint"]
                    st.markdown(f":orange-badge[🏁 Career sprint · {sp['start']:%b} {sp['start'].day} – "
                                f"{sp['end']:%b} {sp['end'].day}"
                                + (f" · {max(0, (sp['end'] - day).days)} days left]" if sp["start"] <= day else
                                   f" · starts in {(sp['start'] - day).days} days]"))
                st.caption(f"{co['role']} · {co['kind']} · ~{co['hours']} h/week · {co['outcome']}")
                st.markdown(" ".join(f"{LRN.LEVEL_ICON[lv]}" for lv in rep.levels.values()) +
                            f" :gray[· applied {rep.applied}/{len(rep.levels)} · mastered {rep.mastered}]")
                st.caption("⚪ not started · 🔹 introduced · 🔸 practiced · 🟡 recalled (7+ days later) · 🟢 applied · "
                           "🏅 mastered (applied + reviews 3+ weeks apart)")
                for u in UNI.units(co["code"]):
                    lv = rep.levels[u["key"]]
                    with st.expander(f"{LRN.LEVEL_ICON[lv]} Week{'s' if '-' in str(u['weeks']) else ''} {u['weeks']} · {u['title']} · {LEVEL_TEXT[lv]}"):
                        unit_panel(u, checked)
    elif view == "Review":
        review_session()
    elif view == "Notes":
        notes_view()
    elif view == "From work":
        st.caption("Learning needs from your Ventures - real problems setting your curriculum. Link a unit to start; "
                   "it counts as applied once the unit is tagged on the initiative.")
        needs = VN.all_needs(s)
        if not needs:
            st.caption("No learning needs yet. Add one from a Ventures initiative (🎓 Learning tab).")
        for i, idx, n, stt in needs:
            icon = {"open": "⬜", "learning": "📘", "applied": "✅"}[stt]
            unit = f" → {n['unit']} · {UNI.unit(n['unit'])['title']}" if n.get("unit") else ""
            st.markdown(f"{icon} **{n['need']}**{unit} :gray[· from: {i.title} · {stt}]")
    elif view == "Catalog":
        for d in UNI.departments():
            cs = UNI.courses(dept=d["code"])
            with st.expander(f"{d['icon']} {d['name']} · {len(cs)} course(s)"):
                st.caption(d["outcome"])
                for co in cs:
                    when = (f"semester {co['semester']}" if co.get("semester") else
                            f"career sprint {co['sprint']['start']:%b} {co['sprint']['start'].day} – "
                            f"{co['sprint']['end']:%b} {co['sprint']['end'].day}" if co.get("sprint") else "not scheduled yet")
                    st.markdown(f"**{co['code']} · {co['title']}** :gray[· {co['kind']} · {when}]  \n{co['outcome']}")
                if d["code"] == "HIS":
                    st.caption("History has no limit - open inquiries anytime under **History**.")
    elif view == "Library":
        types = st.multiselect("Type", list(SRC_ICON), default=list(SRC_ICON), format_func=lambda x: f"{SRC_ICON[x]} {x}")
        st.caption("Papers are cited, not linked - find them on Google Scholar or through a library. Tick ✔ once you've "
                   "opened a source and confirmed it's what it says.")
        for sk, sr in UNI.content()["sources"].items():
            if sr["type"] in types:
                source_line(sk, checked, "lib")
        st.divider()
        st.markdown("**📚 Reading log** - three takeaways and one real action per book")
        from lifeos.models import ReadingEntry
        entries = list(s.scalars(select(ReadingEntry).order_by(ReadingEntry.id.desc())))
        for e in entries:
            if e.status == "done":
                st.markdown(f"✅ **{e.title}** :gray[· finished {e.finished_on:%b %d}]  \n" +
                            "  \n".join(f"• {x}" for x in e.takeaways) + f"  \n→ *{e.action}*")
            else:
                with st.expander(f"📖 Reading: {e.title}"):
                    for i in range(3):
                        st.text_input(f"Takeaway {i + 1}", key=f"tk{e.id}{i}")
                    st.text_input("One real action because of it", key=f"ta{e.id}")
                    st.button("Finish", key=f"tf{e.id}", on_click=act, args=(lambda s, i=e.id: UNI.finish_reading(
                        s, i, [val(f"tk{i}{j}", "") for j in range(3)], val(f"ta{i}", ""), day), "Logged 📚"))
        books = [k_ for k_, v in UNI.content()["sources"].items() if v["type"] in ("book", "paper")]
        r = st.columns([2, 2, 1])
        r[0].selectbox("From the library", [None] + books, key="rl_src",
                       format_func=lambda x: "- or type a title -" if x is None else UNI.source(x)["title"])
        r[1].text_input("Title", key="rl_t")
        r[2].button("Start reading", key="rl_b", on_click=act, args=(lambda s: UNI.start_reading(
            s, val("rl_t", ""), day, source_key=val("rl_src")), "Added to your reading log"))
    elif view == "History":
        from lifeos.models import Inquiry
        UNI.ensure_inquiries(s, day)
        s.commit()
        st.caption("No limit. Method: a question → at least two independent sources → your own conclusion → what would "
                   "change your mind.")
        seeds = {q["key"]: q for q in UNI.content()["inquiries"]}
        for i in s.scalars(select(Inquiry).order_by(Inquiry.status, Inquiry.id)):
            icon = "✅" if i.status == "concluded" else "🔎"
            with st.expander(f"{icon} {i.topic}: {i.question}"):
                seed = seeds.get(i.seed_key or "")
                if seed:
                    for sk in seed["sources"]:
                        source_line(sk, checked, f"h{i.id}")
                    if seed.get("note"):
                        st.caption(seed["note"])
                if i.status == "concluded":
                    st.markdown(f"**Sources:** {i.sources_used}  \n**My conclusion:** {i.conclusion}  \n"
                                f"**Would change my mind:** {i.would_change_mind}")
                else:
                    st.text_area("Sources used (one per line)", key=f"hs{i.id}", height=70)
                    st.text_area("My conclusion - my own argument", key=f"hc{i.id}", height=100)
                    st.text_input("What evidence would change my mind?", key=f"hw{i.id}")
                    st.button("Conclude", key=f"hb{i.id}", on_click=act, args=(lambda s, ii=i.id: UNI.conclude_inquiry(
                        s, ii, sources_used=val(f"hs{ii}", ""), conclusion=val(f"hc{ii}", ""),
                        would_change_mind=val(f"hw{ii}", ""), today=day), "Inquiry concluded"))
        with st.form("hadd", clear_on_submit=True):
            r = st.columns([1, 3])
            r[0].text_input("Topic", key="ha_t", placeholder="e.g. Haiti")
            r[1].text_input("Question", key="ha_q", placeholder="e.g. What did the US occupation of 1915-1934 change?")
            st.form_submit_button("Add inquiry", on_click=act, args=(lambda s: UNI.add_inquiry(
                s, val("ha_t", ""), val("ha_q", ""), day), "Inquiry added"))
    elif view == "Exams":
        from lifeos.models import ExamPlan as _EP
        for ex in UNI.exams():
            plan = s.get(_EP, ex["code"])
            hist = UNI.practice_history(s, ex["code"])
            when = (f"test {plan.test_date:%b %d, %Y} · {(plan.test_date - day).days} days" if plan and plan.test_date
                    else f"target {ex['target'] or 'not scheduled'}")
            with st.expander(f"{'⭐' if not ex.get('optional') else '◽'} {ex['name']} · {when}"):
                st.caption(f"{ex['provider']} · {ex['why']} · [official info]({ex['url']})")
                r = st.columns([1.4, 1.4, 1])
                r[0].date_input("Test date", value=(plan.test_date if plan and plan.test_date else day + dt.timedelta(days=120)),
                                key=f"ed{ex['code']}")
                r[1].text_input("Target score", value=plan.target_score if plan else "", key=f"et{ex['code']}")
                r[2].button("Save", key=f"eb{ex['code']}", on_click=act, args=(lambda s, cc=ex["code"]: UNI.set_exam(
                    s, cc, val(f"ed{cc}"), val(f"et{cc}", ""), day), "Exam plan saved"))
                r = st.columns([1, 1, 2, 1])
                r[0].text_input("Practice score", key=f"ps{ex['code']}")
                r[1].text_input("Out of", key=f"pm{ex['code']}")
                r[2].text_input("Note", key=f"pn{ex['code']}", placeholder="which test, weak areas")
                r[3].button("Log", key=f"pb{ex['code']}", on_click=act, args=(lambda s, cc=ex["code"]: UNI.log_practice(
                    s, cc, val(f"ps{cc}", ""), val(f"pm{cc}", ""), day, val(f"pn{cc}", "")), "Practice score logged"))
                if hist:
                    st.dataframe([{"day": h.day, "score": f"{h.score:g}" + (f" / {h.max_score:g}" if h.max_score else ""),
                                   "note": h.note} for h in hist], hide_index=True, use_container_width=True)
    elif view == "Hands-on":
        from lifeos.models import HandsOnRun as _HR
        for key, cl in UNI.content()["checklists"].items():
            runs = list(s.scalars(select(_HR).where(_HR.checklist_key == key)))
            with st.expander(f"🔧 {cl['title']}" + (f" · done {len(runs)}×" if runs else "")):
                st.warning(cl["safety"], icon="⚠️")
                for sk in cl["sources"]:
                    source_line(sk, checked, f"ho{key}")
                for i, step in enumerate(cl["steps"]):
                    st.checkbox(step, key=f"hs{key}{i}")
                st.text_input("Evidence (note / where the before-after photos are)", key=f"he{key}")
                st.button("Log as done", key=f"hl{key}", on_click=act, args=(lambda s, kk=key, n=len(cl["steps"]): UNI.log_hands_on(
                    s, kk, [i for i in range(n) if val(f"hs{kk}{i}")], val(f"he{kk}", ""), day), "Logged 🔧"))
    else:
        st.caption("Grades reflect demonstrated knowledge and real evidence - not hours spent.")
        for co, rep in zip(s1, reports):
            st.markdown(f"**{co['code']} · {co['title']}**")
            r = st.columns(4)
            r[0].metric("Applied", f"{rep.applied}/{len(rep.levels)}")
            r[1].metric("Mastered", f"{rep.mastered}/{len(rep.levels)}")
            r[2].metric("Quiz accuracy", f"{rep.quiz_correct}/{rep.quiz_total}" if rep.quiz_total else "-")
            r[3].metric("Card recall (30 days)", f"{rep.reviews_30d_correct}/{rep.reviews_30d}" if rep.reviews_30d else "-")
            st.caption(" · ".join(f"{LRN.LEVEL_ICON[v]} {UNI.unit(k_)['title'][:38]}" for k_, v in rep.levels.items()))


# ================================================================== Planner
PL_VIEWS = ["Agenda", "Week", "Month", "Weekly review", "Build my week"]


def _pl_anchor() -> dt.date:
    return SS.get("pl_anchor") or day


def _pl_view() -> str:
    return SS.get("pl_view") or "Agenda"


def pl_move(direction: int) -> None:
    a, v = _pl_anchor(), _pl_view()
    SS["pl_anchor"] = P.shift_month(a, direction) if v == "Month" else a + dt.timedelta(days=7 * direction)


def pl_today() -> None:
    SS["pl_anchor"] = day


def pl_open_day(d: dt.date) -> None:
    SS["pl_anchor"], SS["pl_view"] = d, "Agenda"


def go_weekly_review(week: dt.date) -> None:
    SS["ws"], SS["nav_life"], SS["pl_view"], SS["pl_anchor"] = WSE.LIFE, "Planner", "Weekly review", week


def _short(text: str, n: int = 34) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _day_label(d: dt.date) -> tuple[str, str]:
    if d == day:
        return "Today", f"{d:%a %B} {d.day}"
    if d == day + dt.timedelta(days=1):
        return "Tomorrow", f"{d:%a %B} {d.day}"
    if d == day - dt.timedelta(days=1):
        return "Yesterday", f"{d:%a %B} {d.day}"
    return f"{d:%a}", f"{d:%B} {d.day}"


def agenda_day(a) -> None:
    head, sub = _day_label(a.day)
    st.markdown(f"#### {head} &nbsp;:gray[{sub}]")
    if a.empty:
        st.caption("Nothing planned today" if a.day == day else "Nothing planned")
        return
    for b in a.carry_in:
        end = b.end.strftime("%-I:%M %p").replace(":00 ", " ").lower()
        st.markdown(f"{P.KINDS.get(b.kind, '•')} **until {end}** &nbsp; {b.title} :gray[· from last night]")
    for b in a.blocks:
        where = f" · {b.location}" if b.location else ""
        st.markdown(f"{P.KINDS.get(b.kind, '•')} **{b.time_label}** &nbsp; {b.title}:gray[{where}]")
    for dl in a.deadlines:
        st.markdown(f"🎯 **Deadline** &nbsp; {dl.title} :gray[· {TIER_LABELS[dl.tier]}]")
    for tk in a.tasks:
        if tk.protected:  # sleep, shifts: they're commitments, not to-dos
            continue
        done = tk.status == S.COMPLETED
        cols = st.columns([0.05, 0.85, 0.10])
        if done:
            cols[0].markdown("✅")
            cols[1].markdown(f"~~{tk.title}~~ :gray[· P{tk.priority}]")
            continue
        with cols[2].popover("✏️", help="Edit"):
            edit_form(tk, f"ag{a.day}{tk.id}")
        cols[0].button("○", key=f"ag{a.day}{tk.id}", help="Mark done", on_click=act, args=(
            lambda s, i=tk.id: T.transition(s, i, S.COMPLETED, today=day), "Completed ✓"))
        late = " · :red[overdue]" if tk.due_date and tk.due_date < a.day else ""
        due = f" · due {tk.due_date:%b %d}" if tk.due_date and not late else ""
        cols[1].markdown(f"{ICON.get(tk.pillar_code, '')} {tk.title} :gray[· P{tk.priority}{due}]{late}"
                         + (" ↻" if tk.is_recurring else ""))
    extras = []
    if a.routines:
        extras.append("↻ " + " · ".join(a.routines))
    if a.booked_minutes:
        extras.append(f"⏱️ {a.booked_minutes / 60:.1f} h on the calendar")
    if extras:
        st.caption("  \n".join(extras))


def planner_agenda() -> None:
    for a in P.agenda(s, _pl_anchor(), get_settings().planner.agenda_days, today=day):
        agenda_day(a)
        st.divider()


def planner_week() -> None:
    start = P.week_start(_pl_anchor())
    days = P.agenda(s, start, 7, today=day)
    cols = st.columns(7)
    for col, a in zip(cols, days):
        with col:
            mark = "🔵 " if a.day == day else ""
            st.markdown(f"**{mark}{a.day:%a} {a.day.day}**")
            if a.empty:
                st.caption("—")
            for b in a.blocks:
                st.caption(f"{P.KINDS.get(b.kind, '•')} {b.time_label if b.start else ''} {_short(b.title, 22)}")
            for dl in a.deadlines:
                st.caption(f"🎯 {_short(dl.title, 24)}")
            for tk in a.tasks:
                if tk.protected:
                    continue
                box = "✅" if tk.status == S.COMPLETED else ("🔴" if tk.priority == 1 else "○")
                st.caption(f"{box} {_short(tk.title, 24)}")
            if a.routines:
                st.caption(f"↻ {len(a.routines)} routine{'s' if len(a.routines) != 1 else ''}")
            if a.booked_minutes:
                st.caption(f"⏱️ {a.booked_minutes / 60:.1f}h")
            st.button("Open", key=f"wk{a.day}", on_click=pl_open_day, args=(a.day,))

    st.subheader("🗂️ Plan the week")
    pile = P.unscheduled_tasks(s)
    if not pile:
        st.caption("Every open task already has a day. 🙌")
        return
    st.caption("Tasks with no day yet. Give each one a day - planning ahead never counts as a slip.")
    week_days = [d for d in (start + dt.timedelta(days=i) for i in range(7)) if d >= day] or [day]
    for tk in pile[:15]:
        c = st.columns([5, 2, 1])
        due = f" · due {tk.due_date:%b %d}" if tk.due_date else ""
        c[0].markdown(f"{ICON.get(tk.pillar_code, '')} {tk.title} :gray[· P{tk.priority}{due}]")
        default = week_days.index(tk.due_date) if tk.due_date in week_days else 0
        c[1].selectbox("Day", week_days, index=default, key=f"pd{tk.id}", label_visibility="collapsed",
                       format_func=lambda d: f"{d:%a %b} {d.day}")
        c[2].button("Plan", key=f"pb{tk.id}", on_click=act, args=(
            lambda s, i=tk.id: P.plan_task_on(s, i, val(f"pd{i}"), today=day), "Planned"))
    if len(pile) > 15:
        st.caption(f"+ {len(pile) - 15} more in **All tasks**.")


def planner_month() -> None:
    a = _pl_anchor()
    grid = P.month_weeks(a.year, a.month)
    days = {x.day: x for x in P.agenda(s, grid[0][0], len(grid) * 7, today=day)}
    head = st.columns(7)
    for col, name in zip(head, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
        col.markdown(f"**{name}**")
    for week in grid:
        cols = st.columns(7)
        for col, d in zip(cols, week):
            ag = days[d]
            with col, st.container(border=True):
                num = f"{d.day}"
                if d == day:
                    st.markdown(f"**:blue[● {num}]**")
                elif d.month != a.month:
                    st.caption(num)
                else:
                    st.markdown(f"**{num}**")
                lines = ([f"{P.KINDS.get(b.kind, '•')} {_short(b.title, 16)}" for b in ag.blocks]
                         + [f"🎯 {_short(x.title, 16)}" for x in ag.deadlines]
                         + [f"{'✅' if x.status == S.COMPLETED else '○'} {_short(x.title, 16)}" for x in ag.tasks
                            if not x.protected])
                for line in lines[:3]:
                    st.caption(line)
                if len(lines) > 3:
                    st.caption(f"+{len(lines) - 3} more")
                if d.month == a.month and lines:
                    st.button("›", key=f"mo{d}", on_click=pl_open_day, args=(d,), help="Open this day")


def planner_weekly_review() -> None:
    start = P.week_start(_pl_anchor())
    end = start + dt.timedelta(days=6)
    if start > day:
        st.info("That week hasn't started yet. Use ◀ to go back.")
        return
    w = W.week_summary(s, start, day)
    existing = W.get_review(s, start)
    st.markdown(f"#### {start:%b} {start.day} – {end:%b} {end.day}" + ("  ✅ reviewed" if existing else "")
                + ("  :gray[· in progress - only finished days are scored]" if start <= day <= end else ""))
    pct = lambda r: "n/a" if r is None else f"{r:.0%}"  # noqa: E731
    c = st.columns(5)
    c[0].metric("Completed", len(w.completed))
    c[1].metric("P1 done", pct(w.p1_rate), help=f"{w.p1_done} of {w.p1_total} critical commitments")
    c[2].metric("Routines", pct(w.routine_rate), help=f"{w.routine_done} of {w.routine_total}")
    c[3].metric("Key results met", f"{w.kr_met}/{w.kr_scored}" if w.kr_scored else "n/a")
    hrs = w.metrics()
    c[4].metric("Class + study", f"{hrs['class_hours'] + hrs['study_hours']:.1f} h",
                help=f"Class {hrs['class_hours']} h · study {hrs['study_hours']} h (from the calendar)")
    oc, ck = w.outcomes, w.checks
    c = st.columns(3)
    c[0].metric("Outcomes achieved", f"{oc.get('outcomes_achieved', 0)}/{oc.get('outcomes_total', 0)}"
                if oc.get("outcomes_total") else "n/a",
                help=f"partial {oc.get('outcomes_partial', 0)} · carried {oc.get('outcomes_carried', 0)}")
    c[1].metric("Evening checks", f"{ck.get('checks_done', 0)}/{ck.get('checks_possible', 0)}")
    c[2].metric("Asks", f"{ck.get('asks_got', 0)} won · {ck.get('asks_partial', 0)} partly",
                help=f"planned {ck.get('asks_planned', 0)} · no {ck.get('asks_no', 0)} · didn't ask {ck.get('asks_skipped', 0)}")
    if ck.get("gains"):
        st.caption("💲 What your asks got you: " + " · ".join(ck["gains"]))
    wm = M.week_money(s, start, end)
    if any(v for v in wm.values()):
        st.caption(f"💰 This week: set aside {M.fmt(wm['set_aside'])} · paid down {M.fmt(wm['paid_down'])} · "
                   f"tracked spending {M.fmt(wm['spent_tracked'])} · kept by not buying {M.fmt(wm['kept'])}")
    if w.rescheduled or w.overrides:
        st.caption(f"Rescheduled {w.rescheduled}× · priority overrides {w.overrides}×")
    open_outs = [o for o in O.outcomes_for_week(s, start) if o.status in O.OPEN]
    if open_outs:
        st.markdown("**🎯 Close out this week's outcomes** - nothing rolls over silently")
        for o in open_outs:
            r = st.columns([3, 1.3, 2, 0.9, 1.1])
            r[0].markdown(outcome_line(o))
            r[1].selectbox("As", ["achieved", "partial", "missed", "dropped"], key=f"wo_s{o.id}",
                           label_visibility="collapsed")
            r[2].text_input("Note", key=f"wo_n{o.id}", label_visibility="collapsed",
                            placeholder="evidence / what happened")
            r[3].button("Close", key=f"wo_c{o.id}", on_click=act, args=(
                lambda s, i=o.id: O.close_outcome(s, i, val(f"wo_s{i}"), val(f"wo_n{i}", "")), "Outcome closed"))
            r[4].button("Carry →", key=f"wo_r{o.id}", on_click=act, args=(
                lambda s, i=o.id: O.carry_outcome(s, i, val(f"wo_n{i}", "")), "Carried to next week"))

    left, right = st.columns(2)
    with left:
        st.markdown("**✅ Got done**")
        for x in w.completed[:12]:
            st.caption(f"✓ {x.title}")
        if not w.completed:
            st.caption("Nothing recorded this week.")
    with right:
        st.markdown("**↪️ Slipped**")
        for x in w.slipped[:12]:
            st.caption(f"○ {x.title} · P{x.priority}")
        for x in w.missed_routines[:6]:
            st.caption(f"↻ missed: {x.title} ({x.occurrence_date:%a})")
        if not (w.slipped or w.missed_routines):
            st.caption("Nothing slipped. 🔥")
    if w.key_results:
        st.markdown("**🎯 Key results this week**")
        for kr, status in w.key_results:
            st.caption(f"{STATUS_ICON[status.status]} {kr.title} · {STATUS_TEXT[status.status]}")
    ahead_tasks = W.tasks_due_between(s, end + dt.timedelta(days=1), end + dt.timedelta(days=14))
    if w.deadlines_ahead or ahead_tasks:
        st.markdown("**⏳ Coming up in the next two weeks**")
        for d in w.deadlines_ahead:
            st.caption(f"🎯 {d.date:%a %b} {d.date.day} · {d.title}")
        for x in ahead_tasks[:10]:
            st.caption(f"📌 {x.due_date:%a %b} {x.due_date.day} · {x.title} · P{x.priority}")

    focus = list(existing.focus) if existing else []
    with st.form(f"wr{start}"):
        st.markdown("**Reflect**")
        st.text_area("Wins - what went well?", value=existing.wins if existing else "", key=f"wr_w{start}")
        st.text_area("What slipped, and why? (design, not discipline: too big? wrong time? missing info?)",
                     value=existing.slipped if existing else "", key=f"wr_s{start}")
        st.text_area("Lessons - what will you change next week?", value=existing.lessons if existing else "",
                     key=f"wr_l{start}")
        st.select_slider("Energy this week", options=[1, 2, 3, 4, 5], key=f"wr_e{start}",
                         value=(existing.energy if existing and existing.energy else 3),
                         format_func=lambda n: {1: "1 😫", 2: "2 😕", 3: "3 😐", 4: "4 🙂", 5: "5 🔥"}[n])
        st.markdown("**Next week's outcomes** - up to 3 finish lines: what will be visibly different by next Sunday?")
        f = st.columns(3)
        for i in range(3):
            f[i].text_input(f"#{i + 1}", value=focus[i] if i < len(focus) else "", key=f"wr_f{i}{start}")
        st.form_submit_button("Save weekly review", type="primary", on_click=act, args=(
            lambda s: W.save_weekly_review(
                s, start, day, wins=val(f"wr_w{start}", ""), slipped=val(f"wr_s{start}", ""),
                lessons=val(f"wr_l{start}", ""), energy=val(f"wr_e{start}"),
                focus=[val(f"wr_f{i}{start}", "") for i in range(3)]), "Weekly review saved 🔥"))

    st.divider()
    parking_review()
    nxt = P.week_start(day) + dt.timedelta(days=7)
    st.button(f"🗓️ Next: build the week of {nxt:%b} {nxt.day}", key="wr_build", type="primary",
              on_click=go_build_week, args=(nxt,))
    hist = W.history(s)
    if hist:
        st.markdown("**📈 Past weeks**")
        rate = lambda a, b: None if not b else round(100 * a / b)  # noqa: E731
        st.dataframe([{
            "week": f"{h.week_start:%b %d}", "completed": h.summary.get("completed"),
            "P1 %": rate(h.summary.get("p1_done", 0), h.summary.get("p1_total", 0)),
            "routines %": rate(h.summary.get("routine_done", 0), h.summary.get("routine_total", 0)),
            "KRs met": f"{h.summary.get('kr_met', 0)}/{h.summary.get('kr_scored', 0)}",
            "class+study h": (h.summary.get("class_hours", 0) or 0) + (h.summary.get("study_hours", 0) or 0),
            "energy": h.energy, "top 3": " · ".join(h.focus or []),
        } for h in hist], hide_index=True, use_container_width=True)


def go_build_week(week: dt.date) -> None:
    SS["ws"], SS["nav_life"], SS["pl_view"], SS["pl_anchor"] = WSE.LIFE, "Planner", "Build my week", week


def _plan_lines(rows, plan) -> None:
    by_day: dict = {}
    for r in rows:
        if r.kind in ("task", "money"):
            by_day.setdefault(r.day, []).append(r)
    last = plan.week_start + dt.timedelta(days=6)
    days = [plan.first_day + dt.timedelta(days=i) for i in range((last - plan.first_day).days + 1)]
    editable = plan.status == "proposed"
    for d0 in days:
        lines = by_day.get(d0, [])
        mins = sum((r.minutes or 0) for r in lines if r.included and r.lane != "work")
        with st.expander(f"{d0:%a %b %d} · {len([r for r in lines if r.included])} item(s) · {mins} min of your own time",
                         expanded=bool(lines) and (editable or d0 <= day + dt.timedelta(days=1))):
            if not lines:
                st.caption("Nothing planned - room to breathe.")
            for r in lines:
                c = st.columns([5, 1.6, 1]) if editable else st.columns([1])
                when = r.start_time.strftime("%-I:%M %p").lower() if r.start_time else "Any time"
                txt = (f"{'⭐ ' if r.focus else ''}**{when}** · {r.title} · {r.minutes or 0} min"
                       + (" · 💼 work hours" if r.lane == "work" else ""))
                c[0].markdown(txt if r.included else f"~~{txt}~~")
                c[0].caption(r.reason + (" · the day's ONE task" if r.focus else ""))
                if editable:
                    c[1].selectbox("Day", days, index=days.index(r.day), key=f"wb_d{r.id}", label_visibility="collapsed",
                                   format_func=lambda x: f"{x:%a %b %d}")
                    c[1].button("Move", key=f"wb_m{r.id}", on_click=act, args=(
                        lambda s, i=r.id: WB.edit_item(s, i, day=val(f"wb_d{i}")), "Moved"))
                    c[2].button("Drop" if r.included else "Keep", key=f"wb_x{r.id}", on_click=act, args=(
                        lambda s, i=r.id, inc=r.included: WB.edit_item(s, i, included=not inc),
                        "Dropped" if r.included else "Kept"))


def planner_build_week() -> None:
    """Propose the week from your records; change any line; approve. Nothing moves until you approve."""
    wk = P.week_start(_pl_anchor())
    st.caption("Fixed time first (your calendar, recovery days, payday money). Then 🔴 Critical, this week's 🎯 outcomes, "
               "🟠 High, and 🟡 Moderate / ⚪ Low only if there's room - never past a day's realistic limit or a due "
               "date. Import your work schedule (.ics) below so work hours block time.")
    if wk + dt.timedelta(days=6) < day:
        st.info("That week is over - pick this week or a later one with ▶.")
        return
    if WB.replan_due(s, day) and wk == P.week_start(day):
        st.warning(f"🔁 {len(WB.slipped(s, day))} task(s) slipped - re-plan the rest of this week?", icon="🔁")
        st.button("Propose a re-plan", key="wb_replan", on_click=act, args=(
            lambda s: WB.build_replan(s, day), "Re-plan proposed - check it, then approve"))
    plan = WB.latest(s, wk)
    c = st.columns([1.4, 3])
    c[0].button("Build this week's plan" if plan is None else "Rebuild the proposal", key="wb_build", type="primary",
                on_click=act, args=(lambda s: WB.build_week(s, wk, day), "Proposal ready - check it, then approve"))
    if plan is None:
        c[1].caption("No plan for this week yet.")
        return
    status = {"proposed": "📝 Proposed - nothing has moved yet", "approved": f"✅ Approved {plan.approved_on:%b %d}"
              if plan.approved_on else "✅ Approved", "superseded": "Superseded"}[plan.status]
    c[1].markdown(f"**{'Re-plan' if plan.kind == 'replan' else 'Week plan'} #{plan.id}** · {status}")
    if plan.notes:
        st.caption(plan.notes)
    rows = WB.items(s, plan.id)
    decisions = [r for r in rows if r.kind == "decision"]
    for r in decisions:
        st.error(f"⚖️ **{r.title}** - {r.reason}")
    _plan_lines(rows, plan)
    pushed = [r for r in rows if r.kind == "deferred"]
    if pushed:
        with st.expander(f"⏭️ Next week ({len(pushed)}) - no room after higher tiers"):
            for r in pushed:
                st.markdown(f"- {r.title} - :gray[{r.reason}]")
    if plan.status == "proposed" and WB.is_stale(s, plan, day):
        st.warning(f"This proposal is from {plan.created_on:%a %b %d} and has work on days that have passed - "
                   "click **Rebuild the proposal** so it starts from today.", icon="⏳")
    elif plan.status == "proposed":
        st.button("✅ Approve this week", key="wb_ok", type="primary", on_click=act, args=(
            lambda s, i=plan.id: WB.approve(s, i, day), "Approved - your week is planned"))
    elif plan.status == "approved":
        st.download_button("📲 Download for your phone's calendar (.ics)", WB.export_ics(s, plan.id),
                           file_name=f"lifeos-week-{wk:%Y-%m-%d}.ics", mime="text/calendar", key="wb_ics",
                           help="Import into Google or Apple Calendar. Work items show only as 'Work block'.")


def planner_add_section() -> None:
    st.divider()
    kinds = list(P.KINDS)
    kind_fmt = lambda k: f"{P.KINDS[k]} {k}"  # noqa: E731
    pillar_opts = [None] + _pillar_options()
    pillar_fmt = lambda x: "-" if x is None else f"{ICON[x]} {x}"  # noqa: E731
    a, b, c = st.columns(3)
    with a.expander("➕ Add an event"):
        with st.form("ev_add", clear_on_submit=True):
            st.text_input("What", key="ev_t", placeholder="e.g. Office hours with Prof. Smith")
            st.date_input("Day", value=_pl_anchor(), key="ev_d")
            st.checkbox("All day", key="ev_all")
            x = st.columns(2)
            x[0].time_input("Start", value=dt.time(9), key="ev_s", step=900)
            x[1].time_input("End", value=dt.time(10), key="ev_e", step=900)
            st.selectbox("Kind", kinds, key="ev_k", format_func=kind_fmt)
            st.selectbox("Pillar", pillar_opts, key="ev_p", format_func=pillar_fmt)
            st.text_input("Where", key="ev_l")
            st.form_submit_button("Add event", type="primary", on_click=act, args=(lambda s: P.add_event(
                s, title=val("ev_t", ""), day=val("ev_d"), start_time=None if val("ev_all") else val("ev_s"),
                end_time=None if val("ev_all") else val("ev_e"), kind=val("ev_k"), pillar=val("ev_p"),
                location=val("ev_l", "")), "Event added"))
    with b.expander("🎓 Add a class schedule"):
        with st.form("ser_add", clear_on_submit=True):
            st.text_input("Class", key="se_t", placeholder="e.g. Contracts")
            st.multiselect("Days", ["MO", "TU", "WE", "TH", "FR", "SA", "SU"], key="se_days")
            x = st.columns(2)
            x[0].time_input("Start", value=dt.time(9), key="se_s", step=900)
            x[1].time_input("End", value=dt.time(10, 30), key="se_e", step=900)
            x = st.columns(2)
            x[0].date_input("First day", value=day, key="se_sd")
            x[1].date_input("Last day", value=day + dt.timedelta(days=100), key="se_ed")
            st.selectbox("Kind", kinds, key="se_k", format_func=kind_fmt)
            st.selectbox("Pillar", pillar_opts, index=pillar_opts.index("EDU"), key="se_p", format_func=pillar_fmt)
            st.text_input("Where", key="se_l")
            st.checkbox("Every other week", key="se_bi")
            st.form_submit_button("Add schedule", type="primary", on_click=act, args=(lambda s: P.add_series(
                s, title=val("se_t", ""), weekdays=val("se_days", []), start_date=val("se_sd"), end_date=val("se_ed"),
                start_time=val("se_s"), end_time=val("se_e"), kind=val("se_k"), pillar=val("se_p"),
                location=val("se_l", ""), biweekly=val("se_bi", False)), "Schedule added"))
    with c.expander("📥 Import a calendar (.ics)"):
        st.caption("Canvas: Calendar → Calendar Feed → open the link to download the .ics. Google Calendar: "
                   "Settings → Import & export → Export. Re-importing updates items instead of duplicating them.")
        st.file_uploader("Calendar file", type=["ics"], key="ics_file", label_visibility="collapsed")
        st.selectbox("Pillar for imported items", pillar_opts, index=pillar_opts.index("EDU"), key="ics_p",
                     format_func=pillar_fmt)
        st.button("Import calendar", key="ics_go", disabled=val("ics_file") is None, on_click=do_ics_import)

    with st.expander("🛠️ Manage calendar items"):
        a0 = P.week_start(_pl_anchor())
        items = [b for b in P.blocks_between(s, a0, a0 + dt.timedelta(days=27))]
        singles = [b for b in items if b.event_id]
        st.caption("One-off and imported items in the next four weeks shown:")
        for bl in singles[:40]:
            r = st.columns([5, 1.4, 1])
            r[0].markdown(f"{P.KINDS.get(bl.kind, '•')} {bl.day:%a %b} {bl.day.day} · {bl.time_label} · {bl.title}")
            if bl.task_id is None:
                r[1].button("Make it a task", key=f"et{bl.event_id}", on_click=act, args=(
                    lambda s, i=bl.event_id: P.event_to_task(s, i), "Task created from calendar item"))
            else:
                r[1].caption("✓ task")
            r[2].button("Delete", key=f"ed{bl.event_id}", on_click=act, args=(
                lambda s, i=bl.event_id: P.delete_event(s, i), "Deleted"))
        from lifeos.models import EventSeries
        series = list(s.scalars(select(EventSeries).where(EventSeries.active.is_(True))))
        if series:
            st.caption("Repeating schedules:")
        for ser in series:
            r = st.columns([5, 1.2, 1.2, 1])
            r[0].markdown(f"{P.KINDS.get(ser.kind, '•')} {ser.title} · {ser.frequency_label} · "
                          f"{ser.start_time:%-I:%M}-{ser.end_time:%-I:%M %p} · until {ser.end_date:%b %d}")
            r[1].date_input("Skip", value=_pl_anchor(), key=f"sk_s{ser.id}", label_visibility="collapsed")
            r[2].button("Skip that day", key=f"skb_s{ser.id}", on_click=act, args=(
                lambda s, i=ser.id: P.skip_series_day(s, i, val(f"sk_s{i}")), "Day skipped"))
            r[3].button("End", key=f"end_s{ser.id}", on_click=act, args=(
                lambda s, i=ser.id: P.end_series(s, i), "Schedule ended"))


def do_ics_import() -> None:
    from lifeos.services.ics_import import import_ics
    f = val("ics_file")
    try:
        text = f.getvalue().decode("utf-8", errors="replace")
    except Exception as exc:
        flash("error", f"Couldn't read that file: {exc}")
        return
    result = {}

    def run(s):
        result.update(import_ics(s, text, day, pillar=val("ics_p")))
    act(run, "Calendar imported")
    if result:
        flash("success", f"Calendar imported: {result['added']} new, {result['updated']} updated.")


# ------------------------------------------------------------------ jobs
def _new_role(s_) -> None:
    r = JB.create_role(s_, val("jr_company", ""), val("jr_title", ""), day, url=val("jr_url", ""),
                       posting=val("jr_posting", ""))
    n = JB.import_requirements(s_, r.id) if val("jr_import", True) else 0
    for code in val("jr_courses", []) or []:
        JB.link(s_, r.id, "course", code)
    SS["job_sel"] = r.id
    SS["job_view"] = "Roles"
    SS["jr_added"] = n


def role_header(rep) -> None:
    r = rep.role
    st.markdown(f"### {JP.STATUS_ICON[r.status]} {r.title} · {r.company}")
    bits = [f"**{r.status}**"]
    if r.applied_on:
        bits.append(f"applied {r.applied_on:%b} {r.applied_on.day}")
    if r.next_step:
        when = ""
        if rep.days_to_next is not None:
            d = rep.days_to_next
            when = " today" if d == 0 else (f" :red[{-d} day(s) overdue]" if d < 0 else f" in {d} day(s)")
        bits.append(f"next: {r.next_step}{when}")
    if r.url:
        bits.append(f"[posting]({r.url})")
    st.markdown(" · ".join(bits))
    problem = (r.strategy or {}).get("problem", "").strip()
    st.caption(f"🌐 **Solves:** {problem[:220]}{'…' if len(problem) > 220 else ''}" if problem else
               "🌐 Start with **Big picture**: what problem does this seat solve for the organization?")
    rd = rep.readiness
    pct = lambda x: "-" if x is None else f"{round(x * 100)}%"
    m = st.columns(4)
    m[0].metric("Readiness", pct(rd.overall), help="Average of requirements proven and study applied. "
                "Only evidence counts - a requirement you haven't rated counts as zero.")
    m[1].metric("Requirements proven", pct(rd.requirements),
                help=" · ".join(f"{JP.STRENGTH_ICON[k]} {k} {v}" for k, v in rd.counts.items()))
    m[2].metric("Linked study applied", pct(rd.study))
    open_tasks = [t for t in rep.tasks if t.status in OPEN_STATES]
    m[3].metric("Prep tasks open", len(open_tasks))


def role_tabs(rep) -> None:
    r = rep.role
    rid = r.id
    tabs = st.tabs(["🌐 Big picture", "🧭 Strategy", "✅ Requirements", "⚡ Automation", "🎓 Study & proof",
                    "🛠️ Tasks & stories", "📝 Notes", "⚙️ Status", "📄 Posting", "🕓 History"])
    tabs = list(tabs)
    big, auto = tabs.pop(0), tabs.pop(2)
    with big:
        st.caption("Understand the seat before you sell yourself for it: where it sits, the problem it exists to solve, "
                   "and how success is judged. Everything else (pitch, stories, automation ideas) should answer this.")
        for k_, label, prompt in JP.BIG_PICTURE:
            st.text_area(label, value=(r.strategy or {}).get(k_, ""), key=f"js{rid}{k_}", help=prompt,
                         height=120 if k_ == "problem" else 90, placeholder=prompt)
        st.button("Save big picture", type="primary", key=f"jbp{rid}", on_click=act, args=(lambda s: JB.save_strategy(
            s, rid, {k_: val(f"js{rid}{k_}", "") for k_ in JP.BIG_PICTURE_KEYS}), "Big picture saved"))
    with auto:
        automation_tab(rep)
    with tabs[0]:
        st.caption("Write the plan for THIS role. Each section has a prompt - hover the ⓘ.")
        for k_, label, prompt in JP.STRATEGY:
            st.text_area(label, value=(r.strategy or {}).get(k_, ""), key=f"js{rid}{k_}", help=prompt,
                         height=110 if k_ in ("needs", "proof", "gaps", "plan") else 80, placeholder=prompt)
        st.button("Save strategy", type="primary", key=f"jss{rid}", on_click=act, args=(lambda s: JB.save_strategy(
            s, rid, {k_: val(f"js{rid}{k_}", "") for k_ in JP.STRATEGY_KEYS}), "Strategy saved"))
    with tabs[1]:
        st.caption("What they want vs what you can prove. 🟢 strong (you have proof) · 🟡 partial · 🔴 gap · ⚪ not rated. "
                   "For a gap: link a unit or make a prep task, so it closes.")
        if r.posting.strip():
            st.button("Import requirements from the posting's bullet points", key=f"jri{rid}", on_click=act, args=(
                lambda s: JB.import_requirements(s, rid), "Requirements imported (duplicates skipped)"))
        for q in r.requirements:
            with st.container(border=True):
                c = st.columns([5, 2, 1])
                c[0].markdown(f"{JP.STRENGTH_ICON[q.strength]} **{q.text}**")
                c[1].selectbox("Strength", JP.STRENGTHS, index=JP.STRENGTHS.index(q.strength), key=f"jrs{q.id}",
                               label_visibility="collapsed", format_func=lambda x: f"{JP.STRENGTH_ICON[x]} {x}")
                c[2].button("✕", key=f"jrx{q.id}", help="Remove", on_click=act, args=(
                    lambda s, i=q.id: JB.remove_requirement(s, i), "Requirement removed"))
                c[0].text_input("Evidence", value=q.evidence, key=f"jre{q.id}", label_visibility="collapsed",
                                placeholder="Proof: what you did, numbers, a repo, a portfolio piece")
                c[1].button("Save", key=f"jrv{q.id}", on_click=act, args=(lambda s, i=q.id: JB.update_requirement(
                    s, i, strength=val(f"jrs{i}"), evidence=val(f"jre{i}", "")), "Saved"))
        c = st.columns([5, 1])
        c[0].text_input("Add a requirement", key=f"jrn{rid}", label_visibility="collapsed",
                        placeholder="Add a requirement in your own words")
        c[1].button("Add", key=f"jrna{rid}", on_click=act, args=(lambda s: JB.add_requirement(
            s, rid, val(f"jrn{rid}", "")), "Requirement added"))
    with tabs[2]:
        st.caption("Link University courses or units to this role. Their progress counts toward readiness, notes on "
                   "them show up here, and applied evidence becomes proof you can cite.")
        for ln in [x for x in r.links if x.kind in ("course", "unit")]:
            c = st.columns([6, 1])
            label = UNI.course(ln.ref)["title"] if ln.kind == "course" else UNI.unit(ln.ref)["title"]
            c[0].markdown(f"🎓 **{ln.ref}** · {label}")
            c[1].button("Unlink", key=f"jul{ln.id}", on_click=act, args=(lambda s, i=ln.id: JB.unlink(s, i), "Unlinked"))
        if rep.unit_levels:
            st.markdown(" ".join(f"{LRN.LEVEL_ICON[lv]}" for lv in rep.unit_levels.values()) +
                        f" :gray[· {sum(lv in ('applied', 'mastered') for lv in rep.unit_levels.values())}/"
                        f"{len(rep.unit_levels)} units applied]")
        sug = JB.suggestions(s, rid)
        if sug:
            st.markdown("**Suggested from your University** - the posting uses these terms:")
            for uk, terms in sug[:6]:
                c = st.columns([6, 1])
                c[0].markdown(f"{uk} · {UNI.unit(uk)['title']}  \n:gray[{', '.join(terms)}]")
                c[1].button("Link", key=f"jsu{rid}{uk}", on_click=act, args=(
                    lambda s, u_=uk: JB.link(s, rid, "unit", u_), f"Linked {uk}"))
        c = st.columns([5, 1])
        c[0].selectbox("Link a course", [co["code"] for co in UNI.courses()], key=f"jlc{rid}", index=None,
                       placeholder="Link a whole course", label_visibility="collapsed",
                       format_func=lambda x: f"{x} · {UNI.course(x)['title']}")
        c[1].button("Link", key=f"jlcb{rid}", on_click=act, args=(lambda s: JB.link(
            s, rid, "course", val(f"jlc{rid}") or ""), "Course linked"))
        if rep.proof_from_study:
            st.markdown("**Proof from your study** (applied units)")
            for uk, ev in rep.proof_from_study:
                st.markdown(f"- 🟢 {uk}: {ev}")
        st.markdown("**Repos and portfolio pieces**")
        for ln in rep.repos:
            c = st.columns([6, 1])
            c[0].markdown(f"🔗 {ln.ref}" + (f" - {ln.note}" if ln.note else ""))
            c[1].button("Unlink", key=f"jrl{ln.id}", on_click=act, args=(lambda s, i=ln.id: JB.unlink(s, i), "Unlinked"))
        c = st.columns([3, 3, 1])
        c[0].text_input("Repo or piece", key=f"jrp{rid}", label_visibility="collapsed",
                        placeholder="github.com/you/repo or 'NDA redline + memo'")
        c[1].text_input("Why it matters", key=f"jrpn{rid}", label_visibility="collapsed",
                        placeholder="What it proves for this role")
        c[2].button("Add", key=f"jrpa{rid}", on_click=act, args=(lambda s: JB.link(
            s, rid, "repo", val(f"jrp{rid}", ""), val(f"jrpn{rid}", "")), "Added"))
    with tabs[3]:
        st.markdown("**Prep tasks** - real tasks: they show on Today and in the Planner.")
        for t in rep.tasks:
            due = f" · due {t.due_date:%b} {t.due_date.day}" if t.due_date else ""
            done = t.status not in OPEN_STATES
            st.markdown(f"- {'✅' if done else '⬜'} {'~~' if done else ''}{t.title}{'~~' if done else ''} "
                        f":gray[P{t.priority} · {t.status}{due}]")
        c = st.columns([4, 2, 1, 1])
        c[0].text_input("Task", key=f"jt{rid}", label_visibility="collapsed",
                        placeholder="e.g. Timed NDA redline (45 min)")
        c[1].date_input("Due", value=None, key=f"jtd{rid}", label_visibility="collapsed")
        c[2].selectbox("Priority", [1, 2, 3], index=1, key=f"jtp{rid}", label_visibility="collapsed",
                       format_func=lambda x: f"P{x}")
        c[3].button("Add task", key=f"jta{rid}", on_click=act, args=(lambda s: JB.create_prep_task(
            s, rid, val(f"jt{rid}", ""), day, due=val(f"jtd{rid}"), priority=val(f"jtp{rid}", 2)), "Prep task added"))
        st.markdown("**Stories for this role**")
        for st_ in rep.stories:
            with st.expander(f"⭐ {st_.title}"):
                story_body(st_)
        mine = {x.id for x in rep.stories}
        others = [x for x in JB.stories(s) if x.id not in mine]
        if others:
            c = st.columns([5, 1])
            c[0].selectbox("Link a story", [x.id for x in others], key=f"jls{rid}", index=None,
                           placeholder="Link a story from your bank", label_visibility="collapsed",
                           format_func=lambda i: next(x.title for x in others if x.id == i))
            c[1].button("Link", key=f"jlsb{rid}", on_click=act, args=(lambda s: JB.link(
                s, rid, "story", str(val(f"jls{rid}") or "")), "Story linked"))
        else:
            st.caption("Add stories on the **Story bank** tab - write each once, reuse it for every role.")
    with tabs[4]:
        st.text_area("Job prep note", key=f"jn{rid}", height=110, label_visibility="collapsed",
                     placeholder="Recruiter call notes, research, interview debrief, what to say differently. #tags work.")
        st.button("Save note", key=f"jns{rid}", on_click=act, args=(lambda s: NT.add_note(
            s, day, val(f"jn{rid}", ""), role_id=rid), "Note saved"))
        st.caption("Includes your study notes on units linked to this role.")
        for n in rep.notes:
            note_card(n, f"r{rid}")
    with tabs[5]:
        c = st.columns([2, 3, 1])
        c[0].selectbox("Status", JP.STATUSES, index=JP.STATUSES.index(r.status), key=f"jst{rid}",
                       format_func=lambda x: f"{JP.STATUS_ICON[x]} {x}")
        c[1].text_input("Reason (required to close)", key=f"jstr{rid}")
        c[2].button("Update", key=f"jstb{rid}", on_click=act, args=(lambda s: JB.set_status(
            s, rid, val(f"jst{rid}"), day, val(f"jstr{rid}")), "Status updated"))
        c = st.columns([3, 2, 1])
        c[0].text_input("Next step", value=r.next_step, key=f"jnx{rid}", placeholder="e.g. Phone screen with recruiter")
        c[1].date_input("When", value=r.next_step_date, key=f"jnxd{rid}")
        c[2].button("Save", key=f"jnxb{rid}", on_click=act, args=(lambda s: JB.set_next_step(
            s, rid, val(f"jnx{rid}", ""), val(f"jnxd{rid}")), "Next step saved - it shows on Today"))
    with tabs[6]:
        c = st.columns(2)
        c[0].text_input("Company", value=r.company, key=f"jpc{rid}")
        c[1].text_input("Title", value=r.title, key=f"jpt{rid}")
        st.text_input("Link to the posting", value=r.url, key=f"jpu{rid}")
        st.text_area("Posting text (paste it - postings disappear)", value=r.posting, key=f"jpp{rid}", height=260)
        st.button("Save posting", key=f"jpb{rid}", on_click=act, args=(lambda s: JB.update_role(
            s, rid, company=val(f"jpc{rid}"), title=val(f"jpt{rid}"), url=val(f"jpu{rid}"),
            posting=val(f"jpp{rid}")), "Saved"))
    with tabs[7]:
        for e in reversed(r.events):
            arrow = f"{e.from_value} → {e.to_value}" if e.from_value and e.to_value else (e.to_value or e.from_value or "")
            st.markdown(f"- :gray[{e.at:%b %d %H:%M}] **{e.event_type.replace('_', ' ')}** {arrow}"
                        + (f" - _{e.reason}_" if e.reason else ""))


def automation_tab(rep) -> None:
    rid = rep.role.id
    st.caption("Ways you'd remove manual work in this seat. Rank by impact vs effort; build one quick win into a small "
               "demo so you can show it, not just say it. Use sample data only, never the employer's documents.")
    with st.expander("🔎 Questions that find automation"):
        for q in JP.AUTOMATION_PROMPTS:
            st.markdown(f"- {q}")
    for i in rep.ideas:
        with st.container(border=True):
            win = " :green-badge[⚡ quick win]" if JP.is_quick_win(i.impact, i.effort) else ""
            st.markdown(f"{JP.IDEA_ICON[i.status]} **{i.title}**{win} :gray[· impact {i.impact} · effort {i.effort}]")
            if i.pain or i.approach:
                st.markdown((f"**Manual today:** {i.pain}  \n" if i.pain else "") +
                            (f"**How:** {i.approach}" if i.approach else ""))
            if i.link:
                st.caption(f"🔗 {i.link}")
            with st.popover("Edit / progress"):
                st.text_input("Idea", value=i.title, key=f"ait{i.id}")
                st.text_area("Manual step it removes", value=i.pain, key=f"aip{i.id}", height=70)
                st.text_area("How you'd do it", value=i.approach, key=f"aia{i.id}", height=70)
                c = st.columns(3)
                c[0].selectbox("Impact", JP.IMPACTS, index=JP.IMPACTS.index(i.impact), key=f"aii{i.id}")
                c[1].selectbox("Effort", JP.EFFORTS, index=JP.EFFORTS.index(i.effort), key=f"aie{i.id}")
                c[2].selectbox("Status", JP.IDEA_STATUSES, index=JP.IDEA_STATUSES.index(i.status), key=f"ais{i.id}",
                               format_func=lambda x: f"{JP.IDEA_ICON[x]} {x}")
                st.text_input("Demo / repo / screenshot link", value=i.link, key=f"ail{i.id}")
                b = st.columns(3)
                b[0].button("Save", key=f"aiv{i.id}", type="primary", on_click=act, args=(
                    lambda s, x=i.id: JB.update_idea(s, x, title=val(f"ait{x}"), pain=val(f"aip{x}"),
                                                     approach=val(f"aia{x}"), impact=val(f"aii{x}"),
                                                     effort=val(f"aie{x}"), status=val(f"ais{x}"), link=val(f"ail{x}")),
                    "Idea saved"))
                b[1].button("→ Prep task", key=f"aik{i.id}", help="Create a task to build a demo of this",
                            on_click=act, args=(lambda s, x=i.id: JB.idea_to_task(s, x, day), "Demo task added - see Tasks"))
                b[2].button("Remove", key=f"aix{i.id}", on_click=act, args=(
                    lambda s, x=i.id: JB.remove_idea(s, x), "Idea removed"))
    st.markdown("**➕ New idea**")
    st.text_input("Idea", key=f"ain{rid}", placeholder="e.g. Auto-fill the contract tracker from signed agreements")
    c = st.columns(2)
    c[0].text_area("Manual step it removes", key=f"ainp{rid}", height=70,
                   placeholder="e.g. Someone retypes parties, dates and renewal terms into a spreadsheet")
    c[1].text_area("How you'd do it", key=f"aina{rid}", height=70,
                   placeholder="e.g. Ironclad repository fields + a weekly renewal report; or a Python extractor")
    c = st.columns([1, 1, 2])
    c[0].selectbox("Impact", JP.IMPACTS, index=0, key=f"aini{rid}")
    c[1].selectbox("Effort", JP.EFFORTS, index=0, key=f"aine{rid}")
    c[2].button("Add idea", key=f"ainb{rid}", on_click=act, args=(lambda s: JB.add_idea(
        s, rid, val(f"ain{rid}", ""), day, pain=val(f"ainp{rid}", ""), approach=val(f"aina{rid}", ""),
        impact=val(f"aini{rid}"), effort=val(f"aine{rid}")), "Idea added"))


def story_body(x) -> None:
    for lab, v in (("Situation", x.situation), ("Task", x.task), ("Action", x.action), ("Result", x.result)):
        if v:
            st.markdown(f"**{lab}:** {v}")
    if x.skills:
        st.caption("Shows: " + ", ".join(x.skills))


def story_form(x=None) -> None:
    p = f"sb{x.id}" if x else "sbn"
    st.text_input("Title", value=x.title if x else "", key=f"{p}t", placeholder="e.g. Got a vendor to accept a 24-hour breach notice")
    c = st.columns(2)
    c[0].text_area("Situation", value=x.situation if x else "", key=f"{p}s", height=90, placeholder="Context in 1-2 sentences")
    c[1].text_area("Task", value=x.task if x else "", key=f"{p}k", height=90, placeholder="What you were responsible for")
    c[0].text_area("Action", value=x.action if x else "", key=f"{p}a", height=110, placeholder="What YOU did - the steps, your judgment calls")
    c[1].text_area("Result", value=x.result if x else "", key=f"{p}r", height=110, placeholder="The outcome. Numbers if you have them; don't invent any.")
    st.text_input("Skills it shows (comma-separated)", value=", ".join(x.skills) if x else "", key=f"{p}x",
                  placeholder="negotiation, contract review, escalation judgment")
    fields = lambda: dict(title=val(f"{p}t", ""), situation=val(f"{p}s", ""), task=val(f"{p}k", ""),
                          action=val(f"{p}a", ""), result=val(f"{p}r", ""), skills=val(f"{p}x", "").split(","))
    if x:
        st.button("Save story", key=f"{p}b", on_click=act, args=(lambda s: JB.update_story(s, x.id, **fields()), "Story saved"))
    else:
        st.button("Add story", type="primary", key=f"{p}b", on_click=act, args=(
            lambda s: JB.add_story(s, today=day, **fields()), "Story added to your bank"))


def page_jobs() -> None:
    st.title("💼 Job Prep")
    page_principle("career")
    open_roles = JB.roles(s)
    soon = JB.coming_up(s, day, 14)
    c = st.columns(4)
    c[0].metric("Open roles", len(open_roles))
    c[1].metric("Interviewing", sum(r.status == "interviewing" for r in open_roles))
    if soon:
        d = (soon[0].next_step_date - day).days
        c[2].metric("Next step", "today" if d == 0 else (f"{-d}d overdue" if d < 0 else f"in {d}d"),
                    help=f"{soon[0].next_step} · {soon[0].title} @ {soon[0].company}")
    else:
        c[2].metric("Next step", "-")
    c[3].metric("Stories in bank", len(JB.stories(s)))
    SS.setdefault("job_view", "Roles" if open_roles else "Add role")
    view = st.segmented_control("Jobs view", ["Roles", "Story bank", "Add role"], key="job_view",
                                label_visibility="collapsed") or "Roles"
    if view == "Add role":
        st.caption("Paste the posting - postings get taken down, and the bullet points become your requirements list.")
        c = st.columns(2)
        c[0].text_input("Company", key="jr_company")
        c[1].text_input("Job title", key="jr_title")
        st.text_input("Link to the posting (optional)", key="jr_url")
        st.text_area("Posting text", key="jr_posting", height=220)
        st.checkbox("Turn the posting's bullet points into requirements", value=True, key="jr_import")
        st.multiselect("Link University courses that prepare you", [co["code"] for co in UNI.courses()],
                       key="jr_courses", format_func=lambda x: f"{x} · {UNI.course(x)['title']}")
        st.button("Create role", type="primary", on_click=act, args=(_new_role, "Role created - write your strategy next"))
        return
    if view == "Story bank":
        st.caption("Interview stories in STAR form (Situation, Task, Action, Result). Write each once; link it to "
                   "every role where it answers a likely question.")
        with st.expander("➕ New story", expanded=not JB.stories(s)):
            story_form()
        for x in JB.stories(s):
            used = [r for r in JB.roles(s, include_closed=True) if str(x.id) in JB.refs(r, "story")]
            with st.expander(f"⭐ {x.title}" + (f" · used for {len(used)} role(s)" if used else "")):
                story_body(x)
                if used:
                    st.caption("Linked to: " + ", ".join(f"{r.title} @ {r.company}" for r in used))
                with st.popover("Edit story"):
                    story_form(x)
        return
    show_closed = st.toggle("Show closed roles", key="job_closed")
    rows = JB.roles(s, include_closed=show_closed)
    if not rows:
        st.info("No roles yet. Use **Add role** to start one.")
        return
    ids = [r.id for r in rows]
    if SS.get("job_sel") not in ids:
        SS["job_sel"] = ids[0]
    st.selectbox("Role", ids, key="job_sel", label_visibility="collapsed",
                 format_func=lambda i: next(f"{JP.STATUS_ICON[r.status]} {r.title} @ {r.company} · {r.status}"
                                            for r in rows if r.id == i))
    if SS.pop("jr_added", None):
        st.caption("Requirements came from the posting's bullet points - rate each one against your proof.")
    rep = JB.report(s, SS["job_sel"], day)
    with st.container(border=True):
        role_header(rep)
    role_tabs(rep)


# ------------------------------------------------------------------ studio
NEXT_LABEL = {"idea": "📋 Schedule it", "planned": "🎬 Mark shot", "shot": "✂️ Mark edited", "edited": "✅ Mark posted"}


def _date_bits(c) -> str:
    bits = []
    if c.brand:
        bits.append(f"{ST.BRAND_ICON[c.brand.status]} {c.brand.name}")
    if c.platform:
        bits.append(c.platform)
    if c.status == "posted" and c.posted_on:
        bits.append(f"posted {c.posted_on:%b} {c.posted_on.day}")
    else:
        if c.shoot_date:
            late = c.status in ("idea", "planned") and c.shoot_date < day
            bits.append((":red[" if late else "") + f"shoot {c.shoot_date:%a %b} {c.shoot_date.day}" + ("]" if late else ""))
        if c.post_date:
            late = c.post_date < day
            bits.append((":red[" if late else "") + f"post {c.post_date:%a %b} {c.post_date.day}" + ("]" if late else ""))
    return " · ".join(bits)


def content_card(c, prefix: str = "") -> None:
    cid, p = c.id, f"{prefix}sc{c.id}"
    with st.expander(f"{ST.CONTENT_ICON[c.status]} **{c.title}** · {_date_bits(c)}"):
        if c.plan:
            st.markdown(c.plan)
        if c.link:
            st.markdown(f"🔗 {c.link}")
        if c.status != "posted":
            nxt = ST.CONTENT_STATUSES[ST.CONTENT_STATUSES.index(c.status) + 1]
            if nxt == "posted":
                st.text_input("Link to the post", key=f"{p}lk", placeholder="Paste the post URL")
                if c.brand_id:
                    st.checkbox("Disclosed (#gifted / #ad or the paid-partnership label)", value=c.disclosed, key=f"{p}ds")
            st.button(NEXT_LABEL[c.status], key=f"{p}nx", type="primary", on_click=act, args=(
                lambda s: ST.advance(s, cid, day, link=val(f"{p}lk", ""), disclosed=val(f"{p}ds")),
                f"{c.title}: {nxt}" + (" - brand follow-up set" if nxt == "posted" and c.brand_id else "")))
        with st.popover("Edit"):
            st.text_input("Title", value=c.title, key=f"{p}t")
            bl = ST.brands(s)
            st.selectbox("Brand", [None] + [b.id for b in bl], key=f"{p}b",
                         index=([None] + [b.id for b in bl]).index(c.brand_id) if c.brand_id in [b.id for b in bl] else 0,
                         format_func=lambda i: "- none (own content)" if i is None else next(b.name for b in bl if b.id == i))
            cc = st.columns(2)
            cc[0].date_input("Shoot date", value=c.shoot_date, key=f"{p}sd")
            cc[1].date_input("Post date", value=c.post_date, key=f"{p}pd")
            st.text_input("Platform", value=c.platform, key=f"{p}pf")
            st.text_area("Concept & shot list", value=c.plan, key=f"{p}pl", height=120)
            st.text_input("Post link", value=c.link, key=f"{p}ln")
            st.button("Save", key=f"{p}sv", on_click=act, args=(lambda s: ST.update_content(
                s, cid, title=val(f"{p}t"), brand_id=val(f"{p}b"), shoot_date=val(f"{p}sd"), post_date=val(f"{p}pd"),
                platform=val(f"{p}pf"), plan=val(f"{p}pl"), link=val(f"{p}ln")), "Saved"))


def brand_card(b) -> None:
    bid = b.id
    pieces = [c for c in ST.content(s) if c.brand_id == bid]
    posted = sum(c.status == "posted" for c in pieces)
    with st.container(border=True):
        fu = ""
        if b.follow_up:
            d = (b.follow_up - day).days
            fu = (" · :red[follow up overdue]" if d < 0 else " · **follow up today**" if d == 0
                  else f" · follow up {b.follow_up:%a %b} {b.follow_up.day}")
        st.markdown(f"{ST.BRAND_ICON[b.status]} **{b.name}** · {b.status}{fu}  \n"
                    f":gray[{b.contact or ('no contact yet - find out who sent it' if b.status == 'gifted' else 'no contact yet')} · {len(pieces)} piece(s), {posted} posted]")
        if b.notes:
            st.caption(b.notes)
        due_now = bool(b.follow_up and b.follow_up <= day)
        c = st.columns([1, 1, 4]) if due_now else st.columns([1, 5])
        if due_now:
            c[0].button("Done +14d", key=f"bfd{bid}", help="Followed up - check in again in 14 days", on_click=act,
                        args=(lambda s: ST.update_brand(s, bid, follow_up=day + dt.timedelta(days=14)), "Next follow-up in 14 days"))
        with c[1 if due_now else 0].popover("Edit"):
            st.selectbox("Status", ST.BRAND_STATUSES, index=ST.BRAND_STATUSES.index(b.status), key=f"bst{bid}",
                         format_func=lambda x: f"{ST.BRAND_ICON[x]} {x}")
            st.date_input("Next follow-up", value=b.follow_up, key=f"bfu{bid}")
            st.text_input("Contact (person, email, PR agency)", value=b.contact, key=f"bct{bid}")
            st.text_area("Notes", value=b.notes, key=f"bnt{bid}", height=90)
            st.button("Save", key=f"bsv{bid}", on_click=act, args=(lambda s: ST.update_brand(
                s, bid, status=val(f"bst{bid}"), follow_up=val(f"bfu{bid}"), contact=val(f"bct{bid}", ""),
                notes=val(f"bnt{bid}", "")), "Brand saved"))


def page_studio() -> None:
    st.title("🎬 Studio")
    page_principle("studio")
    st.caption("Run it like a job: shoot what's planned, post on schedule, and turn every post into the next brand conversation.")
    sb = ST.scoreboard(s, day)
    m = st.columns(4)
    m[0].metric("Posted this month", sb["posted_this_month"])
    m[1].metric("In production", sb["in_production"])
    m[2].metric("Active brands", sb["brands_active"])
    m[3].metric("Paying brands", sb["paid_brands"])
    ag = ST.due(s, day)
    if ag:
        with st.container(border=True):
            st.markdown("**🔥 Needs you today**")
            for c in ag.shoots:
                st.markdown(f"- 🎬 Shoot: **{c.title}**" + (f" ({c.brand.name})" if c.brand else ""))
            for c in ag.posts:
                st.markdown(f"- 📤 Post: **{c.title}** - {c.status}")
            for b in ag.follow_ups:
                st.markdown(f"- 💬 Follow up: **{b.name}**" + (f" · {b.contact}" if b.contact else ""))
    SS.setdefault("studio_view", "Content")
    view = st.segmented_control("Studio view", ["Content", "Brands"], key="studio_view", label_visibility="collapsed") or "Content"
    if view == "Content":
        bl = ST.brands(s)
        with st.expander("➕ New piece"):
            st.text_input("Working title", key="sn_t", placeholder="e.g. Vendetta - 15s cinematic commercial")
            c = st.columns(3)
            c[0].selectbox("Brand", [None] + [b.id for b in bl], key="sn_b", index=0,
                           format_func=lambda i: "- none (own content)" if i is None else next(b.name for b in bl if b.id == i))
            c[1].date_input("Shoot date", value=None, key="sn_sd")
            c[2].date_input("Post date", value=None, key="sn_pd")
            st.text_input("Platform", key="sn_pf", placeholder="Instagram, TikTok, YouTube")
            st.text_area("Concept & shot list", key="sn_pl", height=100,
                         placeholder="Look, location, wardrobe, shots, hook. e.g. dark set, gold reflections, slow motion")
            st.button("Add piece", type="primary", key="sn_add", on_click=act, args=(lambda s: ST.add_content(
                s, val("sn_t", ""), day, brand_id=val("sn_b"), shoot_date=val("sn_sd"), post_date=val("sn_pd"),
                platform=val("sn_pf", ""), plan=val("sn_pl", "")), "Piece added"))
        rows = ST.content(s)
        if not rows:
            st.caption("Nothing in production yet. Add your first piece above.")
        for status, label in (("planned", "📋 Planned"), ("shot", "🎬 Shot - edit next"), ("edited", "✂️ Edited - post next"),
                              ("idea", "💡 Ideas"), ("posted", "✅ Posted")):
            group = [c for c in rows if c.status == status]
            if status == "posted":
                group = group[:10]
            if group:
                st.markdown(f"**{label}** ({len(group)})")
                for c in group:
                    content_card(c)
    else:
        with st.expander("➕ Add brand"):
            c = st.columns(2)
            c[0].text_input("Brand", key="bn_n", placeholder="e.g. Valentino Beauty")
            c[1].selectbox("Status", ST.BRAND_STATUSES, key="bn_s", format_func=lambda x: f"{ST.BRAND_ICON[x]} {x}")
            st.text_input("Contact (person, email, PR agency)", key="bn_c")
            st.date_input("Follow up on", value=None, key="bn_f")
            st.text_area("Notes", key="bn_nt", height=80, placeholder="What they sent, what they're launching next, what you pitched")
            st.button("Add brand", type="primary", key="bn_add", on_click=act, args=(lambda s: ST.add_brand(
                s, val("bn_n", ""), day, contact=val("bn_c", ""), status=val("bn_s"), follow_up=val("bn_f"),
                notes=val("bn_nt", "")), "Brand added"))
        st.caption("🎯 prospect · 🎁 gifted · 💬 talking · 💰 paid · 💤 paused. Posting brand content sets a follow-up "
                   f"{ST.FOLLOW_UP_AFTER_POST} days later - ask about upcoming launches and paid work.")
        for b in ST.brands(s):
            brand_card(b)


# ------------------------------------------------------------------ capital plan
def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def phase_item_row(it, phases_all) -> None:
    got = CP.item_progress(it)
    frac = float(got / it.amount) if it.amount else 0.0
    done = got >= it.amount
    due = f" · by {it.due:%b} {it.due.day}" if it.due else ""
    fund = f" · 🔗 {it.fund.name}" if it.fund else " · :gray[not linked to Money]"
    c = st.columns([5, 1])
    c[0].markdown(f"{'✅' if done else CP.CATEGORIES[it.category].split()[0]} **{it.title}** · "
                  f"{M.fmt(got)} of {M.fmt(it.amount)}{due}{fund}")
    c[0].progress(min(1.0, frac))
    with c[1].popover("⋯", use_container_width=True):
        k = f"pi{it.id}"
        if not it.fund_id:
            st.button(f"Create a Money fund for it", key=f"{k}cf", type="primary", on_click=act, args=(
                lambda s, i=it.id: CP.create_fund_for(s, i, day), "Fund created - record money there and this bar fills"))
            funds = [f for sp in M.SPACES for f in M.funds_in(s, sp) if f.kind in ("save", "debt")]
            st.selectbox("…or link an existing fund", [None] + [f.id for f in funds], key=f"{k}lf",
                         format_func=lambda i: "-" if i is None else next(f"{f.name} ({M.SPACES[f.space]})" for f in funds if f.id == i))
            st.button("Link", key=f"{k}lb", on_click=act, args=(lambda s, i=it.id, k=k: CP.link_fund(s, i, val(f"{k}lf")), "Linked"))
            st.text_input("…or set funded so far $", value=str(it.funded or ""), key=f"{k}mf")
            st.button("Save funded", key=f"{k}mb", on_click=act, args=(lambda s, i=it.id, k=k: CP.set_funded(s, i, val(f"{k}mf", "0")), "Saved"))
        else:
            st.caption("This bar follows its Money fund: set aside or pay there.")
            st.button("Unlink fund", key=f"{k}ul", on_click=act, args=(lambda s, i=it.id: CP.link_fund(s, i, None), "Unlinked"))
        st.divider()
        st.text_input("Amount $", value=str(it.amount), key=f"{k}am")
        st.date_input("Due", value=it.due, key=f"{k}du")
        st.selectbox("Phase", [p.id for p in phases_all], index=[p.id for p in phases_all].index(it.phase_id), key=f"{k}ph",
                     format_func=lambda i: next(f"Phase {p.number} · {p.name}" for p in phases_all if p.id == i))
        st.button("Save", key=f"{k}sv", on_click=act, args=(lambda s, i=it.id, k=k: CP.update_item(
            s, i, amount=val(f"{k}am"), due=val(f"{k}du"), phase_id=val(f"{k}ph")), "Item saved"))
        st.button("Remove", key=f"{k}rm", on_click=act, args=(lambda s, i=it.id: CP.remove_item(s, i), "Removed"))


def phase_card(v, phases_all) -> None:
    p = v.phase
    current = p.start and p.end and p.start <= day <= p.end
    with st.container(border=True):
        dates = f"{p.start:%b %d} – {p.end:%b %d, %Y}" if p.start else "after the plan · discretionary"
        st.markdown(f"### {'🔥 ' if current else ''}Phase {p.number} · {p.name}" if p.start else f"### {p.name}")
        st.caption(f"{dates} · **{v.countdown}** · {v.complete} of {len(p.items)} done")
        if p.focus:
            st.markdown(p.focus)
        st.progress(min(1.0, v.fraction), text=f"💰 {M.fmt(v.done)} of {M.fmt(v.needs)} funded ({_pct(min(1.0, v.fraction))})")
        if p.start:
            st.progress(v.time_used, text=f"⏳ {_pct(v.time_used)} of the phase's time used")
        if v.money:
            m = v.money
            line = (f"Forecast savings in this window {M.fmt(m.forecast)} + carried in {M.fmt(m.carry_in)} = "
                    f"**{M.fmt(m.available)}** available vs **{M.fmt(m.needs)}** planned → ")
            line += (f":green[{M.fmt(m.carry_out)} carries over]" if m.carry_out >= 0 else f":red[{M.fmt(m.gap)} gap]")
            st.markdown(line)
            if m.gap > 0:
                avg, margin, tax = CP.booking_assumptions(s)
                from lifeos.engines import capital as CE
                st.markdown("**In order** - money goes to the first item until it's covered, then the next:")
                running = M.ZERO
                for it, short in CP.deployment(v):
                    running += short
                    if short <= 0:
                        st.markdown(f"- ✅ {it.title}: covered by money already in hand")
                        continue
                    extra = ""
                    if avg:
                        n, per = CE.bookings_needed(running, avg, margin, tax)
                        extra = f" → about **{n} paid bookings** to reach this point"
                    st.markdown(f"- {it.title}: short {M.fmt(short)} (running total {M.fmt(running)}){extra}")
                if avg:
                    per = CE.bookings_needed(M.ZERO, avg, margin, tax)[1]
                    st.caption(f"🌊 Bookings at {M.fmt(avg)} × {margin}% margin, keeping {tax}% for taxes = {M.fmt(per)} "
                               "profit each. Living costs keep running in months without paychecks. Or add income - ⚡ What if.")
        for it in p.items:
            phase_item_row(it, phases_all)
        if p.exit_position:
            st.caption(f"🏁 Exit position: {p.exit_position}")
        with st.expander("➕ Add to this phase"):
            k = f"pa{p.id}"
            c = st.columns([3, 1, 1, 1])
            c[0].text_input("What for", key=f"{k}t", placeholder="e.g. Jet ski #3")
            c[1].text_input("Amount $", key=f"{k}a")
            c[2].selectbox("Type", list(CP.CATEGORIES), key=f"{k}c", format_func=lambda x: CP.CATEGORIES[x])
            c[3].date_input("Due", value=None, key=f"{k}d")
            st.button("Add", key=f"{k}b", on_click=act, args=(lambda s, i=p.id, k=k: CP.add_item(
                s, i, title=val(f"{k}t", ""), amount=val(f"{k}a", ""), category=val(f"{k}c"), due=val(f"{k}d")), "Added"))


def page_capital() -> None:
    st.title("🧭 Capital Plan")
    page_principle("capital")
    vault_level_strip()
    st.caption("Where every dollar goes, phase by phase, based on the income you expect. Bars fill as you set money "
               "aside or pay in Money - so the plan always reflects what really happened.")
    r = CP.report(s, day)
    if not r.phases:
        st.info("No plan yet. Import your plan file (📥 below) or add income and phases.")
    c = st.columns(4)
    c[0].metric("Mission funded", M.fmt(r.done), help=f"of {M.fmt(r.total)} · {r.complete} of {r.count} objectives done")
    if r.milestones:
        d0, lab = r.milestones[0]
        c[1].metric("Next milestone", "today" if d0 == day else f"in {(d0 - day).days} days", help=f"{d0:%b %d}: {lab}")
    else:
        c[1].metric("Next milestone", "-")
    delta = r.actual_to_date - r.forecast_to_date
    c[2].metric("Income vs forecast", M.fmt(r.actual_to_date), delta=None if not r.forecast_to_date else
                f"{'+' if delta >= 0 else '-'}{M.fmt(abs(delta))} vs {M.fmt(r.forecast_to_date)} expected",
                help="Take-home you've logged vs what the forecast expected by today.")
    c[3].metric("Debts outside the plan", len(r.unplanned_debts))
    if r.total:
        st.progress(min(1.0, float(r.done / r.total)),
                    text=f"🎯 Total mission: {_pct(float(r.done / r.total))} · {r.complete} of {r.count} objectives")
    if r.unplanned_debts:
        st.warning("💳 Not in any phase yet: " + ", ".join(f"**{f.name}** ({M.fmt(M.remaining(f))})" for f in r.unplanned_debts)
                   + ". Add them to a phase (or a monthly payment in the Debt playbook), or the plan is short by that much.")
    gaps = [v for v in r.phases if v.money and v.money.gap > 0]
    for v in gaps:
        st.info(f"Phase {v.phase.number} is short **{M.fmt(v.money.gap)}** on current income. See the phase for "
                f"ways to close it.")
    for v in r.phases:
        phase_card(v, [x.phase for x in r.phases])
    if r.milestones:
        with st.expander("🗓️ Key dates"):
            for d0, lab in r.milestones[:20]:
                st.markdown(f"- **{d0:%a %b %d, %Y}** · {lab} :gray[· in {(d0 - day).days} days]")
    t = st.tabs(["📈 Forecast", "💵 Log income", "⚙️ Income & assumptions", "⚡ What if", "📥 Import plan"])
    with t[0]:
        if r.month_rows:
            st.dataframe([{"Month": f"{m.month:%B %Y}", "Take-home": M.fmt(m.net), "Savings after living": M.fmt(m.savings),
                           "Cumulative": M.fmt(m.cumulative)} for m in r.month_rows], hide_index=True, use_container_width=True)
            st.caption(f"Living costs {M.fmt(CP.living_monthly(s))}/month are subtracted every month, including months "
                       "without paychecks. Before debt payments and purchases.")
            win = CP.plan_window(s)
            with st.expander("Week by week"):
                from lifeos.engines import capital as CE
                srcs = CP.sources(s)
                rows = CE.weekly(CP._engine_sources(s), CP.living_monthly(s), srcs[0].first_date if srcs else win[0], win[1])
                names = {x.id: x.name for x in srcs}
                st.dataframe([{"Week ending": f"{w.day:%b %d}", **{names[k]: M.fmt(v) for k, v in w.by_source.items()},
                               "Saved so far*": M.fmt(w.cumulative)} for w in rows], hide_index=True, use_container_width=True)
                st.caption("*After prorated living costs, before debts and purchases.")
        else:
            st.caption("Add income sources to see the forecast.")
    with t[1]:
        srcs = CP.sources(s)
        c = st.columns([2, 1, 1, 1])
        c[0].selectbox("From", [None] + [x.id for x in srcs], key="ci_src",
                       format_func=lambda i: "Other" if i is None else next(x.name for x in srcs if x.id == i))
        c[1].text_input("Take-home $", key="ci_amt")
        c[2].date_input("Arrived", value=day, key="ci_day")
        c[3].markdown("&nbsp;")
        c[3].button("Log it", type="primary", key="ci_add", on_click=act, args=(lambda s: CP.log_income(
            s, val("ci_amt", ""), val("ci_day"), day, val("ci_src")), "Income logged - now split it in Money → Got paid?"))
        st.caption("Then use **Money → 💵 Got paid? Split it** to put it where the plan says.")
        ents = CP.income_entries(s)[:20]
        if ents:
            names = {x.id: x.name for x in CP.sources(s, active_only=False)}
            st.dataframe([{"Day": f"{e.day:%b %d, %Y}", "From": names.get(e.source_id, "Other"), "Take-home": M.fmt(e.amount)}
                          for e in ents], hide_index=True, use_container_width=True)
    with t[2]:
        for x in CP.sources(s):
            if x.kind == "weekly":
                st.markdown(f"- **{x.name}** · {M.fmt(x.rate)}/hr · {x.hours_first or x.hours}h first, {x.hours}h after · "
                            f"weekly {x.first_date:%b %d} – {x.end_date:%b %d, %Y}" if x.end_date else "" + f" · {x.take_home_pct}% take-home")
            else:
                st.markdown(f"- **{x.name}** · {M.fmt(x.amount)} gross on {x.first_date:%b %d, %Y} · {x.take_home_pct}% take-home")
        c = st.columns(4)
        c[0].text_input("Living costs per month $", value=str(CP.living_monthly(s) or ""), key="cs_liv")
        avg, margin, tax = CP.booking_assumptions(s)
        c[1].text_input("Avg booking $", value="" if avg is None else str(avg), key="cs_avg")
        c[2].text_input("Operating margin %", value=str(margin), key="cs_mar")
        c[3].text_input("Tax reserve %", value=str(tax), key="cs_tax")
        st.button("Save assumptions", key="cs_save", on_click=act, args=(lambda s: (
            CP.set_living_monthly(s, val("cs_liv", "0") or "0"),
            CP.set_booking_assumptions(s, val("cs_avg"), val("cs_mar"), val("cs_tax"))), "Assumptions saved"))
        with st.expander("➕ Add income"):
            c = st.columns(3)
            c[0].text_input("Name", key="cn_name", placeholder="e.g. Part-time GRC contract")
            c[1].selectbox("Kind", ["weekly", "semimonthly", "one_time"], key="cn_kind",
                           format_func=lambda k: {"weekly": "Weekly paycheck (hourly)", "semimonthly": "Salary, twice a month",
                                                  "one_time": "One-time payment"}[k])
            c[2].text_input("Take-home %", value="80", key="cn_pct")
            c = st.columns(5)
            c[0].text_input("Hourly rate $", key="cn_rate")
            c[1].text_input("Hours (first check)", key="cn_h1")
            c[2].text_input("Hours (regular)", key="cn_h")
            c[3].text_input("Gross $ (one-time, or per salary check)", key="cn_amt",
                            help="Salary twice a month: annual gross / 24.")
            c[4].date_input("First payday / date", value=None, key="cn_first")
            c = st.columns(2)
            c[0].date_input("Last payday (weekly / salary)", value=None, key="cn_end")
            c[1].text_input("Salary pay days", value="1, 15", key="cn_pdays", help="Twice a month: the two days, e.g. 1, 15.")
            st.button("Add income", key="cn_add", on_click=act, args=(lambda s: CP.add_source(
                s, name=val("cn_name", ""), kind=val("cn_kind"), first_date=val("cn_first") or day,
                take_home_pct=val("cn_pct", "80") or "80", rate=val("cn_rate"), hours_first=val("cn_h1"), hours=val("cn_h"),
                end_date=val("cn_end"), amount=val("cn_amt"), pay_days=val("cn_pdays", "1, 15")),
                "Income added to the forecast"))
    with t[3]:
        rows = CP.accelerate(s, day)
        if rows:
            st.markdown("Extra saved each week, from today to the end of the plan:")
            st.dataframe([{"Extra per week": M.fmt(a), "By the end of the plan": M.fmt(b)} for a, b in rows],
                         hide_index=True, use_container_width=True)
            st.caption("A part-time contract or freelance work, without 80-hour weeks. Add it under ⚙️ Income & "
                       "assumptions and every phase updates.")
    with t[4]:
        st.caption("Your plan file stays private: keep it in `data/plans/` (ignored by Git). Importing replaces the "
                   "phases and income sources; Money funds and logged income are never touched.")
        up = st.file_uploader("Upload your plan file (.yaml)", type=["yaml", "yml", "txt"], key="cp_upload")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", type="primary", key="cp_imp_up", on_click=act, args=(
                lambda s, t_=text: CP.import_plan_text(s, t_, day), "Plan imported"))
        st.caption("…or import from a file in the LIFE OS folder:")
        st.text_input("Path to the plan file", value="data/plans/capital-plan.yaml", key="cp_path")
        st.button("Import", key="cp_imp", on_click=act, args=(lambda s: CP.import_plan(s, val("cp_path", ""), day),
                  "Plan imported"))


# ------------------------------------------------------------------ family (custody & co-parenting)
CELL = {"me": "🟢", "other": "🔵", "split": "🟣", None: "▫️"}


def fam_calendar() -> None:
    from lifeos.engines import family as FE
    SS.setdefault("fam_month", day.replace(day=1))
    c = st.columns([1, 2, 1])
    if c[0].button("◀ Prev", key="fam_prev"):
        m = SS["fam_month"]
        SS["fam_month"] = (m - dt.timedelta(days=1)).replace(day=1)
    if c[2].button("Next ▶", key="fam_next"):
        m = SS["fam_month"]
        SS["fam_month"] = (m + dt.timedelta(days=32)).replace(day=1)
    m = SS["fam_month"]
    c[1].markdown(f"### {m:%B %Y}")
    lo = m
    hi = (m + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    rows = {d.day: d for d in F.days_between(s, lo, hi)}
    st_ = F.time_stats(s, lo, hi)
    k = st.columns(4)
    k[0].metric("Scheduled with you", "-" if st_.scheduled_pct is None else f"{round(st_.scheduled_pct * 100)}%",
                help=f"{st_.scheduled_mine:g} of {st_.scheduled_days} scheduled overnights · target {F.target_pct(s)}%")
    k[1].metric("Actually with you", "-" if st_.actual_pct is None else f"{round(st_.actual_pct * 100)}%",
                help=f"{st_.actual_mine:g} of {st_.actual_days} logged overnights")
    k[2].metric("Changes from schedule", len(st_.deviations))
    k[3].metric("If proposals accepted", f"{st_.proposal_change:+g} nights",
                help="Pending requests to change the schedule this month, counted in overnights.")
    st.caption("Each day shows scheduled / actual overnight. 🟢 you · 🔵 other parent · 🟣 split · ▫️ not set · "
               "⚠️ a proposed change is pending.")
    head = st.columns(7)
    for i, name in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
        head[i].markdown(f"**{name}**")
    for week in FE.month_grid(m.year, m.month):
        cols = st.columns(7)
        for i, d in enumerate(week):
            if d is None:
                continue
            r = rows.get(d)
            sch, act_ = (r.scheduled, r.actual) if r else (None, None)
            warn = " ⚠️" if r and r.proposed and r.proposed != r.scheduled else ""
            today_mark = " **•**" if d == day else ""
            cols[i].markdown(f"{d.day}{today_mark}  \n{CELL[sch]} / {CELL[act_]}{warn}")
    with st.expander("✏️ Log or change a day"):
        c = st.columns(4)
        c[0].date_input("Day", value=day, key="fd_day")
        opts = [None, "me", "other", "split"]
        lab = lambda x: "- not set" if x is None else F.WHO_LABEL[x]
        c[1].selectbox("Scheduled", opts, key="fd_sch", format_func=lab)
        c[2].selectbox("Actual", opts, key="fd_act", format_func=lab)
        c[3].selectbox("Proposed change", opts, key="fd_pro", format_func=lab)
        st.text_input("Proposal (what was asked, by whom, when)", key="fd_pn")
        st.text_input("Note - facts only (exchange time, delays, appointments)", key="fd_note")
        st.button("Save day", type="primary", key="fd_save", on_click=act, args=(lambda s: F.set_day(
            s, val("fd_day"), scheduled=val("fd_sch"), actual=val("fd_act"), proposed=val("fd_pro"),
            proposal_note=val("fd_pn", ""), note=val("fd_note", "")), "Day saved"))
    with st.expander("🔁 Fill a pattern (e.g. your regular days)"):
        c = st.columns(4)
        c[0].date_input("From", value=lo, key="fr_lo")
        c[1].date_input("To", value=hi, key="fr_hi")
        c[2].selectbox("Field", ["scheduled", "actual", "proposed"], key="fr_field")
        c[3].selectbox("With", ["me", "other", "split"], key="fr_who", format_func=lambda x: F.WHO_LABEL[x])
        st.multiselect("Weekdays", list(range(7)), key="fr_wd",
                       format_func=lambda i: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i])
        st.button("Fill", key="fr_go", on_click=act, args=(lambda s: F.set_range(
            s, val("fr_lo"), val("fr_hi"), val("fr_wd", []), val("fr_field"), val("fr_who")), "Pattern saved"))
    notes = [r for r in rows.values() if r.note or r.proposal_note]
    if notes:
        st.markdown("**This month's notes**")
        for r in sorted(notes, key=lambda x: x.day):
            st.markdown(f"- **{r.day:%a %b %d}** · " + " · ".join(x for x in (
                f"proposal: {r.proposal_note}" if r.proposal_note else "", r.note) if x))


def fam_records(kind: str, fields: str = "") -> None:
    rows = F.entries(s, kind)
    k = f"fe{kind}"
    with st.expander(f"➕ Add {F.KINDS[kind].split(' ', 1)[1].lower()}", expanded=not rows):
        c = st.columns([1, 3])
        c[0].date_input("Date", value=day if kind in ("chronology", "comms") else None, key=f"{k}d")
        c[1].text_input("One line", key=f"{k}t")
        if kind == "chronology":
            st.selectbox("Type", list(F.FACT_TYPES), key=f"{k}c", format_func=lambda x: F.FACT_TYPES[x])
        if kind == "evidence":
            st.selectbox("Folder", F.EVIDENCE_FOLDERS, key=f"{k}c")
        extra_keys = {"issue": [("risk", "Risk"), ("control", "Proposed control"), ("next", "Next action")],
                      "provision": [("preferred", "Preferred position"), ("fallback", "Fallback"),
                                    ("interest", "The interest underneath (why it matters for your son)")]}.get(kind, [])
        for ek, label in extra_keys:
            st.text_input(label, key=f"{k}x{ek}")
        st.text_area("Details" if kind != "comms" else "What was said or asked - factual summary, no commentary",
                     key=f"{k}det", height=80)
        if kind in ("chronology", "evidence", "comms", "issue"):
            st.text_input("Where the proof is kept (folder / file name)", key=f"{k}ev")
        st.button("Save", type="primary", key=f"{k}save", on_click=act, args=(lambda s: F.add_entry(
            s, kind, val(f"{k}t", ""), day=val(f"{k}d"), details=val(f"{k}det", ""), category=val(f"{k}c", "") or "",
            evidence_ref=val(f"{k}ev", ""), extra={ek: val(f"{k}x{ek}", "") for ek, _ in extra_keys if val(f"{k}x{ek}")}),
            "Saved"))
    for e in rows:
        date = f"**{e.day:%b %d, %Y}** · " if e.day else ""
        with st.container(border=True):
            tag = F.FACT_TYPES.get(e.category, e.category)
            st.markdown(f"{date}{e.title}" + (f" :gray[· {tag}]" if tag else "") +
                        (f" :orange[· {e.status}]" if kind in ("issue", "question", "provision") else ""))
            ex = e.extra or {}
            bits = [f"**{lbl}:** {ex[key]}" for key, lbl in (("preferred", "Preferred"), ("fallback", "Fallback"),
                                                             ("interest", "Interest"), ("risk", "Risk"),
                                                             ("control", "Control"), ("next", "Next"))
                    if ex.get(key)]
            if ex.get("corrects"):
                bits.append(f"_Corrects record #{ex['corrects']}_")
            if bits:
                st.markdown("  \n".join(bits))
            if e.details:
                st.caption(e.details)
            if e.evidence_ref:
                st.caption(f"📎 {e.evidence_ref}")
            if kind == "chronology":
                linked_line(e, ["factor", "evidence", "authority"])
            if kind in ("chronology", "evidence"):
                links_editor(e, ["factor", "evidence", "authority"] if kind == "chronology" else ["chronology", "control"])
            if kind in F.APPEND_ONLY:
                with st.popover("Add a correction"):
                    st.text_area("Correction", key=f"cor{e.id}")
                    st.button("Save correction", key=f"cors{e.id}", on_click=act, args=(
                        lambda s, i=e.id: F.correct(s, i, val(f"cor{i}", ""), day), "Correction added"))
            elif kind in ("issue", "question", "provision"):
                opts = list(F.ISSUE_STATUS if kind == "issue" else F.PROVISION_STATUS if kind == "provision"
                            else ("open", "answered"))
                with st.popover("Update"):
                    st.selectbox("Status", opts, index=opts.index(e.status) if e.status in opts else 0, key=f"fs{e.id}")
                    st.text_area("Notes / answer", value=e.details, key=f"fn{e.id}")
                    st.button("Save", key=f"fsv{e.id}", on_click=act, args=(lambda s, i=e.id: F.update_entry(
                        s, i, status=val(f"fs{i}"), details=val(f"fn{i}", "")), "Updated"))


RATING_ICON = {"critical": "🟥", "high": "🟧", "medium": "🟨", "low": "🟩", "not rated": "⬜"}
COVER_ICON = {"supported": "🟢", "weak": "🟡", "gap": "🔴"}


def links_editor(e, kinds: list[str]) -> None:
    """Popover to tie a record to facts, evidence, laws, factors, risks or controls."""
    with st.popover("🔗 Links"):
        for k in kinds:
            pool = F.entries(s, k)
            cur = [x.id for x in F.linked(s, e.id, k)]
            st.multiselect(F.KINDS[k], [x.id for x in pool], default=cur, key=f"lk{e.id}{k}",
                           format_func=lambda i, pool=pool: next((x.title[:70] for x in pool if x.id == i), str(i)))
        st.button("Save links", key=f"lks{e.id}", on_click=act, args=(lambda s, eid=e.id: [
            F.set_links(s, eid, k, val(f"lk{eid}{k}", [])) for k in kinds], "Links saved"))


def linked_line(e, kinds: list[str]) -> None:
    bits = []
    for k in kinds:
        xs = F.linked(s, e.id, k)
        if xs:
            label = F.KINDS[k].split(" ", 1)[0]
            bits.append(label + " " + "; ".join(
                (x.extra or {}).get("citation") and f"{x.title.split(' - ')[0]} ({x.extra['citation']})" or x.title[:90]
                for x in xs))
    if bits:
        st.caption("  \n".join(bits))


def grc_dashboard() -> None:
    from lifeos.engines import family as FE
    if not F.entries(s, "factor"):
        st.info("Start by loading the NY custody framework: best-interests factors, key statutes and cases, and "
                "conduct rules. Everything starts as 'verify with your attorney'.")
        st.button("📚 Load the NY custody framework", type="primary", key="grc_load", on_click=act,
                  args=(lambda s: F.load_framework(s), "Framework loaded"))
        return
    risks = [r for r in F.risk_register(s) if r.status != "closed"]
    crit = sum(1 for r in risks if FE.rating(F.risk_scores(r)[1] or F.risk_scores(r)[0]) in ("critical", "high"))
    cov = F.factor_coverage(s)
    sup = sum(1 for c in cov if c["status"] == "supported")
    ctrls = F.entries(s, "control")
    oper = sum(1 for c in ctrls if c.status == "operating")
    pct, weeks = F.compliance(s)
    m = st.columns(4)
    m[0].metric("High / critical risks", crit, help="Ranked by residual score once you've rated it, else inherent.")
    m[1].metric("Factors supported", f"{sup}/{len(cov)}", help="A factor is supported when at least one verified fact "
                "with evidence is linked to it.")
    m[2].metric("Controls operating", f"{oper}/{len(ctrls)}")
    m[3].metric("Conduct compliance", "-" if pct is None else f"{round(pct * 100)}%", help=f"Last {weeks} weekly check(s)")
    c = st.columns([1, 1])
    with c[0]:
        st.markdown("**Risk heat map** (likelihood ↑ × impact →)")
        hm = FE.heatmap([((r.extra or {}).get("residual_likelihood") or (r.extra or {}).get("likelihood"),
                          (r.extra or {}).get("residual_impact") or (r.extra or {}).get("impact")) for r in risks])
        for li in range(5, 0, -1):
            row = st.columns(6)
            row[0].caption(f"L{li}")
            for im in range(1, 6):
                n = hm.get((li, im), 0)
                icon = RATING_ICON[FE.rating(li * im)]
                row[im].markdown(f"{icon} **{n}**" if n else f"{icon}")
        st.caption("I1 … I5 left to right · 🟥 critical 🟧 high 🟨 medium 🟩 low")
    with c[1]:
        st.markdown("**Best-interests factors - how well your record covers them**")
        for x in cov:
            st.markdown(f"{COVER_ICON[x['status']]} {x['factor'].title} :gray[· {x['facts']} fact(s), "
                        f"{x['with_evidence']} with evidence · {x['laws']} law(s)]")
    st.markdown("**Top risks**")
    for r in risks[:5]:
        inh, res = F.risk_scores(r)
        st.markdown(f"- {RATING_ICON[FE.rating(res or inh)]} **{r.title}** :gray[· inherent {inh or '-'} → residual "
                    f"{res or '-'} · {len(F.linked(s, r.id, 'control'))} control(s)]")
    g = F.gaps(s)
    if g:
        with st.expander(f"🔍 Gaps in the record ({len(g)})", expanded=True):
            for x in g[:25]:
                st.markdown(f"- {x}")
    with st.expander("🧾 This week's conduct check"):
        rules = F.entries(s, "conduct")
        for r in rules:
            st.checkbox(r.title, value=True, key=f"att{r.id}")
        st.text_area("If you missed one: what happened, and what you'll do differently", key="att_note", height=70)
        st.button("Record this week", key="att_save", on_click=act, args=(lambda s: F.attest(
            s, day, {r.id: bool(val(f"att{r.id}", True)) for r in rules}, val("att_note", "")), "Weekly check recorded"))


def grc_risks() -> None:
    from lifeos.engines import family as FE
    st.caption("Risk = what could cost you parenting time or decision-making. Rate likelihood and impact 1-5, link the "
               "controls that reduce it, then rate the residual (after controls). Never score the other parent.")
    for r in F.risk_register(s):
        inh, res = F.risk_scores(r)
        x = r.extra or {}
        with st.container(border=True):
            st.markdown(f"{RATING_ICON[FE.rating(res or inh)]} **{r.title}** :gray[· {r.status} · {x.get('treatment', '')}]  \n"
                        f"Inherent L{x.get('likelihood') or '-'}×I{x.get('impact') or '-'} = **{inh or '-'}** · "
                        f"Residual L{x.get('residual_likelihood') or '-'}×I{x.get('residual_impact') or '-'} = **{res or '-'}**")
            if r.details:
                st.caption(r.details)
            linked_line(r, ["control", "factor", "authority", "chronology"])
            c = st.columns([1, 1, 4])
            with c[0].popover("Rate"):
                cc = st.columns(2)
                opts = [None, 1, 2, 3, 4, 5]
                for col, key, lab in ((cc[0], "likelihood", "Likelihood"), (cc[1], "impact", "Impact"),
                                      (cc[0], "residual_likelihood", "Residual likelihood"),
                                      (cc[1], "residual_impact", "Residual impact")):
                    col.selectbox(lab, opts, index=opts.index(x.get(key)), key=f"rr{r.id}{key}",
                                  format_func=lambda v: "-" if v is None else str(v))
                st.selectbox("Treatment", list(F.TREATMENTS), index=list(F.TREATMENTS).index(x.get("treatment", "mitigate")),
                             key=f"rr{r.id}t")
                st.selectbox("Status", list(F.RISK_STATUS), index=list(F.RISK_STATUS).index(r.status) if r.status in F.RISK_STATUS else 0,
                             key=f"rr{r.id}s")
                st.button("Save", key=f"rr{r.id}b", on_click=act, args=(lambda s, i=r.id: (F.rate_risk(
                    s, i, likelihood=val(f"rr{i}likelihood"), impact=val(f"rr{i}impact"),
                    residual_likelihood=val(f"rr{i}residual_likelihood"), residual_impact=val(f"rr{i}residual_impact"),
                    treatment=val(f"rr{i}t")), F.update_entry(s, i, status=val(f"rr{i}s"))), "Risk updated"))
            with c[1]:
                links_editor(r, ["control", "factor", "authority", "chronology"])
    with st.expander("➕ Add a risk"):
        st.text_input("Risk", key="nr_t", placeholder="e.g. No order, so the current pattern becomes the status quo")
        cc = st.columns(3)
        cc[0].selectbox("Likelihood", [None, 1, 2, 3, 4, 5], key="nr_l", format_func=lambda v: "-" if v is None else str(v))
        cc[1].selectbox("Impact", [None, 1, 2, 3, 4, 5], key="nr_i", format_func=lambda v: "-" if v is None else str(v))
        cc[2].selectbox("Treatment", list(F.TREATMENTS), key="nr_tr")
        st.button("Add risk", key="nr_b", on_click=act, args=(lambda s: F.add_risk(
            s, val("nr_t", ""), likelihood=val("nr_l"), impact=val("nr_i"), treatment=val("nr_tr")), "Risk added"))
    st.markdown("### 🛡️ Controls")
    st.caption("What you do to reduce a risk. 'Operating' means you can show it happening (e.g. the comms log).")
    for c_ in F.entries(s, "control"):
        x = c_.extra or {}
        with st.container(border=True):
            icon = {"operating": "🟢", "designed": "🟡", "not operating": "🔴"}.get(c_.status, "⬜")
            st.markdown(f"{icon} **{c_.title}** :gray[· {x.get('type', '')} · {c_.status}"
                        + (f" · {x['frequency']}" if x.get("frequency") else "") + "]")
            linked_line(c_, ["risk", "evidence"])
            cc = st.columns([1, 1, 4])
            with cc[0].popover("Status"):
                st.selectbox("Status", list(F.CONTROL_STATUS), index=list(F.CONTROL_STATUS).index(c_.status)
                             if c_.status in F.CONTROL_STATUS else 0, key=f"cs{c_.id}")
                st.button("Save", key=f"csb{c_.id}", on_click=act, args=(lambda s, i=c_.id: F.update_entry(
                    s, i, status=val(f"cs{i}")), "Control updated"))
            with cc[1]:
                links_editor(c_, ["risk", "evidence"])
    with st.expander("➕ Add a control"):
        cc = st.columns([3, 1, 1])
        cc[0].text_input("Control", key="nc_t", placeholder="e.g. Use a co-parenting app for all scheduling")
        cc[1].selectbox("Type", list(F.CONTROL_TYPES), key="nc_ty")
        cc[2].text_input("How often", key="nc_f", placeholder="every message")
        st.button("Add control", key="nc_b", on_click=act, args=(lambda s: F.add_control(
            s, val("nc_t", ""), ctype=val("nc_ty"), frequency=val("nc_f", "")), "Control added"))
    st.markdown("### ⚖️ Issues")
    fam_records("issue")


def grc_law() -> None:
    st.caption("Laws and cases, each tied to the best-interests factors it speaks to. Summaries are paraphrases for "
               "organizing your case - verify each one with your attorney or the official source, and never cite one "
               "in a filing without that check. Cases are cited, not linked; look them up through the NY courts.")
    for a in F.entries(s, "authority"):
        x = a.extra or {}
        with st.container(border=True):
            badge = f":green-badge[✔ verified - {x.get('verified_by', '')}]" if x.get("verified") else ":orange-badge[verify]"
            link = f" · [official text]({x['url']})" if x.get("url") else ""
            st.markdown(f"📚 **{a.title}** {badge}  \n:gray[{a.category} · {x.get('citation', '')}]{link}")
            st.markdown(a.details)
            linked_line(a, ["factor", "chronology", "risk"])
            cc = st.columns([1, 1, 4])
            if not x.get("verified"):
                with cc[0].popover("Verify"):
                    st.text_input("Confirmed by (attorney, official site)", key=f"av{a.id}")
                    st.button("Mark verified", key=f"avb{a.id}", on_click=act, args=(lambda s, i=a.id: F.verify_authority(
                        s, i, val(f"av{i}", ""), day), "Marked verified"))
            with cc[1]:
                links_editor(a, ["factor", "chronology", "risk"])
    with st.expander("➕ Add a law, case, court rule or order"):
        cc = st.columns([3, 1])
        cc[0].text_input("Title", key="na_t")
        cc[1].selectbox("Type", ["case", "statute", "regulation", "court rule", "order", "agreement", "guide"], key="na_k")
        st.text_input("Citation", key="na_c", placeholder="e.g. 56 N.Y.2d 167 (1982)")
        st.text_input("Official link (statutes/rules only)", key="na_u")
        st.text_area("What it says - in your words", key="na_p", height=80)
        st.button("Add", key="na_b", on_click=act, args=(lambda s: F.add_authority(
            s, title=val("na_t", ""), kind=val("na_k"), citation=val("na_c", ""), principle=val("na_p", ""),
            url=val("na_u", "")), "Added (unverified)"))
    st.markdown("### 📏 Your conduct rules")
    st.caption("The compliance side: rules you hold yourself to, checked weekly on the dashboard.")
    for r in F.entries(s, "conduct"):
        st.markdown(f"- {r.title}")
    c = st.columns([4, 1])
    c[0].text_input("Add a rule", key="ncr_t", label_visibility="collapsed", placeholder="Add a conduct rule")
    c[1].button("Add rule", key="ncr_b", on_click=act, args=(lambda s: F.add_entry(s, "conduct", val("ncr_t", "")), "Rule added"))


def page_family() -> None:
    st.title("👨‍👦 Family")
    page_principle("family")
    st.caption("🔒 Private. Custody and co-parenting records live only in your local database - never in Git, never "
               "sent anywhere. Facts, dates and evidence only. This organizes your case; it isn't legal advice.")
    lo = day.replace(day=1)
    hi = (lo + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    st_ = F.time_stats(s, lo, hi)
    acts = F.actions(s)
    done = sum(F.action_done(s, e) for e, _ in acts)
    nxt = F.next_dates(s, day)
    c = st.columns(4)
    c[0].metric("Parenting time (scheduled)", "-" if st_.scheduled_pct is None else f"{round(st_.scheduled_pct * 100)}%",
                help=f"This month · target {F.target_pct(s)}%")
    c[1].metric("Custody order", F.ORDER_STATUS[F.order_status(s)])
    c[2].metric("Action plan", f"{done}/{len(acts)}")
    c[3].metric("Next date", f"in {(nxt[0][0] - day).days}d" if nxt else "-", help=nxt[0][1] if nxt else None)
    tabs = st.tabs(["🏛️ GRC dashboard", "📅 Calendar", "✅ Action plan", "🕓 Facts", "🗂️ Evidence", "⚠️ Risks & controls",
                    "📚 Rules & law", "💬 Comms log", "📜 Attorney & plan", "📥 Import"])
    with tabs[0]:
        grc_dashboard()
        st.divider()
        if acts:
            st.progress(done / len(acts), text=f"Action plan: {done} of {len(acts)} done")
        open_now = [(e, t) for e, t in acts if not F.action_done(s, e)]
        for e, t in open_now[:6]:
            due = f"{e.day:%a %b %d}" if e.day else ""
            late = e.day and e.day < day
            st.markdown(f"- {'🔴' if late else '⬜'} **{e.title}** · {due} :gray[· tier {e.extra.get('tier', 1)}]")
        if nxt:
            st.markdown("**Coming up (30 days)**")
            for d0, lab in nxt[:8]:
                st.markdown(f"- {d0:%a %b %d} · {lab} :gray[· in {(d0 - day).days} days]")
        c = st.columns([2, 1])
        c[0].selectbox("Custody order status", list(F.ORDER_STATUS), index=list(F.ORDER_STATUS).index(F.order_status(s)),
                       key="fam_order", format_func=lambda x: F.ORDER_STATUS[x])
        c[1].markdown("&nbsp;")
        c[1].button("Save status", key="fam_order_s", on_click=act, args=(lambda s: F.set_order_status(s, val("fam_order")),
                    "Saved"))
        with st.expander("What not to do (keep this visible)"):
            st.markdown("- Don't withhold your son or threaten to take custody away.\n- No emotional messages; keep "
                        "texts short, factual and about him.\n- Don't argue at exchanges.\n- Don't agree to permanent "
                        "changes just to end an argument - say you'll confirm in writing.")
    with tabs[1]:
        fam_calendar()
    with tabs[2]:
        st.caption("Each action is a real task (Relationships pillar). Tier 1 = P1, so it sits above everything else "
                   "on Today. Mark it done there or in All tasks.")
        for e, t in acts:
            ok = F.action_done(s, e)
            due = f"{e.day:%a %b %d}" if e.day else ""
            st.markdown(f"{'✅' if ok else '⬜'} {'~~' if ok else ''}**{e.title}**{'~~' if ok else ''} · {due} "
                        f":gray[· tier {(e.extra or {}).get('tier', 1)}{' · task #' + str(t.id) if t else ''}]")
            if e.details:
                st.caption(e.details)
        with st.expander("➕ Add an action"):
            c = st.columns([3, 1, 1])
            c[0].text_input("Action", key="fa_t")
            c[1].date_input("Due", value=day, key="fa_d")
            c[2].selectbox("Tier", [1, 2, 3], key="fa_tier")
            st.button("Add action", key="fa_add", on_click=act, args=(lambda s: F.add_action(
                s, val("fa_t", ""), val("fa_d"), day, tier=val("fa_tier", 1)), "Action added - it's on Today"))
    with tabs[3]:
        st.caption("Birth to today. Mark each entry as a verified fact, a claim, or your interpretation, and include "
                   "events that don't flatter you - a balanced record is more credible. Entries can't be edited; add "
                   "a correction instead.")
        fam_records("chronology")
    with tabs[4]:
        st.caption("An index of where proof is kept (folder and file name). Keep originals with timestamps in a "
                   "private, encrypted folder - files are never stored in LIFE OS.")
        for fo in F.EVIDENCE_FOLDERS:
            n = sum(1 for e in F.entries(s, "evidence") if e.category == fo)
            st.markdown(f"- 📁 {fo} :gray[· {n}]")
        fam_records("evidence")
    with tabs[5]:
        grc_risks()
    with tabs[6]:
        grc_law()
    with tabs[7]:
        st.caption("Factual summaries of parenting communications: date, what was asked or said, the outcome. No "
                   "commentary about the other parent. Saved entries can't be edited - add a correction.")
        fam_records("comms")
    with tabs[8]:
        st.markdown("**❓ Questions for the attorney / legal help line**")
        fam_records("question")
        st.markdown("**📜 Proposed parenting plan** - preferred position, fallback, and the interest underneath")
        fam_records("provision")
        st.markdown("**📇 Contacts** (legal aid, court, mediator, attorney)")
        fam_records("contact")
    with tabs[9]:
        st.caption("Load your private plan file (actions, issues, questions, provisions, key days). It adds to what's "
                   "here and skips anything already loaded.")
        up = st.file_uploader("Upload family plan (.yaml)", type=["yaml", "yml", "txt"], key="fam_up")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", type="primary", key="fam_imp", on_click=act, args=(
                lambda s, t_=text: F.import_text(s, t_, day), "Family plan imported - Tier 1 actions are on Today"))


# ------------------------------------------------------------------ mission (year scorecard)
KPI_ICON = {"ahead": "🚀", "on pace": "🟢", "behind": "🔴", "hit": "✅", "not yet": "⏳", "-": "▫️"}


def _fmt_kpi(v, unit: str) -> str:
    if v is None:
        return "-"
    if unit == "$":
        return M.fmt(M.money(v))
    if unit == "%":
        return f"{float(v):.0f}%"
    return f"{v.normalize():f}" if hasattr(v, "normalize") else str(v)


def mission_check_in(c: dict, default_week: dt.date) -> None:
    from lifeos.engines import mission as ME
    opts = [ME.week_start(day) - dt.timedelta(days=7 * i) for i in range(0, 8)]
    opts = [w for w in opts if w >= ME.week_start(c["start"])] or [ME.week_start(day)]
    wk = st.selectbox("Week of", opts, index=opts.index(default_week) if default_week in opts else 0, key="mi_wk",
                      format_func=lambda d: f"{d:%a %b %d} – {d + dt.timedelta(days=6):%a %b %d}")
    ex = (MS.get_week(s, wk).data if MS.get_week(s, wk) else {}) or {}
    k = f"mi{wk:%Y%m%d}"
    st.markdown("**🎯 Lead actions** - what you controlled this week")
    leads = [l for l in c.get("leads", []) if ME.is_active(l, wk)]
    cols = st.columns(max(1, min(3, len(leads))))
    for i, l in enumerate(leads):
        cols[i % len(cols)].number_input(f"{l['title']} (goal {l['weekly']})", min_value=0, step=1,
                                         value=int(ME.num(ex.get(f"lead:{l['key']}"))), key=f"{k}l{l['key']}")
    st.markdown("**💵 Money that came in** (pre-tax; business lines are operating profit)")
    cols = st.columns(3)
    for i, (f, lab, _) in enumerate(MS.MONEY_FIELDS):
        cols[i % 3].text_input(lab, value=ex.get(f, ""), key=f"{k}{f}", placeholder="0")
    st.markdown("**📈 Numbers**")
    cols = st.columns(5)
    for i, (f, lab) in enumerate(MS.COUNT_FIELDS + MS.STATE_FIELDS):
        cols[i].text_input(lab, value=ex.get(f, ""), key=f"{k}{f}")
    st.markdown("**🛡️ Non-negotiables** - did they hold?")
    for i, nn in enumerate(c.get("non_negotiables", [])):
        st.checkbox(nn, value=ex.get(f"nn:{i}", True) is not False, key=f"{k}nn{i}")
    st.markdown("**🔇 Noise** - did any of these take your time?")
    for i, nz in enumerate(c.get("noise", [])):
        st.checkbox(nz, value=bool(ex.get(f"noise:{i}")), key=f"{k}nz{i}")
    _dw = DL.summarize(DL.between(s, wk, wk + dt.timedelta(days=6)))
    if _dw.total:
        st.caption(f"🧠 Decisions this week: {_dw.toward} toward · {_dw.away} away"
                   + (f" · alignment {round(_dw.alignment * 100)}%" if _dw.alignment is not None else "")
                   + (f" · side money +{M.fmt(_dw.money_in)} (count it under Other income if it's real income)"
                      if _dw.money_in else ""))
    note = MS.get_week(s, wk).note if MS.get_week(s, wk) else ""
    st.text_area("Biggest win · what got in the way · the one thing you'll do differently", value=note, key=f"{k}note")

    def collect():
        d = {f"lead:{l['key']}": val(f"{k}l{l['key']}", 0) for l in leads}
        d.update({f: val(f"{k}{f}", "") for f, _, _ in MS.MONEY_FIELDS})
        d.update({f: val(f"{k}{f}", "") for f, _ in MS.COUNT_FIELDS + MS.STATE_FIELDS})
        d.update({f"nn:{i}": bool(val(f"{k}nn{i}", True)) for i in range(len(c.get("non_negotiables", [])))})
        d.update({f"noise:{i}": bool(val(f"{k}nz{i}", False)) for i in range(len(c.get("noise", [])))})
        return d
    st.button("Save check-in", type="primary", key=f"{k}save", on_click=act, args=(
        lambda s: MS.save_week(s, wk, collect(), day, val(f"{k}note", "")), "Check-in saved - the scorecard is updated"))


def page_mission() -> None:
    r = MS.report(s, day)
    if r is None:
        st.title("🏆 Mission")
        st.info("Import your mission file (your private blueprint: income engines and monthly plan, KPIs, weekly lead "
                "actions, non-negotiables, noise list, milestones).")
        up = st.file_uploader("Mission file (.yaml)", type=["yaml", "yml", "txt"], key="mi_up")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", type="primary", key="mi_imp", on_click=act, args=(
                lambda s, t_=text: MS.import_text(s, t_), "Mission imported"))
        return
    c = r.config
    st.title(f"🏆 {c['name']}")
    page_principle("career")
    for line in c.get("philosophy", [])[:3]:
        st.caption(f"_{line}_")
    lv = {k: M.money(v) for k, v in c["levels"].items()}
    p = r.pace
    m = st.columns(4)
    m[0].metric(f"Earned in {c['year']}", M.fmt(p.actual),
                help="Pre-tax: professional income + Jet Life and training operating profit + other income, from check-ins.")
    m[1].metric("Pace", MS.STATUS_TEXT[p.status].split(" ", 1)[0] + " " + p.status,
                help=MS.STATUS_TEXT[p.status])
    m[2].metric("Projected year", "-" if p.status == "not started" else M.fmt(p.projected),
                help="What you've earned + the rest of the plan, scaled to how you're tracking so far. Not a promise - "
                     "a mirror. Shows once the year's plan has started.")
    _rh = MS.mission_rhythm(s, day)
    m[3].metric("Relentless weeks", _rh.score, help=f"{_rh.label}. Weeks hitting 80%+ of your lead-action targets "
                "(last 12). Never miss twice: one missed week is a warning, not a reset. A missed check-in counts as missed.")
    stretch = lv["stretch"]
    st.progress(min(1.0, float(p.actual / stretch)) if stretch else 0.0,
                text=f"{M.fmt(p.actual)} of the {M.fmt(stretch)} stretch · floor {M.fmt(lv['floor'])} · "
                     f"target {M.fmt(lv['target'])}")
    if p.lines:
        st.caption(f"Expected by today on the plan's seasonal curve: floor **{M.fmt(p.lines['floor'])}** · target "
                   f"**{M.fmt(p.lines['target'])}** · stretch **{M.fmt(p.lines['stretch'])}**")
    due = MS.check_in_due(s, day)
    if due:
        st.warning(f"✍️ Weekly check-in due for the week of {due:%b %d} - 2 minutes, below.", icon="⏰")
    if r.this_week:
        st.markdown("**This week's lead actions**")
        leads = {l["key"]: l for l in c.get("leads", [])}
        cols = st.columns(len(r.this_week))
        for col, (key, done) in zip(cols, r.this_week.items()):
            goal = int(leads[key]["weekly"])
            col.progress(min(1.0, done / goal), text=f"{leads[key]['title']}: {done}/{goal}")
    tabs = st.tabs(["📊 Scorecard", "✍️ Weekly check-in", "🏁 Milestones", "🧭 Signal vs noise", "📥 Import"])
    with tabs[0]:
        st.markdown("**Income engines** - earned vs where the plan says you'd be by today")
        rows = []
        for key, (actual, ep) in r.engines.items():
            e = c["engines"][key]
            tot = sum((M.money(v) for v in e["monthly"].values()), M.ZERO)
            rows.append({"Engine": f"{e['icon']} {e['title']}", "Earned": M.fmt(actual),
                         "Plan by today": M.fmt(ep.plan_to_date), "Year plan": M.fmt(tot),
                         "Status": "⏳ season not started" if ep.plan_to_date == 0 else
                         ("🟢 on or above plan" if actual >= ep.plan_to_date else
                          f"🔴 {M.fmt(ep.plan_to_date - actual)} behind")})
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.markdown("**Scorecard**")
        st.dataframe([{"": KPI_ICON[k.status], "KPI": k.title, "Now": _fmt_kpi(k.value, k.unit),
                       "Expected by today": _fmt_kpi(k.expected, k.unit) if k.expected is not None else "",
                       "Target": _fmt_kpi(k.target, k.unit) + (f" by {k.by:%b %d}" if k.by else ""),
                       "Status": k.status} for k in r.kpis], hide_index=True, use_container_width=True)
        st.markdown("**Where your effort went** (lead actions) vs where you said it would")
        alloc_rows = []
        for key, e in c["engines"].items():
            alloc_rows.append({"Engine": f"{e['icon']} {e['title']}", "Planned attention": f"{e['allocation']}%",
                               "Actual lead actions": f"{round(r.allocation.get(key, 0) * 100)}%"})
        st.dataframe(alloc_rows, hide_index=True, use_container_width=True)
        kept, checked = r.nn_kept
        st.caption(f"🛡️ Non-negotiables held in {kept} of {checked} checked weeks · 🔇 noise took time in "
                   f"{r.noise_weeks} week(s)")
    with tabs[1]:
        from lifeos.engines import mission as ME
        mission_check_in(c, due or ME.week_start(day))
    with tabs[2]:
        ms = r.milestones
        done = sum(1 for x in ms if x.done_on)
        if ms:
            st.progress(done / len(ms), text=f"{done} of {len(ms)} milestones")
        for x in ms:
            dd = (x.due - day).days
            when = "✅ done" if x.done_on else ("🔴 overdue" if dd < 0 else f"in {dd} days")
            cc = st.columns([6, 1])
            eng = c["engines"].get(x.engine, {}).get("icon", "•")
            cc[0].markdown(f"{eng} **{x.due:%b %d}** · {'~~' if x.done_on else ''}{x.title}{'~~' if x.done_on else ''} "
                           f":gray[· {when}]")
            cc[1].button("Undo" if x.done_on else "Done", key=f"ms{x.id}", on_click=act, args=(
                lambda s, i=x.id, d=bool(x.done_on): MS.mark_milestone(s, i, day, not d), "Milestone updated"))
    with tabs[3]:
        cc = st.columns(2)
        cc[0].markdown("**🔇 Noise - not this year**")
        for nz in c.get("noise", []):
            cc[0].markdown(f"- {nz}")
        cc[1].markdown("**🛡️ Non-negotiables**")
        for nn in c.get("non_negotiables", []):
            cc[1].markdown(f"- {nn}")
        st.caption("Checked every week in the check-in. Before saying yes to something new, ask: does it move one of "
                   "the three engines this month?")
    with tabs[4]:
        st.caption("Re-import an updated mission file any time. Targets update; check-ins and milestones are kept.")
        up = st.file_uploader("Mission file (.yaml)", type=["yaml", "yml", "txt"], key="mi_up2")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", type="primary", key="mi_imp2", on_click=act, args=(
                lambda s, t_=text: MS.import_text(s, t_), "Mission updated"))


# ------------------------------------------------------------------ principles
def _esc(t: str) -> str:
    import html
    return html.escape(t or "")


def principle_card(p, *, label: str = "", big: bool = False, lived: bool = False) -> None:
    """A designed card: domain accent bar, serif quote, the why underneath."""
    icon, name, color = PR.DOMAINS.get(p.domain, PR.DOMAINS["identity"])
    tier = "🔒 Core" if p.tier == "core" else "✏️ Working"
    head = " · ".join(x for x in (label, f"{icon} {name}", tier, "✔ lived today" if lived else "") if x)
    size, pad = ("27px", "22px 26px") if big else ("19px", "14px 18px")
    why = f'<div style="font-size:14px;color:#5b615d;margin-top:6px;line-height:1.45">{_esc(p.why)}</div>' if p.why else ""
    src = (f'<div style="font-size:12px;color:#8a8f8b;margin-top:6px">— {_esc(p.source)}</div>' if p.source else "")
    st.markdown(
        f'<div style="border-radius:14px;padding:{pad};margin:4px 0 10px;border-left:6px solid {color};'
        f'background:linear-gradient(135deg,{color}1f,{color}06);">'
        f'<div style="font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:{color};font-weight:700">{_esc(head)}</div>'
        f'<div style="font-family:Georgia,\'Times New Roman\',serif;font-size:{size};line-height:1.3;color:#1f2421;'
        f'margin-top:8px">“{_esc(p.text)}”</div>{why}{src}</div>', unsafe_allow_html=True)


def principle_of_the_day(where: str = "today") -> None:
    p = PR.of_the_day(s, day)
    if p is None:
        return
    lived = PR.lived_today(s, p.id, day)
    principle_card(p, label="Principle of the day", big=True, lived=lived)
    if not lived:
        st.button("✔ I lived this today", key=f"prn_live_{where}", on_click=act, args=(
            lambda s, i=p.id: PR.live(s, i, day), "Logged - that's who you are"))


def page_principle(domain: str) -> None:
    """The domain's principle for today, at the top of its page."""
    p = PR.of_the_day(s, day, domain)
    if p is not None:
        principle_card(p, label="Today, here")


def page_principles() -> None:
    st.title("🧭 Principles")
    st.caption("What you stand on - the same on good days and bad ones. 🔒 Core principles are sealed: the words "
               "never change; they can only be retired with a reason on record. ✏️ Working principles are still being "
               "tested - seal one once you've proven it.")
    principle_of_the_day("principles")
    rows = PR.active(s)
    week = day - dt.timedelta(days=day.weekday())
    m = st.columns(4)
    m[0].metric("🔒 Core", sum(p.tier == "core" for p in rows))
    m[1].metric("✏️ Working", sum(p.tier == "working" for p in rows))
    m[2].metric("Lived this week", PR.lived_count(s, since=week))
    m[3].metric("Domains covered", len({p.domain for p in rows}), help=f"of {len(PR.DOMAINS)}")
    with st.expander("➕ Add a principle", expanded=not rows):
        st.text_input("The principle - one sentence you'd stand on", key="pr_text",
                      placeholder="e.g. Buy equipment only when the business can afford it.")
        st.text_area("Why you stand on it (you'll need this on the hard days)", key="pr_why", height=80)
        c = st.columns(3)
        c[0].selectbox("Domain", list(PR.DOMAINS), key="pr_dom",
                       format_func=lambda d: f"{PR.DOMAINS[d][0]} {PR.DOMAINS[d][1]}")
        c[1].selectbox("Tier", list(PR.TIERS), index=1, key="pr_tier", format_func=lambda t: PR.TIERS[t])
        c[2].text_input("Source (optional)", key="pr_src", placeholder="a book, a person, a hard lesson")
        st.button("Add principle", type="primary", key="pr_add", on_click=act, args=(lambda s: PR.add(
            s, val("pr_text", ""), day, why=val("pr_why", ""), domain=val("pr_dom"), tier=val("pr_tier"),
            source=val("pr_src", "")), "Principle added"))
    opts = ["all"] + [d for d in PR.DOMAINS if any(p.domain == d for p in rows)]
    SS.setdefault("pr_filter", "all")
    pick = st.segmented_control("Domain", opts, key="pr_filter", label_visibility="collapsed",
                                format_func=lambda d: "All" if d == "all" else f"{PR.DOMAINS[d][0]} {PR.DOMAINS[d][1]}") or "all"
    shown = [p for p in rows if pick == "all" or p.domain == pick]
    cols = st.columns(2)
    for i, p in enumerate(shown):
        with cols[i % 2]:
            principle_card(p, lived=PR.lived_today(s, p.id, day))
            c = st.columns([1, 1, 2])
            if not PR.lived_today(s, p.id, day):
                c[0].button("✔ Lived", key=f"prl{p.id}", on_click=act, args=(
                    lambda s, i=p.id: PR.live(s, i, day), "Logged"))
            with c[1].popover("⋯"):
                if p.tier == "working":
                    st.text_input("Principle", value=p.text, key=f"pre{p.id}")
                st.text_area("Why", value=p.why, key=f"prw{p.id}", height=80)
                st.selectbox("Domain", list(PR.DOMAINS), index=list(PR.DOMAINS).index(p.domain), key=f"prd{p.id}",
                             format_func=lambda d: f"{PR.DOMAINS[d][0]} {PR.DOMAINS[d][1]}")
                st.button("Save", key=f"prs{p.id}", on_click=act, args=(lambda s, i=p.id, t=p.tier: PR.edit(
                    s, i, text=val(f"pre{i}") if t == "working" else None, why=val(f"prw{i}", ""),
                    domain=val(f"prd{i}")), "Saved"))
                if p.tier == "working":
                    st.button("🔒 Seal as core", key=f"prk{p.id}", on_click=act, args=(
                        lambda s, i=p.id: PR.seal(s, i, day), "Sealed - this one doesn't change"))
                st.divider()
                st.text_input("Reason to retire" + (" (core: a full sentence)" if p.tier == "core" else ""),
                              key=f"prr{p.id}")
                st.button("Retire", key=f"prx{p.id}", on_click=act, args=(
                    lambda s, i=p.id: PR.retire(s, i, val(f"prr{i}", "")), "Retired - kept on record"))
            n = PR.lived_count(s, p.id)
            if n:
                c[2].caption(f"lived {n} day(s)")
    old = PR.retired(s)
    if old:
        with st.expander(f"Retired ({len(old)}) - kept on record"):
            for p in old:
                st.markdown(f"- ~~{p.text}~~ :gray[· {PR.TIERS[p.tier]} · why retired: {p.retired_reason}]")
    with st.expander("📥 Import principles"):
        up = st.file_uploader("Principles file (.yaml)", type=["yaml", "yml", "txt"], key="pr_up")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", key="pr_imp", on_click=act, args=(
                lambda s, t_=text: PR.import_text(s, t_, day), "Principles imported"))


# ------------------------------------------------------------------ decision log
def _now_on(d: dt.date) -> dt.datetime:
    """The current local time, on the planning date."""
    now = dt.datetime.now(get_settings().tz).replace(tzinfo=None)
    return dt.datetime.combine(d, now.time())


def quick_decision(where: str) -> None:
    """One line, one tap. Details are optional."""
    k = f"qd{where}"
    with st.form(k, clear_on_submit=True, border=True):
        c = st.columns([5, 3, 1])
        c[0].text_input("Decision", key=f"{k}t", label_visibility="collapsed",
                        placeholder="🧠 What did I just decide?  e.g. Hungry, did 1 DoorDash for food")
        c[1].radio("Direction", list(DL.DIRECTIONS), key=f"{k}d", horizontal=True, label_visibility="collapsed",
                   format_func=lambda x: DL.DIRECTIONS[x], index=None)
        with st.expander("+ money · time · area · the better move"):
            cc = st.columns(4)
            cc[0].text_input("$ in", key=f"{k}mi", placeholder="16")
            cc[1].text_input("$ out", key=f"{k}mo", placeholder="16")
            cc[2].number_input("Minutes", min_value=0, max_value=1440, value=0, step=5, key=f"{k}min")
            cc[3].selectbox("Area", list(PR.DOMAINS), key=f"{k}a",
                            format_func=lambda d: f"{PR.DOMAINS[d][0]} {PR.DOMAINS[d][1]}")
            st.text_input("The $200K move would have been…", key=f"{k}b",
                          placeholder="e.g. 3 more dashes, stack $50 toward Phase 1")
        c[2].form_submit_button("Log", type="primary", on_click=act, args=(lambda s: DL.log(
            s, val(f"{k}t", ""), val(f"{k}d") or "", _now_on(day), domain=val(f"{k}a", "identity"),
            money_in=val(f"{k}mi"), money_out=val(f"{k}mo"), minutes=val(f"{k}min"), better_move=val(f"{k}b", "")),
            "Logged - honest beats perfect"))


def decision_row(d, key: str) -> None:
    icon = DL.DIRECTIONS[d.direction].split()[0]
    bits = [f"{d.at:%-I:%M %p}" if d.day == day else f"{d.at:%a %b %d · %-I:%M %p}",
            f"{PR.DOMAINS.get(d.domain, ('•', ''))[0]}"]
    if d.money_in:
        bits.append(f":green[+{M.fmt(d.money_in)}]")
    if d.money_out:
        bits.append(f":red[−{M.fmt(d.money_out)}]")
    if d.minutes:
        bits.append(f"{d.minutes} min")
    if d.regraded_from:
        bits.append(f"regraded from {d.regraded_from}")
    c = st.columns([8, 1])
    c[0].markdown(f"{icon} **{d.text}**" + (" :violet-badge[major]" if d.kind == "major" else "") +
                  f"  \n:gray[{' · '.join(bits)}]" + (f"  \n↳ _$200K move: {d.better_move}_" if d.better_move else ""))
    with c[1].popover("⋯"):
        st.radio("Honest second look", list(DL.DIRECTIONS), index=list(DL.DIRECTIONS).index(d.direction),
                 key=f"{key}rg{d.id}", format_func=lambda x: DL.DIRECTIONS[x])
        st.text_input("The $200K move", value=d.better_move, key=f"{key}bm{d.id}")
        st.button("Save", key=f"{key}sv{d.id}", on_click=act, args=(lambda s, i=d.id: DL.regrade(
            s, i, val(f"{key}rg{i}"), val(f"{key}bm{i}", "")), "Updated"))
        st.button("Delete (logged by mistake)", key=f"{key}rm{d.id}", on_click=act, args=(
            lambda s, i=d.id: DL.remove(s, i), "Removed"))


def _bars(counter, order=None) -> None:
    total = sum(counter.values())
    if not total:
        st.caption("Nothing yet.")
        return
    keys = order or [k for k, _ in counter.most_common()]
    for k in keys:
        if counter.get(k):
            st.progress(counter[k] / total, text=f"{k}: {counter[k]}")


def page_decisions() -> None:
    st.title("🧠 Decisions")
    page_principle("identity")
    st.caption("Catch yourself when your actions don't match your goals. Log any decision - micro or major - in one "
               "line, and grade it honestly: toward, away or neutral.")
    quick_decision("page")
    today_rows = DL.between(s, day, day)
    week_lo = day - dt.timedelta(days=day.weekday())
    week_rows = DL.between(s, week_lo, day)
    st_d, st_w = DL.summarize(today_rows), DL.summarize(week_rows)
    pct = lambda x: "-" if x is None else f"{round(x * 100)}%"
    m = st.columns(4)
    m[0].metric("Today's alignment", pct(st_d.alignment), help=f"{st_d.toward} toward · {st_d.away} away · "
                f"{st_d.neutral} neutral")
    m[1].metric("This week", pct(st_w.alignment), help=f"{st_w.toward} toward · {st_w.away} away")
    _drh = DL.rhythm(s, day)
    m[2].metric("Toward days", _drh.score, help=f"{_drh.label}. Days where toward beat away, last 2 weeks; recovery "
                "days and days with nothing logged are skipped.")
    m[3].metric("Money from decisions (week)", f"+{M.fmt(st_w.money_in)} / −{M.fmt(st_w.money_out)}")
    due = DL.due_reviews(s, day)
    if due:
        st.warning(f"⏰ {len(due)} major decision(s) due for review - see the Major tab.")
    tabs = st.tabs(["📅 Today", "📊 This week", "⚖️ Major decisions", "🗂️ History"])
    with tabs[0]:
        if not today_rows:
            st.caption("No decisions logged today. Start with the last one you made.")
        for d in today_rows:
            decision_row(d, "t")
        st.caption("At night: open ⋯ on anything you graded too kindly. 'Neutral' at 2 pm is often 'away' at 10 pm.")
    with tabs[1]:
        c = st.columns(3)
        with c[0]:
            st.markdown("**When 'away' happens**")
            _bars(st_w.away_by_part, [p for p, _ in DL.PARTS])
        with c[1]:
            st.markdown("**Where it happens**")
            _bars(type(st_w.away_by_domain)({f"{PR.DOMAINS[k][0]} {PR.DOMAINS[k][1]}": v
                                              for k, v in st_w.away_by_domain.items()}))
        with c[2]:
            st.markdown("**Which days**")
            _bars(st_w.away_by_weekday)
        if st_w.away_minutes:
            st.caption(f"⏳ {st_w.away_minutes} minutes went to 'away' decisions this week.")
        moves = [d for d in week_rows if d.better_move]
        if moves:
            st.markdown("**Your better moves** - what the $200K version would have done this week")
            for d in moves:
                st.markdown(f"- {DL.DIRECTIONS[d.direction].split()[0]} {d.text} → **{d.better_move}**")
    with tabs[2]:
        st.caption("Big calls: write what you expect and when you'll check. Later, judge the decision on what you knew "
                   "then - a good decision can have a bad outcome, and luck isn't skill.")
        with st.expander("➕ Log a major decision", expanded=not due):
            st.text_input("The decision", key="md_t")
            cc = st.columns(3)
            cc[0].selectbox("Direction", list(DL.DIRECTIONS), key="md_d", format_func=lambda x: DL.DIRECTIONS[x])
            cc[1].selectbox("Area", list(PR.DOMAINS), key="md_a", format_func=lambda d: f"{PR.DOMAINS[d][0]} {PR.DOMAINS[d][1]}")
            cc[2].date_input("Review on", value=day + dt.timedelta(days=30), key="md_r")
            st.text_area("What I expect to happen (and why)", key="md_e", height=80)
            st.button("Log major decision", key="md_b", type="primary", on_click=act, args=(lambda s: DL.log(
                s, val("md_t", ""), val("md_d"), _now_on(day), domain=val("md_a"), kind="major",
                expected=val("md_e", ""), review_on=val("md_r")), "Major decision logged - review date set"))
        for d in due:
            with st.container(border=True):
                st.markdown(f"⏰ **{d.text}** :gray[· decided {d.day:%b %d} · expected: {d.expected}]")
                st.text_area("What actually happened?", key=f"mo{d.id}", height=70)
                st.radio("Given what I knew then, the decision was…", ["good", "bad"], key=f"mq{d.id}", horizontal=True)
                st.button("Save review", key=f"ms{d.id}", on_click=act, args=(lambda s, i=d.id: DL.review(
                    s, i, val(f"mo{i}", ""), val(f"mq{i}")), "Reviewed"))
        done = [d for d in DL.between(s, day - dt.timedelta(days=400), day) if d.kind == "major" and d not in due]
        for d in done:
            q = {"good": "✅ good call", "bad": "❌ bad call", None: f"review {d.review_on:%b %d}" if d.review_on else ""}[d.quality]
            st.markdown(f"- **{d.text}** :gray[· {d.day:%b %d} · {q}]" + (f"  \n  ↳ {d.outcome}" if d.outcome else ""))
    with tabs[3]:
        q = st.text_input("Search", key="dh_q", placeholder="Search your decisions", label_visibility="collapsed")
        rows = [d for d in DL.between(s, day - dt.timedelta(days=365), day)
                if not q or q.lower() in (d.text + " " + d.better_move).lower()]
        for d in rows[:100]:
            decision_row(d, "h")


# ------------------------------------------------------------------ keep (money habits for ADHD)
HB_ICON = {True: "✅", False: "❌", None: "⬜"}


def _now_local() -> dt.datetime:
    return dt.datetime.now(get_settings().tz).replace(tzinfo=None)


def vault_level_strip() -> None:
    lv = K.vault_level(s)
    if K.vault(s) is None:
        return
    nxt = lv.level + 1
    st.markdown(
        f'<div style="border-radius:12px;padding:10px 16px;margin:2px 0 10px;background:#2f5d5014;'
        f'border:1px solid #2f5d5033;font-size:15px">🏦 <b>Vault level {lv.level}</b> of {lv.max_level} · '
        f'{M.fmt(lv.balance)} kept · <b>{M.fmt(lv.size - lv.into_level)}</b> to level {nxt}</div>',
        unsafe_allow_html=True)
    st.progress(lv.fraction, text=f"Level {nxt}: {M.fmt(lv.into_level)} of {M.fmt(lv.size)}")


def habits_strip() -> None:
    cols = st.columns(3)
    for col, period, label in ((cols[0], "daily", "Today"), (cols[1], "weekly", "This week"), (cols[2], "monthly", "This month")):
        with col.container(border=True):
            st.markdown(f"**{label}**")
            for key, (per, name, how) in K.HABITS.items():
                if per != period:
                    continue
                stt = K.habit_status(s, key, day)
                rh = K.habit_rhythm(s, key, day)
                st.markdown(f"{HB_ICON[stt]} {name}  \n:gray[{how} · {rh.score} · {rh.label}]")
                if key == "nospend" and stt is None:
                    c = st.columns(2)
                    c[0].button("✅ Yes", key="hb_ns_y", on_click=act, args=(lambda s: K.tick(s, "nospend", day, True), "Kept 💪"))
                    c[1].button("❌ No", key="hb_ns_n", on_click=act, args=(lambda s: K.tick(s, "nospend", day, False),
                                "Logged - honest beats perfect. Log it in Decisions with the better move."))


def payday_autopilot() -> None:
    cfg = K.settings(s)
    st.caption(f"Payday is {K.schedule_text(s)}. Enter the real take-home, move the money in your bank app, then "
               "record it here. Cover food, gas, your son and urgent bills first if this week is tight.")
    _mm = CP.pay_days_mismatch(s)
    if _mm:
        st.warning(_mm, icon="📅")
    c = st.columns([1, 2])
    c[0].text_input("Take-home this paycheck", key="pd_amt", placeholder="$")
    raw = val("pd_amt", "")
    if not raw:
        return
    try:
        plan = K.split_plan(s, raw)
    except Exception:
        st.error("That isn't a number.")
        return
    cols = st.columns(4)
    for col, (k, (icon, name, desc)) in zip(cols, K.BUCKETS.items()):
        col.markdown(
            f'<div style="border-radius:12px;padding:12px 14px;background:#f0eee8;min-height:128px">'
            f'<div style="font-size:12px;color:#5b615d">{icon} {name} · {cfg["split"][k]}%</div>'
            f'<div style="font-size:26px;font-weight:700;margin:4px 0">{M.fmt(plan[k])}</div>'
            f'<div style="font-size:12px;color:#5b615d">{desc}</div></div>', unsafe_allow_html=True)
    if cfg["roll_obligations"] and cfg["split"].get("obligations"):
        _free = K.debt_free(s)
        if _free:
            st.success("Debt-free: the obligations share rolls into the Vault, not into spending.", icon="🎉")
        elif _free is None:
            st.caption("No debts recorded yet - the obligations share stays on obligations until you add them "
                       "(Debt playbook) and pay them off.")
    debts = DP.debts(s, "plan") + DP.debts(s, "settle")
    target = DP.plan(s).target
    ids = [f.id for f in debts]
    c = st.columns([1, 1, 2])
    c[0].text_input("Moved to the Vault", value=str(plan["vault"]), key="pd_va")
    c[1].text_input("Paid to obligations", value=str(plan["obligations"]), key="pd_ob")
    c[2].selectbox("Obligation paid", [None] + ids, key="pd_of",
                   index=(ids.index(target.id) + 1) if target and target.id in ids else 0,
                   format_func=lambda i: "- none this week" if i is None else next(f.name for f in debts if f.id == i))
    st.button("✅ Record payday", type="primary", key="pd_go", on_click=act, args=(lambda s: K.record_payday(
        s, raw, day, vault_amount=val("pd_va"), obligation_amount=val("pd_ob") if val("pd_of") else "0",
        obligation_fund_id=val("pd_of")), "Payday recorded - Vault paid. Now leave it alone. That's the win."))
    jobs = cfg.get("jobs") or []
    if jobs:
        st.caption("Every dollar has a job: " + " · ".join(f"**{j['source']}** → {j['job']}" for j in jobs))


def money_meeting() -> None:
    pre = K.meeting_prefill(s, day)
    ex = s.get(MoneyMeetingModel, K.week_start(day))
    st.caption("Ten minutes, four questions. Numbers you already recorded are filled in.")
    c = st.columns(3)
    c[0].text_input("1. How much did I earn?", value=str(ex.earned if ex else pre["earned"]), key="mm_e")
    c[1].text_input("2. How much did I keep?", value=str(ex.kept if ex else pre["kept"]), key="mm_k",
                    help="Money that went into the Vault this week.")
    c[2].text_input("3. How much did I waste?", value=str(ex.wasted if ex else pre["wasted"]), key="mm_w",
                    help="Pre-filled from 'away' decisions with money out.")
    st.text_input("…on what?", value=ex.wasted_on if ex else "", key="mm_wo")
    c = st.columns(2)
    _cash = ex.cash_available if ex and ex.cash_available is not None else pre["cash"]
    c[0].text_input("Cash available right now", value="" if _cash is None else str(_cash), key="mm_c",
                    help="Pre-filled from your last cash check (Money → Settings), if you've done one.")
    c[1].text_input("Debt & taxes paid this week", value=str(ex.debt_paid if ex and ex.debt_paid is not None else pre["debt_paid"]),
                    key="mm_d", help="Pre-filled from payments recorded in Money I owe.")
    up = "\n".join(pre["upcoming"])
    st.text_area("4. What obligations are coming up (next 14 days)?", value=ex.upcoming if ex else up, key="mm_u", height=90)
    st.button("Save the meeting", type="primary", key="mm_go", on_click=act, args=(lambda s: K.hold_meeting(
        s, day, earned=val("mm_e", "0"), kept=val("mm_k", "0"), wasted=val("mm_w", "0"),
        wasted_on=val("mm_wo", ""), upcoming=val("mm_u", ""), cash_available=val("mm_c"), debt_paid=val("mm_d")),
        "Meeting done - see you next week"))
    rows = K.meetings(s)[-8:]
    if rows:
        rate = K.savings_rate(rows)
        st.markdown(f"**Savings rate, last {len(rows)} week(s): {round(rate * 100) if rate is not None else '-'}%** "
                    f":gray[· target {K.settings(s)['rate_target']}% · keeping, not just earning]")
        st.dataframe([{"Week of": f"{r.week_start:%b %d}", "Earned": M.fmt(r.earned), "Kept": M.fmt(r.kept),
                       "Rate": f"{round(r.kept / r.earned * 100)}%" if r.earned else "-", "Wasted": M.fmt(r.wasted),
                       "Debt & taxes paid": M.fmt(r.debt_paid), "Cash": M.fmt(r.cash_available)}
                      for r in reversed(rows)], hide_index=True, use_container_width=True)


def waiting_list() -> None:
    rows = K.waiting(s)
    if not rows:
        st.caption("Nothing waiting. Over $50 → 24 h · over $100 → 72 h · over $500 → 7 days. Start a wait from 🧠 Before you buy.")
        return
    now = _now_local()
    for w in rows:
        left = w.wait_until - now
        ready = left.total_seconds() <= 0
        hrs = max(0, int(left.total_seconds() // 3600))
        c = st.columns([4, 1, 1])
        c[0].markdown(f"⏳ **{w.item}** · {M.fmt(w.price)} :gray[· " +
                      ("wait's over - still want it?" if ready else f"{hrs // 24}d {hrs % 24}h left") + "]")
        c[1].button("Skip it", key=f"wl_s{w.id}", on_click=act, args=(lambda s, i=w.id: K.resolve_wait(
            s, i, "skip", _now_local()), f"Kept {M.fmt(w.price)} 💪"))
        if ready:
            c[2].button("Buy it", key=f"wl_b{w.id}", on_click=act, args=(lambda s, i=w.id: K.resolve_wait(
                s, i, "buy", _now_local()), "Bought after waiting - that's a real decision"))


def keep_settings() -> None:
    cfg = K.settings(s)
    st.markdown("**Payday split** (must total 100%)")
    cols = st.columns(4)
    for col, k in zip(cols, K.BUCKETS):
        col.number_input(f"{K.BUCKETS[k][0]} {K.BUCKETS[k][1]} %", min_value=0, max_value=100, value=int(cfg["split"][k]),
                         key=f"ks_{k}")
    c = st.columns(4)
    c[0].selectbox("Weekly payday", list(range(7)), index=cfg["payday"], key="ks_pd", format_func=lambda i: K.WEEKDAYS[i],
                   help="Used only when no pay days of the month are set.")
    c[1].text_input("…or pay days of the month", value=", ".join(map(str, cfg["pay_days"])), key="ks_pdays",
                    placeholder="e.g. 1, 15", help="Twice a month? Enter both days. Leave empty for a weekly payday.")
    c[2].selectbox("Payday on a weekend", list(K.WEEKEND_RULES), index=list(K.WEEKEND_RULES).index(cfg["weekend"]),
                   key="ks_wk", format_func=lambda r: {"before": "Paid the Friday before", "after": "Paid the Monday after",
                                                       "on": "Paid that day"}[r])
    c[3].checkbox("Debt-free → obligations share goes to the Vault", value=cfg["roll_obligations"], key="ks_roll")
    c = st.columns(4)
    c[0].date_input("First paycheck (new job)", value=K.pay_start(s), key="ks_pstart",
                    help="No paydays before it - leave empty if you don't know yet.")
    c[1].text_input("Vault goal $", value=cfg["goal"], key="ks_goal")
    c[2].text_input("Level size $", value=cfg["level"], key="ks_lv")
    c[3].number_input("Savings-rate target %", 1, 100, int(cfg["rate_target"]), key="ks_rt")
    st.markdown("**Every income source has a job**")
    st.data_editor(cfg.get("jobs") or [{"source": "", "job": ""}], num_rows="dynamic", key="ks_jobs",
                   use_container_width=True, column_config={"source": "Income source", "job": "Its job"})
    def save(s):
        ed = SS.get("ks_jobs") or {}
        jobs = list(cfg.get("jobs") or [{"source": "", "job": ""}])
        for i, ch in (ed.get("edited_rows") or {}).items():
            jobs[int(i)] = {**jobs[int(i)], **ch}
        jobs += ed.get("added_rows") or []
        for i in sorted(ed.get("deleted_rows") or [], reverse=True):
            jobs.pop(int(i))
        K.configure(s, split={k: val(f"ks_{k}") for k in K.BUCKETS}, payday=val("ks_pd"), goal=val("ks_goal"),
                    level=val("ks_lv"), rate_target=val("ks_rt"), jobs=jobs,
                    pay_days=[x for x in str(val("ks_pdays", "")).replace("&", ",").split(",") if x.strip()],
                    weekend=val("ks_wk"), roll_obligations=val("ks_roll"), pay_start=val("ks_pstart"))
    st.button("Save settings", key="ks_save", on_click=act, args=(save, "Saved"))
    up = st.file_uploader("…or import a Keep settings file (.yaml)", type=["yaml", "yml", "txt"], key="ks_up")
    if up is not None:
        text = up.getvalue().decode("utf-8", errors="replace")
        st.button(f"Import {up.name}", key="ks_imp", on_click=act, args=(lambda s, t_=text: K.import_text(s, t_),
                                                                         "Keep settings imported"))


def keep_panel() -> None:
    st.markdown("### 🔑 Keep")
    st.caption("A system that keeps money even when motivation is low: automate the good, add friction to the bad, "
               "and make keeping a habit you can see.")
    habits_strip()
    pay = K.is_payday(s, day)
    with st.expander("💵 Payday autopilot", expanded=pay):
        payday_autopilot()
    met = s.get(MoneyMeetingModel, K.week_start(day)) is not None
    with st.expander("🗓️ 10-minute money meeting" + (" ✅" if met else ""), expanded=pay and not met):
        money_meeting()
    c = st.columns(2)
    with c[0].expander(f"⏳ Waiting list ({len(K.waiting(s))})"):
        waiting_list()
    with c[1].expander("⚙️ Keep settings & income jobs"):
        keep_settings()


# ------------------------------------------------------------------ ventures (process improvement)
SECTIONS = {
    "quick": ["📝 Basics", "🛠️ Fix & build", "🧪 Testing", "💰 Value", "🎓 Learning", "🔐 Governance", "🧾 Portfolio"],
    "engineering": ["📝 Basics", "🌱 Root cause", "🛠️ Fix & build", "🧪 Testing", "💰 Value", "📡 Monitoring", "🎓 Learning",
                    "🔐 Governance", "🧾 Portfolio"],
    "grc": ["📝 Basics", "🌱 Root cause", "🛡️ Risk & control", "🛠️ Fix & build", "🧪 Testing", "💰 Value", "📡 Monitoring",
            "🎓 Learning", "🔐 Governance", "🧾 Portfolio"],
}
_R = [None, 1, 2, 3, 4, 5]


def _ta(k, f, label, value, fields, h=70, ph=""):
    st.text_area(label, value=value or "", key=f"{k}{f}", height=h, placeholder=ph)
    fields.append(f)


def _ti(col, k, f, label, value, fields, ph=""):
    col.text_input(label, value="" if value is None else str(value), key=f"{k}{f}", placeholder=ph)
    fields.append(f)


def _sel(col, k, f, label, opts, value, fields, fmt=None):
    col.selectbox(label, opts, index=opts.index(value) if value in opts else 0, key=f"{k}{f}",
                  format_func=fmt or (lambda x: "-" if x in (None, "") else str(x)))
    fields.append(f)


def improvement_card(i) -> None:
    v = VN.get_venture(s, i.venture_id)
    k = f"im{i.id}"
    pr = VN.priority(i)
    held = f" :red-badge[{VN.HOLDS[i.hold]}]" if i.hold else ""
    badge = " :green-badge[⚡ quick win]" if VN.is_quick_win(i) and VN.STAGES.index(i.status) < 4 and not i.hold else ""
    due = " :orange-badge[review due]" if VN.review_due(i, day) else ""
    cost = " · ".join(x for x in (f"{i.minutes_lost} min/wk" if i.minutes_lost else "",
                                  f"{M.fmt(i.cost_monthly)}/mo" if i.cost_monthly else "") if x)
    head = (f"{VN.STAGE_ICON[i.status]} **{i.title}**{held}{badge}{due} :gray[· {VN.TYPES[i.kind or 'quick']} · "
            f"{VN.label(s, v)} · {i.status}" + (f" · {cost}" if cost else "") + (f" · priority {pr:.1f}" if pr else "") + "]")
    with st.expander(head):
        if v.governed and i.data_class == "confidential":
            st.caption("🔐 Employer/school initiative: describe the process, never paste real operational data, customer "
                       "or athlete records. Get approval before deploying anything there.")
        fields: list[str] = []
        names = SECTIONS[i.kind or "quick"]
        tabs = dict(zip(names, st.tabs(names)))
        with tabs["📝 Basics"]:
            c = st.columns([2, 1])
            _sel(c[0], k, "kind", "Initiative type", list(VN.TYPES), i.kind or "quick", fields, lambda x: VN.TYPES[x])
            _sel(c[1], k, "frequency", "How often", list(VN.FREQUENCY), i.frequency, fields)
            _ta(k, "pain", "🔍 What happens today", i.pain, fields)
            c = st.columns(3)
            c[0].number_input("Minutes lost / week", 0, 10000, i.minutes_lost or 0, step=5, key=f"{k}minutes_lost")
            fields.append("minutes_lost")
            _ti(c[1], k, "cost_monthly", "$ cost / month", i.cost_monthly, fields)
            _ti(c[2], k, "risk", "⚠️ Risk if it continues", i.risk, fields, "missed payments, safety gap…")
            c = st.columns(2)
            _sel(c[0], k, "impact", "Impact (1-5)", _R, i.impact, fields)
            _sel(c[1], k, "effort", "Effort (1-5)", _R, i.effort, fields)
            st.caption("Type sets how much proof it needs: ⚡ quick fix = basics · 🔩 engineering = + root cause, "
                       "technical docs and a technical test · 🛡️ GRC = + risk assessment, control design, an effectiveness "
                       "test and monitoring.")
        if "🌱 Root cause" in tabs:
            with tabs["🌱 Root cause"]:
                st.caption("Understand it before you fix it - or you'll automate a broken process.")
                _ta(k, "current_workflow", "Current-state workflow (step by step)", i.current_workflow, fields, 90)
                _ta(k, "root_cause", "Root cause - why does it happen?", i.root_cause, fields)
                _ta(k, "contributing", "Contributing factors", i.contributing, fields, 60)
                _ta(k, "existing_controls", "Existing controls - and why they aren't enough", i.existing_controls, fields, 60)
        if "🛡️ Risk & control" in tabs:
            with tabs["🛡️ Risk & control"]:
                c = st.columns(3)
                _sel(c[0], k, "risk_category", "Risk category", [""] + list(VN.RISK_CATEGORIES), i.risk_category or "", fields)
                _sel(c[1], k, "likelihood", "Likelihood (1-5)", _R, i.likelihood, fields)
                _sel(c[2], k, "risk_impact", "Impact (1-5)", _R, i.risk_impact, fields)
                c = st.columns(3)
                _sel(c[0], k, "residual_likelihood", "Residual likelihood", _R, i.residual_likelihood, fields)
                _sel(c[1], k, "residual_impact", "Residual impact", _R, i.residual_impact, fields)
                _ti(c[2], k, "control_owner", "Control owner", i.control_owner, fields)
                from lifeos.engines.family import rating as _rt, risk_score as _rs
                inh, res = _rs(i.likelihood, i.risk_impact), _rs(i.residual_likelihood, i.residual_impact)
                st.caption(f"Inherent risk: **{inh or '-'}** ({_rt(inh)}) → residual: **{res or '-'}** ({_rt(res)})")
                _ta(k, "requirements", "Applicable policy, compliance or customer requirements", i.requirements, fields, 60)
        with tabs["🛠️ Fix & build"]:
            c = st.columns(2)
            _sel(c[0], k, "approach", "Approach", [""] + list(VN.APPROACHES), i.approach or "", fields,
                 lambda x: "-" if not x else VN.APPROACHES[x])
            _sel(c[1], k, "control_type", "Control type", [""] + list(VN.CONTROL_TYPES), i.control_type or "", fields)
            _ta(k, "fix", "The design", i.fix, fields)
            c = st.columns(2)
            _ti(c[0], k, "tools", "Tools", i.tools, fields, "Excel, Python, a checklist…")
            _ti(c[1], k, "evidence", "📎 Implementation evidence", i.evidence, fields, "where the proof lives")
            if i.kind in ("engineering", "grc"):
                st.markdown("**Technical documentation**")
                c = st.columns(2)
                _ti(c[0], k, "technologies", "Technologies", i.technologies, fields, "Python, Power Query, Google Apps Script")
                _ti(c[1], k, "repo", "Repository (authorized)", i.repo, fields, "github.com/you/project")
                _ta(k, "architecture", "Architecture", i.architecture, fields, 60)
                _ta(k, "data_flow", "Data flow", i.data_flow, fields, 60, "source → transform → output")
                c = st.columns(3)
                with c[0]:
                    _ta(k, "integrations", "Integrations", i.integrations, fields, 60)
                with c[1]:
                    _ta(k, "decisions", "Implementation decisions", i.decisions, fields, 60)
                with c[2]:
                    _ta(k, "challenges", "Technical challenges", i.challenges, fields, 60)
            sols = VN.solutions(s)
            if sols:
                st.multiselect("🧰 Reused from your library", [x.id for x in sols], default=[x for x in (i.solutions or [])
                               if x in [y.id for y in sols]], key=f"{k}sol",
                               format_func=lambda x: next(y.title for y in sols if y.id == x))
        with tabs["🧪 Testing"]:
            st.caption("Evidence it was built isn't evidence it works. Implementation · technical · control effectiveness.")
            for n, t_ in enumerate(i.tests or []):
                icon = {"pass": "✅", "fail": "❌"}.get(t_.get("result"), "⏳")
                st.markdown(f"{icon} **{t_['objective']}** :gray[· {t_['kind']} · expected: {t_['expected']}"
                            + (f" · actual: {t_['actual']}" if t_.get("actual") else "") + "]"
                            + (f"  \n⚠️ exceptions: {t_['exceptions']}" if t_.get("exceptions") else "")
                            + (f"  \n🔧 remediation: {t_['remediation']}" if t_.get("remediation") else ""))
                with st.popover("Record result"):
                    st.text_input("Actual result", value=t_.get("actual", ""), key=f"{k}ta{n}")
                    st.radio("Result", ["pass", "fail"], key=f"{k}tr{n}", horizontal=True)
                    st.text_input("Exceptions", value=t_.get("exceptions", ""), key=f"{k}te{n}")
                    st.text_input("Remediation (needed for a fail)", value=t_.get("remediation", ""), key=f"{k}tm{n}")
                    st.button("Save result", key=f"{k}ts{n}", on_click=act, args=(lambda s, n=n: VN.record_test(
                        s, i.id, n, day, actual=val(f"{k}ta{n}", ""), result=val(f"{k}tr{n}"), exceptions=val(f"{k}te{n}", ""),
                        remediation=val(f"{k}tm{n}", "")), "Test result saved"))
            c = st.columns([3, 3, 2, 1])
            c[0].text_input("Test objective", key=f"{k}nto", placeholder="e.g. A seeded error gets flagged")
            c[1].text_input("Expected result", key=f"{k}nte")
            c[2].selectbox("Kind", list(VN.TEST_KINDS), key=f"{k}ntk", index=1)
            c[3].markdown("&nbsp;")
            c[3].button("Add", key=f"{k}nta", on_click=act, args=(lambda s: VN.add_test(
                s, i.id, day, objective=val(f"{k}nto", ""), expected=val(f"{k}nte", ""), kind=val(f"{k}ntk")), "Test planned"))
        with tabs["💰 Value"]:
            c = st.columns(4)
            _ti(c[0], k, "impl_hours", "Build hours", i.impl_hours, fields)
            _ti(c[1], k, "impl_cost", "Build cost $", i.impl_cost, fields)
            _ti(c[2], k, "maint_cost_annual", "Maintenance $/yr", i.maint_cost_annual, fields)
            c[3].number_input("Min saved / week", 0, 10000, i.minutes_saved or 0, step=5, key=f"{k}minutes_saved")
            fields.append("minutes_saved")
            c = st.columns(4)
            _ti(c[0], k, "revenue_annual", "Revenue $/yr", i.revenue_annual, fields)
            _ti(c[1], k, "costs_avoided_annual", "Costs avoided $/yr", i.costs_avoided_annual, fields)
            _ti(c[2], k, "errors_before", "Errors before", i.errors_before, fields, "3/week")
            _ti(c[3], k, "errors_after", "Errors after", i.errors_after, fields, "0/week")
            c = st.columns(3)
            _ti(c[0], k, "before_metric", "Before (metric)", i.before_metric, fields, "90 min/wk by hand")
            _ti(c[1], k, "after_metric", "After (metric)", i.after_metric, fields, "10 min/wk")
            _sel(c[2], k, "value_basis", "These numbers are…", ["estimated", "validated"], i.value_basis or "estimated", fields)
            vv = VN.value(i, M.hourly_rate(s))
            st.caption(f"≈ {vv.annual_hours} hours/yr back"
                       + (f" ({M.fmt(vv.hours_value)} at your take-home rate)" if vv.hours_value else " (set your hourly rate in Money → Settings to price time)")
                       + f" · annual net {M.fmt(vv.annual_net)} · first year {M.fmt(vv.first_year_net)} · **{vv.basis}**")
        if "📡 Monitoring" in tabs:
            with tabs["📡 Monitoring"]:
                c = st.columns(3)
                c[0].number_input("Review every (days)", 0, 365, i.review_every or 0, step=15, key=f"{k}review_every")
                fields.append("review_every")
                c[1].markdown(f"**Health:** {VN.HEALTH[i.control_health or 'unknown']}")
                c[2].markdown(f"**Last validated:** {i.last_validated:%b %d, %Y}" if i.last_validated else "**Last validated:** never")
                _ta(k, "maintenance", "Maintenance requirements and log", i.maintenance, fields, 70)
                c = st.columns([2, 3, 1])
                c[0].selectbox("Today's check", ["healthy", "degraded", "failing"], key=f"{k}vh")
                c[1].text_input("What you checked", key=f"{k}vn", placeholder="e.g. ran with 3 seeded errors - all caught")
                c[2].markdown("&nbsp;")
                c[2].button("Validate", key=f"{k}vb", on_click=act, args=(lambda s: VN.validate_now(
                    s, i.id, val(f"{k}vh"), day, val(f"{k}vn", "")), "Validated"))
        with tabs["🎓 Learning"]:
            units = list(UNI.content()["units"].keys())
            st.multiselect("Units I learned or applied here", units, default=[u for u in (i.units or []) if u in units],
                           key=f"{k}units", format_func=lambda u: f"{u} · {UNI.unit(u)['title'][:50]}")
            fields.append("units")
            st.markdown("**What I need to learn to solve this** - shows up on University → From work")
            for n, need in enumerate(i.learning_needs or []):
                stt = VN.need_status(i, need)
                c = st.columns([3, 3, 1])
                c[0].markdown(f"{ {'open': '⬜', 'learning': '📘', 'applied': '✅'}[stt]} {need['need']} :gray[· {stt}]")
                c[1].selectbox("Unit", [None] + units, index=([None] + units).index(need.get("unit")) if need.get("unit") in units else 0,
                               key=f"{k}nu{n}", label_visibility="collapsed",
                               format_func=lambda u: "- link a University unit" if u is None else f"{u} · {UNI.unit(u)['title'][:40]}")
                c[2].button("Link", key=f"{k}nl{n}", on_click=act, args=(lambda s, n=n: VN.link_need(
                    s, i.id, n, val(f"{k}nu{n}")), "Linked"))
            c = st.columns([5, 1])
            c[0].text_input("New learning need", key=f"{k}nn", label_visibility="collapsed",
                            placeholder="e.g. Power Query merges, SQL joins, process mapping")
            c[1].button("Add need", key=f"{k}nnb", on_click=act, args=(lambda s: VN.add_need(s, i.id, val(f"{k}nn", "")), "Added"))
        with tabs["🔐 Governance"]:
            c = st.columns(3)
            _sel(c[0], k, "data_class", "Data classification", list(VN.DATA_CLASSES), i.data_class or "internal", fields)
            _sel(c[1], k, "approval", "Approval to deploy", list(VN.APPROVALS), i.approval or "not needed", fields)
            _sel(c[2], k, "sharing", "Portfolio sharing", list(VN.SHARING), i.sharing or "shareable", fields,
                 lambda x: VN.SHARING[x])
            st.caption("Confidential: keep real data out of LIFE OS - describe the process, use synthetic samples. "
                       "'Share without names' writes portfolio material as 'an employer' / 'a coaching program'.")
        with tabs["🧾 Portfolio"]:
            if VN.STAGES.index(i.status) >= VN.STAGES.index("proven") and i.sharing != "private":
                out = VN.outputs(s, i)
                for lab, key in (("STAR interview answer", "star"), ("Résumé bullet", "resume"),
                                 ("Technical project summary", "technical")):
                    st.markdown(f"**{lab}**")
                    st.code(out[key], language=None, wrap_lines=True)
                st.markdown("**GRC case study**")
                st.markdown(out["case_study"])
            elif i.sharing == "private":
                st.caption("Marked 'never share' - no portfolio material is generated.")
            else:
                st.caption("Portfolio material appears once it's **proven** (before → after). Until then it's a proposal, "
                           "and LIFE OS never presents a proposal as something you did.")

        def save(s, i_id=i.id, fl=tuple(fields)):
            data = {f: val(f"{k}{f}") for f in fl}
            for f in ("cost_monthly", "impl_hours", "impl_cost", "maint_cost_annual", "revenue_annual", "costs_avoided_annual"):
                if f in data and data[f] in (None, ""):
                    data[f] = None
            VN.update(s, i_id, day, **data)
            if f"{k}sol" in SS:
                for sid in val(f"{k}sol", []):
                    VN.use_solution(s, i_id, sid)
        b = st.columns([1, 2, 2, 1])
        b[0].button("Save", key=f"{k}sv", on_click=act, args=(save, "Saved"))
        idx = VN.STAGES.index(i.status)
        if not i.hold and idx < len(VN.STAGES) - 2:
            nxt = VN.STAGES[idx + 1]
            miss = VN.missing_for(i, nxt)
            b[1].button(f"{VN.STAGE_ICON[nxt]} Move to {nxt}", key=f"{k}nx", type="primary", disabled=bool(miss),
                        on_click=act, args=(lambda s, i_id=i.id, n=nxt: VN.advance(s, i_id, n, day), f"Moved to {nxt}"))
            if miss:
                b[2].caption("To move on: " + "; ".join(miss))
        elif not i.hold and i.status == "proven":
            b[1].button("🧾 Document → Story bank", key=f"{k}doc", type="primary", disabled=bool(VN.missing_for(i, "documented")),
                        on_click=act, args=(lambda s, i_id=i.id: VN.send_to_story_bank(s, i_id, day), "In your Story bank"))
            miss = VN.missing_for(i, "documented")
            if miss:
                b[2].caption("To document: " + "; ".join(miss))
        with b[3].popover("⏸️"):
            if i.hold:
                st.caption(f"{VN.HOLDS[i.hold]}: {i.hold_reason}")
                st.button("Reopen", key=f"{k}ro", on_click=act, args=(lambda s: VN.set_hold(s, i.id, None), "Reopened"))
            else:
                st.radio("Put on hold", list(VN.HOLDS), key=f"{k}hs", format_func=lambda x: VN.HOLDS[x])
                st.text_input("Why", key=f"{k}hr")
                st.button("Hold", key=f"{k}hb", on_click=act, args=(lambda s: VN.set_hold(
                    s, i.id, val(f"{k}hs"), val(f"{k}hr", "")), "On hold - nothing is marked done"))


def page_ventures() -> None:
    st.title("🏗️ Ventures")
    page_principle("career")
    st.caption("Improve every place you work and run, the GRC-engineer way: spot → measure → design → build → prove → "
               "document. Proof scales with the problem: a quick fix needs the basics; a GRC engineering project needs "
               "root cause, risk assessment, control design, effectiveness testing and monitoring.")
    vs = VN.ventures(s)
    if ws not in WSE.SEE_ALL:
        mine = {v.id for v in vs if v.workspace == ws}
        mine |= {v.id for v in vs if v.parent_id in mine}
        loose = [v for v in vs if v.workspace is None]
        vs = [v for v in vs if v.id in mine]
        if loose:
            with st.expander(f"🔗 Link a venture to {FA.label(s, ws)}", expanded=not vs):
                c = st.columns([3, 1])
                c[0].selectbox("Venture", [v.id for v in loose], key=f"vn_link_{ws}",
                               format_func=lambda i: VN.label(s, VN.get_venture(s, i)))
                c[1].button("Link", key=f"vn_link_b_{ws}", on_click=act, args=(
                    lambda s: FA.set_venture_workspace(s, val(f"vn_link_{ws}"), ws), "Linked"))
        if SS.get("vn_pick") not in ["all"] + [v.id for v in vs]:
            SS["vn_pick"] = "all"
    if not vs:
        st.info("Add your ventures first (🏢 Ventures tab)." if ws in WSE.SEE_ALL else
                "No venture in this workspace yet - link one above, or add it in 🧭 Life admin → Ventures.")
    opts = ["all"] + [v.id for v in vs]
    SS.setdefault("vn_pick", "all")
    pick = st.segmented_control("Venture", opts, key="vn_pick", label_visibility="collapsed",
                                format_func=lambda x: "All" if x == "all" else
                                ("› " if VN.get_venture(s, x).parent_id else "") + VN.get_venture(s, x).name) or "all"
    ids = None if pick == "all" else VN.family(s, pick)
    rows = VN.improvements(s, ids)
    it = VN.intel(s, rows, day)
    m = st.columns(5)
    m[0].metric("Opportunities", it.opportunities)
    m[1].metric("Implemented", it.implemented)
    m[2].metric("Time back / year", f"{it.annual_hours:g} h")
    m[3].metric("Net value / year", M.fmt(it.value_validated), help=f"Validated. Estimated (not yet proven): {M.fmt(it.value_estimated)}")
    m[4].metric("Controls implemented", it.controls)
    m = st.columns(5)
    m[0].metric("Control test pass rate", "-" if it.test_pass_rate is None else f"{round(it.test_pass_rate * 100)}%")
    m[1].metric("Portfolio-ready", it.portfolio)
    m[2].metric("Technical skills applied", it.skills)
    m[3].metric("Reusable solutions", it.reusable)
    m[4].metric("Reviews due", it.reviews_due)
    if len(it.by_venture) > 1:
        tot = sum(it.by_venture.values()) or 1
        for name, val_ in sorted(it.by_venture.items(), key=lambda kv: -kv[1]):
            st.progress(max(0.0, min(1.0, float(val_ / tot))), text=f"{name}: {M.fmt(val_)}/yr")
    cols = st.columns(len(VN.STAGES))
    st_ = VN.stats([r for r in rows if r.hold != "rejected"])
    for col, sg in zip(cols, VN.STAGES):
        col.markdown(f"<div style='text-align:center;border-radius:10px;padding:8px 4px;background:#f0eee8'>"
                     f"<div style='font-size:20px'>{VN.STAGE_ICON[sg]}</div><div style='font-size:22px;font-weight:700'>"
                     f"{st_.by_stage[sg]}</div><div style='font-size:12px;color:#5b615d'>{sg}</div></div>",
                     unsafe_allow_html=True)
    tabs = st.tabs(["🔍 Pipeline", "⚡ Quick wins", "🧾 Portfolio", "🧰 Library", "🏢 Ventures", "📥 Import"])
    with tabs[0]:
        if vs:
            with st.expander("➕ Spot a pain point", expanded=not rows):
                c = st.columns([2, 3, 1, 2])
                c[0].selectbox("Venture", [v.id for v in vs], key="vn_v",
                               index=[v.id for v in vs].index(pick) if pick != "all" else 0,
                               format_func=lambda x: VN.label(s, VN.get_venture(s, x)))
                c[1].text_input("Pain point", key="vn_t", placeholder="e.g. Dispatch tracker updated by hand")
                c[2].selectbox("How often", VN.FREQUENCY, index=1, key="vn_f")
                c[3].selectbox("Type", list(VN.TYPES), key="vn_k", format_func=lambda x: VN.TYPES[x])
                st.text_input("What happens today (optional)", key="vn_p")
                st.button("Add pain point", type="primary", key="vn_add", on_click=act, args=(lambda s: VN.spot(
                    s, val("vn_v"), val("vn_t", ""), day, pain=val("vn_p", ""), frequency=val("vn_f"), kind=val("vn_k")),
                    "Spotted"))
            with st.expander("🧭 Questions that find pain points"):
                for q in VN.DISCOVERY:
                    st.markdown(f"- {q}")
                st.markdown("**For a GRC lens:** Governance - who owns it and what procedure governs it? · Risk - what "
                            "happens when it's wrong, missed or late? · Compliance - what policy, customer or legal "
                            "requirement applies? · Engineering - can validation or an approved tool reduce the work? · "
                            "Assurance - how would you test it's accurate and complete?")
        for sg in VN.STAGES:
            grp = [i for i in rows if i.status == sg and i.hold != "rejected"]
            if grp:
                st.markdown(f"**{VN.STAGE_ICON[sg]} {sg.capitalize()}** ({len(grp)})")
                for i in grp:
                    improvement_card(i)
        rej = [i for i in rows if i.hold == "rejected"]
        if rej:
            with st.expander(f"🚫 Rejected ({len(rej)})"):
                for i in rej:
                    improvement_card(i)
    with tabs[1]:
        wins = [i for i in rows if VN.STAGES.index(i.status) < 4 and VN.priority(i) and not i.hold]
        if not wins:
            st.caption("Rate impact and effort on your pain points to rank them.")
        for i in sorted(wins, key=lambda i: -(VN.priority(i) or 0))[:15]:
            st.markdown(f"{'⚡' if VN.is_quick_win(i) else '•'} **{i.title}** :gray[· impact {i.impact} / effort {i.effort}"
                        f" · {VN.label(s, VN.get_venture(s, i.venture_id))} · {i.status}]")
    with tabs[2]:
        done = [i for i in rows if VN.STAGES.index(i.status) >= VN.STAGES.index("proven") and i.sharing != "private"]
        if not done:
            st.caption("Proven, shareable work shows up here as a STAR answer, a résumé bullet, a GRC case study and a "
                       "technical summary. Proposals never do.")
        for i in done:
            with st.container(border=True):
                st.markdown(f"#### {i.title}")
                out = VN.outputs(s, i)
                st.code(out["resume"], language=None, wrap_lines=True)
                st.markdown(out["case_study"])
                if i.status == "proven":
                    st.button("🧾 Send to Story bank", key=f"pf{i.id}", disabled=bool(VN.missing_for(i, "documented")),
                              on_click=act, args=(lambda s, i_id=i.id: VN.send_to_story_bank(s, i_id, day), "In your Story bank"))
    with tabs[3]:
        st.caption("Your professional toolkit: scripts, control designs, SOPs, workflows, methods and templates you own "
                   "or have permission to reuse - never an employer's confidential work.")
        for sol in VN.solutions(s):
            n = VN.reuse_count(s, sol.id)
            st.markdown(f"🧰 **{sol.title}** :gray[· {sol.kind} · {sol.ownership}" + (f" · used in {n} initiative(s)" if n else "")
                        + "]" + (f"  \n{sol.description}" if sol.description else "") + (f"  \n📍 {sol.location}" if sol.location else ""))
        with st.expander("➕ Save a reusable solution"):
            c = st.columns([3, 1, 1])
            c[0].text_input("Name", key="sl_t", placeholder="e.g. Daily reconciliation engine")
            c[1].selectbox("Kind", list(VN.SOLUTION_KINDS), key="sl_k")
            c[2].selectbox("I…", ["owned", "permission"], key="sl_o",
                           format_func=lambda x: "own it" if x == "owned" else "have permission")
            st.text_input("Where it lives", key="sl_l", placeholder="repo, folder, doc")
            st.text_area("What it does / how to reuse it", key="sl_d", height=70)
            src = [i for i in VN.improvements(s)]
            st.selectbox("Came from", [None] + [i.id for i in src], key="sl_s",
                         format_func=lambda x: "-" if x is None else next(i.title for i in src if i.id == x))
            st.button("Save to library", key="sl_b", on_click=act, args=(lambda s: VN.add_solution(
                s, val("sl_t", ""), val("sl_k"), day, ownership=val("sl_o"), description=val("sl_d", ""),
                location=val("sl_l", ""), source_id=val("sl_s")), "Saved to your library"))
    with tabs[4]:
        for v in vs:
            c = st.columns([5, 2, 1])
            c[0].markdown(f"{'    › ' if v.parent_id else ''}{VN.KINDS[v.kind].split()[0]} **{v.name}**"
                          + (f" :gray[· {v.role}]" if v.role else "") + (" :orange-badge[approval required]" if v.governed else ""))
            c[1].checkbox("Employer / school (approval to deploy)", value=v.governed, key=f"vg{v.id}")
            c[2].button("Save", key=f"vgs{v.id}", on_click=act, args=(lambda s, i_=v.id: VN.update_venture(
                s, i_, governed=val(f"vg{i_}")), "Saved"))
        with st.expander("➕ Add a venture", expanded=not vs):
            c = st.columns([2, 1, 2])
            c[0].text_input("Name", key="nv_n", placeholder="e.g. Senior IT Auditor")
            c[1].selectbox("Kind", list(VN.KINDS), key="nv_k", format_func=lambda x: VN.KINDS[x])
            c[2].text_input("My role", key="nv_r", placeholder="e.g. Senior IT Auditor")
            parents = [v.id for v in vs if v.parent_id is None]
            st.selectbox("Under (optional)", [None] + parents, key="nv_p",
                         format_func=lambda x: "- top level" if x is None else VN.get_venture(s, x).name)
            st.button("Add venture", key="nv_b", on_click=act, args=(lambda s: VN.add_venture(
                s, val("nv_n", ""), kind=val("nv_k"), role=val("nv_r", ""), parent_id=val("nv_p"),
                workspace=None if ws in WSE.SEE_ALL else ws), "Venture added"))
    with tabs[5]:
        st.caption("Adds new ventures and pain points; updates role and approval settings on existing ventures; never deletes.")
        up = st.file_uploader("Ventures file (.yaml)", type=["yaml", "yml", "txt"], key="vn_up")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", key="vn_imp", on_click=act, args=(
                lambda s, t_=text: VN.import_text(s, t_, day), "Imported"))


# ------------------------------------------------------------------ focus (one task, recovery, parking lot)
def _focus_form(prefix: str, target: dt.date) -> None:
    opts = [None] + [t.id for t in s.scalars(select(Task).where(Task.status.in_(["pending", "in_progress"]))
                                              .order_by(Task.priority, Task.due_date))][:60]
    st.text_input("The one task", key=f"{prefix}t", placeholder="e.g. Draft the AI risk assessment, part 1")
    st.text_input("Start step - the first 2 minutes", key=f"{prefix}s", placeholder="Open a blank doc, write 5 headings")
    c = st.columns(2)
    c[0].text_input("Done when", key=f"{prefix}d", placeholder="System + top 5 risks drafted")
    c[1].text_input("Bad-day version (still counts)", key=f"{prefix}b", placeholder="20 min: list the 5 risks as bullets")
    st.selectbox("Linked task (optional - it completes when you mark this done)", opts, key=f"{prefix}k",
                 format_func=lambda i: "-" if i is None else next(f"P{t.priority} {t.title}" for t in
                                                                   [s.get(Task, i)]))
    st.button(f"Set the one task for {target:%a %b} {target.day}", type="primary", key=f"{prefix}go", on_click=act,
              args=(lambda s: FO.set_focus(s, target, val(f"{prefix}t", ""), start_step=val(f"{prefix}s", ""),
                                           done_when=val(f"{prefix}d", ""), bad_day=val(f"{prefix}b", ""),
                                           task_id=val(f"{prefix}k")), "Set. Tomorrow you only have to start."))


def focus_card() -> None:
    rhythm = FO.focus_rhythm(s, day)
    if FO.is_recovery(s, day):
        st.markdown('<div style="border-radius:14px;padding:16px 20px;margin:4px 0 8px;background:#5b3d7a14;'
                    'border-left:6px solid #5b3d7a"><div style="font-size:11px;letter-spacing:.12em;text-transform:'
                    'uppercase;color:#5b3d7a;font-weight:700">Recovery day</div><div style="font-size:20px;margin-top:6px">'
                    '😴 Rest is the plan today. Nothing counts as missed.</div></div>', unsafe_allow_html=True)
        st.button("Undo recovery day", key="fo_unrest", on_click=act, args=(lambda s: FO.set_recovery(s, day, False), "Back on"))
        return
    f = FO.get_focus(s, day)
    if f is None:
        with st.expander("🎯 Set today's ONE task", expanded=True):
            _focus_form("fo_new", day)
        st.button("😴 Make today a recovery day", key="fo_rest0", on_click=act, args=(
            lambda s: FO.set_recovery(s, day, True), "Recovery day - sleep is part of the plan"))
        return
    done = f.outcome is not None
    color = "#2f5d50"
    status = {"done": "✅ DONE", "bad_day": "🟡 BAD-DAY VERSION - STILL A WIN"}.get(f.outcome or "", "TODAY'S ONE TASK")
    rows = "".join(f'<div style="margin-top:8px;font-size:14px"><b>{lab}</b> {_esc(v)}</div>'
                   for lab, v in (("▶ Start:", f.start_step), ("🏁 Done when:", f.done_when),
                                  ("🌧️ Bad day:", f.bad_day)) if v and not done)
    st.markdown(f'<div style="border-radius:14px;padding:18px 22px;margin:4px 0 8px;background:{color}14;'
                f'border-left:6px solid {color}"><div style="font-size:11px;letter-spacing:.12em;text-transform:uppercase;'
                f'color:{color};font-weight:700">{status} · {rhythm.label}</div><div style="font-size:24px;font-weight:700;'
                f'margin-top:6px;{"text-decoration:line-through;opacity:.7" if done else ""}">{_esc(f.title)}</div>{rows}</div>',
                unsafe_allow_html=True)
    if not done:
        c = st.columns([1, 1.6, 1.2, 3])
        c[0].button("✅ Done", type="primary", key="fo_done", on_click=act, args=(
            lambda s: FO.finish(s, day, "done", day), "Done. That's who you are."))
        if f.bad_day:
            c[1].button("🟡 Did the bad-day version", key="fo_bad", on_click=act, args=(
                lambda s: FO.finish(s, day, "bad_day", day), "Counts as a win. Tomorrow, the full version."))
        c[2].button("😴 Recovery day", key="fo_rest", on_click=act, args=(
            lambda s: FO.set_recovery(s, day, True), "Recovery day - sleep is part of the plan"))
        c[3].caption("Can't start? Set a 10-minute timer and do only the start step. You're allowed to stop after.")
    st.caption(f"One task, {rhythm.score} days kept in the last 2 weeks · never miss twice - a missed day is a "
               "warning, not a reset. There is no day one.")


def plan_ahead() -> None:
    with st.expander("📅 Plan a day's one task ahead"):
        target = st.date_input("For", value=day + dt.timedelta(days=1), key="fo_day")
        cur = FO.get_focus(s, target)
        if cur:
            st.caption(f"Already set: **{cur.title}** - setting it again replaces it (until it's finished).")
        _focus_form("fo_pl", target)


def parking_capture() -> None:
    n = len(FO.parked(s))
    with st.form("park", clear_on_submit=True, border=False):
        c = st.columns([6, 1])
        c[0].text_input("Idea", key="pk_t", label_visibility="collapsed",
                        placeholder=f"💡 New idea? Park it - decided at the Sunday review, never today ({n} parked)")
        c[1].form_submit_button("Park", on_click=act, args=(lambda s: FO.park(s, val("pk_t", ""), day),
                                                            "Parked for Sunday. Back to today's one task."))


def parking_review() -> None:
    ideas = FO.parked(s)
    st.markdown(f"**💡 Parking lot** ({len(ideas)}) - keep (becomes a task next week), drop, or leave parked")
    if not ideas:
        st.caption("Nothing parked.")
    for i in ideas:
        c = st.columns([5, 1, 1, 1])
        c[0].markdown(f"{i.text} :gray[· parked {i.day:%b %d}]")
        c[1].selectbox("Pillar", list(ICON), key=f"pkp{i.id}", label_visibility="collapsed",
                       format_func=lambda p: f"{ICON[p]} {p}")
        c[2].button("Keep", key=f"pkk{i.id}", on_click=act, args=(lambda s, x=i.id: FO.decide(
            s, x, "keep", day, pillar=val(f"pkp{x}", "BUS")), "Kept - it's a task for next week"))
        c[3].button("Drop", key=f"pkd{i.id}", on_click=act, args=(lambda s, x=i.id: FO.decide(s, x, "drop", day), "Dropped"))


def page_planner() -> None:
    a, v = _pl_anchor(), _pl_view()
    top = st.columns([2.6, 0.55, 0.9, 0.55, 3.4])
    label = f"{a:%B %Y}" if v == "Month" else (f"Week of {P.week_start(a):%b} {P.week_start(a).day}"
                                                if v in ("Week", "Weekly review", "Build my week") else f"{a:%b %Y}")
    top[0].markdown(f"### 📅 {label}")
    top[1].button("◀", key="pl_prev", on_click=pl_move, args=(-1,), use_container_width=True)
    top[2].button("Today", key="pl_today", on_click=pl_today, use_container_width=True)
    top[3].button("▶", key="pl_next", on_click=pl_move, args=(1,), use_container_width=True)
    with top[4]:
        st.segmented_control("View", PL_VIEWS, key="pl_view", label_visibility="collapsed")
    due = W.review_due(s, day)
    if due and v != "Weekly review":
        st.info(f"🗓️ Weekly review time - week of {due:%b} {due.day}.", icon="🔥")
        st.button("Start weekly review", key="pl_wr", on_click=go_weekly_review, args=(due,))
    if v in ("Agenda", "Week"):
        outcome_manager()
    {"Agenda": planner_agenda, "Week": planner_week, "Month": planner_month,
     "Weekly review": planner_weekly_review, "Build my week": planner_build_week}[_pl_view()]()
    planner_add_section()


# ------------------------------------------------------------------ pages
def tier_tiles(board: dict) -> None:
    """The four tiers as tiles: the visual of what matters, at a glance."""
    colors = {"critical": "#f6d5d1", "high": "#f8e3c8", "moderate": "#f5efc8", "low": "#ecebe6"}
    cols = st.columns(4)
    for col, tier in zip(cols, TR.TIERS):
        col.markdown(f"<div style='text-align:center;border-radius:12px;padding:10px 4px;background:{colors[tier]}'>"
                     f"<div style='font-size:13px'>{TR.LABEL[tier]}</div>"
                     f"<div style='font-size:28px;font-weight:700'>{len(board[tier])}</div></div>", unsafe_allow_html=True)


def tier_board(items: list, prefix: str, *, show_ws: bool = False, open_tiers=("critical", "high"),
               counts_only=()) -> None:
    """items: (task, gate, overdue). Critical and High are open; the rest stay folded so they don't pull at you."""
    meta = {t.id: (g, o) for t, g, o in items}
    board = FA.board(s, [t for t, _, _ in items], day)
    tier_tiles(board)
    for tier in TR.TIERS:
        rows = board[tier]
        if tier in counts_only:
            if rows:
                by = {}
                for t_, _ in rows:
                    by[FA.of_task(t_)] = by.get(FA.of_task(t_), 0) + 1
                st.caption(f"{TR.LABEL[tier]} · {len(rows)} - " + " · ".join(f"{FA.label(s, w)} {n}" for w, n in by.items())
                           + " - open the workspace to see them")
            continue
        if tier in open_tiers:
            st.markdown(f"#### {TR.LABEL[tier]} · {len(rows)}")
            if not rows:
                st.caption("Clear." if tier == "critical" else "Nothing here.")
            for t_, r in rows:
                g, o = meta[t_.id]
                task_card(t_, g, o, prefix=f"{prefix}{tier}-", tiered=r, show_ws=show_ws)
        elif rows:
            with st.expander(f"{TR.LABEL[tier]} · {len(rows)}"):
                for t_, r in rows:
                    g, o = meta[t_.id]
                    task_card(t_, g, o, prefix=f"{prefix}{tier}-", tiered=r, show_ws=show_ws)


def _queue_items(plan, scope=None) -> list:
    out = []
    for prio in (1, 2, 3):
        for p in plan.queue[prio]:
            if scope is None or scope(p.task):
                out.append((p.task, p.gate, p.overdue))
    return out


def critical_elsewhere(plan, here: str) -> None:
    """The only thing from other workspaces allowed on this page: Critical items, as one line."""
    items = [t for t, _, _ in _queue_items(plan, lambda t: FA.of_task(t) != here)]
    crit = FA.board(s, items, day)["critical"]
    if crit:
        c = st.columns([5, 1])
        c[0].error(f"🔴 Critical elsewhere: " + " · ".join(f"{t.title} ({FA.label(s, FA.of_task(t))})" for t, _ in crit[:3])
                   + (f" +{len(crit) - 3} more" if len(crit) > 3 else ""))
        c[1].button("☀️ Today", key=f"ce_{here}", on_click=go_to, args=(WSE.HOME, "Today"), use_container_width=True)


def page_today() -> None:
    """Triage only: the one task, Critical and High from every workspace, and the day's schedule. Everything else
    lives in its workspace."""
    plan = plan_day(s, day)
    s.commit()
    st.title(f"{day:%A, %B %d}")
    governance_strip()
    principle_of_the_day()
    focus_card()
    if K.is_payday(s, day):
        st.info("💵 **Payday.** Cover the necessities, move the Vault share, then leave it alone - 💵 Money workspace → "
                "Money → 🔑 Keep. Then the 10-minute money meeting.", icon="🏦")
        st.button("Open payday autopilot", key="td_pay", on_click=go_to, args=("money", "Money"))
    due = W.review_due(s, day)
    if due:
        st.info(f"🗓️ End of the week - time for your weekly review (week of {due:%b} {due.day}).", icon="🔥")
        st.button("Start weekly review", key="td_wr", on_click=go_weekly_review, args=(due,))
    for w in plan.warnings:
        st.warning(w, icon="⚠️")
    tier1 = [(e, t_) for e, t_ in F.actions(s) if t_ is not None and t_.status in OPEN_STATES
             and (e.extra or {}).get("tier", 1) == 1 and e.day and e.day <= day + dt.timedelta(days=1)]
    if tier1:
        with st.container(border=True):
            st.markdown(f"#### 👨‍👦 Tier 1 - Family first ({len(tier1)})")
            st.caption("Above the jet skis, purchases and other projects this week. Details: Family workspace.")
            for e, t_ in tier1:
                task_card(t_, overdue=bool(t_.due_date and t_.due_date < day), prefix="fam-")
    for _d in DP.due_status(s, day):
        if _d.missed or _d.days == 0:
            st.error(f"💳 **{_d.fund.name}**: " + ("no payment for the last due date - pay the minimum now" if _d.missed
                     else "minimum due today") + " - Money workspace → Money → Debt playbook")
    today_blocks = P.blocks_between(s, day, day)
    if today_blocks:
        st.caption("📅 Schedule: " + " · ".join(f"{P.KINDS.get(b.kind, '•')} {b.time_label} {b.title}"
                                               for b in today_blocks))
    # follow-ups due today, from every workspace - one line, so nothing waiting slips while you stay on Today
    _fu = [t for t in plan.blocked + plan.waiting if t.follow_up_date and t.follow_up_date <= day and visible(t)]
    if _fu:
        _by: dict = {}
        for t in _fu:
            _by[FA.of_task(t)] = _by.get(FA.of_task(t), 0) + 1
        st.warning(f"🔁 {len(_fu)} follow-up(s) due: " + " · ".join(t.title for t in _fu[:3])
                   + (f" +{len(_fu) - 3} more" if len(_fu) > 3 else "") + " - "
                   + " · ".join(f"{FA.label(s, w)} {n}" for w, n in _by.items()), icon="🔁")
    outcomes_strip("today")
    st.subheader("What matters today")
    st.caption("Tiered like third-party risk: by the consequence of missing it. Moderate and Low wait in their "
               "workspaces - here they're only counted.")
    tier_board(_queue_items(plan, visible), "td-", show_ws=True, counts_only=("moderate", "low"))
    if plan.protected:
        st.caption("🛡️ Protected today: " + " · ".join(p.task.title for p in plan.protected))
    parking_capture()
    quick_decision("today")
    yesterday_card(plan)
    if WB.replan_due(s, day):
        c = st.columns([4, 1.4])
        c[0].warning(f"🔁 {len(WB.slipped(s, day))} task(s) slipped - here's a re-plan, ready to approve.", icon="🔁")
        c[1].button("Re-plan the week", key="td_replan", on_click=go_build_week, args=(day,), use_container_width=True)
    st.divider()
    with st.expander("🌙 Evening check - plan tomorrow in 3 questions", expanded=D.check_due(s, day)):
        daily_check_form()


def ws_signals(here: str, plan) -> None:
    """The reminders that used to crowd Today, each shown only in its own workspace."""
    if here == "money":
        _rw = GV.runway(s, day)
        st.caption(f"{GVE.MODES[_rw.mode][0]} · runway " + ("unknown" if _rw.months is None else f"{_rw.months} months")
                   + " - 🛡️ Governance")
        _known, _gap = PUE.open_total(PU.rows(s, day))
        for _f in PU.flags(s, day):
            if _f.level == "red":
                st.error(f"🛒 {_f.text} - Buy list")
            elif _f.level == "amber":
                st.warning(f"🛒 {_f.text} - Buy list")
        if _known or _gap:
            st.caption(f"🛒 **Buy list:** {M.fmt(_known)} still to buy" + (f" + {_gap} with no price" if _gap else "")
                       + " - Buy list page")
        _cr = CP.report(s, day)
        _cur = next((v for v in _cr.phases if v.phase.start and v.phase.start <= day <= v.phase.end), None)
        if _cur:
            st.caption(f"🧭 **Phase {_cur.phase.number} · {_cur.phase.name}:** {M.fmt(_cur.done)} of {M.fmt(_cur.needs)} "
                       f"funded · {_cur.countdown}" + (f" · next: {_cr.milestones[0][1]} in {(_cr.milestones[0][0] - day).days} days"
                                                       if _cr.milestones else "") + " - Capital page")
        if K.is_payday(s, day):
            st.info("💵 Payday - Money → 🔑 Keep → Payday autopilot.", icon="🏦")
        for _d in DP.due_status(s, day):
            st.caption(f"💳 **{_d.fund.name}**: " + ("no payment for the last due date - pay the minimum now" if _d.missed
                       else f"minimum due {'today' if _d.days == 0 else f'in {_d.days} day(s)'}") + " - Money → Debt playbook")
        if DP.micro_due(s, day) and DP.plan(s).target:
            _t = DP.plan(s).target
            st.button(f"☕ Micro-pay {M.fmt(D_(DP.setting(s, 'micro_amount')))} → {_t.name}", key="td_micro",
                      on_click=act, args=(lambda s: DP.micro_pay(s, day), "Micro-payment logged ☕"))
    if here == "family":
        protected_blocks()
        _fn = F.next_dates(s, day, 7)
        if _fn:
            st.caption("👨‍👦 **Coming up:** " + " · ".join(f"{d0:%a %b %d} {lab}" for d0, lab in _fn[:3]) + " - Family page")
    if here == "training":
        _m, _low = UNI.review_budget(s, day)
        _due = len(UNI.due_cards(s, day, _m, _low))
        if _due:
            st.caption(f"🧠 {_due} flashcard(s) due · ~{max(1, _due * LRN.SECONDS_PER_CARD // 60)} min - University → Review")
        for r in JB.coming_up(s, day, 7):
            d = (r.next_step_date - day).days
            when = "today" if d == 0 else (f"{-d} day(s) overdue" if d < 0 else f"in {d} day(s)")
            st.caption(f"💼 **{r.next_step or 'Next step'}** {when} · {r.title} @ {r.company} - Jobs page")
    if here == "biz_a":
        _ag = ST.due(s, day)
        if _ag:
            bits = [f"🎬 shoot {len(_ag.shoots)}" if _ag.shoots else "", f"📤 post {len(_ag.posts)}" if _ag.posts else "",
                    f"💬 follow up {len(_ag.follow_ups)} brand(s)" if _ag.follow_ups else ""]
            st.caption("🎬 **Studio today:** " + " · ".join(b for b in bits if b) + " - Studio page")
    if here == "biz_b":
        _cr = CP.report(s, day)
        if _cr.milestones:
            st.caption(f"🧭 Next capital milestone: {_cr.milestones[0][1]} in {(_cr.milestones[0][0] - day).days} days"
                       " - Capital page")
    if here in ("work", "biz_a", "biz_b"):
        for v in FA.ventures_in(s, here):
            n = LS.counts(s, v.id)
            st.caption(f"🏗️ **{v.name}**" + (f" · {v.role}" if v.role else "") + " · lessons logged: "
                       + (" · ".join(f"{LS.KINDS[k][0]} {c}" for k, c in n.items()) or "none yet - Lessons page"))
        if here == "work":
            st.caption("🔒 Confidential work stays out of LIFE OS: patterns, counts and your own observations only - "
                       "no client names, vendor names, data or documents.")
    if here == WSE.LIFE:
        _dd = DL.summarize(DL.between(s, day, day))
        if _dd.total:
            st.caption(f"🧠 Today: {_dd.toward} ⬆️ · {_dd.away} ⬇️ · {_dd.neutral} ➖" + (f" · alignment {round(_dd.alignment * 100)}%"
                       if _dd.alignment is not None else "") + " - Decisions page")
        _mr = MS.report(s, day)
        if _mr:
            _due = MS.check_in_due(s, day)
            st.info(f"🏆 **{M.fmt(_mr.pace.actual)}** earned in {_mr.config['year']} · {MS.STATUS_TEXT[_mr.pace.status]} · "
                    f"streak {_mr.streak} wk" + (f" · ✍️ check-in due (week of {_due:%b %d})" if _due else "") +
                    " - Mission page", icon="🎯")
        for f in plan.flags:
            st.info(f.message, icon="🔍")
        road = [d for d in C.upcoming_deadlines(s, day) if d.tier != "vision"][:3]
        if road:
            st.caption("⏳ Countdown: " + " · ".join(
                f"{CD_ICON[d.countdown.state]} {d.title} - {d.countdown.label.split(' (')[0]}" for d in road))
        krs = C.active_key_results(s, day)
        if krs:
            with st.expander(f"🎯 Key results this period ({len(krs)})"):
                for kr in krs:
                    kr_row(kr)


def page_home(here: str) -> None:
    """A workspace's home: only its signals, its tasks by tier, and a quick add that lands here."""
    if here == "gov":
        page_governance()
        return
    plan = plan_day(s, day)
    s.commit()
    n = FA.names(s)[here]
    st.title(f"{n['icon']} {n['name']}")
    st.caption(WSE.WORKSPACES[here].blurb)
    critical_elsewhere(plan, here)
    ws_signals(here, plan)
    if here == WSE.LIFE:
        tier_quality()
    with st.expander("➕ Add a task here"):
        c = st.columns([3, 1, 2, 1.5])
        c[0].text_input("Task", key=f"qa_t_{here}", placeholder="What needs doing?")
        c[1].radio("Priority", [1, 2, 3], index=1, key=f"qa_p_{here}", horizontal=True, format_func=lambda p: f"P{p}")
        cons = [None] + list(TR.CONSEQUENCES)
        c[2].selectbox("If it's missed", cons, key=f"qa_c_{here}", format_func=lambda x: "Not sure yet" if x is None
                       else TR.CONSEQUENCES[x][1])
        c[3].date_input("Due", value=None, key=f"qa_d_{here}")
        st.button("Add", key=f"qa_b_{here}", type="primary", on_click=act, args=(lambda s: FA.add_task(
            s, here, title=val(f"qa_t_{here}", ""), priority=val(f"qa_p_{here}", 2), consequence=val(f"qa_c_{here}"),
            due_date=val(f"qa_d_{here}")), f"Added to {n['name']}"))
    mine = (lambda t: FA.of_task(t) == here) if here != WSE.LIFE else (lambda t: FA.of_task(t) in (WSE.LIFE, None))
    tier_board(_queue_items(plan, mine), f"h{here}-", open_tiers=("critical", "high", "moderate"))
    left, right = st.columns(2)
    with left:
        stuck = [t for t in plan.blocked + plan.waiting if mine(t)]
        st.subheader("Blocked & waiting")
        if not stuck:
            st.caption("Nothing stuck.")
        for t in stuck:
            fu = f" · follow up {t.follow_up_date:%b %d}" if t.follow_up_date else ""
            st.markdown(f"- **{t.title}** - {t.status}: _{t.status_reason}_{fu}")
            with st.expander(f"Manage: {t.title}"):
                task_card(t, prefix=f"bw{here}-")
    with right:
        st.subheader("Coming up")
        up = [t for t in plan.upcoming if mine(t)]
        if not up:
            st.caption("Nothing in the next week.")
        for t in up:
            st.markdown(f"- {t.effective_date:%a %b %d} · :{PRIORITY_COLOR[t.priority]}[P{t.priority}] {t.title}")
    if here == WSE.LIFE:
        workspace_settings()


def tier_quality() -> None:
    """2LoD on yourself: is the tiering evidence-based, and does it agree with the priorities?"""
    q = FA.quality(s, day)
    unsorted = [t for t in FA.open_tasks(s) if FA.of_task(t) is None]
    with st.container(border=True):
        st.markdown("#### ⚖️ Tier check")
        c = st.columns(4)
        c[0].metric("Open tasks", q.total)
        c[1].metric("Consequence set", "-" if q.coverage is None else f"{round(q.coverage * 100)}%",
                    help="Tiers based on a real consequence, not just the priority you typed.")
        c[2].metric("Tier ≠ priority", q.mismatches, help="Critical/High at P3, or Low at P1: one of them is wrong.")
        c[3].metric("Overrides", q.overrides, help="Each one has a written reason on the task's history.")
        if unsorted:
            st.warning(f"{len(unsorted)} business task(s) have no workspace yet - pick one so they stop floating:")
            for t in unsorted[:10]:
                cc = st.columns([4, 2, 1])
                cc[0].markdown(f"- {t.title}")
                opts = [w for w in WSE.ORDER if w != WSE.HOME]
                cc[1].selectbox("Workspace", opts, key=f"us{t.id}", label_visibility="collapsed",
                                format_func=lambda w: FA.label(s, w))
                cc[2].button("Move", key=f"usb{t.id}", on_click=act, args=(
                    lambda s, i=t.id: FA.move_task(s, i, val(f"us{i}")), "Moved"))
        bad = [(t, r) for t in FA.open_tasks(s) for r in [FA.tier_of(s, t, day)] if r.mismatch]
        for t, r in bad[:5]:
            st.caption(f"⚖️ **{t.title}** - {r.mismatch}")


def workspace_settings() -> None:
    with st.expander("⚙️ Workspaces - names and private files"):
        st.caption("Name your workspaces (e.g. your employer and your businesses). Names live in your database, never "
                   "in Git.")
        for w in WSE.ORDER:
            if w == WSE.HOME:
                continue
            c = st.columns([1, 3, 1])
            c[0].text_input("Icon", value=_WS_NAMES[w]["icon"], key=f"wn_i_{w}")
            c[1].text_input(f"Name ({w})", value=_WS_NAMES[w]["name"], key=f"wn_n_{w}")
            c[2].button("Save", key=f"wn_b_{w}", on_click=act, args=(
                lambda s, w_=w: FA.rename(s, w_, name=val(f"wn_n_{w_}"), icon=val(f"wn_i_{w_}")), "Renamed"))
        up = st.file_uploader("Import a private workspaces / lessons file (.yaml)", type=["yaml", "yml", "txt"],
                              key="wn_up")
        if up is not None:
            text = up.getvalue().decode("utf-8", errors="replace")
            st.button(f"Import {up.name}", key="wn_imp", type="primary", on_click=act, args=(
                lambda s, t_=text: (FA.import_text(s, t_), LS.import_text(s, t_, day) if "engagement" in t_ else None),
                "Imported"))


def page_lessons() -> None:
    st.title("📓 Lessons learned")
    st.caption("Pain points, what worked, observations of your own work, lessons and skills - per engagement, kept "
               "after it ends. Carry-forward ones become your playbook. Patterns and your own observations only: no "
               "client names, data or documents.")
    scoped = ws not in WSE.SEE_ALL
    from lifeos.models import Venture as _V
    vs = FA.ventures_in(s, ws, include_closed=True) if scoped else list(s.scalars(select(_V).order_by(_V.name)))
    if not vs:
        st.info("No engagement here yet. Add one on the Ventures page (🏢 Ventures tab) and link it to this workspace.")
        return
    ids = [v.id for v in vs]
    vid = st.selectbox("Engagement", ids, key=f"ls_v_{ws}", format_func=lambda i: next(
        (f"{v.name}" + (f" · {v.role}" if v.role else "") + ("" if v.active else f" · closed {v.closed_on:%b %Y}"
         if v.closed_on else " · closed")) for v in vs if v.id == i))
    v = next(x for x in vs if x.id == vid)
    if not v.active and v.closeout:
        st.info(f"**Closeout:** {v.closeout}", icon="🏁")
    with st.expander("➕ Log one", expanded=v.active):
        c = st.columns([1.4, 4, 1.2])
        c[0].selectbox("Kind", list(LS.KINDS), key="ls_k", format_func=lambda k: f"{LS.KINDS[k][0]} {LS.KINDS[k][1]}")
        c[1].text_input("What happened / what you noticed", key="ls_t")
        c[2].checkbox("Carry forward", key="ls_cf", help="Part of your playbook for the next engagement.")
        st.button("Log it", key="ls_go", type="primary", on_click=act, args=(lambda s: LS.add(
            s, vid, val("ls_k"), val("ls_t", ""), day, carry_forward=val("ls_cf", False)), "Logged"))
    rows = LS.lessons(s, vid)
    for kind, (icon, name) in LS.KINDS.items():
        mine = [r for r in rows if r.kind == kind]
        if mine:
            st.markdown(f"**{icon} {name}** ({len(mine)})")
            for r in mine:
                c = st.columns([8, 1.5])
                c[0].markdown(f"- {r.text}  :gray[{r.day:%b %d, %Y}]")
                c[1].button("★ Playbook" if not r.carry_forward else "☆ Remove", key=f"lscf{r.id}", on_click=act,
                            args=(lambda s, i=r.id, cf=r.carry_forward: LS.set_carry_forward(s, i, not cf),
                                  "Playbook updated"))
    if not rows:
        st.caption("Nothing logged yet.")
    if v.active:
        with st.expander("🏁 Close this engagement"):
            st.caption("It leaves your workspaces, its open improvements are deferred, its lessons stay here.")
            st.text_area("Closeout: why it ended and what you're taking with you", key="ls_close")
            st.button(f"Close {v.name}", key="ls_close_b", on_click=act, args=(
                lambda s: LS.close_engagement(s, vid, day, val("ls_close", "")), f"{v.name} closed - lessons kept"))
    pb = LS.playbook(s)
    if pb:
        st.subheader("🧭 Playbook - carried forward")
        for r, src in pb:
            st.markdown(f"- {LS.KINDS[r.kind][0]} {r.text}  :gray[from {src.name if src else '?'}]")


def _kr_options() -> list[str | None]:
    return [None] + [kr.code for kr in s.scalars(select(KeyResult).where(KeyResult.status == "active")
                                                 .order_by(KeyResult.code))]


def _kr_label(code: str | None) -> str:
    if code is None:
        return "- not linked -"
    kr = s.scalar(select(KeyResult).where(KeyResult.code == code))
    return f"{kr.title}  ({kr.objective.title})"


def _pillar_options() -> list[str]:
    return [p.code for p in s.scalars(select(Pillar).order_by(Pillar.sort_order))]


def _goal_options() -> list[str | None]:
    return [None] + [g.code for g in s.scalars(select(Goal).order_by(Goal.code))]


def _goal_label(code: str | None) -> str:
    if code is None:
        return "- none -"
    title = s.scalar(select(Goal.title).where(Goal.code == code))
    return f"{code} · {title}" if title else code


def page_add() -> None:
    st.title("Add")
    one, rec = st.tabs(["One-time task", "Recurring task"])
    with one, st.form("add_task", clear_on_submit=True):
        st.text_input("What needs to happen?", key="nt_title")
        c = st.columns(3)
        c[0].selectbox("Pillar", _pillar_options(), key="nt_pillar", format_func=lambda x: f"{ICON[x]} {x}")
        c[1].radio("Priority", [1, 2, 3], index=1, key="nt_prio", horizontal=True, format_func=lambda p: f"P{p}")
        c[2].number_input("Estimate (min)", min_value=0, value=30, step=5, key="nt_est")
        c = st.columns(3)
        c[0].date_input("Due date", value=None, key="nt_due")
        c[1].date_input("Don't start before", value=None, key="nt_sched")
        c[2].selectbox("Goal", _goal_options(), key="nt_goal", format_func=_goal_label)
        open_tasks = list(s.scalars(select(Task).where(Task.status.in_([str(x) for x in OPEN_STATES]))))
        st.multiselect("Can't start until these are done", [t.id for t in open_tasks], key="nt_deps",
                       format_func=lambda i: next(f"#{t.id} {t.title}" for t in open_tasks if t.id == i))
        st.selectbox("Drives which key result? ↑", _kr_options(), key="nt_kr", format_func=_kr_label)
        c = st.columns(2)
        c[0].checkbox("Requires evidence to complete", key="nt_ev")
        c[1].checkbox("Protected (never gated: sleep, shifts, caregiving)", key="nt_prot")
        st.text_area("Notes", key="nt_desc")
        st.form_submit_button("Add task", type="primary", on_click=act, args=(lambda s: T.create_task(
            s, title=val("nt_title", ""), pillar=val("nt_pillar"), priority=val("nt_prio"),
            description=val("nt_desc", ""), due_date=val("nt_due"), scheduled_date=val("nt_sched"),
            estimated_minutes=val("nt_est") or None, goal_code=val("nt_goal"), evidence_required=val("nt_ev"),
            protected=val("nt_prot"), depends_on=val("nt_deps", []), key_result_code=val("nt_kr")), "Task added"))
    with rec, st.form("add_tpl", clear_on_submit=True):
        st.text_input("Routine", key="rt_title")
        c = st.columns(3)
        c[0].selectbox("Pillar", _pillar_options(), key="rt_pillar", format_func=lambda x: f"{ICON[x]} {x}")
        c[1].radio("Priority", [1, 2, 3], index=1, key="rt_prio", horizontal=True, format_func=lambda p: f"P{p}")
        c[2].number_input("Estimate (min)", min_value=0, value=15, step=5, key="rt_est")
        c = st.columns(3)
        c[0].selectbox("Repeats", ["daily", "weekdays", "weekly", "biweekly", "monthly", "custom"], key="rt_freq")
        c[1].multiselect("On days", ["MO", "TU", "WE", "TH", "FR", "SA", "SU"], key="rt_days",
                         help="For 'weekdays', 'weekly', 'biweekly'.")
        c[2].number_input("Day of month", min_value=0, max_value=31, value=0, key="rt_mday",
                          help="For 'monthly'. 0 = same day as start.")
        st.text_input("Custom RRULE (advanced)", key="rt_custom", placeholder="FREQ=WEEKLY;BYDAY=TU,TH")
        c = st.columns(3)
        c[0].date_input("Starts", value=day, key="rt_start")
        c[1].date_input("Ends (optional)", value=None, key="rt_end")
        c[2].selectbox("If a day is missed", [str(m) for m in MissedPolicy], key="rt_policy",
                       format_func=lambda m: {"mark_missed": "Record as missed, move on",
                                              "carry_over": "Carry over until done"}[m])
        st.selectbox("Drives which key result? ↑", _kr_options(), key="rt_kr", format_func=_kr_label)
        st.checkbox("Protected (never gated)", key="rt_prot")
        st.form_submit_button("Create routine", type="primary", on_click=act, args=(lambda s: R.create_template(
            s, title=val("rt_title", ""), pillar=val("rt_pillar"), priority=val("rt_prio"),
            frequency=val("rt_freq"), weekdays=val("rt_days") or None, month_day=val("rt_mday") or None,
            custom_rule=val("rt_custom") or None, start_date=val("rt_start"), end_date=val("rt_end"),
            estimated_minutes=val("rt_est") or None, missed_policy=val("rt_policy"), protected=val("rt_prot"),
            key_result_code=val("rt_kr")),
            "Routine created"))


def page_recurring() -> None:
    st.title("Recurring tasks")
    st.caption("Each day's occurrence is its own record - finishing today never touches tomorrow.")
    for tpl in s.scalars(select(RecurringTemplate).order_by(RecurringTemplate.pillar_code, RecurringTemplate.id)):
        if pillar_filter and tpl.pillar_code not in pillar_filter:
            continue
        done, total = recurring_adherence(s, tpl.id, day)
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 2, 1.4])
            c1.markdown(f"**{tpl.title}** {'🛡️' if tpl.protected else ''}")
            c1.caption(f"{ICON.get(tpl.pillar_code)} {tpl.pillar_code} · P{tpl.priority} · {tpl.frequency_label} · "
                       f"{'missed → recorded' if tpl.missed_policy == 'mark_missed' else 'carries over'}"
                       f"{'' if tpl.active else ' · **paused**'}")
            c2.metric("Last 14 days", f"{done}/{total}" if total else "-")
            c3.button("Resume" if not tpl.active else "Pause", key=f"tp{tpl.id}", on_click=act, args=(
                lambda s, i=tpl.id, a=not tpl.active: R.set_active(s, i, a), "Updated"))
            nxt = R.upcoming_dates(tpl, day + dt.timedelta(days=1), 14)[:5]
            st.caption("Next: " + (", ".join(d.strftime("%a %b %d") for d in nxt) or "none"))
            if tpl.key_result:
                st.caption(f"↑ drives: {tpl.key_result.title}")
            with st.expander("✏️ Edit routine"):
                routine_edit_form(tpl)
            with st.expander("Link to a key result ↑"):
                krs = _kr_options()
                cur = tpl.key_result.code if tpl.key_result else None
                st.selectbox("Key result", krs, index=krs.index(cur) if cur in krs else 0, key=f"tk{tpl.id}",
                             format_func=_kr_label)
                st.button("Save link", key=f"tkb{tpl.id}", on_click=act, args=(
                    lambda s, i=tpl.id: C.link_template(s, i, val(f"tk{i}")), "Routine linked"))
            with st.expander("Skip a date"):
                st.date_input("Date to skip", key=f"sk{tpl.id}", value=day + dt.timedelta(days=1))
                st.button("Skip it", key=f"skb{tpl.id}", on_click=act, args=(
                    lambda s, i=tpl.id: R.add_exception(s, i, val(f"sk{i}")), "Date skipped"))


def _task_row(tk: Task, k: str, compact: bool = False) -> None:
    """One actionable line: ○ done · title · meta · ✏️ edit. Compact (board) puts the buttons under the title."""
    bits = [f"P{tk.priority}"]
    if tk.due_date:
        bits.append(f"due {tk.due_date:%b} {tk.due_date.day}")
    elif tk.scheduled_date:
        bits.append(f"on {tk.scheduled_date:%a %b} {tk.scheduled_date.day}")
    if tk.status in (S.WAITING, S.BLOCKED):
        bits.append(f"{tk.status}: {tk.status_reason or ''}".strip())
    if tk.status == S.IN_PROGRESS:
        bits.append("in progress")
    flag = "🔴 " if tk.priority == 1 else ""
    text = f"{flag}{tk.title}{' ↻' if tk.is_recurring else ''}  \n:gray[{' · '.join(bits)}]"
    done = dict(key=f"rd{k}{tk.id}", help="Mark done", on_click=act,
                args=(lambda s, i=tk.id: T.transition(s, i, S.COMPLETED, today=day), "Completed ✓"))
    if compact:
        st.markdown(text)
        b = st.columns(2)
        b[0].button("✓", use_container_width=True, **done)
        with b[1].popover("✏️", help="Edit", use_container_width=True):
            edit_form(tk, f"{k}{tk.id}")
        return
    cols = st.columns([0.05, 0.83, 0.12])
    cols[0].button("○", **done)
    cols[1].markdown(text)
    with cols[2].popover("✏️", help="Edit"):
        edit_form(tk, f"{k}{tk.id}")


def _pillar_header(g) -> str:
    name = s.get(Pillar, g.code).name if s.get(Pillar, g.code) else g.code
    parts = [f"{g.open_count} open"]
    if g.p1_count:
        parts.append(f"{g.p1_count} P1")
    if g.overdue_count:
        parts.append(f"{g.overdue_count} overdue")
    return f"{ICON.get(g.code, '')} {name} · " + " · ".join(parts)


def page_all() -> None:
    st.title("All tasks")
    SS.setdefault("all_view", "By pillar")
    view = st.segmented_control("View", ["By pillar", "Board", "Table"], key="all_view",
                                label_visibility="collapsed") or "By pillar"
    if view == "Table":
        return all_tasks_table()
    from lifeos.services.views import BUCKET_LABELS, BUCKETS, group_by_pillar
    tasks = [x for x in s.scalars(select(Task)) if visible(x)]
    codes = [c for c in _pillar_options() if not pillar_filter or c in pillar_filter]
    groups = group_by_pillar(tasks, codes, day)
    total = sum(g.open_count for g in groups)
    st.caption(f"{total} open tasks across {sum(1 for g in groups if g.open_count)} pillars · protected commitments "
               "(sleep, shifts) aren't listed · use the sidebar to show only routines or one-time tasks")
    if view == "By pillar":
        for g in groups:
            with st.expander(_pillar_header(g), expanded=g.urgent):
                if not g.open_count:
                    st.caption("Nothing open here.")
                for b in BUCKETS:
                    items = g.buckets[b]
                    if not items:
                        continue
                    st.markdown(f"**{BUCKET_LABELS[b]}** :gray[({len(items)})]")
                    for tk in items:
                        _task_row(tk, f"pg{b}")
        return
    cols = st.columns(len(groups) or 1)
    for col, g in zip(cols, groups):
        with col:
            st.markdown(f"**{ICON.get(g.code, '')} {s.get(Pillar, g.code).name}**")
            st.caption(" · ".join(x for x in [f"{g.open_count} open", f"{g.p1_count} P1" if g.p1_count else "",
                                              f"{g.overdue_count} overdue" if g.overdue_count else ""] if x))
            for b in BUCKETS:
                items = g.buckets[b]
                if not items:
                    continue
                with st.expander(f"{BUCKET_LABELS[b]} ({len(items)})", expanded=b in ("overdue", "this_week")):
                    for tk in items:
                        _task_row(tk, f"bd{b}", compact=True)


def all_tasks_table() -> None:
    c = st.columns(2)
    statuses = c[0].multiselect("Status", [str(x) for x in S], default=[str(x) for x in OPEN_STATES])
    prios = c[1].multiselect("Priority", [1, 2, 3], default=[1, 2, 3], format_func=lambda p: f"P{p}")
    rows = [t for t in s.scalars(select(Task).order_by(Task.priority, Task.due_date, Task.id))
            if t.status in statuses and t.priority in prios and visible(t)]
    st.dataframe([{"#": t.id, "P": t.priority, "title": t.title, "pillar": t.pillar_code, "status": t.status,
                   "type": "recurring" if t.is_recurring else "one-time", "scheduled": t.scheduled_date,
                   "due": t.due_date, "goal": t.goal.code if t.goal else None} for t in rows],
                 hide_index=True, use_container_width=True)
    pick = st.selectbox("Open a task", [None] + [t.id for t in rows],
                        format_func=lambda i: "-" if i is None else next(f"#{t.id} {t.title}" for t in rows if t.id == i))
    if pick:
        t = s.get(Task, pick)
        task_card(t, T.gate_for(s, t, day) if t.status in (S.PENDING, S.IN_PROGRESS) else None,
                  bool(t.due_date and t.due_date < day and t.status in OPEN_STATES), prefix="all-")
        if t.description:
            st.markdown(t.description)


STATUS_ICON = {"met": "✅", "on_track": "🟢", "behind": "🟠", "missed": "🔴", "below": "🔵", "no_target": "📝",
               "no_data": "⚪", "not_started": "🗓️"}
STATUS_TEXT = {"met": "met", "on_track": "on track", "behind": "behind pace", "missed": "missed", "below": "not there yet",
               "no_target": "tracking", "no_data": "no reading yet", "not_started": "not started"}


def fmt_amount(value, unit: str = "") -> str:
    q = f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"${q}" if unit.upper() in ("USD", "$") else (f"{q} {unit}".strip())


CD_ICON = {"on_clock": "⏳", "due_soon": "🟠", "due_today": "🔴", "overdue": "🔴", "not_started": "🗓️",
           "no_deadline": "⚪"}
SLOT_ICON = {"achieved": "✅", "missed": "❌", "active": "▶️", "planned": "🗓️", "unplanned": "⬜", "gap": "⚠️",
             "lead": "⏸️"}
SLOT_TEXT = {"achieved": "achieved", "missed": "missed", "active": "now", "planned": "planned",
             "unplanned": "not planned yet", "gap": "nothing was planned", "lead": "before this goal's first phase"}


def countdown_bar(entity: str, row) -> None:
    """Deadline + countdown + how much of the time window is already used."""
    cd = C.countdown_for(entity, row, day)
    moves = C.deadline_moves(s, entity, row.code)
    text = f"{CD_ICON[cd.state]} {cd.label}"
    if cd.deadline:
        text += f" · deadline {cd.deadline:%b %d, %Y} · {cd.elapsed_fraction:.0%} of the time used"
    if moves:
        text += f" · moved {moves}×"
    if cd.deadline:
        st.progress(cd.elapsed_fraction, text=text)
    else:
        st.caption(text + " - set one under **Change deadline**.")


def prefill_objective(goal_code: str, start: dt.date, end: dt.date | None = None) -> None:
    SS["o_g"], SS["o_s"], SS["o_e"] = goal_code, start, end
    flash("info", f"Objective form below is pre-filled for {goal_code} starting {start:%b %d}. Give it a title.")


def goal_timeline_row(g: Goal) -> None:
    slots = C.goal_timeline(g, day)
    if not slots:
        return
    cols = st.columns(len(slots))
    first_open = next((sl for sl in slots if sl.state == "unplanned"), None)
    for i, (col, sl) in enumerate(zip(cols, slots), 1):
        with col:
            mark = " ◀ now" if sl.current else ""
            st.caption(f"**Q{i}**{mark}  \n{sl.start:%b %d} - {sl.end:%b %d '%y}  \n"
                       f"{SLOT_ICON[sl.state]} {SLOT_TEXT[sl.state]}")
            if sl is first_open:
                st.button("Plan it", key=f"pq{g.code}{i}", on_click=prefill_objective,
                          args=(g.code, max(sl.start, day), sl.end))


def kr_row(kr: KeyResult) -> None:
    (lo, hi), status = C.kr_progress(s, kr, day)
    icon, word = STATUS_ICON[status.status], STATUS_TEXT[status.status]
    target = f"target {fmt_amount(kr.target, kr.unit)}" if kr.target > 0 else "track only"
    if status.status == "not_started":
        text = f"{icon} **{kr.title}** - {target} · starts {kr.objective.start_date:%b %d}"
    elif status.status == "no_data":
        text = f"{icon} **{kr.title}** - {target} · no reading yet"
    elif kr.measure == "level":
        value, when = C.kr_latest(kr, day)
        now = "no reading yet" if value is None else f"{fmt_amount(value, kr.unit)} (as of {when:%b %d})"
        goal = f" of {fmt_amount(kr.target, kr.unit)}" if kr.target > 0 else ""
        text = f"{icon} **{kr.title}** - {now}{goal} · {word}"
    else:
        period = "today" if kr.cadence == "daily" else f"week of {lo:%b %d}"
        goal = f" / {fmt_amount(kr.target, kr.unit)}" if kr.target > 0 else (f" {kr.unit}" if kr.unit and kr.unit.upper() != "USD" else "")
        text = f"{icon} **{kr.title}** - {fmt_amount(status.actual, kr.unit if kr.target > 0 else (kr.unit if kr.unit.upper() == 'USD' else ''))}{goal} {period} · {word}"
    st.progress(status.fraction, text=text)


def do_import() -> None:
    import yaml
    from lifeos.services.plan_import import import_plan
    f = val("plan_file")
    try:
        data = yaml.safe_load(f.getvalue().decode("utf-8"))
    except Exception as exc:  # malformed YAML
        flash("error", f"Couldn't read that file: {exc}")
        return

    def run(s):
        result = import_plan(s, data, day)
        SS["plan_warnings"] = result["warnings"]
        SS["import_summary"] = result["summary"]
    act(run, "Plan imported")
    if "import_summary" in SS and SS.get("flash", ("",))[0] == "success":
        sm = SS.pop("import_summary")
        flash("success", "Plan imported: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sm.items() if v))


def page_plan() -> None:
    st.title("Plan")
    ladder, summary = st.columns([1, 1.4])
    with ladder:
        st.markdown(
            "🔭 **Vision** · 3-5 years  \n&nbsp;&nbsp;&nbsp;↑  \n"
            "🎯 **Goals** · 6-12 months  \n&nbsp;&nbsp;&nbsp;↑  \n"
            "📅 **Objectives** · 3 months  \n&nbsp;&nbsp;&nbsp;↑  \n"
            "✅ **Key results** · daily / weekly  \n&nbsp;&nbsp;&nbsp;↑  \n"
            "_your tasks & routines_"
        )
        st.caption("Every arrow points up: each tier exists to serve the one above it.")
    gaps = C.cascade_gaps(s, day)
    unlinked = C.unlinked_open_tasks(s)
    with summary:
        by_tier = {tier: [g for g in gaps if g.tier == tier] for tier in ("vision", "goal", "objective", "key_result")}
        if not gaps:
            st.success("Every tier is connected. 👏")
        else:
            st.markdown(f"**🧭 {len(gaps)} gap(s) in the chain**")
            for tier, items in by_tier.items():
                if items:
                    st.caption(f"{TIER_LABELS[tier]}: {len(items)}")
            with st.expander("See all gaps"):
                for g in gaps:
                    st.markdown(f"- {g.message}")
        if unlinked:
            st.caption(f"{len(unlinked)} open task(s) aren't linked to a key result. Fine for chores; link the ones "
                       "that move a goal (task → More → Link ↑).")
        with st.expander("📥 Import a plan file"):
            st.caption("A .yaml plan (vision, goals, objectives, key results, tasks). Imported once, all or nothing. "
                       "Keep plan files in your data/ folder, never in Git.")
            st.file_uploader("Plan file", type=["yaml", "yml"], key="plan_file", label_visibility="collapsed")
            st.button("Import plan", key="plan_import", disabled=val("plan_file") is None, on_click=do_import)
    st.divider()

    for pillar in s.scalars(select(Pillar).order_by(Pillar.sort_order)):
        if pillar_filter and pillar.code not in pillar_filter:
            continue
        st.subheader(f"{ICON[pillar.code]} {pillar.name}")
        visions = list(s.scalars(select(Vision).where(Vision.pillar_code == pillar.code).order_by(Vision.code)))
        loose = list(s.scalars(select(Goal).where(Goal.pillar_code == pillar.code, Goal.vision_id.is_(None))
                               .order_by(Goal.code)))
        for v in visions:
            with st.container(border=True):
                st.markdown(f"🔭 **{v.title}**" + (f" · by {v.target_year}" if v.target_year else "")
                            + ("" if v.status == "active" else f" · _{v.status}_"))
                if v.description:
                    st.caption(v.description)
                countdown_bar("vision", v)
                for g in v.goals:
                    goal_block(g)
                if not v.goals:
                    st.caption("No goals feeding this vision yet.")
        if loose:
            st.caption("Goals not yet connected to a vision:")
            for g in loose:
                with st.container(border=True):
                    goal_block(g)
        if not visions and not loose:
            st.caption("Nothing planned here yet.")

    st.divider()
    st.subheader("Build the chain")
    tv, tg, to, tk, tc, ts = st.tabs(["Vision", "Goal", "Objective", "Key result", "Check in", "Close / change"])
    pillars = _pillar_options()
    with tv, st.form("f_vision", clear_on_submit=True):
        st.caption("3-5 years out: where do you want to be?")
        c = st.columns([1, 3, 1])
        c[0].selectbox("Pillar", pillars, key="v_p", format_func=lambda x: f"{ICON[x]} {x}")
        c[1].text_input("Vision", key="v_t", placeholder="e.g. Debt-free, 6 months of savings, own my home")
        c[2].number_input("By year", min_value=day.year, max_value=day.year + 15, value=day.year + 4, key="v_y")
        st.text_area("What it looks like", key="v_d")
        st.form_submit_button("Add vision", type="primary", on_click=act_warn, args=(lambda s: C.create_vision(
            s, pillar=val("v_p"), title=val("v_t", ""), description=val("v_d", ""), target_year=val("v_y"),
            today=day), "Vision added"))
    with tg, st.form("f_goal", clear_on_submit=True):
        st.caption("6-12 months out: what has to be true within a year?")
        c = st.columns([1, 3])
        c[0].selectbox("Pillar", pillars, key="g_p", format_func=lambda x: f"{ICON[x]} {x}")
        c[1].text_input("Goal", key="g_t")
        c = st.columns(2)
        c[0].date_input("Target date", value=day + dt.timedelta(days=270), key="g_d")
        c[1].selectbox("Serves vision ↑", [None] + [v.code for v in s.scalars(select(Vision).order_by(Vision.code))],
                       key="g_v", format_func=lambda x: "-" if x is None else f"{x} {s.scalar(select(Vision.title).where(Vision.code == x))}")
        st.text_input("How will you know it's achieved? (evidence)", key="g_e")
        st.form_submit_button("Add goal", type="primary", on_click=act_warn, args=(lambda s: C.create_goal(
            s, pillar=val("g_p"), title=val("g_t", ""), target_date=val("g_d"), vision_code=val("g_v"),
            progress_evidence=val("g_e", ""), today=day), "Goal added"))
        st.caption("To connect an existing goal to a vision, use **Close / change**.")
    goals = list(s.scalars(select(Goal).where(Goal.status == "active").order_by(Goal.code)))
    goal_label = {g.code: f"{g.code} {g.title}" for g in goals}
    with to, st.form("f_obj", clear_on_submit=True):
        st.caption("3 months: what must this quarter deliver toward the goal?")
        st.selectbox("Serves goal ↑", list(goal_label), key="o_g", format_func=goal_label.get)
        st.text_input("Objective", key="o_t", placeholder="e.g. Know exactly which years are unfiled and what I owe")
        c = st.columns(2)
        c[0].date_input("Starts", value=day, key="o_s")
        c[1].date_input("Ends (default: 3 months)", value=None, key="o_e")
        st.form_submit_button("Add objective", type="primary", on_click=act, args=(lambda s: C.create_objective(
            s, goal_code=val("o_g"), title=val("o_t", ""), start_date=val("o_s"), end_date=val("o_e")),
            "Objective added"))
    objs = list(s.scalars(select(Objective).where(Objective.status == "active").order_by(Objective.code)))
    obj_label = {o.code: f"{o.title} ({o.goal.code})" for o in objs}
    with tk, st.form("f_kr", clear_on_submit=True):
        st.caption("Daily/weekly: the measurable thing you do that moves the objective.")
        st.selectbox("Serves objective ↑", list(obj_label), key="k_o", format_func=obj_label.get)
        st.text_input("Key result", key="k_t", placeholder="e.g. Tax-paperwork sessions")
        c = st.columns(4)
        c[0].radio("Every", ["weekly", "daily"], key="k_c", horizontal=True)
        c[1].text_input("Target (blank = just track it)", value="", key="k_n")
        c[2].text_input("Unit (optional)", key="k_u", placeholder="sessions, $, pages")
        c[3].radio("Measured by", ["completions", "manual", "level"], key="k_m",
                   format_func=lambda m: {"completions": "Linked tasks done", "manual": "Amount I enter each period",
                                          "level": "Running total (latest reading)"}[m])
        st.form_submit_button("Add key result", type="primary", on_click=act, args=(lambda s: C.create_key_result(
            s, objective_code=val("k_o"), title=val("k_t", ""), cadence=val("k_c"), target=val("k_n", ""),
            unit=val("k_u", ""), measure=val("k_m")), "Key result added"))
    manual = [kr for kr in C.active_key_results(s, day) if kr.measure in ("manual", "level")]
    with tc, st.form("f_ci", clear_on_submit=True):
        if not manual:
            st.caption("Check-ins are for key results you enter numbers for. Only key results in an objective "
                       "that's running today show here.")
        st.caption("For running totals (skis ready, cash on hand), enter the current total, not the change.")
        st.selectbox("Key result", [kr.code for kr in manual], key="c_k", format_func=_kr_label)
        c = st.columns(2)
        c[0].date_input("Day", value=day, key="c_d")
        c[1].text_input("Amount", key="c_v")
        st.text_input("Note", key="c_n")
        st.form_submit_button("Record", type="primary", on_click=act, args=(lambda s: C.check_in(
            s, val("c_k"), val("c_d"), val("c_v", ""), val("c_n", "")), "Checked in"))
    with ts, st.form("f_status", clear_on_submit=True):
        c = st.columns(3)
        c[0].selectbox("Tier", list(C.STATUSES), key="x_t", format_func=lambda x: TIER_LABELS[x])
        c[1].text_input("Code", key="x_c", placeholder="e.g. FIN-G003-O1")
        c[2].text_input("New status", key="x_s", placeholder="achieved / missed / dropped / retired")
        st.text_input("What happened? (required)", key="x_r")
        st.form_submit_button("Update status", on_click=act, args=(lambda s: C.set_status(
            s, val("x_t"), val("x_c", "").strip(), val("x_s", "").strip(), val("x_r", "")), "Status updated"))
    with ts, st.form("f_deadline", clear_on_submit=True):
        st.caption("Change deadline - setting the first one is free; moving one needs a reason and is counted.")
        c = st.columns(3)
        c[0].selectbox("Tier", ["goal", "objective", "vision"], key="d_t", format_func=lambda x: TIER_LABELS[x])
        c[1].text_input("Code", key="d_c", placeholder="e.g. BUS-G001")
        c[2].date_input("New deadline (visions use the year)", value=day + dt.timedelta(days=180), key="d_d")
        st.text_input("Why is it moving?", key="d_r")
        st.form_submit_button("Save deadline", on_click=act, args=(lambda s: C.change_deadline(
            s, val("d_t"), val("d_c", "").strip(),
            val("d_d").year if val("d_t") == "vision" else val("d_d"), val("d_r", "")), "Deadline saved"))
    with ts, st.form("f_relink", clear_on_submit=True):
        st.caption("Connect a goal to a vision ↑")
        c = st.columns(2)
        c[0].selectbox("Goal", list(goal_label), key="r_g", format_func=goal_label.get)
        c[1].selectbox("Vision", [None] + [v.code for v in s.scalars(select(Vision).order_by(Vision.code))], key="r_v",
                       format_func=lambda x: "- none -" if x is None else f"{x} {s.scalar(select(Vision.title).where(Vision.code == x))}")
        st.form_submit_button("Connect", on_click=act, args=(lambda s: C.link_goal_to_vision(
            s, val("r_g"), val("r_v")), "Goal connected"))


TIER_ICON = {"vision": "🔭", "goal": "🎯", "objective": "📅"}
# Categorical slots 1-5 of the validated chart palette, in fixed pillar order (dataviz validator: PASS on #fbfaf7;
# three slots sit below 3:1 contrast, so every bar carries a visible text label and By pillar is the table view).
PILLAR_COLORS = {"BUS": "#2a78d6", "REL": "#eb6834", "ENV": "#1baf7a", "FIN": "#eda100", "EDU": "#e87ba4"}


def _deadline_line(d, show_pillar: bool = False) -> None:
    cd = d.countdown
    pill = f"{ICON.get(d.code.split('-')[0], '')} " if show_pillar else ""
    moved = f" · moved {d.moves}×" if d.moves else ""
    st.markdown(f"{pill}{TIER_ICON[d.tier]} **{d.title}** :gray[· {TIER_LABELS[d.tier].split(' (')[0]} · due "
                f"{d.date:%a %b} {d.date.day}, {d.date.year}{moved}]")
    st.progress(cd.elapsed_fraction, text=f"{CD_ICON[cd.state]} {cd.label.split(' (')[0]} · "
                                          f"{cd.elapsed_fraction:.0%} of the time used")


def timeline_by_pillar_view(groups) -> None:
    for g in groups:
        name = s.get(Pillar, g.code).name
        nxt = g.next_up(day)
        bits = [f"{len(g.deadlines)} deadline{'s' if len(g.deadlines) != 1 else ''}"]
        if g.overdue(day):
            bits.append(f"{len(g.overdue(day))} past due")
        if nxt:
            bits.append(f"next: {_short(nxt.title, 40)} ({nxt.countdown.label.split(' (')[0].lower()})")
        if g.undated_goals:
            bits.append(f"{len(g.undated_goals)} goal{'s' if len(g.undated_goals) != 1 else ''} without a date")
        urgent = bool(g.overdue(day) or g.due_within(day, 30))
        with st.expander(f"{ICON.get(g.code, '')} {name} · " + " · ".join(bits), expanded=urgent):
            if not g.deadlines and not g.undated_goals:
                st.caption("Nothing planned here yet - add a vision or goal on the **Plan** page.")
            for d in g.deadlines:
                _deadline_line(d)
            if g.undated_goals:
                st.markdown("**🗓️ Goals without a deadline** :gray[- give each a date so it counts down]")
                for goal in g.undated_goals:
                    r = st.columns([3, 1.4, 0.8])
                    r[0].markdown(f"🎯 {goal.code} · {goal.title}")
                    r[1].date_input("Deadline", value=day + dt.timedelta(days=270), key=f"ud{goal.id}",
                                    label_visibility="collapsed")
                    r[2].button("Set", key=f"udb{goal.id}", on_click=act, args=(
                        lambda s, c=goal.code, i=goal.id: C.change_deadline(s, "goal", c, val(f"ud{i}")),
                        "Deadline set - it's counting down"))


def timeline_roadmap_view(groups) -> None:
    from lifeos.services.views import quarter_label, quarter_start
    items = sorted((d for g in groups for d in g.deadlines), key=lambda d: d.date)
    past = [d for d in items if d.date < day]
    if past:
        with st.expander(f"🔴 Past deadline ({len(past)})", expanded=True):
            for d in past:
                _deadline_line(d, show_pillar=True)
    this_q = quarter_start(day)
    next_q = quarter_start(this_q + dt.timedelta(days=95))
    by_q: dict[dt.date, list] = {}
    for d in items:
        if d.date >= day:
            by_q.setdefault(quarter_start(d.date), []).append(d)
    if not by_q and not past:
        st.caption("No dated plans yet.")
    for q, ds in sorted(by_q.items()):
        icons = " ".join(sorted({ICON.get(d.code.split('-')[0], '') for d in ds}))
        with st.expander(f"{quarter_label(q)} · {len(ds)} deadline{'s' if len(ds) != 1 else ''} · {icons}",
                         expanded=q in (this_q, next_q)):
            month = None
            for d in ds:
                if d.date.month != month:
                    month = d.date.month
                    st.markdown(f"**{d.date:%B}**")
                _deadline_line(d, show_pillar=True)


def timeline_chart_view(groups) -> None:
    import altair as alt
    include_visions = st.checkbox("Include 3-5 year visions", value=False,
                                  help="Visions stretch the scale to years; leave off to see the next 12 months clearly.")
    rows = []
    for g in groups:
        for d in g.deadlines:
            if d.tier == "vision" and not include_visions:
                continue
            rows.append({"item": f"{TIER_ICON[d.tier]} {_short(d.title, 44)}", "pillar": s.get(Pillar, g.code).name,
                         "start": max(d.countdown.start, day - dt.timedelta(days=30)).isoformat(),
                         "deadline": d.date.isoformat(), "tier": TIER_LABELS[d.tier],
                         "left": d.countdown.label.split(" (")[0], "order": f"{g.code}-{d.date}"})
    if not rows:
        st.caption("No dated plans to chart yet.")
        return
    names = [s.get(Pillar, c).name for c in PILLAR_COLORS]
    color = alt.Color("pillar:N", scale=alt.Scale(domain=names, range=list(PILLAR_COLORS.values())),
                      legend=alt.Legend(orient="top", title=None))
    y = alt.Y("item:N", sort=alt.EncodingSortField("order"), title=None,
              axis=alt.Axis(labelLimit=320, labelColor="#1f2421", domain=False, ticks=False))
    bars = alt.Chart(alt.Data(values=rows)).mark_bar(size=14, cornerRadius=4).encode(
        x=alt.X("start:T", title=None, axis=alt.Axis(format="%b %Y", grid=True, gridColor="#ecebe6",
                                                     domain=False, labelColor="#6b6f6c")),
        x2="deadline:T", y=y, color=color,
        tooltip=[alt.Tooltip("item:N", title="Item"), alt.Tooltip("pillar:N", title="Pillar"),
                 alt.Tooltip("tier:N", title="Tier"), alt.Tooltip("deadline:T", title="Deadline", format="%b %d, %Y"),
                 alt.Tooltip("left:N", title="Time left")])
    today_rule = alt.Chart(alt.Data(values=[{"d": day.isoformat()}])).mark_rule(
        color="#1f2421", strokeWidth=2, strokeDash=[4, 3]).encode(x="d:T")
    today_text = alt.Chart(alt.Data(values=[{"d": day.isoformat(), "t": "today"}])).mark_text(
        align="left", dx=4, dy=-6, color="#6b6f6c", fontSize=11).encode(x="d:T", y=alt.value(0), text="t:N")
    st.altair_chart((bars + today_rule + today_text).properties(height=max(120, 30 * len(rows))).configure_view(
        stroke=None), use_container_width=True)
    st.caption("Each bar runs from when the item started to its deadline. Hover a bar for details. The same items, "
               "as text, are in **By pillar**.")


def page_timeline() -> None:
    from lifeos.services.views import timeline_by_pillar
    st.title("Timeline")
    st.caption("Visions, goals and objectives with deadlines. Deadlines only move with a reason, so nothing "
               "quietly resets. Task due dates live in the Planner and All tasks.")
    codes = [c for c in _pillar_options() if not pillar_filter or c in pillar_filter]
    groups = timeline_by_pillar(s, codes, day)
    every = sorted((d for g in groups for d in g.deadlines), key=lambda d: d.date)
    undated = sum(len(g.undated_goals) for g in groups)
    c = st.columns(4)
    c[0].metric("Next 30 days", sum(1 for d in every if 0 <= (d.date - day).days <= 30))
    c[1].metric("Next 12 months", sum(1 for d in every if 0 <= (d.date - day).days <= 365))
    c[2].metric("Goals without a date", undated)
    c[3].metric("Deadlines moved", sum(d.moves for d in every))
    past = [d for d in every if d.date < day]
    if past:
        st.error(f"{len(past)} commitment(s) past their deadline - close each out (achieved / missed) or move the "
                 "deadline with a reason.")
    soon = [d for d in every if day <= d.date][:4]
    if soon:
        st.markdown("**⏳ Coming up:** " + " · ".join(
            f"{ICON.get(d.code.split('-')[0], '')} {_short(d.title, 30)} :gray[({d.countdown.label.split(' (')[0]})]"
            for d in soon))
    SS.setdefault("tl_view", "By pillar")
    view = st.segmented_control("View", ["By pillar", "Roadmap", "Chart"], key="tl_view",
                                label_visibility="collapsed") or "By pillar"
    {"By pillar": timeline_by_pillar_view, "Roadmap": timeline_roadmap_view,
     "Chart": timeline_chart_view}[view](groups)


def goal_block(g: Goal) -> None:
    linked = [t for t in g.tasks if t.status != S.CANCELLED]
    tdate = f" · by {g.target_date:%b %Y}" if g.target_date else ""
    st.markdown(f"🎯 **{g.code} · {g.title}**{tdate}" + ("" if g.status == "active" else f" · _{g.status}_"))
    st.caption(f"Evidence of progress: {g.progress_evidence or ':red[not defined]'} · "
               f"Linked tasks done: {sum(t.status == S.COMPLETED for t in linked)}/{len(linked)} (activity, not achievement)")
    countdown_bar("goal", g)
    goal_timeline_row(g)
    for o in g.objectives:
        if o.status != "active" and o.end_date < day - dt.timedelta(days=120):
            continue
        h = C.objective_health(s, o, day)
        rate = "no finished periods yet" if h.rate is None else f"{h.rate:.0%} of KR periods met ({h.met}/{h.total})"
        st.markdown(f"&nbsp;&nbsp;&nbsp;&nbsp;↳ 📅 **{o.title}** · {o.start_date:%b %d} - {o.end_date:%b %d}"
                    f" · {o.status} · {rate}")
        if o.status == "active":
            cols = st.columns([0.06, 0.94])
            with cols[1]:
                countdown_bar("objective", o)
                left = (o.end_date - day).days
                has_next = any(n.start_date > o.end_date - dt.timedelta(days=7) and n.id != o.id
                               and n.status != "dropped" for n in g.objectives)
                if 0 <= left <= get_settings().cascade.next_objective_lead_days and not has_next and \
                        (g.target_date is None or o.end_date < g.target_date):
                    st.button("Plan next quarter →", key=f"nq{o.code}", on_click=prefill_objective,
                              args=(g.code, o.end_date + dt.timedelta(days=1)))
        for kr in o.key_results:
            if kr.status == "active":
                cols = st.columns([0.06, 0.94])
                with cols[1]:
                    kr_row(kr)


def page_review() -> None:
    st.title(f"End-of-day review · {day:%a %b %d}")
    r = review_day(s, day)
    c = st.columns(4)
    c[0].metric("Completed", len(r.completed))
    c[1].metric("P1 completion", "n/a" if r.p1_rate is None else f"{r.p1_rate:.0%}",
                help=f"{r.p1_completed} of {r.p1_total} P1 commitments due")
    c[2].metric("Missed routines", len(r.missed))
    c[3].metric("Gate overrides", r.gate_overrides)
    left, right = st.columns(2)
    with left:
        st.subheader("Done")
        for t in r.completed:
            st.markdown(f"- ✓ {t.title}")
        if not r.completed:
            st.caption("Nothing recorded yet.")
    with right:
        st.subheader("Still open")
        for t in r.incomplete:
            st.markdown(f"- P{t.priority} {t.title}")
            cc = st.columns([3, 1])
            cc[0].text_input("Why / reason", key=f"rv{t.id}", label_visibility="collapsed",
                             placeholder="Why not done? (feeds pattern review)")
            cc[1].button("→ Tomorrow", key=f"rvb{t.id}", on_click=act, args=(
                lambda s, i=t.id: T.reschedule(s, i, day + dt.timedelta(days=1), val(f"rv{i}"), today=day),
                "Moved to tomorrow"))
    if r.missed:
        st.subheader("Missed routines")
        st.markdown("\n".join(f"- {t.title}" for t in r.missed))
    flags = detect_patterns(s, day)
    if flags:
        st.subheader("Patterns worth a look")
        for f in flags:
            st.info(f.message, icon="🔍")
    st.subheader("Note")
    st.text_area("How did today go? What got in the way?", key="rv_note", label_visibility="collapsed")
    st.button("Save review", type="primary", on_click=act, args=(
        lambda s: save_review(s, day, val("rv_note", "")), "Review saved"))


ROUTES = {"Today": page_today, "Lessons": page_lessons, "Planner": page_planner, "Plan": page_plan, "Timeline": page_timeline, "Capital": page_capital, "Family": page_family, "Mission": page_mission, "Decisions": page_decisions, "Ventures": page_ventures, "Principles": page_principles, "Money": page_money, "Buy list": page_buy_list, "Constitution": page_constitution, "Miami Gate": page_gate, "Risk register": page_risks, "CAPA": page_capa, "Capacity": page_capacity, "Audit": page_audit, "Partner": page_partner, "Legacy": page_legacy, "Goals": page_ws_goals, "Calendar": page_calendar, "Deals": page_deals, "University": page_university, "Jobs": page_jobs, "Studio": page_studio, "Add": page_add, "Recurring": page_recurring, "All tasks": page_all,
 "Review": page_review}
if page == "Home":
    page_home(ws)
else:
    ROUTES[page]()
s.close()
