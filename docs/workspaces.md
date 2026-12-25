# Workspaces, tiers and lessons learned

Built to cut **attention fatigue**: if something isn't part of what you're focused on, it isn't on the page.

## 🗂️ Workspaces (one domain at a time)
- **Choosing a workspace:** the sidebar picks one: ☀️ Today · 💼 Work · 🏃 Business A · 🌊 Business B · 🎓 Training · 💵 Money · 👨‍👦 Family · 🧭 Life admin.
- **What you see inside one:** only its pages and only its tasks. For example, Business B has Home, Deals, Capital, Ventures and Lessons. Nothing from Training or Money appears there.
- **The only exception is a 🔴 Critical item from another workspace.** It shows as one line at the top of the page, with a button to Today.
- **Which workspace a task belongs to:**
  - It follows its pillar by default: Finances → Money, Education → Training, Relationships → Family, Environment → Life admin.
  - **Business tasks are never guessed.** You have more than one business, so they wait in *Life admin → Tier check* until you pick a workspace.
  - Moving a task is a `TaskEvent`.
- **What Today shows:**
  - the one task
  - Family Tier 1
  - debt minimums due today
  - the schedule
  - the week's 3 outcomes
  - Critical and High from every workspace

  Moderate and Low appear only as counts per workspace. Everything else (flashcards, studio, capital phase, key results, mission pace) lives in its own workspace's Home.
- **Names stay out of Git:** names and icons are settings (*Life admin → ⚙️ Workspaces*). Rename them there, or import a private YAML file:
  ```yaml
  workspaces:
    work: {name: My employer, icon: "🏦"}
    biz_a: {name: My first business}
  ```
- **Ventures** are linked to a workspace. A venture added inside a workspace is linked automatically; existing ones use **🔗 Link a venture**.

## 🎚️ Tiers (TPRM-style)
Every task gets a tier from a fixed rubric. The same inputs always give the same tier, and every step writes its reason on the card:

| Step | Rule |
|---|---|
| Base | Consequence of missing it: **severe** (legal, money penalty, the job, custody, health) → 🔴 Critical · **major** → 🟠 High · **minor** → 🟡 Moderate · **none** → ⚪ Low |
| Not set | Starts from the priority (P1 High, P2 Moderate, P3 Low) and says so. Unknown is never invented. |
| +1 | Overdue, or due within 2 days |
| +1 | Other open tasks wait on it |
| Cap | Critical |
| Override | Replaces the result. **Needs a reason**, recorded on the task like a risk acceptance. |

- **Where to set it:** consequence, workspace and override are on each task card under **More → 🎚️ Tier & workspace**. Each change is a `TaskEvent`.
- **⚖️ Tier check (Life admin Home):** the 2LoD review of your own tiering:
  - **Consequence set %:** how many tiers rest on a real consequence, not just the priority you typed.
  - **Tier ≠ priority:** Critical or High at P3, or Low at P1. One of the two is wrong.
  - **Overrides:** each has a written reason.
  - **Tasks with no workspace yet.**
- **The priority gate (P1 → P3) is unchanged.** Tiers show what matters; the gate still controls what you can start.

## 📓 Lessons learned (per engagement)
- **What to log:** for each job, contract or business, log 😣 pain points, ✅ what worked, 👀 observations of your own work, 💡 lessons and 🧰 skills as they happen.
- **★ Playbook:** mark the ones that should shape the next engagement. All of them, across engagements, are listed at the bottom of the Lessons page.
- **Closing an engagement** needs a closeout summary **and at least one lesson**. When it closes:
  - it leaves your workspaces
  - its open improvements are deferred
  - its lessons stay
- **Confidential work stays out:** patterns, counts and your own observations only. No client names, vendor names, data or documents.
- **Private import (YAML):** re-importing skips lessons you already have.
  ```yaml
  engagements:
    - engagement: Old job
      workspace: work
      lessons:
        - {kind: pain, text: "...", carry_forward: true}
      close: {summary: "Why it ended and what I'm taking with me."}
  ```

## 💵 Paydays on fixed days of the month
- **Pay days:** Keep settings take **pay days of the month** (e.g. `1, 15`) instead of a weekday.
- **Weekend rule:** a payday on a weekend moves to the Friday before (or the Monday after, or stays, as you choose).
- **Vault habit:** "Paid the Vault on payday" is checked per **pay period**.
- **Debt-free → Vault:** when nothing is owed, the obligations share rolls into **the Vault**, not into spending.
- **Capital Plan:** it has a **Salary, twice a month** income kind: gross per paycheck (annual / 24), on the two pay days.
- **Keep settings file** (`data/plans/keep.yaml`, ignored by Git):
  ```yaml
  pay_days: [1, 15]
  weekend: before
  roll_obligations: true
  split: {vault: 60, essentials: 15, obligations: 15, fun: 10}
  ```
