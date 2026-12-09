# Wave 1.5 — Fast-follow

> Two phases that extend Wave 1. ~3.5 wk total.
>
> **Frontend rule:** for any phase with `Frontend tasks:` (P1.5.1), invoke the **`ui-ux-pro-max`** skill
> before planning or editing — use it as the design quality checklist. See
> [README — Frontend rule](README.md#frontend-rule-applies-to-every-phase-with-frontend-tasks).
> **Before starting any phase:** read [`PROGRESS.md`](PROGRESS.md), then this phase block in full,
> plus every [`00-reference.md`](00-reference.md) section it cites, **plus the `Handoff` block of every
> phase this one depends on** (Wave 1 phases live in [`wave-1-mvp.md`](wave-1-mvp.md)).
> Follow the [Session Protocol](README.md#session-protocol--follow-this-every-session).

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## P1.5.1 — Sell-Side Coach

**Status:** ⬜ · **Wave** 1.5 · **Effort** ~1.5 wk · **Depends on** P1.10, P1.11

**Goal:** extend the Coach to sell decisions — thesis revisit at sell intent, disposition-effect nudges,
a sell-time tax hint.

**Backend tasks:**
- [ ] extend `services/assistant/coach.py` with sell-mode: pull the position's original logged thesis
  (from `decision_journal`) and surface it; disposition-effect check (winner-sold-fast / loser-held-long
  pattern); sell-time tax hint — "this lot is N days from LTCG eligibility" via a lightweight FIFO over
  `user_trade_history` (full tax engine is P2.2).
- [ ] sell flow → `decision_journal` row (`decision_type='sell'`).

**Frontend tasks:**
- [ ] extend `CoachFlow` for sell intent; show the original-thesis card; `SellTaxHint` component.

**Files:** modify `services/assistant/coach.py`, `dashboard-ui/src/components/coach/*`; create
`dashboard-ui/src/components/coach/SellTaxHint.tsx`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `decision_journal`,
[§2.7](00-reference.md#27-api-contract-master) Coach API.

**User flow:** `/coach` → "Sell 50 INFY" → original thesis surfaced → disposition nudge → "23 days to
LTCG" hint → logs decision.

**Verification:** sell flow surfaces the original thesis + disposition nudge + LTCG-days hint; never says
"sell"; logs to the journal.

**Exit criteria:** sell-side Coach works end-to-end and ties back to the original logged thesis.

**Handoff:** _(fill on completion)_

---

## P1.5.2 — Advanced Behavioral Classifier (learned)

**Status:** ⛔ · **Wave** 1.5 · **Effort** ~2 wk · **Depends on** P1.5, P1.11
**⛔ BLOCKED on Open Q3 — Kite ToS §4(b) counsel sign-off for cross-user pooling** (see
[`00-strategy.md`](00-strategy.md#open-questions-gate-certain-phases)).

**Goal:** graduate the behavioral classifier from V1 rules to a learned model.

**Backend tasks:**
- [ ] collect consented, anonymized cross-user trade-log features + V1 labels + user confirm/dismiss
  feedback.
- [ ] train a gradient-boosted multi-label classifier (same archetype taxonomy); A/B against V1; ship
  behind a flag, V1 remains the fallback.

**Files:** create `services/mirror/behavioral_clf_v2.py`, `scripts/train_behavioral_clf.py`,
`tests/test_behavioral_clf_v2.py`.

**Contracts/schema:** same `behavioral_model` shape; adds `model_version`.

**Verification:** V2 precision/recall > V1 on a held-out labeled set; user confirm/dismiss rate improves.

**Exit criteria:** V2 ships behind a flag, counsel-cleared; V1 is the fallback.

**Handoff:** _(fill on completion)_
