"""Workspaces and tiers: where a task lives, and how much it matters - both audited on the task.

- Each task belongs to one workspace (or follows its pillar's default). Moving it is a TaskEvent.
- Each task gets a tier from the rubric in engines/tiering. Setting its consequence or overriding its tier
  is a TaskEvent; an override needs a reason.
- Workspace names and icons are settings, so your employer's and businesses' names stay out of Git.
"""

from __future__ import annotations

import datetime as dt
import json

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from lifeos.engines import tiering as TR
from lifeos.engines import workspaces as WS
from lifeos.engines.state_machine import OPEN_STATES
from lifeos.enums import EventType
from lifeos.errors import ValidationError
from lifeos.models import Task, TaskDependency, Venture
from lifeos.services import money as M
from lifeos.services import tasks as T


# ---------------------------------------------------------------- names
def names(s: Session) -> dict[str, dict]:
    raw = M.get_setting(s, "workspaces.names")
    custom = json.loads(raw) if raw else {}
    return {k: {"icon": custom.get(k, {}).get("icon") or w.icon, "name": custom.get(k, {}).get("name") or w.name}
            for k, w in WS.WORKSPACES.items()}


def label(s: Session, key: str | None) -> str:
    if key is None:
        return "❔ No workspace"
    n = names(s)[key]
    return f"{n['icon']} {n['name']}"


def rename(s: Session, key: str, *, name: str | None = None, icon: str | None = None) -> dict:
    if key not in WS.WORKSPACES:
        raise ValidationError(f"Unknown workspace '{key}'.")
    raw = M.get_setting(s, "workspaces.names")
    custom = json.loads(raw) if raw else {}
    row = custom.get(key, {})
    if name is not None:
        if not name.strip():
            raise ValidationError("Give the workspace a name.")
        row["name"] = name.strip()[:40]
    if icon is not None:
        row["icon"] = icon.strip()[:4]
    custom[key] = row
    M.set_setting(s, "workspaces.names", json.dumps(custom))
    return names(s)


# ---------------------------------------------------------------- where things live
def of_task(t: Task) -> str | None:
    return WS.resolve(t.workspace, t.pillar_code)


def move_task(s: Session, task_id: int, workspace: str | None) -> Task:
    t = T.get_task(s, task_id)
    if workspace is not None and workspace not in WS.WORKSPACES:
        raise ValidationError(f"Unknown workspace '{workspace}'.")
    if workspace == WS.HOME:
        raise ValidationError("Today isn't a workspace you file tasks in - it shows the most important ones from all of them.")
    if workspace == t.workspace:
        raise ValidationError("It's already there.")
    T.log(s, t, EventType.EDITED, frm=f"workspace={t.workspace}", to=f"workspace={workspace}")
    t.workspace = workspace
    s.flush()
    return t


def ventures_in(s: Session, workspace: str, include_closed: bool = False) -> list[Venture]:
    q = select(Venture).where(Venture.workspace == workspace)
    rows = list(s.scalars(q.order_by(Venture.name)))
    return rows if include_closed else [v for v in rows if v.active]


def set_venture_workspace(s: Session, venture_id: int, workspace: str | None) -> Venture:
    v = s.get(Venture, venture_id)
    if v is None:
        raise ValidationError("No such venture.")
    if workspace is not None and (workspace not in WS.WORKSPACES or workspace == WS.HOME):
        raise ValidationError(f"Pick a workspace (not '{workspace}').")
    v.workspace = workspace
    s.flush()
    return v


PILLAR_FOR = {"gov": "ENV", "work": "BUS", "biz_a": "BUS", "biz_b": "BUS", "training": "EDU", "money": "FIN", "family": "REL",
              "life": "ENV"}


def add_task(s: Session, workspace: str, *, title: str, priority: int = 2, consequence: str | None = None,
             due_date: dt.date | None = None, scheduled_date: dt.date | None = None) -> Task:
    """Quick add from inside a workspace: it lands there, with its consequence (both on the audit trail)."""
    if workspace not in PILLAR_FOR:
        raise ValidationError("Add tasks from inside a workspace.")
    t = T.create_task(s, title=title, pillar=PILLAR_FOR[workspace], priority=priority, due_date=due_date,
                      scheduled_date=scheduled_date)
    if workspace != WS.default_for_pillar(t.pillar_code):
        move_task(s, t.id, workspace)
    if consequence:
        set_consequence(s, t.id, consequence)
    return t


# ---------------------------------------------------------------- tiers
def set_consequence(s: Session, task_id: int, consequence: str | None) -> Task:
    t = T.get_task(s, task_id)
    if consequence is not None and consequence not in TR.CONSEQUENCES:
        raise ValidationError("Consequence is severe, major, minor or none.")
    if consequence == t.consequence:
        raise ValidationError("Nothing changed.")
    T.log(s, t, EventType.EDITED, frm=f"consequence={t.consequence}", to=f"consequence={consequence}")
    t.consequence = consequence
    s.flush()
    return t


def override_tier(s: Session, task_id: int, tier: str | None, reason: str = "") -> Task:
    """Set (or clear, with tier=None) a manual tier. Setting one needs a reason - like a risk acceptance."""
    t = T.get_task(s, task_id)
    reason = (reason or "").strip()
    if tier is not None:
        if tier not in TR.RANK:
            raise ValidationError("Tier is critical, high, moderate or low.")
        if not reason:
            raise ValidationError("Say why the rubric is wrong here - an override without a reason isn't allowed.")
    if tier == t.tier_override:
        raise ValidationError("Nothing changed.")
    T.log(s, t, EventType.EDITED, frm=f"tier_override={t.tier_override}", to=f"tier_override={tier}",
          reason=reason or "Override cleared - back to the rubric")
    t.tier_override, t.tier_reason = tier, (reason or None)
    s.flush()
    return t


def _blocks(s: Session) -> dict[int, int]:
    """task id -> how many OPEN tasks wait on it."""
    out: dict[int, int] = {}
    for dep in s.scalars(select(TaskDependency)):
        waiting = s.get(Task, dep.task_id)
        if waiting is not None and waiting.status in OPEN_STATES:
            out[dep.depends_on_id] = out.get(dep.depends_on_id, 0) + 1
    return out


def tier_of(s: Session, t: Task, today: dt.date, blocks: dict[int, int] | None = None) -> TR.Tiered:
    b = (blocks if blocks is not None else _blocks(s)).get(t.id, 0)
    return TR.tier(priority=t.priority, consequence=t.consequence, due_date=t.due_date, today=today, blocks=b,
                   override=t.tier_override, override_reason=t.tier_reason)


def board(s: Session, tasks: list[Task], today: dt.date) -> dict[str, list[tuple[Task, TR.Tiered]]]:
    """Tasks sorted into the four tiers; inside a tier, earliest due first."""
    blocks = _blocks(s)
    out: dict[str, list] = {k: [] for k in TR.TIERS}
    for t in tasks:
        r = tier_of(s, t, today, blocks)
        out[r.tier].append((t, r))
    far = dt.date.max
    for k in out:
        out[k].sort(key=lambda p: (p[0].due_date or far, p[0].priority, p[0].id))
    return out


def open_tasks(s: Session) -> list[Task]:
    return list(s.scalars(select(Task).where(Task.status.in_([str(x) for x in OPEN_STATES]))))


def quality(s: Session, today: dt.date) -> TR.Quality:
    blocks = _blocks(s)
    return TR.quality([tier_of(s, t, today, blocks) for t in open_tasks(s)])


# ---------------------------------------------------------------- private settings file
def import_text(s: Session, text: str) -> dict:
    """workspaces: {work: {name: ..., icon: ...}, ...} - names stay in your database, never in Git."""
    try:
        d = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ValidationError(f"Not valid YAML: {str(e).splitlines()[0]}")
    done = {}
    for key, row in (d.get("workspaces") or {}).items():
        row = row or {}
        rename(s, key, name=row.get("name"), icon=row.get("icon"))
        done[key] = label(s, key)
    return done


# ---------------------------------------------------------------- goals in a workspace
def set_goal_workspace(s: Session, goal_code: str, workspace: str | None, reason: str = "") -> None:
    """Show a goal (with its phases, key results and timeline) inside a workspace. Logged on the plan history."""
    from lifeos.models import Goal
    from lifeos.services import cascade as C
    if workspace is not None and workspace not in WS.WORKSPACES:
        raise ValidationError(f"Unknown workspace '{workspace}'.")
    g = C.get_by_code(s, "goal", goal_code)
    if g.workspace == workspace:
        raise ValidationError("It's already there.")
    C._plan_log(s, "goal", g.code, "workspace", frm=g.workspace, to=workspace, reason=reason or None)
    g.workspace = workspace
    s.flush()


def goals_in(s: Session, workspace: str, include_closed: bool = False) -> list:
    from lifeos.models import Goal
    rows = list(s.scalars(select(Goal).where(Goal.workspace == workspace).order_by(Goal.target_date, Goal.id)))
    return rows if include_closed else [g for g in rows if g.status == "active"]


def dated_steps(s: Session, workspace: str, today: dt.date, months: int = 9) -> dict[dt.date, list]:
    """Open tasks in this workspace with a date, grouped by month (overdue first) - the business's timeline."""
    out: dict[dt.date, list] = {}
    hi = today + dt.timedelta(days=31 * months)
    for t in s.scalars(select(Task)):
        if of_task(t) != workspace or t.status not in OPEN_STATES:
            continue
        d = t.due_date or t.scheduled_date
        if d is None or d > hi:
            continue
        out.setdefault(min(d, today).replace(day=1) if d < today else d.replace(day=1), []).append(t)
    for v in out.values():
        v.sort(key=lambda t: (t.due_date or t.scheduled_date, t.id))
    return dict(sorted(out.items()))
