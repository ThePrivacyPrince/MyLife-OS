# Focus: one task a day, never miss twice, recovery days, parking lot

These features stop the "start over on Monday" cycle. They're built for low-motivation days.

## 🎯 One task a day (top of Today)
- **Each day has one card:**
  - **the task**
  - **a start step** (the first 2 minutes)
  - **done when**
  - **a bad-day version** (e.g. 20 minutes)
- **Buttons:**
  - ✅ **Done**
  - 🟡 **Did the bad-day version**, which **counts as a win**
  - 😴 **Recovery day**
- **Can't start?** Set a 10-minute timer and do only the start step. You're allowed to stop after.
- **Linking a task:** marking the one task done completes it too. The priority gate is overridden with the reason "chosen as the one task" on record.
- **Planning ahead:** use 📅 *Plan a day's one task ahead*, ideally at the Sunday review. A finished day can't be swapped out.

## 🟢 Never miss twice (replaces reset-to-zero streaks)
- **Where it applies:** the one task, Keep money habits, Mission relentless weeks and Decisions toward-days.
- **How it reads:** **kept / counted**, plus a state:
  - 🟢 on track
  - ⚠️ one miss: get back on it today (a warning, **not a reset**)
  - ❌ missed twice: restart today; there is no day one
- **What's skipped:** recovery days, open periods, and periods before you started tracking.
- **Missed weeks:** a Mission week with no check-in counts as missed.

## 😴 Recovery days
- One tap marks today a recovery day.
- Rest is part of the plan: it isn't a miss for the one task, daily habits or decision days.
- If you wake up wrecked after an overnight, the deep-work block becomes sleep.

## 💡 Parking lot
- **Capture:** a one-line field on Today saves a new idea instantly.
- **When it's decided:** only at the **weekly review** (Planner → Weekly review, on the review day or the day after if you skipped it). **Never the day it appeared.**
- **The choices:**
  - **Keep:** it becomes a task for next Monday
  - **Drop**
  - leave it parked

## 💵 Money meeting additions
- **Cash available:** pre-filled from your last cash check.
- **Debt & taxes paid this week:** pre-filled from Money I owe.

That makes four weekly money numbers: earned, kept, cash available, and debt and taxes paid.

Tests: `tests/unit/test_focus.py` (FOC-01..05), `test_keep07`, `test_int38`.
