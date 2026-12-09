# Ventures (process improvement, the GRC-engineer way)

The **🏗️ Ventures** sidebar page improves every place you work or run and turns each fix into portfolio proof.

- **Ventures** (two levels): e.g. RXO · Legends Never Die training › Don Bosco Track & Field · Jet Life Jet Skis.
  Each one has a kind (job / business / coaching) and your role there. Filter the page by venture; a brand includes its programs.
- **The pipeline:** each pain point moves **🔍 spotted → 📏 measured → 🛠️ designed → ⚙️ built → 📈 proven → 🧾 documented**.
  The evidence trail is enforced at every stage:

  | To reach | You need |
  |---|---|
  | measured | its cost (minutes/week or $/month) or the risk, plus impact and effort (1–5) |
  | designed | an approach (🤖 automate / 🔧 improve / 🛡️ add a control / ✂️ eliminate) and the fix; a control also needs its type (preventive / detective / corrective) |
  | built | evidence (where the proof lives) |
  | proven | before → after metrics |
  | documented | a GRC write-up sent to your Story bank |

- **Quick wins:** impact 4–5 with effort 1–2, ranked by impact ÷ effort.
- **Portfolio write-ups:**
  - Generated **only from your own fields** in GRC language: situation, risk, action, result, evidence, and the control-lifecycle lens.
  - **Send to Story bank** creates or updates a STAR story (Jobs), so it's ready for "tell me about a time you…" questions and can be linked to any role.
- **Learning:** link the University units you learned or applied to each improvement.
- **Discovery questions** help you find pain points anywhere: manual repeats, copy-paste, single points of failure, missing detective controls, audit exposure, repeated questions, manual reports.

## Three initiative types: proof scales with the problem
| | ⚡ Quick fix | 🔩 Engineering project | 🛡️ GRC engineering project |
|---|---|---|---|
| Pain point and cost, impact/effort | ✔ | ✔ | ✔ |
| Root cause | optional | **required** | **required** |
| Risk assessment (category, likelihood × impact) | optional | optional | **required** |
| Control design (type, owner, existing controls, target residual) | optional | optional | **required** |
| Technical docs (technologies, architecture or data flow) | optional | **required** | where applicable |
| Testing | basic | a passed **technical** test | a passed **control-effectiveness** test |
| Failed tests | need remediation | need remediation | need remediation |
| Continuous monitoring (review every N days) | optional | as needed | **required** to document |
| Portfolio | when proven | when proven | when proven |

Pain-point capture stays one line. Each card shows only the sections its type needs: Basics · Root cause · Risk & control · Fix & build · Testing · Value · Monitoring · Learning · Governance · Portfolio.

## The rest
- **Holds:** blocked, deferred or rejected, each with a reason. A held item can't advance, and nothing is ever marked complete by a hold. Reopen it any time; rejected items drop out of the counts.
- **Testing:** objective, expected, actual, pass/fail, exceptions and remediation. Kinds: *implementation* (built as designed), *technical* (works correctly) and *effectiveness* (the control actually reduces the risk). Implementation evidence is kept separate from effectiveness evidence.
- **Business value:**
  - Inputs: build hours and cost, maintenance per year, revenue per year, costs avoided per year, errors before → after.
  - Hours saved per year is calculated from the minutes saved per week, and priced at your Money take-home rate when that's set.
  - Annual net and first-year net are shown, labeled **estimated** or **validated**. The dashboard counts only validated value as "net value" and shows estimated value separately.
- **Continuous monitoring:** a review cadence, last-validated date, health (healthy / degraded / failing) and a maintenance log. "Reviews due" shows on the dashboard.
- **Learning, both ways:**
  - Units you applied are tagged on the initiative.
  - **Learning needs** created from an initiative appear on **University → From work**. Link a unit (📘 learning); once it's tagged on the initiative it counts as ✅ applied.
- **🧰 Reusable solution library:** scripts, control designs, SOPs, workflows, methods and templates. **Only what you own or have permission to reuse.** It tracks where each one came from and how many initiatives reuse it.
- **Governance:**
  - Ventures marked **employer / school** (e.g. RXO, Senior IT Auditor, Don Bosco) default new initiatives to **confidential**, **approval pending** and **share without names**.
  - Reaching *built* requires approval.
  - Confidential initiatives remind you to describe the process, never to paste operational data or athlete records.
- **Portfolio outputs:**
  - A STAR answer, a résumé bullet, a GRC case study and a technical summary, generated **only from your fields** and **only once proven**. A proposal is never presented as done.
  - "Share without names" writes "an employer" or "a coaching program"; "never share" generates nothing.
- **Dashboard:**
  - opportunities, implemented
  - time back per year, net value per year (validated; estimated shown separately)
  - controls implemented, control-test pass rate
  - portfolio-ready, technical skills applied, reusable solutions
  - reviews due
  - value by venture

**Re-importing your file** matches a pain point by its `code` (e.g. `RXO-001`) or its title. It updates the title, fills only fields that are still blank (never overwriting what you wrote), and adds new learning needs, planned tests and library solutions without duplicating them.

Existing records are preserved: earlier pain points become quick fixes, and every new field is optional until the type and stage call for it.

Your ventures and pain points live in your local database. Tests: `tests/unit/test_ventures.py` (VEN-01..09), `test_int36`, `test_int37`.
