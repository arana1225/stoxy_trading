# Wave 3 — Moonshots

> ~12.5 wk total. **Phase definitions are pickup-able; contracts are provisional; several depend on
> CLAUDE.md model-roadmap progress (Phase 2 quantile models, etc.). Re-confirm against the codebase at
> wave entry.**
>
> **Frontend rule:** for any phase with `Frontend tasks:` (P3.1–P3.5 ship UI; P3.6 is backend-only),
> invoke the **`ui-ux-pro-max`** skill before planning or editing — use it as the design quality
> checklist. See [README — Frontend rule](README.md#frontend-rule-applies-to-every-phase-with-frontend-tasks).
> **Before starting any phase:** read [`PROGRESS.md`](PROGRESS.md), then this phase block in full,
> plus every [`00-reference.md`](00-reference.md) section it cites, **plus the `Handoff` block of every
> phase this one depends on**. Follow the
> [Session Protocol](README.md#session-protocol--follow-this-every-session).

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## P3.1 — Calibrated Scenario Simulator on Portfolio

**Status:** ⬜ · **Wave** 3 · **Effort** ~2 wk · **Depends on** P1.1, **CLAUDE.md model Phase 2
(quantile models)**

**Goal:** portfolio-level calibrated scenario bands.

**Backend tasks:**
- [ ] `services/scenarios/portfolio_sim.py` — consume `get_scenarios` per holding → aggregate to a
  portfolio band; calibration check (70% band contains realized ~70%).

**Frontend tasks:**
- [ ] `ScenarioSimulator`.

**Exit criteria:** portfolio scenario bands render; calibration verified. *Blocked until model Phase 2 ships.*

**Handoff:** _(fill on completion)_

---

## P3.2 — Agentic Rebalancing Copilot (no auto-execute)

**Status:** ⬜ · **Wave** 3 · **Effort** ~3 wk · **Depends on** P1.8, P1.12, P2.2

**Goal:** an agentic flow that *proposes* (never executes) a rebalance and deep-links to the broker for
manual confirmation.

**Backend tasks:**
- [ ] `services/assistant/rebalance.py` — agentic multi-step; **never auto-executes**; produces a
  proposed basket + rationale; deep-links to Kite for one-click manual confirmation.

**Frontend tasks:**
- [ ] `RebalanceCopilot`.

**Exit criteria:** copilot proposes, never executes; deep-link works; **counsel sign-off** (highest
regulatory risk); Socratic, no imperatives.

**Handoff:** _(fill on completion)_

---

## P3.3 — SIP / Mutual-Fund Underperformance Review

**Status:** ⬜ · **Wave** 3 · **Effort** ~2 wk · **Depends on** P1.1

**Goal:** read Coin MF holdings + SIPs; benchmark vs. category.

**Backend tasks:**
- [ ] extend the Zerodha adapter with `mf_holdings()`/`mf_sips()`; `services/mf/review.py` —
  category-benchmark comparison.

**Frontend tasks:**
- [ ] `SipReview`.

**Exit criteria:** MF/SIP review renders; underperformance flagged honestly.

**Handoff:** _(fill on completion)_

---

## P3.4 — Thesis-Drift Detector

**Status:** ⬜ · **Wave** 3 · **Effort** ~1.5 wk · **Depends on** P1.1

**Goal:** detect when a holding's value drivers have drifted from the purchase-date thesis.

**Backend tasks:**
- [ ] `services/drift/detector.py` — KS-test / JS-divergence on segment revenue/EBITDA composition (from
  `build_fundamental_features.py`) between purchase date and now; per-stock thresholds.

**Frontend tasks:**
- [ ] `DriftAlerts`.

**Exit criteria:** detector flags known historical drifts (ITC, Vedanta); per-stock thresholds calibrated.

**Handoff:** _(fill on completion)_

---

## P3.5 — Multi-Account / Family View

**Status:** ⬜ · **Wave** 3 · **Effort** ~2 wk · **Depends on** P1.1, P0.1

**Goal:** a consolidated view across consent-linked accounts (spouse/parent).

**Backend tasks:**
- [ ] consent-based account-linking model; consolidated holdings/risk aggregation.

**Frontend tasks:**
- [ ] `FamilyView`.

**Exit criteria:** linked accounts aggregate; strictly consent-gated.

**Handoff:** _(fill on completion)_

---

## P3.6 — Second Broker Adapter (Upstox)

**Status:** ⬜ · **Wave** 3 · **Effort** ~2 wk · **Depends on** P0.3, all Wave 1

**Goal:** prove the broker-agnostic interface by adding Upstox.

**Backend tasks:**
- [ ] `services/broker/upstox/` — implement `BaseBrokerClient`; map Upstox payloads → DTOs; handle
  Upstox's token model + capability flags.

**Verification:** a user connects Upstox → all Wave 1 features work unchanged through the interface.

**Exit criteria:** Upstox adapter works behind the same interface; **zero orchestration-code changes
needed** (the proof the abstraction holds).

**Handoff:** _(fill on completion)_
