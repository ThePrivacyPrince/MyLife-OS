# LIFE OS

Personal governance, execution and accountability system built on the **Five Pillars** —
Business · Relationships · Environment · Finances · Education.

> Automate the repetitive. Systematize the important. Measure the meaningful.
> Preserve human judgment. Continuously improve.

**Current milestone:** 1 — Foundation & Daily Execution ([design + test matrix](docs/milestone-1.md)).

![Today view](docs/img/today.png)

## What it does today

- One-time and recurring tasks in a single P1 → P2 → P3 queue.
- **Priority Assurance Framework:** lower-priority work is gated until higher-priority work is resolved, and every gate explains itself. Overrides are allowed but always recorded.
- Protected commitments (sleep, shifts) are never gated.
- Dependencies (with cycle protection), required evidence, and a full audit history for every task.
- A daily plan with overdue items (never silently dropped), capacity/overcommitment warnings and follow-ups.
- An end-of-day review and constructive pattern detection: repeated rescheduling, weak routine adherence, P1 downgrades.
- **Planning cascade:** 3-5 yr Vision ← 6-12 mo Goals ← 3 mo Objectives ← daily/weekly Key Results ← tasks.
  Progress flows up the chain, and gaps in it are flagged.
- **Countdowns and timelines:** every vision, goal and objective has a deadline that counts down. Deadlines only
  move with a recorded reason, and each goal shows its quarter-by-quarter runway.
- **Planner:** Agenda / Week / Month views, class schedules, calendar (.ics) import from Canvas or Google,
  "plan the week", and a Sunday weekly review with a scorecard and next week's top 3 ([details](docs/planner.md)).
- **Weekly outcomes and the evening check:** up to 3 finish lines a week, closed with evidence. Three evening
  questions (progress, one ask, capacity) plan tomorrow, and capacity follows your real calendar, overnights
  included ([plan](docs/plan-reviews-decisions.md)).
- **Money:** separate tabs for family, holidays, wants, reserves and money owed. Fill-up bars, a 14-day cool-off
  on wants, "Before you buy" (price in hours of work), and a paycheck splitter that funds obligations first
  ([details](docs/money.md)).
- **Deals:** a used-equipment pipeline with risk flags, an inspection checklist, seven purchase gates, ranking,
  and fleet tracking. Purchases never touch protected reserves ([details](docs/deals.md)).
- **Personal University:** 8 departments, Rule-of-One semesters, research-backed courses, flashcards with spaced
  review, earned mastery, history inquiries, exams and hands-on skills ([details](docs/university.md)).
- **Notes and Job Prep:** a daily study journal tied to courses, units and roles; a Jobs page with a strategy per
  role, requirements-vs-proof matrix, linked study, prep tasks, a STAR story bank and evidence-only readiness
  ([details](docs/jobs.md)).
- **Capital Plan:** income forecast, four dated phases with countdowns and bars that fill from Money,
  carryover and gaps in deployment order, bookings needed, debts outside the plan ([details](docs/capital.md)).
- **Family (private):** custody & co-parenting case management: parenting calendar (scheduled vs actual,
  proposals), append-only chronology and comms log, evidence index, issue register, attorney questions, parenting-plan
  positions, and a Tier 1 action plan pinned to the top of Today ([details](docs/family.md)).
- **Governance (your second line of defense):** runway gauge and Red/Amber/Green modes, KRIs with thresholds,
  the 10-second check-in and health alert, protected family time, and your Constitution mapped to the controls
  that enforce it; the Miami Gate cooling-off, a personal risk register, post-mortems (CAPA), a capacity budget
  with a 3-initiative WIP limit, a legacy tracker and letter vault, personal audits and a local governance partner.
  See [docs/governance.md](docs/governance.md).
- **Calendar & Inbox** (Today → Calendar): 1-day, 3-day, 7-day and month views with your events at their times,
  tasks on their days (overdue in red, workspace tags) and an Inbox column (Overdue · Today · undated) you can add
  to and tick off. Dark sidebar, white rounded page, tasks as soft pills - styling in `lifeos/dashboard/style.css`
  and `.streamlit/config.toml`.
- **Buy list:** everything you plan to buy, tiered by what happens if you don't, checked off at what it really
  cost, with spending by category for the day, week, month, quarter and year, monitoring flags, payday
  scheduling in the Week Builder and a calendar file. See [docs/buy-list.md](docs/buy-list.md).
- **Week Builder:** proposes the week around your calendar, by tier, within a realistic day, with a reason on every
  line. You approve it before anything moves; slipped work gets a re-plan; the approved week exports to your phone
  ([details](docs/planner.md#-build-my-week-the-week-builder)).
- **Workspaces, tiers and lessons:** one domain at a time (work, each business, training, money, family, life
  admin) so nothing irrelevant is on the page. Tasks are tiered TPRM-style by the consequence of missing them, with a
  written reason and audited overrides. Each engagement keeps its lessons learned and a carry-forward playbook
  ([details](docs/workspaces.md)).
- **Focus:** one task a day with a start step and a bad-day version that counts, never-miss-twice rhythm
  instead of reset streaks, recovery days, and a parking lot decided only at the Sunday review ([details](docs/focus.md)).
- **Ventures:** process improvement across your jobs and businesses, GRC-engineer style: pain points from
  spotted to documented with the evidence trail enforced, quick wins, and portfolio write-ups sent to the Story bank
  ([details](docs/ventures.md)).
- **Decisions:** a one-line decision log on Today (toward / away / neutral, money, minutes, the $200K move),
  honest re-grades, major-decision reviews, alignment and patterns ([details](docs/decisions.md)).
- **Principles:** what you stand on, by domain; core principles are sealed (retire with a reason, never
  silently edit); a designed principle of the day on Today and a domain principle on each page ([details](docs/principles.md)).
- **Mission:** the year scorecard: earnings on a seasonal pace (floor / target / stretch), KPIs, weekly lead
  actions with a relentless streak, non-negotiables, noise, milestones; shown on Today ([details](docs/mission.md)).
- **Studio:** content creation run like a job: pieces from idea to posted (disclosure required for brand
  content), brands with follow-ups, and today's shoots, posts and follow-ups ([details](docs/studio.md)).
- **Tasks by pillar:** All tasks opens grouped by pillar, then overdue / this week / later / no date / waiting,
  with a side-by-side Board view.
- **Edit anything:** one ✏️ form per task or routine. The audit rules still apply, and a reason is asked for
  only where it matters.
- **Plan files:** load a whole vision-to-tasks plan from YAML in one step ([format](docs/plan-files.md)).
  Plan files stay in your git-ignored `data/` folder.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

lifeos seed        # creates data/lifeos.db with your starter goals, tasks and routines
lifeos today       # text version of today's command center
lifeos dashboard   # opens the Streamlit dashboard at http://localhost:8501
pytest             # run the test suite
```

Your data lives in `data/lifeos.db`, which is **git-ignored**. Back it up yourself.
Point at another database with `LIFEOS_DB=/path/to/file.db`.

## Layout

```
lifeos/engines/    pure rules: state machine, priority gate, recurrence, dependencies
lifeos/services/   every write goes through here (validation + audit trail)
lifeos/dashboard/  Streamlit UI (no business logic)
config/            pillars and behavior settings (capacity, thresholds, timezone)
seed/              starter goals/tasks/routines (no financial figures)
tests/             unit, integration, adversarial, UI smoke tests
docs/              milestone designs and acceptance matrices
```

## Roadmap

1. ✅ Foundation & daily execution
2. Financial recovery: accounts, obligations, buckets, forecasts, FIN-C001..C010 controls
3. Five-Pillar reporting
4. AI Life Assurance Agent (works inside the controls, never around them)
5. ✅ Jet Life acquisition intelligence (Deals) + Personal University
6. Continuous assurance and optimization
