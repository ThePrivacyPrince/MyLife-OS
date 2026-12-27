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

## Phase 2 - Governance

### 🧊 Miami Gate (decision governance and cooling-off)
**What goes through:** a one-time spend of **$250+**, a recurring commitment of **$50+/month**, or a project
needing **more than 3 h/week**.

1. **Log it** with its kind, purpose (need, debt, growth or want), the amounts, and **how you feel right now**.
2. **The restraint window** is fixed when you log it, and there's **no override**:
   - **24 hours** by default.
   - **72 hours** if you weren't calm, it's $1,000+, or it's a project or business spend (Article IV).
3. **Before it can be approved**, it needs:
   - **the stress test:** worst case for your runway · opportunity cost · cash/time/energy · would you still
     want it if nobody knew?
   - **the integrity check** (Article X)
   - **your mode must allow it:**

     | Mode | What can pass |
     |---|---|
     | 🔴 Red | needs and debt payoff only |
     | 🟠 Amber | adds growth that brings recurring revenue |
     | 🟢 Green | anything that passes the stress test |
     | ⚪ Unknown | needs and debt only, until you enter your runway |
4. **Decide:** approve, reject or withdraw. Rejecting or withdrawing needs a reason. The mode at the moment
   you decided is kept, and nothing is deleted.

**Buy list link:** a Buy list item of $250+ goes through the gate automatically if it's a want
(Moderate/Low) or a business spend. You can't check it off until the gate approves it, unless you record
that you bought it anyway, with a reason. Rejecting a want drops it, and its price counts toward *Kept by
not buying*.

### ⚠️ Personal risk register
- **Scores:** likelihood × impact (1-5 each), before and after your controls: 🔴 15+ · 🟠 8-14 · 🟢 under 8.
  Scoring a risk worse after controls than before is refused.
- **Linking a KRI:** the risk flags **🚨 early warning firing** whenever that KRI is red.
- **Reviews:** every 90 days. A risk is also flagged when it has no controls written, or its residual
  score is missing.
- **Changes** are logged in `risk_events`, which is append-only.
- **Import:** load a private `.yaml` (`risks:` with title, domain, cause, likelihood, impact, controls, kri).
  Titles you already have are skipped.

### 🔧 Post-mortem & CAPA
After a setback, record four things, all required:
1. what happened (facts)
2. your contribution vs what was outside your control
3. the root cause (which principle or boundary failed)
4. the control upgrade

**What happens next:**
- **The upgrade** becomes a task in the Governance workspace, tiered High, due in 14 days.
- **30 days after it's done,** you check whether it **held**.
- **If it held,** the CAPA is closed as verified.
- **If it didn't,** the CAPA reopens with a new, more urgent task.

## Phase 3 - Capacity, legacy, audits and the partner

### ⚡ Capacity & the WIP limit
- **Capacity:** set the hours you really have each week (after sleep, your job and the basics). Until you
  do, it stays unknown.
- **Load:** the larger of two numbers, either the hours your active initiatives need or the hours on this
  week's plan.
- **Capacity KRI:** 🟢 up to 85% of capacity · 🟠 up to 100% · 🔴 over.
- **WIP limit:** **at most 3 active strategic initiatives**. To start a 4th, you choose one to pause, drop
  or finish.
  - Pausing or dropping one needs a reason.
  - Every status change stays in the initiative's history.
- **Miami Gate check:** a *project* also can't be approved while you're at the limit, or if it needs more
  hours than you have left.

### 🌱 Legacy (Family workspace)
- **Presence:** logged unplugged time and milestones, plus kept protected family blocks, in hours over
  30 days.
- **Provision:** savings for him and lessons to teach.
- **Warning:** provision with zero presence quotes Article VII.
- **Letter vault:** letters to your son, kept on this computer and downloadable as Markdown.
- **His name** is a private setting. Until you set it, the app says "my son".

### 📋 Personal audit
**Verdicts:** a weekly or monthly verdict for each Article, built only from what LIFE OS recorded:
- ✅ upheld
- 🟠 at risk
- 🔴 breached
- ⚪ no data: LIFE OS can't see it, so it asks you to reflect. It never makes a verdict up.

**What breaks an Article:**
- a want bought in Red mode (VIII)
- a purchase made before its gate was approved (II)
- business scheduled over family time (VII)
- an overdue control upgrade (IX)

**Saving:** you add a reflection and save the audit. The governance dashboard reminds you when last week's
or last month's audit hasn't been run.

### 🧑‍⚖️ Governance partner
A local, rule-based Chief Risk Officer. For any idea or situation you type, it answers in this order:
1. **The bear case first,** with your numbers: the cost in months of runway, the hours against what you
   have left, and the WIP limit.
2. **Cross-examination:** the Articles it touches, given your mode and KRIs right now.
3. **Trigger check:** anger, revenge ("prove them wrong" → Lesson V), FOMO, ego or desperation.
4. **The safe next step:** usually the Miami Gate.

It runs on your computer and sends nothing.

**Go deeper with Claude:** this builds a briefing (your state, your Constitution, and CRO instructions)
that you can copy into Claude yourself. LIFE OS never sends it anywhere.

Tests: `tests/unit/test_governance.py` (GOV-01..09), `tests/unit/test_gate_risks.py` (GATE-01..06, RISK-01..03,
CAPA-01..02), `tests/unit/test_phase3.py` (CAP-01..03, LEG-01, AUD-01..02, CRO-01..03), `test_int43..45`.
