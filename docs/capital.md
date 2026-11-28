# Capital Plan

The **🧭 Capital** sidebar page shows where money goes, phase by phase, based on the income you expect.
Bars fill from what you actually record in **Money**, so the plan always reflects what really happened.
All amounts are exact decimals.

## Pieces
- **Income forecast:**
  - **Weekly paychecks:** hourly rate × hours, with a different number of hours on the first check.
  - **One-time payments:** e.g. a stipend.
  - Each source has its own take-home %. Living costs per month are subtracted every month, including months with no paycheck.
  - Shown month by month, and week by week with a running "saved so far".
- **Phases:** dated windows (plus an undated "later / discretionary" phase).
  - Each phase gets the forecast savings for its months **plus whatever the previous phase left over**. The page shows what carries over, or the gap.
  - Each phase shows a countdown, a 💰 funded bar and a ⏳ time-used bar.
- **Items:** what the money is for (🛒 buy, 💳 debt, 🛡️ reserve, 🚚 move, 🎁 want), with an amount and an optional due date.
  - **Create a Money fund for it** (or link an existing one) and the item's bar fills as you set money aside or pay in Money. A paid-off debt counts as full.
  - Unlinked items take a manual "funded so far" amount.
- **Gaps, in order:** when a phase is short, money is applied to items in their listed order, and the page shows each item's shortfall and running total. With booking assumptions set (average booking, margin, tax reserve), it also shows **how many paid bookings** reach each point.
- **Checks:**
  - **Debts outside the plan:** any Money I owe debt that no phase item covers.
  - **Income vs forecast:** take-home you've logged against what the forecast expected by today.
  - **Moving a phase deadline** needs a reason, which is logged.
- **⚡ What if:** extra saved per week × the weeks left in the plan.
- **Today** shows the current phase's bar, its countdown and the next milestone.

## Your plan file (private)
Import it from **📥 Import plan**: **upload the file** (easiest, straight from Downloads), or give a path in the LIFE OS folder, e.g. `data/plans/capital-plan.yaml`. That folder is ignored by Git.

Re-importing replaces phases and income sources. It never touches Money funds or logged income.

Quote titles that contain `#`, e.g. `"Jet ski #1"`.

Tests: `tests/unit/test_capital.py` (CAP-01..09), `test_int28`, `test_int29`.
