# Family (custody & co-parenting)

The **👨‍👦 Family** sidebar page runs a custody matter like a case you manage, from intake to resolution.

**Privacy:**
- Everything lives only in your local database (`data/`, ignored by Git). Nothing is sent anywhere.
- Evidence files are never stored in LIFE OS, only an index of where you keep them.
- Keep the originals in an encrypted folder.

**This organizes your case; it isn't legal advice.**

## Run it like GRC
| GRC | Your case |
|---|---|
| Control framework | NY **best-interests factors** (12), from `knowledge/ny_custody.yaml` |
| Rules | **📚 Rules & law:** statutes, regulations, cases (and later, your order), plus **📏 your conduct rules** |
| Evidence | **Facts** (chronology) linked to **evidence**, to the **factor** they support, and to the **law** behind it |
| Risk register | **⚠️ Risks:** likelihood × impact (1-5) = inherent score; link controls; re-rate the residual |
| Controls | Preventive / detective / corrective; *designed → operating* when you can show it happening |
| Compliance | **🧾 Weekly conduct check**; a missed rule needs a note |
| Gaps | Factors with no facts behind them, facts without evidence, unrated risks, risks with no control, unverified law |

**🏛️ GRC dashboard:** high and critical risks, factors supported, controls operating, conduct compliance, a 5×5 heat map, factor coverage (🟢 supported, 🟡 weak, 🔴 gap) and the list of gaps.

**About the law library:**
- It holds only well-known NY authorities: DRL §§ 70, 240 and 76; FCA §§ 651, 262 and 516-a; 22 CFR 51.28; and the cases *Eschbach*, *Braiman*, *Bliss*, *Friederwitzer*, *Weiss* and *Tropea*.
- Each entry has a paraphrased principle and the factors it relates to.
- Statutes link to official text. Cases are cited only, never linked to a guessed URL.
- **Everything starts as "verify."** Mark it verified once your attorney or the official source confirms it.
- A test checks every link's domain and that every case has a citation and no URL.

## What's there
- **Overview:** scheduled parenting time vs your target, custody order status, action-plan progress, the next 30 days, and a "what not to do" reminder.
- **📅 Calendar:** each overnight as scheduled and as it actually happened (🟢 you, 🔵 the other parent, 🟣 split), plus ⚠️ pending proposals.
  - **Monthly numbers:** your share of scheduled and actual nights, changes from the schedule, and how many nights you'd gain or lose if every pending proposal were accepted.
  - **Fill a pattern:** sets your regular days in one go.
  - **Day notes:** facts only (exchange time, delays, appointments).
- **✅ Action plan:** each action is a real LIFE OS task in the Relationships pillar.
  - Tier 1 = P1, and open Tier 1 actions due by tomorrow sit in a box at the top of **Today**, above everything else.
- **🕓 Chronology** and **💬 Comms log:**
  - Every entry is dated and marked as a verified fact, a claim, or your interpretation.
  - **Append-only:** corrections are new entries that point to the original, so the record stays credible.
  - The comms log holds factual summaries only, no commentary.
- **🗂️ Evidence:** an index in 10 folders (legal & parentage, parenting history, communications, scheduling, transportation, travel & relocation, housing & employment, childcare & medical, legal consultations, proposed agreements).
- **⚖️ Issues:** issue → risk → proposed control → status → next action.
- **📜 Attorney & plan:**
  - questions for the attorney (open → answered)
  - parenting-plan provisions with preferred position, fallback and the interest underneath (draft → proposed → agreed / disputed)
  - contacts
- **📥 Import:** upload a private YAML plan. It adds new entries and skips ones already loaded.

## Deliberately not built
Messages to the other parent, scores or labels about the other parent, and AI guesses about anyone's intentions.

Tests: `tests/unit/test_family.py` (FAM-01..12), `test_int30`, `test_int31`.
