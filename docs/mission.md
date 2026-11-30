# Mission (the year scorecard)

The **🏆 Mission** sidebar page keeps you accountable to the big goal all year.

## How it works
- **Your blueprint (private file, imported):**
  - Earnings **levels** (floor / target / stretch).
  - A **monthly plan** per income engine. This is the seasonal stretch path, e.g. Jet Life peaks in July and the professional role starts in April.
  - **KPIs**, **weekly lead actions**, **non-negotiables**, a **noise list** and **dated milestones**.
- **Weekly check-in (2 minutes, on Sunday):**
  - lead actions done
  - money that came in (pre-tax; business lines are operating profit)
  - numbers: bookings, memberships, active clients, skis, best hourly rate
  - whether each non-negotiable held, and whether noise took your time
  - A slipped non-negotiable or a noise week needs a note.
- **Scorecard:**
  - **Earnings vs the plan's seasonal curve**, shown on three lines: floor, target and stretch, each expected by today. A status says which band you're in.
  - **Projected year:** what you've earned plus the rest of the plan, scaled to how you're tracking. It shows "–" until the year starts.
  - **Income engines:** each one's earnings vs the plan by today.
  - **KPIs:**
    - cumulative ones are paced on their engine's season
    - "latest" ones are judged against a target and a by-date
    - ratios (average booking, margin) are computed from check-ins
    - the reserve is read live from Money → Reserves
  - **Relentless streak:** weeks in a row hitting **80%+ of your lead-action targets**. A missed check-in breaks it.
  - **Where your effort went:** your share of lead actions per engine vs the attention you planned (e.g. 45/35/15/5).
- **Today** shows earnings, where you're tracking, your streak and whether a check-in is due. If you skip a week, the next one is flagged as overdue.

## Principles built in
- **Lead measures over lag measures:** income lags, but the actions that produce it are yours each week.
- **Pace, not hope:** only check-ins count as actuals. Nothing is credited from forecasts.
- **Floor, target and stretch, kept apart:** don't spend stretch money.

Tests: `tests/unit/test_mission.py` (MSN-01..06), `test_int32`.
