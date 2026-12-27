# 🛒 Buy list (Money → Buy list)

Everything you plan to buy, in one list, tiered by what happens if you don't buy it. You check each one off
when you buy it, at what it really cost. The page then shows where your money went, by category, for the
day, week, month, quarter or year.

**Built on tasks:** every purchase is a task. That gives it a tier, a due date, a place in 🗓️ Build my week
and an audit trail, and shows its price on its task card everywhere. LIFE OS tracks money; it never moves it.

## Adding
- **➕ Add** takes: what it is, the expected price, a category, what happens if you don't buy it (sets the
  tier) and an optional deadline.
- **Price unknown?** Leave it blank. It stays unknown and is counted as "no price", never guessed.
- **Where it lives:** a purchase lands in its category's workspace. Business categories go to their business,
  Work to Work, Training to Training, Family to Family, and everything else to Money.
- **Bought something that wasn't on the list?** Switch on *I already bought it* and log it. Your spending
  picture stays complete, and the monitoring shows how much of it was unplanned.
- **Plan files** can load many at once (see [plan files](plan-files.md)):
  ```yaml
  purchases:
    - title: Contacts
      category: health          # see the categories below
      price: 180                # optional; blank = not known yet
      consequence: severe       # severe | major | minor | none - sets the tier
      due: 2027-02-15           # optional
      where: Optometrist        # optional
      after: [quote]            # optional: waits on a task or purchase key listed above it
  ```

## Categories
Taxes & government · Debt payments · Health (contacts, glasses, care) · Family · Home & bills · Car &
transport · Work & career · Training & courses · Business A · Business B · Personal & clothes · Fun & gifts
· Other.

The Work and business categories use your workspace names, set in Settings, so real names stay out of Git.

## Checking off
- **✅ Bought:** one tap records it at the expected price, today.
- **More:** a different amount or an earlier day, edit the price, category or where, change the tier, or
  **drop it**. Dropping a want (Moderate/Low) that has a price counts toward *Kept by not buying*.
- **Mistake?** Under *Show bought & dropped*, put it back on the list. This needs a reason, and the old
  record stays in the log.
- **The tier on the day you bought it is kept,** so "spent on Critical + High" stays true later.
- **Wants over $50** (Moderate/Low) show Keep's waiting rule and a *Start the wait* button. Critical and
  High purchases are needs and never wait.

## 📊 Where the money went
- **Periods:** Day · Week (Mon–Sun) · Month · Quarter · Year, counted from the sidebar's planning date.
  Spending is counted on the day you paid, at what you actually paid.
- **Totals:**
  - **Spent,** compared with the period before.
  - **Not on the list.**
  - **Spent on Critical + High.**
  - **Estimates vs actual:** what your planned purchases were expected to cost against what they did cost.
- **Per category:**
  - **Spent and share.**
  - **Budget:** monthly, ×3 for a quarter and ×12 for a year; none is shown for a day or week.
  - **Coming up:** open purchases due in the period, with how many have no price.
- **Charts:** a column per category (amount and share on top) and a donut showing each category's share, in
  the same colors, with the total in the middle. The seven biggest categories are shown, the rest fold into
  "Other". Hover for details.
- **Also shown:** a total for each tier, and everything bought in the period.

## 🛰️ Monitoring flags
Continuous monitoring, as in risk management. Each flag says what's wrong:

| Flag | When |
|---|---|
| 🔴 | A Critical or High purchase is overdue |
| 🟠 | A Critical or High purchase has no price (you can't plan money for it) |
| 🟠 | A category is over this month's budget |
| 🟠 | Something cost 20%+ more than expected (last 30 days) |
| 🟠 / ℹ️ | Share of this month's spending that wasn't on the list (amber at 30%+) |
| ℹ️ | What's due in the next 7 days, and its total |

The red and amber flags also show on the Money workspace's Home.

## Your week and your calendar
- **🗓️ Build my week:**
  - Lists each purchase as "🛒 Contacts (~$180)".
  - A purchase with a price and no day of its own goes on **payday**, if payday comes before its deadline.
    Its reason reads "on payday - the money comes in that day".
  - Before your first paycheck there are no paydays, so it schedules purchases like any other task.
- **⚙️ Budgets & calendar → 📅 Download (.ics):** every open purchase with a date, as an all-day event
  ("🛒 Buy: Contacts - about $180.00"). Importing again updates the events instead of duplicating them.
  Work purchases show only as "Work purchase".

Tests: `tests/unit/test_purchases.py` (BUY-01..12), `test_int42`.
