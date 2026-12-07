# Decision log

The **🧠 Decisions** sidebar page, plus a one-line quick log at the top of **Today**, catches the moments when your actions don't match your goals.

- **Log in one line:** the decision, then **⬆️ Toward / ⬇️ Away / ➖ Neutral**.
  - **Optional:** $ in, $ out, minutes, area, and **the $200K move**, i.e. what the relentless version of you would have done.
- **Honest second look:** re-grade any decision later (e.g. at night). The first grade is kept on record.
- **Major decisions:**
  - Write what you expect to happen and set a review date.
  - When it's due, record what actually happened and whether the **decision** was good given what you knew. That's decision quality, not luck (Duke, *Thinking in Bets*).
- **What it shows:**
  - **Alignment:** toward ÷ (toward + away), for today and this week.
  - **Toward streak:** days in a row where toward beat away.
  - **Money:** in and out from your logged decisions.
  - **Patterns:** *when* away decisions happen (time of day, weekday), *where* (area), and the minutes they cost.
  - **Your better moves:** every $200K move you wrote this week, listed together.
- **Connections:**
  - Today shows the day's tally.
  - The Mission weekly check-in shows the week's alignment and any side money, which you can add under Other income if it's real income.

Everything shown is a count of what you logged. Nothing is inferred about you.
Tests: `tests/unit/test_decisions.py` (DEC-01..04), `test_int34`.
