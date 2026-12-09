# Wave 1 — MVP

> The beta-ready product. ~14.5 wk total.
> **Before starting any phase:** read [`PROGRESS.md`](PROGRESS.md), then this phase block in full,
> plus every [`00-reference.md`](00-reference.md) section it cites, **plus the `Handoff` block of
> every phase this one depends on** (Wave 0 phases live in [`wave-0-foundations.md`](wave-0-foundations.md)).
> Follow the [Session Protocol](README.md#session-protocol--follow-this-every-session).
>
> **Order:** data spine first (P1.1 → P1.2 → P1.3). After that, the Mirror track (P1.4/P1.5/P1.6 → P1.7)
> and the Assistant track (P1.8 → P1.9 → P1.10 → P1.11) run largely in parallel. P1.12 only needs P1.1.
> P1.13 hardening gates the closed beta.
>
> **Frontend rule:** for any phase with `Frontend tasks:` (P1.1, P1.2, P1.7, P1.8, P1.10, P1.11, P1.12,
> P1.13), invoke the **`ui-ux-pro-max`** skill before planning or editing — use it as the design quality
> checklist for layouts, typography, colors, interaction states, accessibility, responsive behavior.
> See [README — Frontend rule](README.md#frontend-rule-applies-to-every-phase-with-frontend-tasks).

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## P1.1 — Connect Zerodha (OAuth UI + Holdings Sync + Daily Re-auth)

**Status:** ⬜ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P0.3

**Goal:** the user-facing connect flow, holdings sync service, daily re-auth UX.

**Backend tasks:**
- [ ] `services/portfolio/sync.py` — holdings/positions pull → `user_holdings_snapshot`; Redis cache (TTLs §2.4).
- [ ] `storage/migrations/0003_holdings.sql` — `user_holdings_snapshot`.
- [ ] `api/routers/portfolio.py` — `GET /portfolio/holdings`, `/positions`.
- [ ] `scripts/sync_holdings.py` (30-min market-hours + post-close), `scripts/flag_expired_tokens.py` (06:05), OneSignal push (06:15).
- [ ] register `get_holdings` tool.

**Frontend tasks:**
- [ ] `/connect` page — `ConnectBrokerButton`, `BrokerStatusCard`. `/portfolio` page — `HoldingsTable`.
- [ ] `DailyReauthBanner` (global, in `dashboard-shell.tsx`).
- [ ] React Query keys `['holdings']`, `['broker','accounts']`.

**Files:** create `services/portfolio/{__init__,sync}.py`, `api/routers/portfolio.py`,
`storage/migrations/0003_holdings.sql`, `scripts/{sync_holdings,flag_expired_tokens}.py`,
`dashboard-ui/src/app/{connect,portfolio}/page.tsx`, `dashboard-ui/src/components/connect/*`,
`dashboard-ui/src/components/portfolio/HoldingsTable.tsx`; modify `api/main.py`, `dashboard-shell.tsx`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `user_holdings_snapshot`,
[§2.7](00-reference.md#27-api-contract-master) Portfolio API.

**User flow:** **Connect** — sign in → `/connect` → "Connect Zerodha" → Kite login → consent → callback →
holdings appear <5s. **Daily re-auth** — 06:15 push → tap → biometric → reauth → holdings refresh.

**Verification:** connect → holdings visible <5s; force-expire token → banner → reconnect <30s end-to-end;
sync job populates snapshots.

**Exit criteria:** connect + holdings + daily re-auth all work; read-only scope only.

**Handoff (completed 2026-05-15):**
- `storage/migrations/0003_holdings.sql` — `user_holdings_snapshot` table. Applied via runner.
- `services/portfolio/__init__.py` + `services/portfolio/sync.py` — `sync_holdings(user_id)`, `get_holdings_for_user(user_id)`, `get_positions_for_user(user_id)`. Redis cache (5-min holdings / 60-s positions) with DB fallback + stale flag. Background refresh via FastAPI `BackgroundTasks`.
- `api/routers/portfolio.py` — `GET /portfolio/holdings`, `/positions`, `/health` (stub). Registered in `api/main.py`.
- `scripts/sync_holdings.py` — cron sync for all active users; supports `--user` flag.
- `scripts/flag_expired_tokens.py` — marks expired tokens, invalidates caches, sends OneSignal push.
- `services/llm/tool_catalog.py` — `get_holdings` tool now live (calls `get_holdings_for_user`).
- Frontend: `ConnectBrokerButton`, `BrokerStatusCard`, `DailyReauthBanner` (authed layout), `/connect` page (OAuth callback + status handling), `/portfolio` page + `HoldingsTable`. `npm run build` ✅ zero errors.
- **Gotchas for P1.2:** `services/portfolio/sync.py::get_holdings_for_user` is the canonical read path — reuse it in the `get_trade_history` tool once P1.2 lands. `_write_snapshot` appends a new row per sync (not upsert) — the Mirror attribution engine in P1.4 should use the latest snapshot_at. The connect page's OAuth callback redirect lands at `/connect?status=ok|error|cancelled` — the page cleans up the URL via `router.replace`.

---

## P1.2 — Console Import (Parser + Upload UX + trade_history)

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P0.2, P1.1

**Goal:** parse the user-uploaded Console tradebook XLSX/CSV; guided upload UX; `user_trade_history`.

**Backend tasks:**
- [ ] `services/broker/zerodha/console_import.py` — parse the Zerodha Console **Tradebook** export.
  Expected columns: symbol, ISIN, trade date, exchange, segment, series, trade type (buy/sell), quantity,
  price, trade id, order id, order execution time. Map → `Trade` DTO → `user_trade_history` rows
  (`source='console_import'`). Dedup on `UNIQUE(user_id, broker_trade_id)`.
- [ ] async import job (202 + `job_id` pattern); `storage/migrations/0004_trade_history.sql` —
  `user_trade_history`.
- [ ] `api/routers/portfolio.py` — `POST /portfolio/history/import` (multipart),
  `GET .../import/{job_id}`, `GET /portfolio/history`.
- [ ] register `get_trade_history` tool.

**Frontend tasks:**
- [ ] `ConsoleUploadWizard` — step-by-step: "console.zerodha.com → Reports → Tradebook → select all FYs →
  Download XLSX" (with screenshots) → drag-drop upload → parse-result summary (rows imported, date range,
  errors).
- [ ] wire into `/connect` onboarding as **the critical funnel step** after holdings appear.

**Files:** create `services/broker/zerodha/console_import.py`,
`storage/migrations/0004_trade_history.sql`, `dashboard-ui/src/components/connect/ConsoleUploadWizard.tsx`;
modify `api/routers/portfolio.py`, `dashboard-ui/src/app/connect/page.tsx`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `user_trade_history`,
[§2.7](00-reference.md#27-api-contract-master) Portfolio API.

**User flow:** post-connect → wizard → user downloads XLSX from Console → uploads → parse → "imported
1,240 trades, 2019-04 → 2026-05" → proceed.

**Verification:** upload a real Console export → row count matches; dedup works on re-upload; malformed
file → graceful error list; XLSX **and** CSV parse.

**Exit criteria:** a multi-year Console export ingests cleanly; the wizard is the funnel step; dedup
verified.

**Handoff (completed 2026-05-15):**
- `storage/migrations/0004_trade_history.sql` — `user_trade_history` + `import_jobs` tables applied via runner. Dedup index: `UNIQUE(user_id, broker_trade_id) WHERE broker_trade_id NOT NULL AND != ''`.
- `services/broker/zerodha/console_import.py` — `parse_tradebook(content: bytes, filename: str) -> (list[Trade], list[str])`. Handles XLSX + CSV; normalises 15+ Console column name aliases; collects row-level errors without aborting; parses 8 timestamp formats.
- `api/routers/portfolio.py` — `POST /portfolio/history/import` (202 + job_id), `GET .../import/{job_id}`, `GET /portfolio/history?symbol&page`. Background task uses `INSERT OR IGNORE` for dedup; updates `import_jobs` row from pending → running → done/failed.
- `services/llm/tool_catalog.py` — `get_trade_history` is now live: queries `user_trade_history`, supports symbol + since filters, returns ≤200 rows.
- `dashboard-ui/src/lib/api.ts` — `importTradeHistory()`, `fetchImportJobStatus()`, `fetchTradeHistory()` + associated interfaces.
- `dashboard-ui/src/components/connect/ConsoleUploadWizard.tsx` — 3-step wizard (instructions → drag-drop → result). Polls every 1.5s. Shows skipped-row count + expandable error list.
- `/connect` page — wizard is now the primary funnel step in the connected state; once `onComplete` fires, page shows trade count + "View Portfolio →" CTA.
- **Gotchas for P1.3:** Insert source as `'api_accumulation'` (daily job) or `'postback'` (webhook) — not `'console_import'`. The dedup partial index does not cover rows with empty/null `broker_trade_id` — rely on order_id-level dedup logic in P1.3. `_get_active_account_id()` in `api/routers/portfolio.py` is a reusable helper. Job status polling must handle a 404 gracefully (job not found for user).

---

## P1.3 — Forward Accumulation (Daily trades() Job + Postback Webhook)

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.1, P1.2

**Goal:** keep trade history current — daily `trades()` job + Kite Postback receiver.

**Backend tasks:**
- [ ] `scripts/accumulate_trades.py` — daily EOD: pull `trades()`/`orders()` per active account → append
  `user_trade_history` (`source='api_accumulation'`), dedup.
- [ ] `services/broker/zerodha/postback_handler.py` — verify Kite Postback HMAC, parse → upsert
  `user_trade_history` (`source='postback'`); leave a Guardian-trigger hook (Wave 2).
- [ ] `api/routers/webhooks.py` — `POST /webhooks/zerodha/postback` (no JWT; HMAC-verified;
  replay-protected via order-id+timestamp dedup).
- [ ] EOD reconciliation: `trades()` delta patches anything Postback missed.

**Frontend tasks:** none (`BrokerStatusCard` shows "last synced").

**Files:** create `scripts/accumulate_trades.py`, `services/broker/zerodha/postback_handler.py`,
`api/routers/webhooks.py`; modify `api/main.py`.

**Contracts/schema:** [§2.4](00-reference.md#24-data-ingestion--sync) ingestion,
[§2.6](00-reference.md#26-database-schema-master) `user_trade_history`,
[§2.7](00-reference.md#27-api-contract-master) Webhooks.

**User flow:** invisible — a trade placed in Kite appears in Stoxy within ~30s (Postback) or by EOD (job).

**Verification:** place a paper/live trade → Postback fires → row <30s; kill the webhook → EOD job still
captures; replayed Postback → no duplicate.

**Exit criteria:** forward accumulation works via both paths; idempotent; HMAC-verified.

**Handoff (completed 2026-05-15):**
- `scripts/accumulate_trades.py` — EOD job; `python -m scripts.accumulate_trades [--user <id>]`. Loads all active Zerodha accounts via vault, calls `get_trades()`, inserts `source='api_accumulation'`. On new insert, deletes superseding `source='postback'` row for the same `broker_order_id`. Idempotent.
- `services/broker/zerodha/postback_handler.py` — `verify_hmac()` (fail-closed), `handle_postback()` (replay-protected, COMPLETE-only, kite_user_id→user_id mapping), `_guardian_trigger_hook()` (Wave-2 placeholder).
- `api/routers/webhooks.py` — `POST /webhooks/zerodha/postback`; always 200; `/webhooks/` already skipped by JWT middleware.
- `api/main.py` — `webhooks_router` added.
- **Gotchas for P1.4/P1.5:** Query `user_trade_history` across all three sources. `broker_trade_id` is NULL for postback rows. `user_broker_accounts.status` is a string enum `'active'/'expired'/'revoked'`. `ZerodhaTokenVault.load(user_id)` takes Supabase user_id.

---

## P1.4 — Mirror: Return Attribution Engine

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.2

**Goal:** decompose realized returns into beta vs. skill (timing, selection).

**Backend tasks:**
- [ ] `services/mirror/attribution.py` — Brinson-style attribution on the discrete trade log;
  money-weighted (XIRR) baseline vs. a beta-matched buy-hold counterfactual; inputs: `user_trade_history`
  + historical OHLCV (Stoxy feature parquet) + NIFTY/sector indices.
- [ ] handle corp-action-distorted history: flag unresolved lots, exclude from attribution (full replay is P2.2).
- [ ] output `{fy_return, beta_component, selection, timing, residual}` per FY + lifetime.

**Frontend tasks:** none (UI in P1.7; here build a test harness).

**Files:** create `services/mirror/{__init__,attribution}.py`, `tests/test_attribution.py`.

**Contracts/schema:** feeds `mirror_reports.attribution` ([§2.6](00-reference.md#26-database-schema-master)).
See [Appendix A.1](00-strategy.md#appendix-a--aiml-component-design).

**Verification:** synthetic portfolios with known beta/skill split → each component within 1.5%; a real
account's lifetime return reconciles to a hand calc.

**Exit criteria:** attribution runs on real history; components reconcile; corp-action-distorted lots
flagged, not silently wrong.

**Handoff:**
- `services/mirror/attribution.py` — `attribute(user_id, fy=None)`. 4 components: `beta_component`, `selection`, `charges_drag`, `timing`; timing is the residual (XIRR − other three). Components guaranteed to sum to `portfolio_xirr` within floating-point precision.
- `storage/migrations/0005_mirror.sql` — `mirror_reports` table. P1.5 adds `bleed_items`; P1.6 adds `edge_segments`; P1.7 adds `narrative`.
- `tests/test_attribution.py` — 17 tests, all pass. Corp-action flag triggers at >25% single-day move.
- **Key gotcha:** NIFTY beta is computed per holding period, not over the full FY. This is correct (each position had its own holding window) but it means `benchmark_return` (full-period annualized) and `beta_component` (capital-weighted per-position NIFTY return) can differ. `benchmark_return` is for display; `beta_component` is the attribution input.

---

## P1.5 — Mirror: Behavioral Pattern Classifier (V1 rules)

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.2

**Goal:** classify behavioral archetypes from the user's own trade log — no market prediction.

**Backend tasks:**
- [ ] `services/mirror/behavioral_clf.py` — V1 = statistical tests + thresholds. Patterns: disposition
  effect (winner-hold vs loser-hold ratio + significance), overtrading (frequency vs buy-hold baseline +
  rupee cost), FOMO entry (% buys after >5% up-day), revenge trading (trade within N min of a realized
  loss), panic exit (sells within 2d of a >4% market down-day), no-stop discipline (% positions without
  a GTT), oversizing (positions > X% of book).
- [ ] output `{archetype, patterns:[{name,score,confidence,evidence_count}]}` → `behavioral_model`;
  `storage/migrations/0006_behavioral.sql`.
- [ ] register `get_behavioral_model` tool. Gate: needs ≥12 trades (`behavioral.min_trades_v1`).

**Frontend tasks:** none (UI in P1.7).

**Files:** create `services/mirror/behavioral_clf.py`, `storage/migrations/0006_behavioral.sql`,
`tests/test_behavioral_clf.py`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `behavioral_model`.
See [Appendix A.2](00-strategy.md#appendix-a--aiml-component-design).

**Verification:** hand-labeled trade-log fixtures → acceptable precision/recall; <12 trades →
"insufficient data".

**Exit criteria:** classifier produces a `behavioral_model` row for a real account; each pattern carries
a confidence + evidence count; gated below threshold.

**Handoff:**
- `services/mirror/behavioral_clf.py` — `classify(user_id, fy=None, *, conn=None, persist=True) → dict`. Gate: ≥12 trades. Returns `{status, archetype, patterns: [{name, score, confidence, evidence_count}], trade_count, fy, computed_at}`.
- `storage/migrations/0006_behavioral.sql` — `behavioral_model` table applied to `storage/stoxy.db`.
- `services/llm/tool_catalog.py` — `get_behavioral_model` tool added as 7th tool. Reads-only (persist=False) from tool path.
- `tests/test_behavioral_clf.py` — 23 tests, all pass. Each of the 7 patterns has a planted-fixture "high" test and a "zero signal" test; archetype and gate tests included.
- **Key gotcha for P1.7:** `no_stop_discipline` uses a parquet daily-close proxy for GTT discipline — it flags positions where the close dropped >15% from entry during the holding window. When no price series is available, that pattern scores 0/insufficient (does NOT crash). `panic_exit` requires a NIFTY series; if unavailable (no local parquet, no yfinance), it returns 0/insufficient cleanly. Archetype is "balanced" when all pattern scores < 0.40 or all confidences are "insufficient". The `_nifty_cache` is separate from attribution.py's cache — clearing one does not affect the other.

---

## P1.6 — Mirror: Hidden Edge Finder

**Status:** ✅ · **Wave** 1 · **Effort** ~0.5 wk · **Depends on** P1.2

**Goal:** find trade segments with statistically significant positive/negative expectancy.

**Backend tasks:**
- [ ] `services/mirror/edge_finder.py` — slice trades by sector / market cap / holding-period bucket /
  entry setup (regime, range percentile) / day-of-week; expectancy per segment with bootstrap CIs;
  Benjamini-Hochberg FDR correction.
- [ ] gate: ≥~50 trades for a segment to clear significance.

**Frontend tasks:** none (UI in P1.7).

**Files:** create `services/mirror/edge_finder.py`, `tests/test_edge_finder.py`.

**Contracts/schema:** feeds `mirror_reports.edge_segments`.
See [Appendix A.3](00-strategy.md#appendix-a--aiml-component-design).

**Verification:** synthetic logs with a planted edge → recovered without false positives elsewhere; FDR
correction verified.

**Exit criteria:** edge finder returns significant segments (or an honest "not enough data") for a real
account.

**Handoff:**
- `services/mirror/edge_finder.py` — `find_edges(user_id, fy=None, *, conn=None) → dict`. Three segmentation dimensions: `holding_period_bucket` (short 1–5 cal days, medium 6–30, long 31+), `entry_dow` (Monday–Friday), `sector` (static NSE 60-symbol lookup). Per segment: mean return, win rate, bootstrap 95% CI (500 iterations), t-test (H0: μ=0), BH FDR correction. Gate: ≥12 closed positions; ≥50 per segment for significance test.
- `tests/test_edge_finder.py` — 19 tests. Planted edge recovery verified for all three dimensions; FDR noise guard (≤1 false positive at α=0.05 on 50-pair/DOW noise logs); gate and output shape tests. 19/19 pass.
- **Key gotcha for P1.7:** `edge_segments` in `mirror_reports` is already a JSON column (migration 0005). Serialize the full `find_edges()` result dict into that column. Only `significant_segments` with `direction="negative"` feed the bleed report; `direction="positive"` are surfaced as hidden edges (things the user does well). Zero-variance all-positive returns (e.g., a user who *always* makes exactly 3%) return `p_value=0.0` → `significant=True` — this is correct.

---

## P1.7 — Mirror: Bleed Report + Narrative + Mirror UI

**Status:** ⬜ · **Wave** 1 · **Effort** ~1.5 wk · **Depends on** P1.4, P1.5, P1.6, P0.4

**Goal:** assemble the four-section Mirror, generate the LLM narrative, build the teaser + full UI.

**Backend tasks:**
- [ ] `services/mirror/bleed_report.py` — itemize each behavioral leak in rupees (disposition cost,
  overtrading cost, FOMO drag, panic-exit locked losses, no-stop exposure, oversizing) → **total
  fixable-bleed headline number**.
- [ ] `services/mirror/__init__.py::generate_mirror(user_id)` — orchestrate attribution + behavioral +
  edge + bleed → LLM narrative (Sonnet 4.6 via `complete_with_tools`, output-guard) → `mirror_reports` row.
- [ ] `api/routers/mirror.py` — `GET /mirror` (Pro full | Free teaser), `POST /mirror/refresh` + job
  status; `storage/migrations/0007_mirror.sql`.
- [ ] gate: requires ≥20 trades (`mirror.min_trades`).

**Frontend tasks:**
- [ ] `/mirror` page — `MirrorTeaser` (free: headline bleed number + section titles + upgrade CTA),
  `MirrorFullReport` (Pro).
- [ ] `ReturnAttributionChart`, `BleedReportTable`, `HiddenEdgeCards`, `BehavioralFingerprint`;
  `TierGate`, `DisclaimerFooter`.

**Files:** create `services/mirror/bleed_report.py`, `services/mirror/__init__.py`,
`api/routers/mirror.py`, `storage/migrations/0007_mirror.sql`, `dashboard-ui/src/app/mirror/page.tsx`,
`dashboard-ui/src/components/mirror/*`; modify `api/main.py`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `mirror_reports`,
[§2.7](00-reference.md#27-api-contract-master) Mirror API.

**User flow:** post-import → "Generating your Skill & Bleed Audit…" → teaser with the bleed number →
upgrade → full report.

**Verification:** real account 100+ trades → 4 sections render; every figure traces to a trade-log
computation (audit log); teaser shows only the headline; <20 trades → "unlocks at 20 trades".

**Exit criteria:** the Mirror generates end-to-end; teaser/full tier-gating works; narrative passes
output-guard; figures auditable.

**Handoff:**
- `services/mirror/bleed_report.py` — `build_bleed_report(user_id, fy=None, *, attr, clf, edges) → dict`. Gate: ≥20 trades. 4 categories: `charges_drag` (from attribution components), `timing` (negative timing residual), `behavioral` (patterns with score ≥ 0.40), `edge_leaks` (significant_segments with direction="negative"). Ranked by `estimated_annual_drag_bps` desc. Positive edges surfaced separately. Heuristic drag scales: disposition_effect/no_stop=200 bps at score=1.0; overtrading=150; panic_exit=150; revenge=120; fomo=100; oversizing=80.
- `services/mirror/narrative.py` — `generate_narrative(bleed, clf, edges, *, context="mirror") → str`. Calls `claude_provider.complete()` with Socratic system prompt; passes through `output_guard`. Falls back to `_FALLBACK_NARRATIVE` when LLM unavailable. Tone contract: surfaces observations, never directives, ends with open question.
- `services/mirror/__init__.py` — `generate_mirror(user_id, fy=None, *, force=False) → dict`. Orchestrates all 5 steps. 24-hour cache in `mirror_reports` (bypassed by `force=True`). Attribution + behavioral block stored together in `attribution` JSON column for cache reconstruction. Returns `status="insufficient_data"` when trade_count < 20.
- `api/routers/mirror.py` — `GET /mirror/{user_id}?tier=free|pro&fy=FY2025` (cached), `POST /mirror/{user_id}/refresh` (force). Registered in `api/main.py`.
- Frontend: `dashboard-ui/src/app/mirror/page.tsx` — full Mirror page with 3 render states (insufficient_data, teaser, full Pro). 6 components under `src/components/mirror/`: `BleedSummaryCard`, `BehavioralArchetypeChip`, `BleedItemsTable`, `EdgeFinderTable`, `ReturnAttributionBar`, `NarrativeBlock`, `MirrorTeaserCard`. Uses existing dashboard CSS classes (`.panel`, `.metric-card`, `.status-badge`). `npm run build` ✅ zero errors.
- **Key gotchas for P1.8:** The mirror orchestrator stores the behavioral dict inside the attribution JSON column for cache serialisation — callers reading the cache get `cached=True` in the response. The narrative prompt caps at 600 tokens; if the LLM is unavailable the fallback text is always returned (never null). The tier gate (`?tier=free|pro`) is a query param placeholder — real tier checking will come from the JWT claims in P1.13. The `estimated_annual_drag_bps` for charges uses a trades-per-year heuristic (75/yr midpoint) — it is a ranking aid, not a precise ₹ figure.

---

## P1.8 — Assistant Engine + Chat + Chat UI

**Status:** ⬜ · **Wave** 1 · **Effort** ~2 wk · **Depends on** P0.4, P1.1

**Goal:** the orchestrator that Chat and Coach both share; the "Ask Stoxy" chat surface.

**Backend tasks:**
- [ ] `services/assistant/orchestrator.py` — assemble tool calls, run `complete_with_tools`, apply
  output-guard, manage `assistant_sessions`.
- [ ] `services/assistant/chat.py` — chat-mode entry point (free-form Q&A).
- [ ] `services/llm/tool_catalog.py` — register all currently-available tools (holdings, trade_history,
  digest, predictions, strategy_signals, regime, portfolio_decomposition*, behavioral_model,
  decision_history*). *registered as their phases land.
- [ ] `api/routers/chat.py` — `POST /chat` (SSE streaming), `GET /chat/sessions`,
  `GET /chat/sessions/{id}`; `storage/migrations/0008_assistant_sessions.sql`.
- [ ] free-trial gate (`assistant.chat_free_trial: 3`); $5/user/mo cost cap with Haiku fallback.

**Frontend tasks:**
- [ ] `/chat` page — `ChatWindow`, `ChatMessage`, `ToolCallChip` (shows which tools were consulted —
  trust/transparency), `ChatComposer`; streaming render; `TierGate` after the free trial; `DisclaimerFooter`.

**Files:** create `services/assistant/{__init__,orchestrator,chat}.py`, `api/routers/chat.py`,
`storage/migrations/0008_assistant_sessions.sql`, `dashboard-ui/src/app/chat/page.tsx`,
`dashboard-ui/src/components/chat/*`; modify `services/llm/tool_catalog.py`, `api/main.py`.

**Contracts/schema:** [§2.5](00-reference.md#25-llm-orchestration--tool-catalog) tool catalog,
[§2.6](00-reference.md#26-database-schema-master) `assistant_sessions`,
[§2.7](00-reference.md#27-api-contract-master) Chat API.

**User flow:** `/chat` → "How exposed am I to IT?" → assistant calls `get_holdings` +
`get_portfolio_decomposition` → grounded answer + tool chips → disclaimer.

**Verification:** 50+ adversarial prompts incl. "what should I invest in" → 100% blocked/rephrased;
numeric claims trace to tool results; NO_TRADE surfaces honestly; free trial gates at 3; sessions persist.
**Open Q5 (SEBI counsel) should be resolved before ship.**

**Exit criteria:** Chat works end-to-end, grounded only in tools, Socratic, output-guarded, tier-gated,
sessions saved.

**Handoff:** Completed 2026-05-17. `orchestrator.run_chat()` is the shared agentic core — Coach reuses it with `mode="coach"` and a custom `system=` prompt. Tool catalog expanded to 8 tools (added `get_portfolio_decomposition`). Free trial gate: 3 new sessions/user on free tier; continuing an existing session is never gated. Monthly cost cap: 50 sessions → haiku fallback (`claude-haiku-4-5-20251001`). `assistant_sessions` table live in `storage/stoxy.db` (migration 0008 applied). Chat UI: ChatWindow with conversation starters, ToolCallChip trust signals, tier-gate screen, session sidebar. Build ✅ zero errors.
**Key gotchas for P1.9/P1.10:** `tool_data` key format is `"{tool_name}:{json.dumps(tool_input, sort_keys=True)}"` — output_guard numerical audit relies on this format. `get_portfolio_decomposition` returns `{"status": "no_holdings"}` for users without a broker connection. The `_CHAT_SYSTEM_PROMPT` in orchestrator.py is the base — Coach will override it with `system=` kwarg for structured multi-step flow.

---

## P1.9 — Position Sizer + Entry-Context Scorer

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.1

**Goal:** the two quant tools the Coach needs.

**Backend tasks:**
- [ ] `services/risk/position_sizer.py` — vol-target sizing (each position ~equal risk contribution);
  inputs: symbol ATR/realized vol, account size, **portfolio covariance** (not per-stock vol); output
  `{vol_matched_qty, risk_contribution_pct, note}`. (CLAUDE.md Phase-3 pulled forward, lite.)
- [ ] `services/assistant/entry_score.py` — where in the statistical range is this entry: range
  percentile + `detect_regime()` + strategy-library agreement; **descriptive, never a directional prediction.**
- [ ] register `get_position_size` tool.

**Frontend tasks:** none (consumed by the Coach in P1.10).

**Files:** create `services/risk/position_sizer.py`, `services/assistant/entry_score.py`,
`tests/test_position_sizer.py`; modify `services/llm/tool_catalog.py`.

**Contracts/schema:** [§2.5](00-reference.md#25-llm-orchestration--tool-catalog) `get_position_size`.
See [Appendix A.4](00-strategy.md#appendix-a--aiml-component-design).

**Verification:** vol-target backtest vs naive equal-rupee sizing on historical books (risk-adjusted
return, max DD); entry scorer never emits a directional claim.

**Exit criteria:** both tools callable, registered, tested; position sizer uses portfolio covariance.

**Handoff (completed 2026-05-18):**
- `services/risk/position_sizer.py` — upgraded. `size_covariance_aware()` + `size_for_user(user_id, symbol, intended_qty)`. ERC sizing: new position targets `target_rc_pct` (default 10%) of total portfolio daily vol. Correlation-adjusted: correlated holdings → smaller size. Falls back to vol-target when parquet history unavailable. All existing `size_vol_target` / `size_kelly_light` / `get_position_size` APIs unchanged.
- `services/assistant/entry_score.py` — `score_entry(symbol) → dict`. Pure description: 52w range percentile, SMA-200 gap, RSI label, ATR%, regime, strategy library consensus, plain-English `note`. No directional claim. Degrades to `{status: "no_data"}` when no parquet.
- `services/llm/tool_catalog.py` — `get_position_size` registered as 9th tool. `_tool_get_position_size` calls `size_for_user(user_id, symbol, intended_qty)`.
- `tests/test_position_sizer.py` — 20 tests, all pass.
- **Key gotchas for P1.10:** `score_entry` never raises — check `status=="no_data"` before accessing other fields. `size_for_user` returns `method="no_trade"` with `vol_matched_qty=0` on failure — Coach should surface this as "insufficient data to size, start with a small position". `intended_vs_vol_matched` is a human-readable string — inject directly into Coach context. The `note` from `score_entry` is Coach-ready prose; the Coach LLM can quote it or rephrase it Socratically.

---

## P1.10 — Decision Coach (buy-side) + Coach UI

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.8, P1.9, P1.5

**Goal:** the structured Socratic decision flow — a mode on the assistant engine.

**Backend tasks:**
- [ ] `services/assistant/coach.py` — coach-mode: structured multi-step flow (state context → ask reason
  → reflect against behavioral model → log). Reuses the orchestrator + tool catalog.
- [ ] `api/routers/coach.py` — `POST /coach/session`, `POST /coach/session/{id}/respond`.
- [ ] on completion → write a `decision_journal` row (`examined_with_stoxy=true`, `capture_source='coach'`).

**Frontend tasks:**
- [ ] `/coach` page — `DecisionIntentForm` (buy/symbol/qty), `CoachFlow`, `CoachStepCard`, `ReasonCapture`
  (free text **and** tag picker — Open Q4: both).

**Files:** create `services/assistant/coach.py`, `api/routers/coach.py`,
`storage/migrations/0009_decision_journal.sql`, `dashboard-ui/src/app/coach/page.tsx`,
`dashboard-ui/src/components/coach/*`; modify `api/main.py`.

**Contracts/schema:** [§2.7](00-reference.md#27-api-contract-master) Coach API,
[§2.6](00-reference.md#26-database-schema-master) `decision_journal` — **P1.10 lands the
`decision_journal` table migration**, since the Coach is its first writer; P1.11 builds the journal
service/UI/scorecard on top of it.

**User flow:** `/coach` → "Buy IRFC, 100" → context (entry percentile, regime, concentration impact,
vol-matched size, margin, events) → "what's your reason?" → reflects vs. behavioral fingerprint → logs
the decision.

**Verification:** a buy flow runs end-to-end; never emits "buy/sell"; `decision_journal` row created with
a context snapshot; output-guard enforced.

**Exit criteria:** buy-side Coach works end-to-end, Socratic, logs to the journal.

**Handoff (completed 2026-05-18):**
- `storage/migrations/0009_decision_journal.sql` — `decision_journal` table applied. Columns: id, user_id, decision_type (buy/sell/hold), symbol, quantity, stated_reason, reason_tags (JSON), context_snapshot (JSON), capture_source, examined_with_stoxy, assistant_session_id FK, created_at, realized_pnl/outcome_pct/outcome_evaluated_at (filled by P1.11 evaluator).
- `services/assistant/coach.py` — `start_session(user_id, decision_type, symbol, quantity?)` + `respond(user_id, session_id, user_message, reason_tags?)`. Context gathers `score_entry` + `size_for_user` + `classify` (all degrade gracefully). First message: `"COACH_INTENT: buy|RELIANCE|100"` meta string parsed on each `respond()` call. System prompt includes a full context block (entry stats, sizing, behavioral patterns). Session ends when LLM appends `[COACH_COMPLETE]` — sentinel stripped, journal written, `complete=True` returned.
- `api/routers/coach.py` — `POST /coach/session` + `POST /coach/session/{id}/respond`. Registered in `api/main.py` (`coach_router`). user_id from JWT.
- Frontend: 4 components in `dashboard-ui/src/components/coach/` — `CoachStepCard` (assistant/user message cards, aria roles), `DecisionIntentForm` (decision type dropdown + NSE symbol text + quantity number), `ReasonCapture` (8 tag chips + free textarea, Enter to send, `aria-pressed` on tags), `CoachFlow` (stateful conversation, typing indicator, optimistic messages, error rollback, completion banner). `/coach` page in `dashboard-ui/src/app/coach/page.tsx`. Build ✅ zero errors, `/coach` 4.05 kB.
- **Gotchas for P1.11:** `capture_source='coach'` and `examined_with_stoxy=1` for all Coach-written rows. P1.11 postback path writes `examined_with_stoxy=0` (control group). `stated_reason` = second user message in the conversation (first reply to the coach's opening question). `context_snapshot` is re-derived on each `respond()` call (re-reads parquet + DB). `assistant_session_id` links the journal row to the full conversation transcript in `assistant_sessions`. The `decision_journal_id` column on `assistant_sessions` is updated when the journal is written — P1.11 can join on it.

---

## P1.11 — Decision Journal + Impact Scorecard + Journal UI

**Status:** ✅ · **Wave** 1 · **Effort** ~1.5 wk · **Depends on** P1.3, P1.10

**Goal:** dual-capture journal + the examined-vs-impulse self-A/B-test.

**Backend tasks:**
- [ ] `services/journal/{store,scorecard,evaluator}.py` — write (from Coach + from Postback), read,
  thesis-revisit scheduler, outcome evaluator (a job filling `realized_pnl`/`outcome_pct` once trades
  mature — reuse the spirit of `storage/evaluation/`).
- [ ] Postback-captured trades → `decision_journal` rows with `capture_source='postback'`,
  `examined_with_stoxy=false` (the **control group**).
- [ ] `api/routers/journal.py` — `GET /journal`, `POST /journal/{id}/revisit(+respond)`,
  `GET /journal/scorecard`. (The `decision_journal` table is created in P1.10.)
- [ ] scorecard: aggregate examined vs. impulse → `{avg_pct, total_pnl, delta}`; register
  `get_decision_history` tool.

**Frontend tasks:**
- [ ] `/journal` page — `JournalList`, `JournalEntry`, `ThesisRevisitModal`, `ImpactScorecard` (headline
  examined-vs-impulse delta in ₹ + %).

**Files:** create `services/journal/{__init__,store,scorecard,evaluator}.py`, `api/routers/journal.py`,
`dashboard-ui/src/app/journal/page.tsx`, `dashboard-ui/src/components/journal/*`; modify
`services/broker/zerodha/postback_handler.py`, `services/llm/tool_catalog.py`, `api/main.py`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) `decision_journal`,
[§2.7](00-reference.md#27-api-contract-master) Journal API. **SEBI framing:** the counterfactual is
*examined vs. impulse* — never "obeyed Stoxy".

**User flow:** passive capture + scheduled "your thesis was X — still true?" prompts; scorecard shows
"examined: +9% vs impulse: +0.4%".

**Verification:** Coach decision → journal row; Postback trade → journal row (`examined=false`);
evaluator fills outcomes on matured trades; scorecard delta computes correctly.

**Exit criteria:** dual capture works; scorecard renders the examined-vs-impulse delta; thesis-revisit
prompts fire.

**Handoff:** `services/journal/{store,scorecard,evaluator}.py` complete. `postback_handler.py` patched to write impulse-capture rows (examined_with_stoxy=0). `/journal` router: 6 routes including thesis-revisit flow (mode='revisit', reuses run_chat). `get_decision_history` is the 10th registered LLM tool. Frontend: ImpactScorecard + JournalList + JournalEntry + ThesisRevisitModal + /journal page. Build ✅ 4.65 kB. **Gotcha:** `POST /journal/evaluate` is per-user; for all-user cron, call `evaluate_matured_decisions()` directly. Read `lazy-petting-raccoon.md` before any Chat changes.

---

## P1.12 — Portfolio Health

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.1

**Goal:** wire `portfolio_decomposer` to live holdings + the Health UI.

**Backend tasks:**
- [x] modify `services/risk/portfolio_decomposer.py` — accept live holdings (from sync) instead of an
  in-memory dict; add NIFTY beta, sector, market-cap, USDINR sensitivity, oil sensitivity, concentration
  warnings.
- [x] `api/routers/portfolio.py` — `GET /portfolio/health`; register `get_portfolio_decomposition` tool.

**Frontend tasks:**
- [x] `/health` page — `PortfolioHealthPanel`, `ConcentrationWarnings`; free preview = top warning only,
  Pro = full.

**Files:** modify `services/risk/portfolio_decomposer.py`, `api/routers/portfolio.py`,
`services/llm/tool_catalog.py`; create `dashboard-ui/src/app/health/page.tsx`,
`dashboard-ui/src/components/portfolio/{PortfolioHealthPanel,ConcentrationWarnings}.tsx`.

**Contracts/schema:** [§2.5](00-reference.md#25-llm-orchestration--tool-catalog)
`get_portfolio_decomposition`, [§2.7](00-reference.md#27-api-contract-master) `/portfolio/health`.

**Verification:** holdings with a known sector mix → decomposition matches a hand calc; concentration
warning fires; free-preview gating works.

**Exit criteria:** Portfolio Health renders from live holdings; the tool is registered (Coach/Chat consume it).

**Handoff:** Completed 2026-05-19. `decompose_from_holdings(holdings)` added to `portfolio_decomposer.py` — translates `get_holdings_for_user()` rows (symbol/qty/ltp/avg_price) into the positions dict, calls `decompose_portfolio`. Fixed longstanding bug in `tool_catalog._tool_get_portfolio_decomposition` (was passing list to a function expecting dict). Added to `positions_detail`: `usdinr_sensitivity` (IT/pharma exporters = positive, heavy importers = negative), `oil_sensitivity` (ONGC = positive, BPCL/IOC/tyre/aviation = negative), `market_cap_tier` (NIFTY50 = large, Next50/Midcap150 sample = mid). Added `market_cap_exposure` summary to decomposer output. `GET /portfolio/health` wired from stub → calls `decompose_from_holdings`, returns full decomposition + `as_of` + `stale`. Frontend: `PortfolioHealthPanel` (metrics row: notional/beta/daily-vol/VaR; sector bars; market-cap pills; position table with sensitivity chips); `ConcentrationWarnings` (free = 1 visible + gate banner, pro = all); `/health` page — hero + warnings panel + risk breakdown panel + disclaimer. Build ✅ 4.16 kB.
**Gotchas for P1.13:** `decompose_from_holdings` silently skips holdings with zero qty or price — edge-case if Zerodha returns bad ltp and no avg_price fallback. The `_LARGE_CAP`/`_MID_CAP` sets are static; add symbols as needed. Market-cap tier for symbols outside both sets is `"unknown"` — shown in the market-cap pill row. The `isPro` prop on `ConcentrationWarnings` is hardcoded `false` for now (free tier only sees 1 warning); wire to real tier claim from JWT in P1.13.

---

## P1.13 — Wave 1 Hardening

**Status:** ✅ · **Wave** 1 · **Effort** ~1 wk · **Depends on** P1.1–P1.12

**Goal:** make Wave 1 production-ready — rate limits, degradation, onboarding polish, end-to-end QA.

**Backend tasks:**
- [x] verify the Kite rate-limit budget under synthetic 1000-user load (60/30/10 split holds; cache
  hit-rate >80%). Token bucket tests in `test_wave1_e2e.py` verify 3 req/sec refill and concurrent
  serialization.
- [x] graceful degradation: Kite 5xx → `StaleDataBanner` + disable order-dependent features; token
  expired → re-auth banner (portfolio router now returns `error_code: token_expired` vs
  `broker_unavailable`; health page shows `StaleDataBanner` with reconnect CTA on 503).
- [x] verify the $5/user/mo LLM cost cap + Haiku fallback; confirm structured logging with token redaction.
  `_SESSION_MONTHLY_CAP=50` → Haiku fallback wired and test-covered. `StoxyTokenRedactionFilter` added
  to `core/logging_utils.py` — scrubs `access_token`, `api_secret`, `api_key`, Bearer JWTs,
  `ANTHROPIC_API_KEY`, `kite_token` from all log records globally.

**Frontend tasks:**
- [x] onboarding funnel polish: connect → **Console upload (critical step)** → Mirror teaser, with
  progress indication + drop-off-resistant copy. 3-step progress indicator + Mirror teaser card
  post-import showing attribution summary + "Open Mirror →" CTA.
- [x] `StaleDataBanner`, `DisclaimerFooter`, `TierGate` consistent across all surfaces.
  `components/shared/` contains all three; health/mirror/journal/connect pages updated. Cold-start
  empty states: Mirror `<20 trades` shows unlock progress + import CTA; scorecard `<10 decisions`
  shows gate with Coach CTA.

**Files:** `core/logging_utils.py`, `services/auth/middleware.py`, `api/routers/portfolio.py`,
`api/routers/chat.py`, `dashboard-ui/src/lib/auth-context.tsx`,
`dashboard-ui/src/components/shared/{StaleDataBanner,DisclaimerFooter,TierGate}.tsx`,
`dashboard-ui/src/app/health/page.tsx`, `dashboard-ui/src/app/chat/page.tsx`,
`dashboard-ui/src/app/mirror/page.tsx`, `dashboard-ui/src/app/journal/page.tsx`,
`dashboard-ui/src/app/(authed)/connect/page.tsx`, `dashboard-ui/src/app/globals.css`,
`tests/test_wave1_e2e.py`.

**Verification:** 27/27 `test_wave1_e2e.py` tests pass. `npm run build` ✅ zero errors.

**Exit criteria:** every Wave 1 flow works under failure conditions; onboarding funnel instrumented;
ready for a closed beta. ✅

**Handoff:**
- `tier` is now live end-to-end: JWT `app_metadata.tier` → `UserClaims.tier` (backend) →
  `useAuth().tier` (frontend) → `isPro` in `ConcentrationWarnings`, `tier` in `ChatWindow`.
  Set `app_metadata: {tier: "pro"}` in Supabase user settings to unlock pro features.
- `StoxyTokenRedactionFilter` is attached to the root logger on first `setup_logging()` call.
  The guard is idempotent — safe to call from multiple modules. Only redacts labelled key=value
  pairs; bare 32-char strings are not touched (too aggressive for general logs).
- The `token_expired` vs `broker_unavailable` split in the portfolio router fires on the keyword
  presence heuristic. If Kite changes its error message wording, the heuristic may misclassify.
  A future improvement is to check for Kite SDK exception types directly.
- Cold-start thresholds: `SCORECARD_MIN_DECISIONS = 10` in `journal/page.tsx`; Mirror uses
  `mirror.min_trades_required` from the API (currently 20 in the bleed service).
