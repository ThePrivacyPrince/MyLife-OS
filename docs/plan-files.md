# Plan files

A plan file loads a whole chain in one step: vision → goals → objectives → key results → dated tasks.

**Plan files are private.** Keep them in `data/plans/` (git-ignored). Never commit one: they usually
contain personal and financial details.

Import from the **Plan** page (📥 *Import a plan file*) or the terminal:

```bash
lifeos import-plan data/plans/my-plan.yaml
```

- **All or nothing:** if any part fails validation, nothing is written, and the error says which part.
- **Each `plan:` name can be imported once.** After that, edit on the Plan page.
- **A goal with a `code:` that already exists is updated, not duplicated.** If its deadline changes, that's logged as a deadline move with the reason "Imported plan '…'".

## Format

```yaml
plan: My 2027 plan                  # unique name
workspace: biz_b                    # optional: goals and tasks land in this workspace (its Goals page) unless they say otherwise

vision:
  pillar: BUS                       # BUS REL ENV FIN EDU
  target_year: 2030                 # 3-5 years out
  title: Where I want to be
  description: Optional detail

goals:                              # 6-12 months
  - key: first                      # used to link objectives below
    code: BUS-G001                  # optional: update this existing goal instead of creating one
    pillar: BUS
    title: What must be true
    target_date: 2027-05-31         # required - starts the countdown
    baseline: Where I'm starting    # optional
    target_value: The number        # optional
    evidence: How I'll know it's achieved
    workspace: biz_b                # optional: show it on that workspace's Goals page (default: the plan's workspace)

objectives:                         # about 3 months each (max ~100 days)
  - goal: first
    title: What this quarter delivers
    start: 2026-12-01
    end: 2027-02-28                 # optional, defaults to 91 days
    description: Optional detail
    done_when: What counts as done
    key_results:                    # daily or weekly
      - key: kr1                    # optional, for linking tasks
        title: The measurable thing
        cadence: weekly             # weekly (default) or daily
        measure: manual             # manual | level | completions
        target: 10                  # omit = track only (recorded, never judged)
        unit: sessions              # USD shows as dollars

tasks:                              # dated checklist items
  - title: Something to do
    pillar: BUS                     # default BUS
    priority: 2                     # default 2
    scheduled: 2027-03-01           # don't start before (keeps it from gating today's work)
    due: 2027-03-31
    key_result: kr1                 # optional link up the chain
    notes: Optional
    estimated_minutes: 45           # optional
    key: step1                      # optional, so later tasks can wait on this one
    after: [step1]                  # optional: waits on tasks listed above it (by key)
    consequence: major              # optional: severe | major | minor | none - sets the tier
    workspace: money                # optional: which workspace it lives in
```

```yaml
purchases:                          # the buy list - see buy-list.md
  - title: Contacts
    category: health
    price: 180                      # optional; blank = not known yet
    consequence: severe
    due: 2027-02-15
```

### Key result types

| `measure` | Meaning | Example | How you record it |
|---|---|---|---|
| `manual` | Amount for the period | Bookings this week | Check in each amount; they add up per week |
| `level` | Running total; the latest reading counts | Skis ready, cash on hand | Check in the current total, not the change |
| `completions` | Linked tasks done | Paperwork sessions | Complete linked tasks or routines |

A key result in a phase that hasn't started shows "starts Jun 01". It is never "behind".

## Goals inside a workspace
Set `workspace:` on the plan, or on each goal, and that workspace's **🎯 Goals** page will show:
- **a roadmap:** every phase (objective) on one calendar, colored by goal, with today marked
- **each goal** with its countdown, quarter timeline, phases and key results
- **the workspace's dated steps,** month by month, with overdue steps first

Tasks follow the plan's `workspace:` unless a task sets its own.

To move an existing goal into a workspace, open that workspace's Goals page and use **Bring an existing goal
into this workspace**. The move is recorded in the plan history.
