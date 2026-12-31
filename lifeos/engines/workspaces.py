"""Workspaces (pure): one domain at a time, so nothing irrelevant is on the page.

A workspace is a domain you focus on: your day job, each business, training, money, family, life admin.
Inside one you see only its pages and its tasks. Only Critical items from other workspaces break through.
Names and icons are yours to set (Life admin → Home → ⚙️ Workspaces, or import your private workspaces file); the
defaults here are generic on purpose - no personal data in Git.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Workspace:
    key: str
    icon: str
    name: str
    pages: tuple[str, ...]
    pillars: tuple[str, ...] = ()   # tasks in these pillars land here unless you choose another workspace
    blurb: str = ""


HOME = "today"
LIFE = "life"

WORKSPACES: dict[str, Workspace] = {w.key: w for w in [
    Workspace(HOME, "☀️", "Today", ("Today", "Calendar"), blurb="Only today's one task, the Critical and High tiers, and your schedule."),
    Workspace("gov", "🛡️", "Governance", ("Home", "Constitution", "Miami Gate", "Risk register", "CAPA", "Capacity", "Audit", "Partner"),
              blurb="Your second line of defense: runway, KRIs, the Constitution and the controls that enforce it."),
    Workspace("work", "💼", "Work", ("Home", "Goals", "Lessons", "Ventures"),
              blurb="Your main engagement. Work items only."),
    Workspace("biz_a", "🏃", "Business A", ("Home", "Goals", "Studio", "Ventures", "Lessons"),
              blurb="Your first business. Its tasks, content and improvements only."),
    Workspace("biz_b", "🌊", "Business B", ("Home", "Goals", "Deals", "Capital", "Ventures", "Lessons"),
              blurb="Your second business. Its tasks, deals and capital only."),
    Workspace("training", "🎓", "Training", ("Home", "University", "Jobs", "Planner"), ("EDU",),
              blurb="Courses, certifications and career prep."),
    Workspace("money", "💵", "Money", ("Home", "Buy list", "Money", "Capital"), ("FIN",),
              blurb="The buy list, paydays, the Vault, debts and the capital plan."),
    Workspace("family", "👨‍👦", "Family", ("Home", "Family", "Legacy"), ("REL",),
              blurb="Family first."),
    Workspace(LIFE, "🧭", "Life admin", ("Home", "Mission", "Principles", "Decisions", "Plan", "Timeline", "Planner",
                                        "Review", "Recurring", "All tasks", "Add", "Lessons", "Ventures"), ("ENV",),
              blurb="Mission, planning, reviews and everything across workspaces."),
]}
ORDER = list(WORKSPACES)
# Workspaces whose pages show every task (the cross-workspace views); everywhere else shows only its own.
SEE_ALL = {HOME, LIFE}


def default_for_pillar(pillar: str | None) -> str | None:
    """Where a task goes when you haven't chosen. Business (BUS) has no default: you have more than one business,
    so LIFE OS asks instead of guessing."""
    for w in WORKSPACES.values():
        if pillar in w.pillars:
            return w.key
    return None


def resolve(task_workspace: str | None, pillar: str | None) -> str | None:
    return task_workspace if task_workspace in WORKSPACES else default_for_pillar(pillar)


def owner_of(page: str) -> str:
    """The first workspace that has this page (used to jump to a page from anywhere)."""
    for w in WORKSPACES.values():
        if page in w.pages and page != "Home":
            return w.key
    raise KeyError(page)


def shows(current: str, item_workspace: str | None) -> bool:
    """Is an item from item_workspace on the page in the current workspace?"""
    return current in SEE_ALL or item_workspace == current
