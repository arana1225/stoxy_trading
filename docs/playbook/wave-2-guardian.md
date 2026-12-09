# Wave 2 — Guardian + Analytics Suite

> ~9 wk total. **Phase definitions are pickup-able; API/DB contracts are provisional — confirm against
> codebase state at wave entry, since Wave 1 will have evolved the surface.**
>
> **Frontend rule:** for any phase with `Frontend tasks:` (P2.1–P2.6 all ship UI), invoke the
> **`ui-ux-pro-max`** skill before planning or editing — use it as the design quality checklist. See
> [README — Frontend rule](README.md#frontend-rule-applies-to-every-phase-with-frontend-tasks).
> **Before starting any phase:** read [`PROGRESS.md`](PROGRESS.md), then this phase block in full,
> plus every [`00-reference.md`](00-reference.md) section it cites, **plus the `Handoff` block of every
> phase this one depends on**. Follow the
> [Session Protocol](README.md#session-protocol--follow-this-every-session).

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## P2.1 — Real-Time Guardian

**Status:** ⬜ · **Wave** 2 · **Effort** ~2.5 wk · **Depends on** P1.3, P1.5, P1.8

**Goal:** Postback-driven live intervention — the instant a user trades badly, intervene (Socratically).

**Backend tasks:**
- [ ] `services/guardian/` — consume the Postback hook from P1.3; rules: revenge trade (soon after a
  realized loss), oversizing (position now > X% of book), no-stop (large position, no GTT), concentration
  spike; on trigger → intervention message (Haiku 4.5 + output-guard) → OneSignal push + in-app;
  `guardian_events` table.

**Frontend tasks:**
- [ ] `GuardianFeed`, `GuardianAlertCard`; sensitivity settings.

**Files:** create `services/guardian/*`, `api/routers/guardian.py`,
`storage/migrations/00xx_guardian.sql`, `dashboard-ui/src/app/guardian/*`; modify `postback_handler.py`.

**Contracts/schema:** provisional — `guardian_events` schema to be finalized at wave entry; reuses
[§2.4](00-reference.md#24-data-ingestion--sync) Postback flow.

**Verification:** simulate a revenge-trade pattern → intervention fires <60s; Socratic, not prescriptive.

**Exit criteria:** Guardian intervenes on the rule set; **counsel sign-off obtained** (medium-high
regulatory risk).

**Handoff:** _(fill on completion)_

---

## P2.2 — Tax Engine V1 (Tax-Lot Ledger + Corp-Action Replay)

**Status:** ⬜ · **Wave** 2 · **Effort** ~2 wk · **Depends on** P1.2

**Goal:** per-share-lot accounting from the trade history + corporate-action replay.

**Backend tasks:**
- [ ] `services/tax/lot_ledger.py` — FIFO lot matching from `user_trade_history`; grandfathering
  (pre-2018-01-31 basis = max(cost, 2018-01-31 close)); corp-action replay (bonus, split, demerger
  NAV-ratio basis allocation per IT Act §49) using a curated `config/corp_actions_basis_map.yaml` (~30
  most common Indian demergers); uncovered cases → flag "review with CA".
- [ ] `user_tax_lots` table; FY-versioned tax-rules config; register `get_tax_lots` tool.

**Frontend tasks:**
- [ ] `TaxLotLedger` view.

**Files:** create `services/tax/{__init__,lot_ledger}.py`, `config/corp_actions_basis_map.yaml`,
`storage/migrations/00xx_tax_lots.sql`; modify `api/routers/portfolio.py`,
`services/llm/tool_catalog.py`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `user_tax_lots`.

**Verification:** an account with 100+ trades + 2 corp actions → lots reconcile to Console tax P&L within
±₹100 (CA spot-check, 5 users).

**Exit criteria:** lot ledger reconciles; corp-action replay covers the curated set; uncovered cases
flagged honestly.

**Handoff:** _(fill on completion)_

---

## P2.3 — LTCG Harvest Recommender

**Status:** ⬜ · **Wave** 2 · **Effort** ~1 wk · **Depends on** P2.2

**Goal:** forward-looking, actionable LTCG-harvest ranking.

**Backend tasks:**
- [ ] `services/tax/harvest.py` — rank lots to sell this FY to maximize the ₹1.25L tax-free LTCG headroom,
  sector exposure preserved within ±2%; "wait N days for LTCG" hints; symmetric tax-loss-harvest view;
  `GET /portfolio/tax/harvest`.

**Frontend tasks:**
- [ ] `HarvestRecommender` view + plain-English narrative (Sonnet + output-guard).

**Files:** create `services/tax/harvest.py`; modify `api/routers/portfolio.py`; create
`dashboard-ui/src/app/tax/*`.

**Contracts/schema:** consumes `user_tax_lots` ([§2.6](00-reference.md#26-database-schema-master)).

**Verification:** sample portfolio with ₹2L unrealized LTCG, ₹0 YTD realized → recommends lots totalling
~₹1.25L; sector constraint holds.

**Exit criteria:** harvest ranking works; narrative passes output-guard; "not tax advice, consult a CA"
disclaimer present.

**Handoff:** _(fill on completion)_

---

## P2.4 — Holdings-Aware Daily Brief

**Status:** ⬜ · **Wave** 2 · **Effort** ~1 wk · **Depends on** P1.8, P1.12

**Goal:** a personalized morning brief scoped to the user's holdings.

**Backend tasks:**
- [ ] `services/brief/builder.py` — 4 sections (market context, events on my holdings, probability deltas
  where models are READY, action items); Sonnet via `complete_with_tools` + output-guard; `daily_briefs`
  table; 08:30 IST job.

**Frontend tasks:**
- [ ] `DailyBrief` component; free 1-line teaser, Pro full.

**Files:** create `services/brief/*`, `api/routers/brief.py`,
`storage/migrations/00xx_daily_briefs.sql`, `scripts/generate_briefs.py`,
`dashboard-ui/src/components/brief/*`.

**Contracts/schema:** provisional — `daily_briefs` schema finalized at wave entry; uses
[§2.5](00-reference.md#25-llm-orchestration--tool-catalog) tool catalog.

**Verification:** brief personalized to holdings; numeric claims trace to tools; open-rate instrumented.

**Exit criteria:** daily brief generates + delivers; tier-gated.

**Handoff:** _(fill on completion)_

---

## P2.5 — Portfolio Event Calendar + Holdings-Scoped Alerts

**Status:** ⬜ · **Wave** 2 · **Effort** ~1 wk · **Depends on** P1.1

**Goal:** earnings / corp-actions / insider / sentiment events scoped to holdings + alerts.

**Backend tasks:**
- [ ] `services/events/builder.py` — reuse `services/digest/earnings_calendar.py` + corp-action + insider
  features, scoped to holdings; extend the existing `alert_rule`/`alert_history` tables for
  holdings-scoped rules; `portfolio_events` table; push at T-2 days.

**Frontend tasks:**
- [ ] `EventCalendar`, `EventCard`; alert settings.

**Files:** create `services/events/*`, `api/routers/events.py`, `dashboard-ui/src/app/events/*`; modify
the watchlist/alerts router.

**Contracts/schema:** provisional `portfolio_events` schema; reuses existing alerts tables.

**Verification:** connected account → 21-day event window scoped to holdings; alerts fire at T-2; tier
caps (Free 5/day, Pro 20/day).

**Exit criteria:** calendar + alerts work; tier caps enforced.

**Handoff:** _(fill on completion)_

---

## P2.6 — Money-Weighted XIRR vs. Benchmark

**Status:** ⬜ · **Wave** 2 · **Effort** ~1.5 wk · **Depends on** P1.2

**Goal:** an honest XIRR vs. a size/sector-matched benchmark (not vanity TWRR).

**Backend tasks:**
- [ ] `services/portfolio/xirr.py` — money-weighted XIRR from `user_trade_history` cashflows; matched
  benchmark (NIFTY + sector + size); factor attribution.

**Frontend tasks:**
- [ ] `XirrVsBenchmark` chart.

**Files:** create `services/portfolio/xirr.py`; modify `api/routers/portfolio.py`; create
`dashboard-ui/src/components/portfolio/XirrVsBenchmark.tsx`.

**Contracts/schema:** consumes `user_trade_history` ([§2.6](00-reference.md#26-database-schema-master)).

**Verification:** XIRR reconciles to a hand calc; the benchmark is money-weighted.

**Exit criteria:** XIRR vs. benchmark renders honestly.

**Handoff:** _(fill on completion)_
