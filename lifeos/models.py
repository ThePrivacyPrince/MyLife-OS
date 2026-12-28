"""Database schema (SQLAlchemy 2.0). Milestone 1 entities.

All timestamps are naive UTC. Calendar fields (scheduled/due dates) are the user's local dates.
"""

from __future__ import annotations

import datetime as dt

from decimal import Decimal

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, Time, UniqueConstraint, CheckConstraint,
)
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from lifeos.config import utcnow


class Base(DeclarativeBase):
    pass


class DecimalText(TypeDecorator):
    """Exact decimals stored as text. SQLite has no decimal type, and floats are never allowed for amounts."""

    impl = String(40)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else str(Decimal(value))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class Pillar(Base):
    __tablename__ = "pillars"
    code: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(Text, default="")
    subdomains: Mapped[list] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class Goal(Base):
    __tablename__ = "goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)  # e.g. FIN-G001
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    pillar_code: Mapped[str] = mapped_column(ForeignKey("pillars.code"))
    secondary_pillars: Mapped[list] = mapped_column(JSON, default=list)
    target_metric: Mapped[str | None] = mapped_column(String(200))
    baseline: Mapped[str | None] = mapped_column(String(200))
    target_value: Mapped[str | None] = mapped_column(String(200))
    current_value: Mapped[str | None] = mapped_column(String(200))  # unknown stays None, never invented
    progress_evidence: Mapped[str] = mapped_column(Text, default="")  # how progress is demonstrated
    target_date: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    vision_id: Mapped[int | None] = mapped_column(ForeignKey("visions.id"))
    workspace: Mapped[str | None] = mapped_column(String(20))   # which workspace shows it (None = Life admin only)

    tasks: Mapped[list["Task"]] = relationship(back_populates="goal")
    vision: Mapped["Vision | None"] = relationship(back_populates="goals")
    objectives: Mapped[list["Objective"]] = relationship(back_populates="goal", order_by="Objective.start_date")


class Vision(Base):
    """Tier 1 - where I want to be in 3-5 years."""

    __tablename__ = "visions"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)  # e.g. FIN-V1
    pillar_code: Mapped[str] = mapped_column(ForeignKey("pillars.code"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    target_year: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    goals: Mapped[list[Goal]] = relationship(back_populates="vision", order_by="Goal.code")


class Objective(Base):
    """Tier 3 - what this quarter (about 3 months) must deliver toward a goal."""

    __tablename__ = "objectives"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(48), unique=True)  # e.g. FIN-G003-O1
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[dt.date] = mapped_column(Date)
    end_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|achieved|missed|dropped
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    goal: Mapped[Goal] = relationship(back_populates="objectives")
    key_results: Mapped[list["KeyResult"]] = relationship(back_populates="objective", order_by="KeyResult.id")


class KeyResult(Base):
    """Tier 4 - a measurable daily/weekly result that drives an objective."""

    __tablename__ = "key_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(56), unique=True)  # e.g. FIN-G003-O1-KR1
    objective_id: Mapped[int] = mapped_column(ForeignKey("objectives.id"))
    title: Mapped[str] = mapped_column(String(200))
    cadence: Mapped[str] = mapped_column(String(8))           # daily | weekly
    measure: Mapped[str] = mapped_column(String(16))          # completions (of linked tasks) | manual (check-ins)
    target: Mapped[Decimal] = mapped_column(DecimalText)      # per period
    unit: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | retired
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    objective: Mapped[Objective] = relationship(back_populates="key_results")
    tasks: Mapped[list["Task"]] = relationship(back_populates="key_result")
    templates: Mapped[list["RecurringTemplate"]] = relationship(back_populates="key_result")
    checkins: Mapped[list["KeyResultCheckIn"]] = relationship(back_populates="key_result",
                                                              order_by="KeyResultCheckIn.day")


class KeyResultCheckIn(Base):
    __tablename__ = "key_result_checkins"
    id: Mapped[int] = mapped_column(primary_key=True)
    key_result_id: Mapped[int] = mapped_column(ForeignKey("key_results.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(DecimalText)
    note: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    key_result: Mapped[KeyResult] = relationship(back_populates="checkins")


class PlanEvent(Base):
    """Append-only audit trail for the planning cascade (visions, goals, objectives, key results)."""

    __tablename__ = "plan_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(16))
    entity_code: Mapped[str] = mapped_column(String(56))
    event_type: Mapped[str] = mapped_column(String(32))
    from_value: Mapped[str | None] = mapped_column(String(200))
    to_value: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(32), default="user")
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class RecurringTemplate(Base):
    """A schedule that generates independent TaskOccurrence rows (Task.kind == 'occurrence')."""

    __tablename__ = "recurring_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    pillar_code: Mapped[str] = mapped_column(ForeignKey("pillars.code"))
    priority: Mapped[int] = mapped_column(Integer)
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    rule: Mapped[str] = mapped_column(String(200))  # RRULE
    frequency_label: Mapped[str] = mapped_column(String(64), default="")
    start_date: Mapped[dt.date] = mapped_column(Date)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    exceptions: Mapped[list] = mapped_column(JSON, default=list)  # ISO dates to skip
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)
    missed_policy: Mapped[str] = mapped_column(String(16), default="mark_missed")
    protected: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_required: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    generated_through: Mapped[dt.date | None] = mapped_column(Date)
    key_result_id: Mapped[int | None] = mapped_column(ForeignKey("key_results.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    occurrences: Mapped[list["Task"]] = relationship(back_populates="template")
    key_result: Mapped[KeyResult | None] = relationship(back_populates="templates")

    __table_args__ = (CheckConstraint("priority BETWEEN 1 AND 3", name="ck_template_priority"),)


class Task(Base):
    """One unified task table so one-time tasks and recurring occurrences share one priority queue."""

    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    pillar_code: Mapped[str] = mapped_column(ForeignKey("pillars.code"))
    priority: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16), default="one_time")
    template_id: Mapped[int | None] = mapped_column(ForeignKey("recurring_templates.id"))
    occurrence_date: Mapped[dt.date | None] = mapped_column(Date)
    scheduled_date: Mapped[dt.date | None] = mapped_column(Date)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    status_reason: Mapped[str | None] = mapped_column(Text)
    follow_up_date: Mapped[dt.date | None] = mapped_column(Date)
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    evidence_required: Mapped[bool] = mapped_column(Boolean, default=False)
    protected: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    key_result_id: Mapped[int | None] = mapped_column(ForeignKey("key_results.id"))
    workspace: Mapped[str | None] = mapped_column(String(20))        # None = follow the pillar's workspace
    consequence: Mapped[str | None] = mapped_column(String(10))      # severe | major | minor | none (None = not set)
    tier_override: Mapped[str | None] = mapped_column(String(10))    # critical | high | moderate | low
    tier_reason: Mapped[str | None] = mapped_column(Text)            # why the override

    goal: Mapped[Goal | None] = relationship(back_populates="tasks")
    key_result: Mapped[KeyResult | None] = relationship(back_populates="tasks")
    template: Mapped[RecurringTemplate | None] = relationship(back_populates="occurrences")
    events: Mapped[list["TaskEvent"]] = relationship(back_populates="task", order_by="TaskEvent.id")
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="task", order_by="Evidence.id")
    prerequisites: Mapped[list["TaskDependency"]] = relationship(
        foreign_keys="TaskDependency.task_id", back_populates="task"
    )

    __table_args__ = (
        UniqueConstraint("template_id", "occurrence_date", name="uq_occurrence_per_day"),
        CheckConstraint("priority BETWEEN 1 AND 3", name="ck_task_priority"),
    )

    @property
    def effective_date(self) -> dt.date | None:
        return self.scheduled_date or self.due_date

    @property
    def is_recurring(self) -> bool:
        return self.kind == "occurrence"


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    depends_on_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    task: Mapped[Task] = relationship(foreign_keys=[task_id], back_populates="prerequisites")
    depends_on: Mapped[Task] = relationship(foreign_keys=[depends_on_id])

    __table_args__ = (UniqueConstraint("task_id", "depends_on_id", name="uq_dependency"),)


class TaskEvent(Base):
    """Append-only audit trail. Never updated or deleted."""

    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    event_type: Mapped[str] = mapped_column(String(32))
    from_value: Mapped[str | None] = mapped_column(String(200))
    to_value: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(32), default="user")
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    task: Mapped[Task] = relationship(back_populates="events")


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"))
    description: Mapped[str] = mapped_column(Text)
    uri: Mapped[str | None] = mapped_column(String(500))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    task: Mapped[Task] = relationship(back_populates="evidence")


class DayReview(Base):
    __tablename__ = "day_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date, unique=True)
    note: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CalendarEvent(Base):
    """A one-off block on the calendar: an appointment, exam, study block, or an imported calendar item."""

    __tablename__ = "calendar_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    day: Mapped[dt.date] = mapped_column(Date)
    start_time: Mapped[dt.time | None] = mapped_column(Time)  # None = all day
    end_time: Mapped[dt.time | None] = mapped_column(Time)
    kind: Mapped[str] = mapped_column(String(16), default="other")
    pillar_code: Mapped[str | None] = mapped_column(ForeignKey("pillars.code"))
    location: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual | ics
    source_uid: Mapped[str | None] = mapped_column(String(300))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))  # set when turned into a task
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("source", "source_uid", "day", name="uq_imported_event"),)


class EventSeries(Base):
    """A repeating block, e.g. a class every Mon/Wed 9:00-10:30 for the semester. Expanded when read."""

    __tablename__ = "event_series"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16), default="class")
    pillar_code: Mapped[str | None] = mapped_column(ForeignKey("pillars.code"))
    rule: Mapped[str] = mapped_column(String(200))
    frequency_label: Mapped[str] = mapped_column(String(64), default="")
    start_date: Mapped[dt.date] = mapped_column(Date)
    end_date: Mapped[dt.date] = mapped_column(Date)
    start_time: Mapped[dt.time] = mapped_column(Time)
    end_time: Mapped[dt.time] = mapped_column(Time)
    location: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    exceptions: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class WeeklyReview(Base):
    __tablename__ = "weekly_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[dt.date] = mapped_column(Date, unique=True)  # Monday
    wins: Mapped[str] = mapped_column(Text, default="")
    slipped: Mapped[str] = mapped_column(Text, default="")
    lessons: Mapped[str] = mapped_column(Text, default="")
    energy: Mapped[int | None] = mapped_column(Integer)  # 1-5
    focus: Mapped[list] = mapped_column(JSON, default=list)  # top 3 for next week
    summary: Mapped[dict] = mapped_column(JSON, default=dict)  # metrics snapshot
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class WeeklyOutcome(Base):
    """A finish line for the week: something visibly different by Sunday, proven by evidence."""

    __tablename__ = "weekly_outcomes"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[dt.date] = mapped_column(Date)  # Monday
    title: Mapped[str] = mapped_column(String(200))  # the finish line
    pillar_code: Mapped[str | None] = mapped_column(ForeignKey("pillars.code"))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    next_task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    evidence: Mapped[str] = mapped_column(Text, default="")
    follow_up_date: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="open")
    # open | waiting | achieved | partial | missed | dropped | carried
    close_note: Mapped[str] = mapped_column(Text, default="")
    carried_from_id: Mapped[int | None] = mapped_column(ForeignKey("weekly_outcomes.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    next_task: Mapped["Task | None"] = relationship(foreign_keys=[next_task_id])
    goal: Mapped["Goal | None"] = relationship(foreign_keys=[goal_id])


class DailyCheck(Base):
    """The evening check: three questions that plan tomorrow (progress, one ask, capacity)."""

    __tablename__ = "daily_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    for_date: Mapped[dt.date] = mapped_column(Date, unique=True)  # the day being planned
    # 1. Progress
    progress_outcome_id: Mapped[int | None] = mapped_column(ForeignKey("weekly_outcomes.id"))
    progress_task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    # 2. Negotiation - one ask (lives here, not in the task queue: it's a message, not gated work)
    no_ask: Mapped[bool] = mapped_column(Boolean, default=False)
    ask_who: Mapped[str] = mapped_column(String(200), default="")
    ask_area: Mapped[str] = mapped_column(String(16), default="")  # price | timing | terms | scope
    ask_what: Mapped[str] = mapped_column(Text, default="")
    ask_script: Mapped[str] = mapped_column(Text, default="")
    ask_result: Mapped[str | None] = mapped_column(String(16))  # got | partial | no | not_asked
    ask_gain: Mapped[str] = mapped_column(Text, default="")
    ask_result_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    # 3. Capacity
    protect_note: Mapped[str] = mapped_column(Text, default="")
    awake_minutes: Mapped[int | None] = mapped_column(Integer)
    bump_task_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    progress_outcome: Mapped["WeeklyOutcome | None"] = relationship(foreign_keys=[progress_outcome_id])
    progress_task: Mapped["Task | None"] = relationship(foreign_keys=[progress_task_id])


class Fund(Base):
    """A money bucket: something you're saving for, a debt you're paying down, or spending you're tracking.

    Money is tracked, not moved: entries record what you actually set aside, paid or spent elsewhere."""

    __tablename__ = "funds"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(8))          # save | debt | spend
    space: Mapped[str] = mapped_column(String(16))        # family | holiday | wants | reserves | owed
    target: Mapped[Decimal | None] = mapped_column(DecimalText)  # save: goal · debt: amount owed · spend: monthly budget
    deadline: Mapped[dt.date | None] = mapped_column(Date)
    counterparty: Mapped[str] = mapped_column(String(120), default="")  # who you owe
    kept_where: Mapped[str] = mapped_column(String(120), default="")    # e.g. "Savings account", "envelope"
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="active")   # active | done | dropped
    paid_price: Mapped[Decimal | None] = mapped_column(DecimalText)     # what a want actually cost
    # debt terms (Debt playbook) - unknown stays None
    apr: Mapped[Decimal | None] = mapped_column(DecimalText)            # percent, e.g. 24.99
    min_payment: Mapped[Decimal | None] = mapped_column(DecimalText)
    due_day: Mapped[int | None] = mapped_column(Integer)                # day of month the minimum is due
    autopay: Mapped[bool] = mapped_column(Boolean, default=False)       # minimum on autopay
    debt_status: Mapped[str] = mapped_column(String(14), default="active")  # active | payment_plan | charged_off | collections
    owner: Mapped[str] = mapped_column(String(10), default="personal")       # personal | business
    holder: Mapped[str] = mapped_column(String(120), default="")             # who holds it now (bank, collector, school)
    first_delinquency: Mapped[dt.date | None] = mapped_column(Date)          # drives the 7-year credit report clock
    validated: Mapped[bool] = mapped_column(Boolean, default=False)          # collector proved the debt in writing
    settle_open: Mapped[Decimal | None] = mapped_column(DecimalText)         # opening settlement offer
    settle_target: Mapped[Decimal | None] = mapped_column(DecimalText)
    settle_walkaway: Mapped[Decimal | None] = mapped_column(DecimalText)     # the most you'll pay
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime)

    entries: Mapped[list["FundEntry"]] = relationship(back_populates="fund", order_by="FundEntry.id")


class FundEntry(Base):
    """Append-only money log for a fund."""

    __tablename__ = "fund_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    fund_id: Mapped[int] = mapped_column(ForeignKey("funds.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(12))  # add | withdraw | payment | charge | spend | purchase
    amount: Mapped[Decimal] = mapped_column(DecimalText)  # always positive; kind says which way it moves
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

    fund: Mapped[Fund] = relationship(back_populates="entries")


class ImpulseCheck(Base):
    """'Before you buy': an item you thought about, its price, and what you decided."""

    __tablename__ = "impulse_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    item: Mapped[str] = mapped_column(String(160))
    price: Mapped[Decimal] = mapped_column(DecimalText)
    decision: Mapped[str] = mapped_column(String(12))  # skip | wishlist | buy | waiting
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    wait_until: Mapped[dt.datetime | None] = mapped_column(DateTime)  # the waiting rule: no buying before this


class UserSetting(Base):
    """Small personal settings kept only in your local database (never in Git), e.g. take-home hourly rate."""

    __tablename__ = "user_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AcquisitionCandidate(Base):
    """A used asset under consideration (e.g. a jet ski). Unknown facts stay None / 'unknown' - never guessed."""

    __tablename__ = "acquisition_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    source: Mapped[str] = mapped_column(String(60), default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    manufacturer: Mapped[str] = mapped_column(String(60), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    year: Mapped[int | None] = mapped_column(Integer)
    asking_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    location: Mapped[str] = mapped_column(String(120), default="")
    engine_hours: Mapped[int | None] = mapped_column(Integer)
    hull_condition: Mapped[str] = mapped_column(String(12), default="unknown")        # unknown|good|fair|poor
    mechanical_condition: Mapped[str] = mapped_column(String(12), default="unknown")  # as stated / observed
    title_status: Mapped[str] = mapped_column(String(12), default="unknown")          # unknown|clean|lien|missing|salvage
    title_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    trailer_included: Mapped[str] = mapped_column(String(8), default="unknown")       # unknown|yes|no
    seller_statements: Mapped[str] = mapped_column(Text, default="")
    est_repairs: Mapped[Decimal | None] = mapped_column(DecimalText)
    transport_cost: Mapped[Decimal | None] = mapped_column(DecimalText)
    prep_cost: Mapped[Decimal | None] = mapped_column(DecimalText)  # registration, safety gear, rental-ready work
    rental_suitable: Mapped[str] = mapped_column(String(8), default="unknown")        # unknown|yes|no
    market_value: Mapped[Decimal | None] = mapped_column(DecimalText)  # what similar units really sell for (your research)
    cash_ready: Mapped[bool] = mapped_column(Boolean, default=False)   # you can pay cash and pick up quickly
    rental_note: Mapped[str] = mapped_column(Text, default="")
    inspection: Mapped[dict] = mapped_column(JSON, default=dict)  # item -> {"result": pass|fail|na, "note": ""}
    funding_fund_id: Mapped[int | None] = mapped_column(ForeignKey("funds.id"))
    stage: Mapped[str] = mapped_column(String(12), default="found")
    # found | contacted | inspecting | negotiating | approved | owned | passed
    offer: Mapped[Decimal | None] = mapped_column(DecimalText)
    agreed_price: Mapped[Decimal | None] = mapped_column(DecimalText)
    first_seen: Mapped[dt.date] = mapped_column(Date)
    last_verified: Mapped[dt.date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    price_history: Mapped[list["CandidatePrice"]] = relationship(back_populates="candidate",
                                                                 order_by="CandidatePrice.day")
    funding_fund: Mapped["Fund | None"] = relationship(foreign_keys=[funding_fund_id])


class CandidatePrice(Base):
    __tablename__ = "candidate_prices"
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("acquisition_candidates.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    price: Mapped[Decimal] = mapped_column(DecimalText)
    note: Mapped[str] = mapped_column(Text, default="")

    candidate: Mapped[AcquisitionCandidate] = relationship(back_populates="price_history")


# ---------------------------------------------------------------- Personal University (progress only - content is YAML)
class UnitProgress(Base):
    __tablename__ = "uni_unit_progress"
    unit_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    started_on: Mapped[dt.date | None] = mapped_column(Date)
    recall_text: Mapped[str] = mapped_column(Text, default="")
    recall_hits: Mapped[list] = mapped_column(JSON, default=list)
    recall_on: Mapped[dt.date | None] = mapped_column(Date)
    evidence: Mapped[str] = mapped_column(Text, default="")
    evidence_runs: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_on: Mapped[dt.date | None] = mapped_column(Date)


class QuizAttempt(Base):
    __tablename__ = "uni_quiz_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_key: Mapped[str] = mapped_column(String(40))
    q_index: Mapped[int] = mapped_column(Integer)
    day: Mapped[dt.date] = mapped_column(Date)
    correct: Mapped[bool] = mapped_column(Boolean)
    answer: Mapped[str] = mapped_column(Text, default="")


class CardState(Base):
    __tablename__ = "uni_card_state"
    card_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    unit_key: Mapped[str] = mapped_column(String(40))
    box: Mapped[int] = mapped_column(Integer, default=0)
    due: Mapped[dt.date] = mapped_column(Date)
    reviews: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    last_reviewed: Mapped[dt.date | None] = mapped_column(Date)


class CardReview(Base):
    __tablename__ = "uni_card_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    card_key: Mapped[str] = mapped_column(String(200))
    unit_key: Mapped[str] = mapped_column(String(40))
    day: Mapped[dt.date] = mapped_column(Date)
    correct: Mapped[bool] = mapped_column(Boolean)


class SourceCheck(Base):
    __tablename__ = "uni_source_checks"
    source_key: Mapped[str] = mapped_column(String(60), primary_key=True)
    checked_on: Mapped[dt.date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(Text, default="")


class ReadingEntry(Base):
    __tablename__ = "uni_reading_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str | None] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), default="reading")  # reading | done
    takeaways: Mapped[list] = mapped_column(JSON, default=list)
    action: Mapped[str] = mapped_column(Text, default="")
    started_on: Mapped[dt.date] = mapped_column(Date)
    finished_on: Mapped[dt.date | None] = mapped_column(Date)


class Inquiry(Base):
    __tablename__ = "uni_inquiries"
    id: Mapped[int] = mapped_column(primary_key=True)
    seed_key: Mapped[str | None] = mapped_column(String(40), unique=True)
    topic: Mapped[str] = mapped_column(String(160))
    question: Mapped[str] = mapped_column(Text)
    sources_used: Mapped[str] = mapped_column(Text, default="")
    conclusion: Mapped[str] = mapped_column(Text, default="")
    would_change_mind: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | concluded
    created_on: Mapped[dt.date] = mapped_column(Date)
    concluded_on: Mapped[dt.date | None] = mapped_column(Date)


class ExamPlan(Base):
    __tablename__ = "uni_exam_plans"
    code: Mapped[str] = mapped_column(String(20), primary_key=True)
    test_date: Mapped[dt.date | None] = mapped_column(Date)
    target_score: Mapped[str] = mapped_column(String(40), default="")


class PracticeScore(Base):
    __tablename__ = "uni_practice_scores"
    id: Mapped[int] = mapped_column(primary_key=True)
    exam_code: Mapped[str] = mapped_column(String(20))
    day: Mapped[dt.date] = mapped_column(Date)
    score: Mapped[Decimal] = mapped_column(DecimalText)
    max_score: Mapped[Decimal | None] = mapped_column(DecimalText)
    note: Mapped[str] = mapped_column(Text, default="")


class HandsOnRun(Base):
    __tablename__ = "uni_hands_on"
    id: Mapped[int] = mapped_column(primary_key=True)
    checklist_key: Mapped[str] = mapped_column(String(40))
    day: Mapped[dt.date] = mapped_column(Date)
    steps_done: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- notes (University + job prep)
class Note(Base):
    """A dated note. It can be tied to a course, a unit and/or a job role, so one note shows up in every place
    it's relevant (the unit's Notes tab, the University journal, the role's prep page)."""

    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(12), default="study")  # study | job
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(Text)
    course_code: Mapped[str | None] = mapped_column(String(20))
    unit_key: Mapped[str | None] = mapped_column(String(40))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("job_roles.id"))
    tags: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


# ---------------------------------------------------------------- job prep
class JobRole(Base):
    """A role you're preparing for. The strategy is a set of named sections (see services/jobs.STRATEGY)."""

    __tablename__ = "job_roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    company: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(160))
    url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(16), default="researching")
    status_reason: Mapped[str | None] = mapped_column(Text)
    posting: Mapped[str] = mapped_column(Text, default="")
    strategy: Mapped[dict] = mapped_column(JSON, default=dict)
    applied_on: Mapped[dt.date | None] = mapped_column(Date)
    next_step: Mapped[str] = mapped_column(String(200), default="")
    next_step_date: Mapped[dt.date | None] = mapped_column(Date)
    created_on: Mapped[dt.date] = mapped_column(Date)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    requirements: Mapped[list["RoleRequirement"]] = relationship(
        back_populates="role", order_by="RoleRequirement.position", cascade="all, delete-orphan")
    links: Mapped[list["RoleLink"]] = relationship(back_populates="role", order_by="RoleLink.id",
                                                   cascade="all, delete-orphan")
    events: Mapped[list["RoleEvent"]] = relationship(back_populates="role", order_by="RoleEvent.id")


class RoleRequirement(Base):
    """One thing the employer wants, how strongly you can prove it, and the proof."""

    __tablename__ = "job_requirements"
    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("job_roles.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(String(300))
    strength: Mapped[str] = mapped_column(String(10), default="unknown")  # strong | partial | gap | unknown
    evidence: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[JobRole] = relationship(back_populates="requirements")


class RoleLink(Base):
    """Ties a role to something else in LIFE OS: a course, unit, task, story or repo/portfolio piece."""

    __tablename__ = "job_links"
    __table_args__ = (UniqueConstraint("role_id", "kind", "ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("job_roles.id"))
    kind: Mapped[str] = mapped_column(String(12))  # course | unit | task | story | repo
    ref: Mapped[str] = mapped_column(String(300))
    note: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[JobRole] = relationship(back_populates="links")


class RoleEvent(Base):
    """Append-only history of a role: created, status changes, applications, links."""

    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("job_roles.id"))
    event_type: Mapped[str] = mapped_column(String(32))
    from_value: Mapped[str | None] = mapped_column(String(200))
    to_value: Mapped[str | None] = mapped_column(String(300))
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    role: Mapped[JobRole] = relationship(back_populates="events")


class Story(Base):
    """A reusable interview story (STAR). One story can serve many roles."""

    __tablename__ = "job_stories"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    situation: Mapped[str] = mapped_column(Text, default="")
    task: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[str] = mapped_column(Text, default="")
    skills: Mapped[list] = mapped_column(JSON, default=list)
    created_on: Mapped[dt.date] = mapped_column(Date)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AutomationIdea(Base):
    """An automation idea for a role: the manual pain, how you'd fix it, and how far you've built it."""

    __tablename__ = "job_automation_ideas"
    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("job_roles.id"))
    title: Mapped[str] = mapped_column(String(200))
    pain: Mapped[str] = mapped_column(Text, default="")       # the manual step it removes
    approach: Mapped[str] = mapped_column(Text, default="")   # how: tool, script, workflow
    impact: Mapped[str] = mapped_column(String(8), default="medium")
    effort: Mapped[str] = mapped_column(String(8), default="medium")
    status: Mapped[str] = mapped_column(String(12), default="idea")
    link: Mapped[str] = mapped_column(String(500), default="")  # demo, repo, screenshot
    created_on: Mapped[dt.date] = mapped_column(Date)


# ---------------------------------------------------------------- studio (content creation)
class Brand(Base):
    """A brand you work with or want to: who to talk to, where things stand, when to follow up."""

    __tablename__ = "studio_brands"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    contact: Mapped[str] = mapped_column(String(300), default="")  # person, email, PR agency
    status: Mapped[str] = mapped_column(String(12), default="prospect")
    follow_up: Mapped[dt.date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_on: Mapped[dt.date] = mapped_column(Date)


class ContentPiece(Base):
    """One video or post, from idea to published."""

    __tablename__ = "studio_content"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("studio_brands.id"))
    status: Mapped[str] = mapped_column(String(10), default="idea")
    shoot_date: Mapped[dt.date | None] = mapped_column(Date)
    post_date: Mapped[dt.date | None] = mapped_column(Date)
    platform: Mapped[str] = mapped_column(String(40), default="")
    plan: Mapped[str] = mapped_column(Text, default="")  # concept + shot list
    link: Mapped[str] = mapped_column(String(500), default="")
    disclosed: Mapped[bool] = mapped_column(Boolean, default=False)
    posted_on: Mapped[dt.date | None] = mapped_column(Date)
    created_on: Mapped[dt.date] = mapped_column(Date)
    brand: Mapped[Brand | None] = relationship()


class StudioEvent(Base):
    """Append-only history for brands and content (status, dates)."""

    __tablename__ = "studio_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(10))  # brand | content
    entity_id: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(24))
    from_value: Mapped[str | None] = mapped_column(String(200))
    to_value: Mapped[str | None] = mapped_column(String(200))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class CreditReportItem(Base):
    """One account as a credit bureau reports it, entered from your free report, matched to a debt."""

    __tablename__ = "credit_report_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    pulled_on: Mapped[dt.date] = mapped_column(Date)
    bureau: Mapped[str] = mapped_column(String(12))  # Equifax | Experian | TransUnion
    creditor: Mapped[str] = mapped_column(String(120))
    last4: Mapped[str] = mapped_column(String(4), default="")
    status: Mapped[str] = mapped_column(String(14))  # open | closed | charged_off | collections | paid
    balance: Mapped[Decimal | None] = mapped_column(DecimalText)
    first_delinquency: Mapped[dt.date | None] = mapped_column(Date)
    fund_id: Mapped[int | None] = mapped_column(ForeignKey("funds.id"))
    note: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- capital plan (phased money)
class IncomeSource(Base):
    """Expected income: an hourly weekly paycheck or a one-time payment (stipend). Forecast only."""

    __tablename__ = "cap_income_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12))  # weekly | semimonthly | one_time
    pay_days: Mapped[str] = mapped_column(String(20), default="")    # semimonthly: e.g. "1,15"
    rate: Mapped[Decimal | None] = mapped_column(DecimalText)          # $/hour (weekly)
    hours_first: Mapped[Decimal | None] = mapped_column(DecimalText)   # first paycheck hours
    hours: Mapped[Decimal | None] = mapped_column(DecimalText)         # regular hours per paycheck
    amount: Mapped[Decimal | None] = mapped_column(DecimalText)        # gross (one_time, or each semimonthly check)
    first_date: Mapped[dt.date] = mapped_column(Date)                  # first payday / payment date
    end_date: Mapped[dt.date | None] = mapped_column(Date)             # last payday (weekly)
    take_home_pct: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class IncomeEntry(Base):
    """Money that actually arrived (take-home), to compare against the forecast."""

    __tablename__ = "cap_income_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("cap_income_sources.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(DecimalText)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class CapitalPhase(Base):
    __tablename__ = "cap_phases"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    start: Mapped[dt.date | None] = mapped_column(Date)   # None = discretionary / later
    end: Mapped[dt.date | None] = mapped_column(Date)
    focus: Mapped[str] = mapped_column(Text, default="")
    exit_position: Mapped[str] = mapped_column(Text, default="")
    items: Mapped[list["PhaseItem"]] = relationship(back_populates="phase", order_by="PhaseItem.position",
                                                    cascade="all, delete-orphan")


class PhaseItem(Base):
    """Where money goes in a phase. Linked to a Money fund, its bar fills as you set aside or pay."""

    __tablename__ = "cap_phase_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    phase_id: Mapped[int] = mapped_column(ForeignKey("cap_phases.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(160))
    amount: Mapped[Decimal] = mapped_column(DecimalText)
    category: Mapped[str] = mapped_column(String(10), default="buy")  # buy | debt | reserve | move | want
    due: Mapped[dt.date | None] = mapped_column(Date)
    fund_id: Mapped[int | None] = mapped_column(ForeignKey("funds.id"))
    funded: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))  # manual progress when no fund is linked
    phase: Mapped[CapitalPhase] = relationship(back_populates="items")
    fund: Mapped[Fund | None] = relationship()


# ---------------------------------------------------------------- family (custody & co-parenting) - private
class ParentingDay(Base):
    """Who has the child overnight: as scheduled, as it actually happened, and as a pending proposal."""

    __tablename__ = "fam_parenting_days"
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    scheduled: Mapped[str | None] = mapped_column(String(6))   # me | other | split
    actual: Mapped[str | None] = mapped_column(String(6))
    proposed: Mapped[str | None] = mapped_column(String(6))    # a requested change, not yet agreed
    proposal_note: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")        # exchanges, delays, appointments - facts only
    on_time: Mapped[bool | None] = mapped_column(Boolean)


class FamilyEntry(Base):
    """A case record: chronology event, evidence item, issue, communication, attorney question, plan provision,
    or action. Chronology and communication entries are append-only once saved (add a correction instead)."""

    __tablename__ = "fam_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    day: Mapped[dt.date | None] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(300))
    details: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(16), default="open")
    evidence_ref: Mapped[str] = mapped_column(Text, default="")   # where the proof is kept (folder/file), never the file
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class FamilyLink(Base):
    """Connects two case records: a fact to its evidence, a fact to a factor or law, a risk to a control..."""

    __tablename__ = "fam_links"
    __table_args__ = (UniqueConstraint("a_id", "b_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("fam_entries.id"))
    b_id: Mapped[int] = mapped_column(ForeignKey("fam_entries.id"))


# ---------------------------------------------------------------- mission (year scorecard & weekly accountability)
class MissionWeek(Base):
    """One Sunday check-in: money in, lead actions done, current numbers, non-negotiables, noise."""

    __tablename__ = "mission_weeks"
    week_start: Mapped[dt.date] = mapped_column(Date, primary_key=True)  # Monday
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MissionMilestone(Base):
    __tablename__ = "mission_milestones"
    id: Mapped[int] = mapped_column(primary_key=True)
    due: Mapped[dt.date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(300))
    engine: Mapped[str] = mapped_column(String(12), default="")
    done_on: Mapped[dt.date | None] = mapped_column(Date)


# ---------------------------------------------------------------- principles
class Principle(Base):
    """A principle you live by. Core principles are sealed: their words never change; they can only be retired,
    with a reason. Working principles are being tested and can still be edited."""

    __tablename__ = "principles"
    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(String(300))
    why: Mapped[str] = mapped_column(Text, default="")
    domain: Mapped[str] = mapped_column(String(16), default="identity")
    tier: Mapped[str] = mapped_column(String(8), default="working")  # core | working
    source: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(8), default="active")  # active | retired
    retired_reason: Mapped[str] = mapped_column(Text, default="")
    created_on: Mapped[dt.date] = mapped_column(Date)
    sealed_on: Mapped[dt.date | None] = mapped_column(Date)


class PrincipleLog(Base):
    """'I lived this today' - one per principle per day."""

    __tablename__ = "principle_log"
    __table_args__ = (UniqueConstraint("day", "principle_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    principle_id: Mapped[int] = mapped_column(ForeignKey("principles.id"))


# ---------------------------------------------------------------- decision log
class Decision(Base):
    """A decision, big or micro, and the hard truth: did it move you toward your goals or away from them?"""

    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime)            # local time it was made
    day: Mapped[dt.date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(String(300))
    direction: Mapped[str] = mapped_column(String(8))            # toward | away | neutral
    domain: Mapped[str] = mapped_column(String(16), default="identity")
    kind: Mapped[str] = mapped_column(String(6), default="micro")  # micro | major
    money_in: Mapped[Decimal | None] = mapped_column(DecimalText)
    money_out: Mapped[Decimal | None] = mapped_column(DecimalText)
    minutes: Mapped[int | None] = mapped_column(Integer)
    better_move: Mapped[str] = mapped_column(Text, default="")   # what the $200K version would have done
    expected: Mapped[str] = mapped_column(Text, default="")      # major: what you expect to happen
    review_on: Mapped[dt.date | None] = mapped_column(Date)      # major: when to look back
    outcome: Mapped[str] = mapped_column(Text, default="")
    quality: Mapped[str | None] = mapped_column(String(8))       # good | bad - the decision, not the luck
    regraded_from: Mapped[str | None] = mapped_column(String(8))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- keep (money habits)
class MoneyMeeting(Base):
    """The 10-minute weekly money meeting: earned, kept, wasted, what's coming."""

    __tablename__ = "money_meetings"
    week_start: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    held_on: Mapped[dt.date] = mapped_column(Date)
    earned: Mapped[Decimal] = mapped_column(DecimalText)
    kept: Mapped[Decimal] = mapped_column(DecimalText)
    wasted: Mapped[Decimal] = mapped_column(DecimalText, default=Decimal(0))
    wasted_on: Mapped[str] = mapped_column(Text, default="")
    upcoming: Mapped[str] = mapped_column(Text, default="")
    cash_available: Mapped[Decimal | None] = mapped_column(DecimalText)
    debt_paid: Mapped[Decimal | None] = mapped_column(DecimalText)


class HabitCheck(Base):
    """A habit you tick yourself (e.g. 'no unplanned spending today')."""

    __tablename__ = "habit_checks"
    __table_args__ = (UniqueConstraint("day", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    key: Mapped[str] = mapped_column(String(24))
    kept: Mapped[bool] = mapped_column(Boolean)


# ---------------------------------------------------------------- ventures (process improvement, GRC-engineer style)
class Venture(Base):
    """Something you work in or run: a job, a business, a team. Can sit under another (e.g. a program under a brand)."""

    __tablename__ = "ventures"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("ventures.id"))
    kind: Mapped[str] = mapped_column(String(10), default="business")  # job | business | coaching
    role: Mapped[str] = mapped_column(String(160), default="")          # your role there
    description: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    governed: Mapped[bool] = mapped_column(Boolean, default=False)  # employer/school: approval before deploying
    workspace: Mapped[str | None] = mapped_column(String(20))
    closed_on: Mapped[dt.date | None] = mapped_column(Date)
    closeout: Mapped[str] = mapped_column(Text, default="")          # one-paragraph summary when it ended


class Improvement(Base):
    """A pain point taken from spotted to documented: measure it, fix it (automate / improve / control / eliminate),
    prove it, then write it up for your portfolio."""

    __tablename__ = "improvements"
    id: Mapped[int] = mapped_column(primary_key=True)
    venture_id: Mapped[int] = mapped_column(ForeignKey("ventures.id"))
    title: Mapped[str] = mapped_column(String(200))
    pain: Mapped[str] = mapped_column(Text, default="")            # what happens today
    frequency: Mapped[str] = mapped_column(String(10), default="weekly")
    minutes_lost: Mapped[int | None] = mapped_column(Integer)      # per week
    cost_monthly: Mapped[Decimal | None] = mapped_column(DecimalText)
    risk: Mapped[str] = mapped_column(Text, default="")            # what could go wrong if it continues
    impact: Mapped[int | None] = mapped_column(Integer)            # 1-5
    effort: Mapped[int | None] = mapped_column(Integer)            # 1-5
    approach: Mapped[str] = mapped_column(String(10), default="")  # automate | improve | control | eliminate
    control_type: Mapped[str] = mapped_column(String(12), default="")  # preventive | detective | corrective
    fix: Mapped[str] = mapped_column(Text, default="")             # the design
    tools: Mapped[str] = mapped_column(String(200), default="")
    evidence: Mapped[str] = mapped_column(Text, default="")        # where the proof is
    before_metric: Mapped[str] = mapped_column(String(200), default="")
    after_metric: Mapped[str] = mapped_column(String(200), default="")
    minutes_saved: Mapped[int | None] = mapped_column(Integer)     # per week, once proven
    units: Mapped[list] = mapped_column(JSON, default=list)        # University unit keys learned/applied
    story_id: Mapped[int | None] = mapped_column(ForeignKey("job_stories.id"))
    status: Mapped[str] = mapped_column(String(10), default="spotted")
    created_on: Mapped[dt.date] = mapped_column(Date)
    updated_on: Mapped[dt.date] = mapped_column(Date)
    # initiative type and pipeline flexibility
    kind: Mapped[str] = mapped_column(String(12), default="quick")        # quick | engineering | grc
    hold: Mapped[str | None] = mapped_column(String(10))                  # blocked | deferred | rejected
    hold_reason: Mapped[str] = mapped_column(Text, default="")
    # root cause
    current_workflow: Mapped[str] = mapped_column(Text, default="")
    root_cause: Mapped[str] = mapped_column(Text, default="")
    contributing: Mapped[str] = mapped_column(Text, default="")
    existing_controls: Mapped[str] = mapped_column(Text, default="")      # and why they aren't enough
    # risk and control assessment
    risk_category: Mapped[str] = mapped_column(String(30), default="")
    likelihood: Mapped[int | None] = mapped_column(Integer)
    risk_impact: Mapped[int | None] = mapped_column(Integer)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    control_owner: Mapped[str] = mapped_column(String(120), default="")
    requirements: Mapped[str] = mapped_column(Text, default="")           # policy / compliance / customer obligations
    # testing (list of dicts) and technical documentation
    tests: Mapped[list | None] = mapped_column(JSON, default=list)
    technologies: Mapped[str] = mapped_column(String(300), default="")
    architecture: Mapped[str] = mapped_column(Text, default="")
    integrations: Mapped[str] = mapped_column(Text, default="")
    data_flow: Mapped[str] = mapped_column(Text, default="")
    decisions: Mapped[str] = mapped_column(Text, default="")
    challenges: Mapped[str] = mapped_column(Text, default="")
    repo: Mapped[str] = mapped_column(String(300), default="")
    learning_needs: Mapped[list | None] = mapped_column(JSON, default=list)  # [{need, unit}]
    # business value
    impl_hours: Mapped[Decimal | None] = mapped_column(DecimalText)
    impl_cost: Mapped[Decimal | None] = mapped_column(DecimalText)
    maint_cost_annual: Mapped[Decimal | None] = mapped_column(DecimalText)
    revenue_annual: Mapped[Decimal | None] = mapped_column(DecimalText)
    costs_avoided_annual: Mapped[Decimal | None] = mapped_column(DecimalText)
    errors_before: Mapped[str] = mapped_column(String(100), default="")
    errors_after: Mapped[str] = mapped_column(String(100), default="")
    value_basis: Mapped[str] = mapped_column(String(10), default="estimated")  # estimated | validated
    # continuous monitoring
    review_every: Mapped[int | None] = mapped_column(Integer)             # days
    last_validated: Mapped[dt.date | None] = mapped_column(Date)
    control_health: Mapped[str] = mapped_column(String(14), default="unknown")
    maintenance: Mapped[str] = mapped_column(Text, default="")
    # authorization and confidentiality
    data_class: Mapped[str] = mapped_column(String(12), default="internal")    # public | internal | confidential
    approval: Mapped[str] = mapped_column(String(12), default="not needed")    # not needed | pending | approved | denied
    sharing: Mapped[str] = mapped_column(String(12), default="shareable")      # shareable | anonymize | private
    solutions: Mapped[list | None] = mapped_column(JSON, default=list)         # reusable solutions used


class Solution(Base):
    """A reusable piece of your toolkit: a script, control design, SOP, workflow, method or template you own or
    have permission to reuse."""

    __tablename__ = "solutions"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(14))
    description: Mapped[str] = mapped_column(Text, default="")
    location: Mapped[str] = mapped_column(String(300), default="")
    ownership: Mapped[str] = mapped_column(String(12))          # owned | permission
    source_id: Mapped[int | None] = mapped_column(ForeignKey("improvements.id"))
    tags: Mapped[str] = mapped_column(String(200), default="")
    created_on: Mapped[dt.date] = mapped_column(Date)


# ---------------------------------------------------------------- focus (one task a day, recovery days, parking lot)
class DailyFocus(Base):
    """Today's ONE task: a start step, what 'done' means, and a bad-day version that still counts."""

    __tablename__ = "daily_focus"
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    start_step: Mapped[str] = mapped_column(Text, default="")
    done_when: Mapped[str] = mapped_column(Text, default="")
    bad_day: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    outcome: Mapped[str | None] = mapped_column(String(10))  # done | bad_day (both count as wins)
    note: Mapped[str] = mapped_column(Text, default="")


class RecoveryDay(Base):
    """A planned recovery day - rest is part of the plan, so nothing counts as missed."""

    __tablename__ = "recovery_days"
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    note: Mapped[str] = mapped_column(Text, default="")


class ParkedIdea(Base):
    """A new idea, parked. Never acted on the day it appears; decided at the Sunday review."""

    __tablename__ = "parked_ideas"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(8), default="parked")  # parked | kept | dropped
    decided_on: Mapped[dt.date | None] = mapped_column(Date)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))


# ---------------------------------------------------------------- lessons learned (per engagement: a job, a contract, a business)
class Lesson(Base):
    """A pain point, what worked, an observation of your own work, a lesson or a skill - kept when the engagement ends."""

    __tablename__ = "lessons"
    id: Mapped[int] = mapped_column(primary_key=True)
    venture_id: Mapped[int] = mapped_column(ForeignKey("ventures.id"))
    day: Mapped[dt.date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(12))   # pain | worked | observation | lesson | skill
    text: Mapped[str] = mapped_column(Text)
    carry_forward: Mapped[bool] = mapped_column(Boolean, default=False)  # part of your playbook for the next one


# ---------------------------------------------------------------- week builder (proposed and approved weeks, kept)
class WeekPlan(Base):
    """A proposed week (or a mid-week re-plan). Nothing moves until it's approved; old plans stay on the books."""

    __tablename__ = "week_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[dt.date] = mapped_column(Date)              # Monday
    first_day: Mapped[dt.date] = mapped_column(Date)               # first day planned (a re-plan starts mid-week)
    kind: Mapped[str] = mapped_column(String(8), default="week")   # week | replan
    status: Mapped[str] = mapped_column(String(10), default="proposed")  # proposed | approved | superseded
    created_on: Mapped[dt.date] = mapped_column(Date)
    approved_on: Mapped[dt.date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")


class WeekPlanItem(Base):
    __tablename__ = "week_plan_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("week_plans.id"))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    kind: Mapped[str] = mapped_column(String(10))                  # task | money | deferred | decision
    title: Mapped[str] = mapped_column(String(200))
    day: Mapped[dt.date | None] = mapped_column(Date)
    start_time: Mapped[dt.time | None] = mapped_column(Time)
    minutes: Mapped[int | None] = mapped_column(Integer)
    lane: Mapped[str] = mapped_column(String(10), default="personal")  # personal | work
    tier: Mapped[str] = mapped_column(String(10), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    focus: Mapped[bool] = mapped_column(Boolean, default=False)    # the day's ONE task
    included: Mapped[bool] = mapped_column(Boolean, default=True)  # you can drop a line before approving


class Purchase(Base):
    """One line on the buy list. It rides on a Task (tier, dates, Week Builder, audit trail); this row adds the money.
    price None = not known yet (never guessed). paid_* are filled in when you check it off."""

    __tablename__ = "purchases"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), unique=True)
    category: Mapped[str] = mapped_column(String(20))
    price: Mapped[Decimal | None] = mapped_column(DecimalText)       # what you expect to pay
    where: Mapped[str] = mapped_column(String(120), default="")      # store, site or person
    planned: Mapped[bool] = mapped_column(Boolean, default=True)     # False = bought without being on the list
    paid: Mapped[Decimal | None] = mapped_column(DecimalText)        # what it actually cost
    paid_on: Mapped[dt.date | None] = mapped_column(Date)
    paid_tier: Mapped[str | None] = mapped_column(String(10))        # its tier on the day you bought it
    created_on: Mapped[dt.date] = mapped_column(Date)
    task: Mapped[Task] = relationship()



# ---------------------------------------------------------------- governance (your personal second line of defense)
class Vitals(Base):
    """The 10-second daily check-in: sleep, energy, stress and creative/coaching time. Unknown stays None."""

    __tablename__ = "vitals"
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    sleep_hours: Mapped[Decimal | None] = mapped_column(DecimalText)
    energy: Mapped[int | None] = mapped_column(Integer)            # 1-5
    stress: Mapped[int | None] = mapped_column(Integer)            # 1-5
    creative_minutes: Mapped[int | None] = mapped_column(Integer)  # creative or coaching work, minutes
    note: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class FamilyBlockLog(Base):
    """Append-only: what happened to a protected family block (kept, rescheduled or missed). The latest row wins."""

    __tablename__ = "family_block_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[dt.date] = mapped_column(Date)
    block_key: Mapped[str] = mapped_column(String(20))    # e<event id> or s<series id>
    title: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(12))       # kept | rescheduled | missed
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GateReview(Base):
    """The Miami Gate: one consequential decision, its restraint window, stress test and outcome. Never deleted."""

    __tablename__ = "gate_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(12))            # purchase | recurring | project | capex
    purpose: Mapped[str] = mapped_column(String(8))          # need | debt | growth | want
    emotion: Mapped[str] = mapped_column(String(12))         # how you felt when you logged it
    amount: Mapped[Decimal | None] = mapped_column(DecimalText)
    monthly: Mapped[Decimal | None] = mapped_column(DecimalText)
    hours_week: Mapped[Decimal | None] = mapped_column(DecimalText)
    revenue: Mapped[bool] = mapped_column(Boolean, default=False)   # brings recurring revenue
    workspace: Mapped[str | None] = mapped_column(String(20))
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"))
    worst_case: Mapped[str] = mapped_column(Text, default="")
    opportunity_cost: Mapped[str] = mapped_column(Text, default="")
    infrastructure: Mapped[str] = mapped_column(Text, default="")
    ego_check: Mapped[str] = mapped_column(Text, default="")
    integrity_ok: Mapped[bool | None] = mapped_column(Boolean)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime)
    wait_until: Mapped[dt.datetime] = mapped_column(DateTime)
    window_reason: Mapped[str] = mapped_column(String(120), default="")
    mode_at_open: Mapped[str] = mapped_column(String(8), default="unknown")
    status: Mapped[str] = mapped_column(String(10), default="cooling")   # cooling | approved | rejected | withdrawn
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    mode_at_decision: Mapped[str | None] = mapped_column(String(8))
    reason: Mapped[str] = mapped_column(Text, default="")


class LifeRisk(Base):
    """A risk in your personal risk register: likelihood x impact before and after controls."""

    __tablename__ = "life_risks"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(16))
    cause: Mapped[str] = mapped_column(Text, default="")             # trigger / what history says causes it
    likelihood: Mapped[int | None] = mapped_column(Integer)
    impact: Mapped[int | None] = mapped_column(Integer)
    controls: Mapped[str] = mapped_column(Text, default="")
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    kri: Mapped[str | None] = mapped_column(String(16))              # the KRI that warns early
    review_on: Mapped[dt.date | None] = mapped_column(Date)
    last_reviewed: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(8), default="open")   # open | closed
    created_on: Mapped[dt.date] = mapped_column(Date)


class RiskEvent(Base):
    """Append-only history of the risk register."""

    __tablename__ = "risk_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    risk_id: Mapped[int] = mapped_column(ForeignKey("life_risks.id"))
    event: Mapped[str] = mapped_column(String(16))
    from_value: Mapped[str | None] = mapped_column(String(200))
    to_value: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Capa(Base):
    """Post-mortem and corrective & preventive action: a setback turned into a control upgrade."""

    __tablename__ = "capas"
    id: Mapped[int] = mapped_column(primary_key=True)
    opened_on: Mapped[dt.date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(200))
    incident: Mapped[str] = mapped_column(Text)          # facts only
    mine: Mapped[str] = mapped_column(Text)              # within my control (Article V)
    outside: Mapped[str] = mapped_column(Text, default="")
    root_cause: Mapped[str] = mapped_column(Text)
    article: Mapped[str | None] = mapped_column(String(5))
    control_upgrade: Mapped[str] = mapped_column(Text)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    risk_id: Mapped[int | None] = mapped_column(ForeignKey("life_risks.id"))
    verified_on: Mapped[dt.date | None] = mapped_column(Date)
    verify_note: Mapped[str] = mapped_column(Text, default="")
    task: Mapped[Task | None] = relationship()


class Initiative(Base):
    """A strategic initiative - at most 3 active at once (Article XIII). Status changes are kept in history."""

    __tablename__ = "initiatives"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    workspace: Mapped[str | None] = mapped_column(String(20))
    hours_week: Mapped[Decimal | None] = mapped_column(DecimalText)
    why: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(8), default="active")   # active | paused | dropped | done
    started_on: Mapped[dt.date] = mapped_column(Date)
    ended_on: Mapped[dt.date | None] = mapped_column(Date)
    history: Mapped[str] = mapped_column(Text, default="")


class LegacyEntry(Base):
    """Presence, provision, milestones, lessons to teach, and letters to your son. Private."""

    __tablename__ = "legacy_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))       # presence | provision | milestone | lesson | letter
    title: Mapped[str] = mapped_column(String(200))
    day: Mapped[dt.date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(Text, default="")
    minutes: Mapped[int | None] = mapped_column(Integer)
    amount: Mapped[Decimal | None] = mapped_column(DecimalText)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class AuditRun(Base):
    """A saved personal audit: each Article's verdict for a week or month, and your reflection."""

    __tablename__ = "audit_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    period: Mapped[str] = mapped_column(String(6))      # week | month
    lo: Mapped[dt.date] = mapped_column(Date)
    hi: Mapped[dt.date] = mapped_column(Date)
    created_on: Mapped[dt.date] = mapped_column(Date)
    upheld: Mapped[int] = mapped_column(Integer, default=0)
    at_risk: Mapped[int] = mapped_column(Integer, default=0)
    breached: Mapped[int] = mapped_column(Integer, default=0)
    no_data: Mapped[int] = mapped_column(Integer, default=0)
    reflection: Mapped[str] = mapped_column(Text, default="")
    report: Mapped[str] = mapped_column(Text, default="")
