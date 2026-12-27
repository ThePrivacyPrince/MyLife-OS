# 🛡️ Governance - your personal second line of defense

The 🛡️ **Governance** workspace turns your Constitution into controls. They challenge assumptions, enforce
cooling-off periods and protect the downside. Like a 2LoD risk function, LIFE OS informs your decisions; it
never makes them. Every indicator says what it reads, the threshold it's judged against, and the Article it
protects. **Unknown stays grey, never green.**

Names and amounts live only in your local database. Names come from your settings (Workspaces, the son's
name). Nothing personal is in Git.

## Phase 1 - Foundation

### Runway gauge and governance modes (Executive dashboard)
**Runway = cash on hand ÷ bare-bones monthly burn.**
- **Cash on hand:** what you last reported, either on the dashboard or under Money → Settings. It's flagged
  if it's more than 2 weeks old.
- **Burn:** set on the dashboard. If you haven't set one, Capital's living expenses are used. Either figure
  unknown means the runway is unknown.

| Mode | Runway | What it means |
|---|---|---|
| 🔴 Red | under 3 months | Survival & stabilization. **Wants on the Buy list are frozen.** Recording one needs a reason, which is logged as an override. New business spending is blocked at the Miami Gate. |
| 🟠 Amber | 3-6 months | Foundation building. Needs, debt payoff and recurring-revenue investments only. |
| 🟢 Green | 6+ months | Controlled expansion. Vetted growth spending is unlocked. |

The blueprint suggested two slightly different scales (Red under 2 months in one place, under 3 in another).
LIFE OS uses **one** scale everywhere (3 and 6), so the mode and the runway KRI always agree.

**Income concentration** shows each source's share of the income you recorded in the last 90 days
(Article XII).

### KRIs
| KRI | 🟢 | 🟠 | 🔴 | Source |
|---|---|---|---|---|
| Liquid runway | ≥6 months | 3-5.9 | <3 | cash ÷ burn |
| Savings rate | ≥20% | 10-19% | <10% | money meetings, last 30 days |
| Sleep | ≥7 h | 6-6.9 | <6 | 7-day average of check-ins (needs 3) |
| Protected family time | all kept | 1 moved or missed | 2+ missed | family blocks, last 7 days |
| Overdue commitments | 0-2 | 3-5 | >5 | open tasks past due, not counting Low |
| Creative & coaching output | ≥2 h this week | some | none for 2 weeks | check-ins |
| Income concentration | top source ≤70% | ≤90% | >90% | recorded income, last 90 days |

**🌩️ Storm forming:** shows when 2+ KRIs are red, or 3+ are red or amber together. It appears on the
dashboard and at the top of Today.

### The 10-second check-in
Record sleep, energy (1-5), stress (1-5) and creative/coaching minutes, on Today or on the dashboard. Blank
stays unknown.

**🩺 Health Infrastructure Alert:** shows after under 6 hours of sleep on 3 days in a row. It lists Moderate
and Low business tasks due in the next 3 days and offers to move them all out 3 days. Each move is logged on
the task with the reason.

### Protected family time
- **What counts as protected:** any calendar block of kind **family**. Build my week never schedules over one.
- **Marking blocks:** on 👨‍👦 Family → Home, mark each past block **Kept**, **Moved** or **Missed**. Moved or
  missed needs a note. The latest mark wins, and the history stays.
- **⚖️ Constitution violation (Article VII):** shown when another block (work, a meeting, anything) overlaps a
  protected one.

### 📜 Constitution
- **What the page shows:** each of the 15 Articles, with the controls that enforce it and their live status.
- **Where the words live:** in your private Principles, with source "Constitution · Article N", loaded from a
  private .yaml as sealed core principles.
- **Articles not loaded yet** show as missing, never made up.

Tests: `tests/unit/test_governance.py` (GOV-01..09), `test_int43`.
