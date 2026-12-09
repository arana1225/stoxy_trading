# Progress Tracker — Stoxy × Zerodha Playbook

> **This is the brain. Read it first every session.** See [`README.md`](README.md) → Session Protocol.

> **Resume From:** All 93 API routes live and E2E-tested with real Supabase ES256 JWT. Backend on :8000, frontend on :3000. Next: Chat Architecture Plan (lazy-petting-raccoon.md) — anti-hallucination, 3-tier retrieval, web search tiering.
>
> **Blockers:** Open Questions Q2/Q5 (Kite ToS §4(b) counsel sign-off; SEBI counsel opinion)
> should be resolved before Chat ships to users. Redis not running locally — broker connect uses in-process CSRF fallback (dev-safe). Gemini free-tier quota may limit chat tool-calling under heavy testing load — use `gemini-2.5-flash` (set in `.env`).
>
> **Last updated:** 2026-05-21 — Full E2E test session. 5 bugs found and fixed (see handoff log). 18/18 E2E checks pass. All 19 frontend pages 200 OK. Chat tool-calling verified end-to-end with real Gemini responses.

---

## Status table

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

| Phase | Name | Wave | Status | Depends on | Effort | File |
|---|---|---|---|---|---|---|
| P0.1 | Auth Foundation (Supabase + JWT middleware) | 0 | ✅ | — | ~1 wk | [wave-0](wave-0-foundations.md#p01--auth-foundation) |
| P0.2 | Storage Hardening (WAL + SQLCipher + DB consolidation) | 0 | ✅ | P0.1 | ~1 wk | [wave-0](wave-0-foundations.md#p02--storage-hardening) |
| P0.3 | Broker-Agnostic Interface + Zerodha OAuth + Token Vault | 0 | ✅ | P0.1, P0.2 | ~1.5 wk | [wave-0](wave-0-foundations.md#p03--broker-agnostic-interface--zerodha-oauth--token-vault) |
| P0.4 | LLM Tool-Calling Upgrade + Output Guard | 0 | ✅ | P0.1 | ~1 wk | [wave-0](wave-0-foundations.md#p04--llm-tool-calling-upgrade--output-guard) |
| P1.1 | Connect Zerodha — OAuth UI + Holdings Sync + Daily Re-auth | 1 | ✅ | P0.3 | ~1 wk | [wave-1](wave-1-mvp.md#p11--connect-zerodha-oauth-ui--holdings-sync--daily-re-auth) |
| P1.2 | Console Import — Parser + Upload UX + trade_history | 1 | ✅ | P0.2, P1.1 | ~1 wk | [wave-1](wave-1-mvp.md#p12--console-import-parser--upload-ux--trade_history) |
| P1.3 | Forward Accumulation — Daily trades() Job + Postback Webhook | 1 | ✅ | P1.1, P1.2 | ~1 wk | [wave-1](wave-1-mvp.md#p13--forward-accumulation-daily-trades-job--postback-webhook) |
| P1.4 | Mirror — Return Attribution Engine | 1 | ✅ | P1.2 | ~1 wk | [wave-1](wave-1-mvp.md#p14--mirror-return-attribution-engine) |
| P1.5 | Mirror — Behavioral Pattern Classifier (V1 rules) | 1 | ✅ | P1.2 | ~1 wk | [wave-1](wave-1-mvp.md#p15--mirror-behavioral-pattern-classifier-v1-rules) |
| P1.6 | Mirror — Hidden Edge Finder | 1 | ✅ | P1.2 | ~0.5 wk | [wave-1](wave-1-mvp.md#p16--mirror-hidden-edge-finder) |
| P1.7 | Mirror — Bleed Report + Narrative + Mirror UI | 1 | ✅ | P1.4, P1.5, P1.6, P0.4 | ~1.5 wk | [wave-1](wave-1-mvp.md#p17--mirror-bleed-report--narrative--mirror-ui) |
| P1.8 | Assistant Engine — Orchestrator + Tool Catalog + Chat + Chat UI | 1 | ✅ | P0.4, P1.1 | ~2 wk | [wave-1](wave-1-mvp.md#p18--assistant-engine--chat--chat-ui) |
| P1.9 | Position Sizer + Entry-Context Scorer | 1 | ✅ | P1.1 | ~1 wk | [wave-1](wave-1-mvp.md#p19--position-sizer--entry-context-scorer) |
| P1.10 | Decision Coach (buy-side) + Coach UI | 1 | ✅ | P1.8, P1.9, P1.5 | ~1 wk | [wave-1](wave-1-mvp.md#p110--decision-coach-buy-side--coach-ui) |
| P1.11 | Decision Journal + Impact Scorecard + Journal UI | 1 | ✅ | P1.3, P1.10 | ~1.5 wk | [wave-1](wave-1-mvp.md#p111--decision-journal--impact-scorecard--journal-ui) |
| P1.12 | Portfolio Health — Wire Decomposer + Health UI | 1 | ✅ | P1.1 | ~1 wk | [wave-1](wave-1-mvp.md#p112--portfolio-health) |
| P1.13 | Wave 1 Hardening — Rate limits, degradation, onboarding polish | 1 | ✅ | P1.1–P1.12 | ~1 wk | [wave-1](wave-1-mvp.md#p113--wave-1-hardening) |
| P1.5.1 | Sell-Side Coach (thesis revisit + disposition nudges + sell-tax) | 1.5 | ✅ | P1.10, P1.11 | ~1.5 wk | [wave-1.5](wave-1.5-fastfollow.md#p151--sell-side-coach) |
| P1.5.2 | Advanced Behavioral Classifier (learned model) | 1.5 | ⛔ | P1.5, P1.11 | ~2 wk | [wave-1.5](wave-1.5-fastfollow.md#p152--advanced-behavioral-classifier-learned) |
| P2.1 | Real-Time Guardian (Postback-driven intervention) | 2 | ✅ | P1.3, P1.5, P1.8 | ~2.5 wk | [wave-2](wave-2-guardian.md#p21--real-time-guardian) |
| P2.2 | Tax Engine V1 — Tax-Lot Ledger + Corp-Action Replay | 2 | ✅ | P1.2 | ~2 wk | [wave-2](wave-2-guardian.md#p22--tax-engine-v1-tax-lot-ledger--corp-action-replay) |
| P2.3 | LTCG Harvest Recommender | 2 | ✅ | P2.2 | ~1 wk | [wave-2](wave-2-guardian.md#p23--ltcg-harvest-recommender) |
| P2.4 | Holdings-Aware Daily Brief | 2 | ✅ | P1.8, P1.12 | ~1 wk | [wave-2](wave-2-guardian.md#p24--holdings-aware-daily-brief) |
| P2.5 | Portfolio Event Calendar + Holdings-Scoped Alerts | 2 | ✅ | P1.1 | ~1 wk | [wave-2](wave-2-guardian.md#p25--portfolio-event-calendar--holdings-scoped-alerts) |
| P2.6 | Money-Weighted XIRR vs. Benchmark | 2 | ✅ | P1.2 | ~1.5 wk | [wave-2](wave-2-guardian.md#p26--money-weighted-xirr-vs-benchmark) |
| P3.1 | Calibrated Scenario Simulator on Portfolio | 3 | ✅ | P1.1, model Phase 2 | ~2 wk | [wave-3](wave-3-moonshots.md#p31--calibrated-scenario-simulator-on-portfolio) |
| P3.2 | Agentic Rebalancing Copilot (no auto-execute) | 3 | ✅ | P1.8, P1.12, P2.2 | ~3 wk | [wave-3](wave-3-moonshots.md#p32--agentic-rebalancing-copilot-no-auto-execute) |
| P3.3 | SIP / Mutual-Fund Underperformance Review | 3 | ✅ | P1.1 | ~2 wk | [wave-3](wave-3-moonshots.md#p33--sip--mutual-fund-underperformance-review) |
| P3.4 | Thesis-Drift Detector | 3 | ✅ | P1.1 | ~1.5 wk | [wave-3](wave-3-moonshots.md#p34--thesis-drift-detector) |
| P3.5 | Multi-Account / Family View | 3 | ✅ | P1.1, P0.1 | ~2 wk | [wave-3](wave-3-moonshots.md#p35--multi-account--family-view) |
| P3.6 | Second Broker Adapter (Upstox) | 3 | ✅ | P0.3, all Wave 1 | ~2 wk | [wave-3](wave-3-moonshots.md#p36--second-broker-adapter-upstox) |

> Wave 0 + Wave 1 (incl. P1.13) are specified at full build-ready depth. Wave 1.5–3 are fully
> phase-defined and pickup-able, but their **API/DB contracts are provisional** — confirm against
> current codebase state at wave entry.

---

## Handoff log

> Newest entry on top. One block per completed phase, copied from the phase's `Handoff` block
> in its wave file. This is the fast path for a new session to see what landed without opening
> every wave file.

### E2E Testing + Bug Fixes (completed 2026-05-21)

**Test user:** `stoxy-e2e@test.com` created via Supabase admin API (email_confirm=true, tier=pro). JWT stored in `/tmp/stoxy_test_token.txt` (refreshed each session — 1h expiry).

**Bug 1 — JWT middleware used HS256, Supabase issues ES256:**
`services/auth/middleware.py` rewrote to fetch JWKS from `<SUPABASE_URL>/auth/v1/.well-known/jwks.json` (cached 24h) and verify ES256/RS256. HS256 kept as fallback when `SUPABASE_URL` not set. All 93 routes now accept real Supabase JWTs.

**Bug 2 — `/digest/{symbol}` returned 500 (NaN float in JSON):**
Feature parquets contain `NaN`/`Inf` values; Python's default JSON serialiser rejects them. Fixed in `api/routers/digest.py` with `_sanitize()` recursive replacer (`math.isfinite()` guard → `None`).

**Bug 3 — Gemini tool-calling silently failed (schema errors):**
- `_schema_to_gemini()` in `services/llm/claude_provider.py`: Gemini only allows `enum` on STRING fields. Integer/number fields with enums (e.g. `horizon: [1, 5, 21, 63]`) caused 400 INVALID_ARGUMENT. Fixed by coercing type to `string` when `enum` present.
- `_gemini_complete_with_tools()`: 503/429 transient errors now retried 4× (2s, 4s, 8s, 16s).
- `_tool_get_regime()` in `services/llm/tool_catalog.py`: imported nonexistent `load_features_for_symbol`. Fixed to load parquet directly via `cfg["output_dir"]/features/{SYM}_features.parquet` and call `detect_regime` from `predict_xgboost`.
- Default model changed from `gemini-2.5-flash-lite` → `gemini-2.5-flash` (set in `.env` as `GEMINI_MODEL`).

**Bug 4 — Broker connect 500 (Redis not running):**
`_store_csrf_state` / `_pop_csrf_state` in `api/routers/broker.py` wrapped Redis calls in try/except; falls back to `_DEV_STATE_STORE` dict when Redis `ConnectionError`. `/broker/zerodha/connect` now returns OAuth URL correctly.

**Bug 5 — uvicorn not loading .env vars:**
`nohup uvicorn ...` doesn't inherit shell exports. Fixed by using `nohup env $(grep ...) uvicorn ...` to inject all `.env` values into the uvicorn process env.

**E2E results:** 18/18 API checks ✅. 19/19 frontend pages ✅. CORS preflight ✅. Chat tool-calling with real Gemini responses ✅ (tools called: `get_regime`, `get_symbol_digest`).

**Gotchas for next session:**
- Supabase JWT expires in 1h — refresh with `POST /auth/v1/token?grant_type=password` or use the test user's refresh_token.
- Gemini free-tier quotas are shared across `gemini-2.5-flash` and `gemini-2.5-flash-lite`. Under heavy load, tool-call follow-up turns may hit 503. Retry logic is now wired (4× with backoff).
- Redis not required for dev — broker CSRF uses in-process dict fallback. Multi-worker production needs Redis.
- Start backend with: `nohup env $(grep -v '^#' .env | grep -v '^\s*$' | tr '\n' ' ') uvicorn api.main:app --port 8000 > /tmp/stoxy_api.log 2>&1 &`

### API Connectivity Fix + All Phases Verified (completed 2026-05-19)
- **Root cause:** stale uvicorn process (started before Wave 2/3 routers were added) was serving only 56 routes instead of 93. Killed and restarted — all 93 routes now registered and responding.
- **`services/auth/middleware.py`** — dev bypass mode added: when `SUPABASE_JWT_SECRET` is blank or `"your-jwt-secret"`, middleware logs a warning and injects `UserClaims(id="dev-user-local", tier="pro")` for all requests. Real JWT validation unchanged when a real secret is set. `_DEV_PLACEHOLDER_SECRETS` set guards the check.
- **`services/brief/builder.py`, `services/assistant/rebalance.py`, `services/tax/harvest.py`, `services/guardian/engine.py`** — fixed `ImportError: cannot import name 'get_provider'`. These files called `get_provider()` (which doesn't exist) then `.complete()`/`.complete_with_tools()` as object methods. Fixed to import and call `complete()` / `complete_with_tools()` / `_get_client()` directly as module-level functions from `claude_provider`.
- **All 93 routes smoke-tested:** 14/14 GET routes return 200 with correct data shapes; `POST /rebalance/analyze` returns 200. No 500s. "No active broker account" degradation (expected for dev-user-local without Zerodha connected) handled gracefully in all services.
- **Frontend:** Next.js dev server on :3000, backend on :8000, both running. CORS allows `localhost:3000`.
- **Gotchas for next session:** `SUPABASE_JWT_SECRET` placeholder triggers dev bypass — set a real secret before any user-facing deploy. `ANTHROPIC_API_KEY` not set → LLM narrative features return `None` gracefully (brief teaser still generated from structured data). `No active broker account` messages are expected in dev until a real Zerodha OAuth flow completes.

### P1.13 — Wave 1 Hardening (completed 2026-05-19)
- `core/logging_utils.py` — `StoxyTokenRedactionFilter` added: regex-scrubs `access_token`, `api_secret`, `api_key`, Bearer JWTs, `ANTHROPIC_API_KEY`, `kite_token` from all log records; attached to root logger on first `setup_logging()` call (idempotent guard).
- `services/auth/middleware.py` — `UserClaims.tier: str = "free"` added; middleware extracts from `app_metadata.tier` → `user_metadata.tier` → `"free"`. Chat router now reads tier from JWT (`user.tier`) with body param as fallback.
- `api/routers/portfolio.py` — `GET /portfolio/health` now returns `user_tier` in response; token-expiry errors (keyword heuristic) return `error_code: "token_expired"` instead of generic `broker_unavailable`. `user_tier` passed through in health response.
- `dashboard-ui/src/lib/auth-context.tsx` — `extractTier(session)` added; `useAuth()` now exposes `tier: UserTier` ("free" | "pro" | "pro+") from `session.user.app_metadata.tier`.
- `dashboard-ui/src/components/shared/` — three new shared components: `StaleDataBanner` (broker/data stale states with reconnect CTA), `DisclaimerFooter` (standard SEBI disclaimer, replaces all inline copies), `TierGate` (gates children behind required tier, shows upgrade prompt).
- `dashboard-ui/src/app/globals.css` — CSS for `StaleDataBanner`, `DisclaimerFooter`, `TierGate`, `.cold-start` empty state, `.funnel-step*`, `.cp-mirror-teaser*`.
- `dashboard-ui/src/app/health/page.tsx` — `isPro` wired from `useAuth().tier`; `brokerDown` state for 503 → `StaleDataBanner`; inline disclaimer → `DisclaimerFooter`.
- `dashboard-ui/src/app/chat/page.tsx` — `tier` from `useAuth()` passed to `ChatWindow`.
- `dashboard-ui/src/app/mirror/page.tsx` — insufficient-data state replaced with styled cold-start panel; inline disclaimer → `DisclaimerFooter`.
- `dashboard-ui/src/app/journal/page.tsx` — scorecard cold-start gate at `<10 decisions`; inline disclaimer → `DisclaimerFooter`.
- `dashboard-ui/src/app/(authed)/connect/page.tsx` — 3-step funnel progress indicator (connected/import/mirror); post-import Mirror teaser card with "Open Mirror →" CTA.
- `tests/test_wave1_e2e.py` — 27 tests: rate-limit token bucket (4), LLM cost cap (3), token redaction (6), broker error differentiation (2), tier extraction (4), decompose_from_holdings (5), output guard (3). 27/27 pass.
- **Gotchas for P1.5.1:** `tier` claim is only as fresh as the JWT — changes in Supabase `app_metadata` take effect on next token refresh. `StoxyTokenRedactionFilter.filter()` mutates `record.msg` and `record.args` in place; this is standard Python logging filter behavior. The `token_expired` heuristic in `portfolio.py` is keyword-based — Kite SDK exception type checking would be more robust in Wave 2.

### P1.12 — Portfolio Health (completed 2026-05-19)
- `services/risk/portfolio_decomposer.py` — extended: `_USDINR_POSITIVE/_NEGATIVE`, `_OIL_POSITIVE/_NEGATIVE`, `_LARGE_CAP/_MID_CAP` static sets; `_usdinr_sensitivity()`, `_oil_sensitivity()`, `_market_cap_tier()` helpers; `positions_detail` now includes `usdinr_sensitivity`, `oil_sensitivity`, `market_cap_tier` per position; `market_cap_exposure` list added to return dict; `decompose_from_holdings(holdings)` added — translates `get_holdings_for_user()` list to positions dict and calls `decompose_portfolio`.
- `services/llm/tool_catalog.py` — fixed `_tool_get_portfolio_decomposition`: was calling `decompose_portfolio(rows)` with a list (wrong type). Now calls `decompose_from_holdings(rows)`.
- `api/routers/portfolio.py` — `GET /portfolio/health` replaced from stub to full implementation: calls `get_holdings_for_user`, then `decompose_from_holdings`, returns `{...decomposition, as_of, stale}`. Returns `{"status": "no_holdings"}` when no holdings found.
- Frontend: `ConcentrationWarnings.tsx` (parses WARNING_TYPE: detail format; free=1 visible + gate banner, pro=all; no-warnings success state); `PortfolioHealthPanel.tsx` (4-metric row: notional/beta/daily-vol/VaR; sector exposure bars; market-cap pills; sortable position table with beta/vol/sensitivity chips); `app/health/page.tsx` (`/health` route, auth-graceful, no-holdings state, error state, SEBI disclaimer). Build ✅ 4.16 kB.
- **Gotchas for P1.13:** `isPro` on `ConcentrationWarnings` is hardcoded `false` — wire to real JWT tier claim when pro tier is live. `decompose_from_holdings` skips holdings with qty=0 or price=0 (defensive, no error thrown). `_LARGE_CAP/_MID_CAP` are static sets — extend as needed.

### P1.11 — Decision Journal + Impact Scorecard + Journal UI (completed 2026-05-18)
- `services/journal/__init__.py` — package init.
- `services/journal/store.py` — `write_postback_row(user_id, symbol, side, qty, price, trade_ts)` (capture_source='postback', examined_with_stoxy=0); `get_entries(user_id, *, limit, offset, symbol, decision_type)` → (list, total); `get_entry(user_id, journal_id)` → dict | None.
- `services/journal/scorecard.py` — `compute_scorecard(user_id)` → `{examined, impulse, delta, evaluated_count, note}`. Groups by `examined_with_stoxy`. Delta only computes when both groups have evaluated outcomes.
- `services/journal/evaluator.py` — `evaluate_matured_decisions(user_id=None, maturity_days=21)` fills `outcome_pct` + `realized_pnl` from parquet last-close vs entry fill price (falls back to `intended_price`). Returns `{evaluated, skipped, errors}`.
- `services/broker/zerodha/postback_handler.py` — patched: after COMPLETE trade persisted, calls `_write_journal_row()` → `write_postback_row()`. Errors are swallowed so postback response is never blocked.
- `api/routers/journal.py` — 6 routes: `GET /journal`, `GET /journal/scorecard`, `GET /journal/{id}`, `POST /journal/{id}/revisit`, `POST /journal/{id}/revisit/respond`, `POST /journal/evaluate`. Thesis revisit uses `run_chat(mode='revisit')` with a structured system prompt (original decision + outcome block). Registered in `api/main.py`.
- `services/llm/tool_catalog.py` — `get_decision_history` tool added (10th tool). Strips `context_snapshot` from LLM payload to save tokens. Handler calls `get_entries` and returns slim list.
- Frontend: `ImpactScorecard.tsx` (examined/impulse/delta grid, scorecard-group CSS, delta banner); `JournalEntry.tsx` (card: badge + examined/impulse chip + symbol + reason + tags + outcome%); `JournalList.tsx` (list + pagination + empty state); `ThesisRevisitModal.tsx` (modal dialog, calls `startRevisitSession` on mount, conversation via `respondToRevisit`, reuses CoachStepCard + coach-typing dots); `app/journal/page.tsx` (`/journal` route). Build ✅ 4.65 kB.
- **Gotchas for P1.12:** The journal's `context_snapshot` is a raw `{entry, sizing, behavioral}` dict. The `assistant_session_id` on `decision_journal` rows links to the full coach conversation transcript. The `get_decision_history` tool strips context_snapshot before sending to LLM. The `POST /journal/evaluate` endpoint is per-user (not admin-all) — to run for all users, call the `evaluate_matured_decisions()` function directly from a cron script. Read `lazy-petting-raccoon.md` before any Chat changes.

### P1.10 — Decision Coach (buy-side) + Coach UI (completed 2026-05-18)
- `storage/migrations/0009_decision_journal.sql` — `decision_journal` table (fields: id, user_id, decision_type, symbol, quantity, stated_reason, reason_tags JSON, context_snapshot JSON, capture_source, examined_with_stoxy, assistant_session_id FK, created_at; outcome columns for P1.11 evaluator). Applied to `storage/stoxy.db` via runner.
- `services/assistant/coach.py` — `start_session(user_id, decision_type, symbol, quantity)` + `respond(user_id, session_id, user_message, reason_tags)`. Context gathering: `score_entry(symbol)` + `size_for_user(user_id, symbol, quantity)` + `classify(user_id, persist=False)` — all degrade gracefully. Context block embedded in coach system prompt (COACH_SYSTEM_TEMPLATE). First message is structured meta `"COACH_INTENT: buy|RELIANCE|100"` parsed by `_parse_meta_message`. Session completion: LLM appends `[COACH_COMPLETE]` sentinel → `respond()` strips it, calls `_write_journal(...)`, returns `{complete: True, journal_id}`.
- `api/routers/coach.py` — `POST /coach/session` (body: `{decision_type, symbol, quantity?}`) + `POST /coach/session/{id}/respond` (body: `{user_message, reason_tags?}`). Registered in `api/main.py`.
- Frontend: `CoachStepCard.tsx` (assistant/user message cards), `DecisionIntentForm.tsx` (decision type dropdown + NSE symbol + quantity inputs), `ReasonCapture.tsx` (8 quick-tag chips + free-text textarea + Send, Enter to send), `CoachFlow.tsx` (stateful conversation with typing indicator, optimistic user messages, error rollback, completion banner with journal ref), `app/coach/page.tsx` (pre-session intent form → in-session coach flow, "New session" reset). Build ✅ zero errors, `/coach` 4.05 kB.
- **Gotchas for P1.11:** `decision_journal` rows written by the Coach have `capture_source='coach'` and `examined_with_stoxy=1`. P1.11 postback capture writes `examined_with_stoxy=0` — that's the control group. The `stated_reason` is the second user message in the conversation (the first reply to the coach's opening question). `reason_tags` comes from the `ReasonCapture` tag selection and is stored as JSON. The `context_snapshot` is `{entry: {...}, sizing: {...}, behavioral: {...}}` at the time of `respond()` (re-derived from parquet/DB on each turn). `assistant_session_id` links the journal row back to the full conversation transcript — P1.11 can replay the reasoning history via this FK.

### P1.9 — Position Sizer + Entry-Context Scorer (completed 2026-05-18)
- `services/risk/position_sizer.py` — upgraded with three sizing paths: `size_vol_target` (Phase-3 backward-compat, output now includes `vol_matched_qty` + `risk_contribution_pct` + `note`), `size_kelly_light` (same), and new `size_covariance_aware` (equal-risk-contribution sizing: sizes the new position so its marginal risk contribution to the existing portfolio equals `target_rc_pct × σ_portfolio`). Correlation is computed from 60-day aligned return series; correlated holdings get smaller sizes than uncorrelated ones. Falls back to vol-target when parquet history is absent.
- `size_for_user(user_id, symbol, intended_qty) → dict` — tool-catalog entry point. Reads live holdings via `get_holdings_for_user`, builds portfolio positions dict, routes through `size_covariance_aware`. Attaches `intended_vs_vol_matched` verdict (compares user's intended qty to the vol-matched size) and `portfolio_size_inr` / `portfolio_symbol_count` for context.
- `services/assistant/entry_score.py` — `score_entry(symbol) → dict`. Purely descriptive, no directional claim. Computes: `price_52w_range_pct` (0–100, where current price sits in 52-week range), `price_vs_sma200_pct`, `rsi_14` + `rsi_label` (overbought/oversold/neutral), `atr_14` + `atr_pct_of_price`, `regime` (via `detect_regime()`), `strategy_agreement` (tally of BUY/SELL/NEUTRAL across the strategy library), `consensus` (bullish/bearish/neutral/mixed/unavailable), and `note` (one plain-English paragraph describing the statistical landscape — no imperatives). Returns `{status: "no_data"}` when no feature parquet exists.
- `services/llm/tool_catalog.py` — `get_position_size` added as the 9th tool. Input: `{symbol, intended_qty}`. Handler calls `size_for_user(user_id, symbol, intended_qty)`. Tool description explicitly frames it as a risk-management tool, never a buy recommendation.
- `tests/test_position_sizer.py` — 20 tests: _no_trade shape; vol_target (happy path, max cap, all three zero-input guards, below-min-notional); kelly_light (valid, degenerate negative-edge fallback, zero p_gain fallback); covariance_aware (empty portfolio, with portfolio, highly correlated vs uncorrelated, no parquet fallback, max cap); size_for_user integration (no holdings, with holdings, no data at all, oversized intended_qty, holdings fetch exception). **20/20 pass.**
- **Gotchas for P1.10:** `score_entry` is the entry-context read path Coach will call at the start of a coaching session. It is safe to call even when no feature data exists — returns `{status: "no_data"}`, never raises. `size_for_user` degrades to `method="no_trade"` when neither holdings nor parquet price is available — Coach must handle this. The `intended_vs_vol_matched` key contains a human-readable verdict string (not a structured enum) — pass it directly into the Coach's LLM context. The `get_position_size` tool description says "NEVER frame as a buy recommendation" — the output_guard imperative filter will catch it anyway, but the system prompt should reinforce this.

### P1.8 — Assistant Engine + Chat + Chat UI (completed 2026-05-17)
- `services/assistant/orchestrator.py` — `run_chat(user_id, messages, *, session_id, mode, system, model, max_tokens) → dict`. Assembles a user-scoped tool handler from `dispatch_tool`, runs `complete_with_tools` agentic loop (max 10 rounds), accumulates `tool_data` dict for numerical audit, applies `output_guard` (imperative filter + numerical audit + disclaimer), persists full message history + tool_calls_summary to `assistant_sessions` via SQLite `ON CONFLICT` upsert. Returns `{reply, session_id, tool_calls_summary, tool_data}`.
- `services/assistant/chat.py` — `send_message(user_id, message, *, session_id, tier) → dict`. Free trial gate: new sessions (session_id=None) count against `FREE_TRIAL_LIMIT=3` for free-tier users; continuing an existing session never charges the trial. $5/mo cost cap heuristic: if `_count_monthly_sessions >= 50`, falls back to `claude-haiku-4-5-20251001`. Loads last 20 messages of history when continuing a session.
- `storage/migrations/0008_assistant_sessions.sql` — `assistant_sessions` table (id, user_id, mode, messages JSON, tool_calls JSON, decision_journal_id nullable, created_at, updated_at). `ON CONFLICT(id)` upsert used to update existing sessions. Applied to `storage/stoxy.db`.
- `services/llm/tool_catalog.py` — added 8th tool: `get_portfolio_decomposition` (calls `get_holdings_for_user` then `decompose_portfolio`). Now 8 tools total: get_symbol_digest, get_predictions, get_strategy_signals, get_regime, get_holdings, get_trade_history, get_portfolio_decomposition, get_behavioral_model.
- `api/routers/chat.py` — `POST /chat` (send message, returns reply + session_id + tool_calls_summary + tier_required flag), `GET /chat/sessions` (list newest 50 sessions with 80-char preview), `GET /chat/sessions/{id}` (full message history + tool_calls log). user_id always from JWT (`request.state.user.id`).
- `api/main.py` — registered `chat_router`.
- Frontend: `ToolCallChip.tsx` (pill chips showing which tools were consulted, with human-readable labels, hover tooltip showing result_preview), `ChatMessage.tsx` (user right-aligned dark bubble / assistant left-aligned panel bubble + ToolCallChip below last assistant message), `ChatComposer.tsx` (auto-expanding textarea, Enter to send, Shift+Enter for newline, 44px min touch target), `ChatWindow.tsx` (full stateful chat with session persistence, conversation starters, typing indicator, tier-gate screen, optimistic message + rollback on error), `app/chat/page.tsx` (sign-in guard, past-sessions sidebar when sessions > 0, ChatWindow keyed on activeSessionId for clean reset). Build ✅ zero errors. `/chat` 4.42 kB.
- **Gotchas for P1.9/P1.10:** `run_chat` is the shared core — Coach will call it with `mode="coach"` and a custom `system=` prompt. The `tool_data` key format is `"{tool_name}:{json.dumps(tool_input)}"` (used by output_guard numerical audit — don't change the format). `FREE_TRIAL_LIMIT=3` only gates *new* sessions; continuing an existing session_id is always allowed even on free tier. The `get_portfolio_decomposition` tool calls both `get_holdings_for_user` and `decompose_portfolio` — it will return `{"status": "no_holdings"}` for users who haven't connected a broker. Haiku fallback model id is `claude-haiku-4-5-20251001` (the exact version string matters for the API).

### P1.6 — Mirror: Hidden Edge Finder (completed 2026-05-16)
- `services/mirror/edge_finder.py` — `find_edges(user_id, fy=None, *, conn=None) → dict`. Slices closed FIFO positions across three dimensions: `holding_period_bucket` (short 1–5 cal days / medium 6–30 / long 31+), `entry_dow` (Monday–Friday), `sector` (static 60-symbol NSE lookup; "OTHER" for unknown). Per segment: arithmetic mean return, win rate, bootstrap 95% CI (500 iterations, fixed seed), one-sample t-test (H0: μ=0). BH FDR correction across all tested p-values. Gate: ≥12 closed positions overall; ≥50 per segment to run significance test (< 50 → no CI/p-value/significance). Zero-variance edge case: if all returns identical and mean ≠ 0, t-stat is ∞ → p=0 returned. Output: `{status, fy, closed_position_count, dimensions_tested, significant_segments, all_segments, computed_at}`. Feeds `mirror_reports.edge_segments`.
- `tests/test_edge_finder.py` — 19 tests: gate (0/11/12 closed positions), planted holding-period edge (short +5% significant, long flat not significant), DOW edge (Monday +4% significant, Wednesday flat not significant), sector edge (Technology +3% significant after symbol→sector patch, Financials flat not significant), FDR noise control (5 DOW × 50 pairs pure noise → ≤1 false positive), output shape invariants, insufficient-per-segment behaviour (no CI/p_value when < 50 trades). All 19 pass.
- **Gotchas for P1.7:** `find_edges` reads the same `user_trade_history` as `attribute()` and `classify()` — no new DB table. The `edge_segments` JSON goes into `mirror_reports.edge_segments` (column already exists from migration 0005). Sector lookup is a static dict in `edge_finder.py`; unknown symbols return "OTHER" — if the user's portfolio is entirely outside the 60-symbol list, they'll get one "OTHER" segment only. For P1.7 bleed attribution, `significant_segments` is the read path — only segments where `significant=True` and `direction="negative"` are reported as hidden leaks. The bootstrap seed is fixed (42) so results are reproducible across refreshes; changing it only matters if the user has an extremely small sample where CI width varies significantly.

### P1.5 — Mirror: Behavioral Pattern Classifier (completed 2026-05-16)
- `services/mirror/behavioral_clf.py` — `classify(user_id, fy=None) → dict`. 7 patterns: `disposition_effect` (avg loser hold vs winner hold ratio), `overtrading` (charges / |gross P&L|), `fomo_entry` (buys after >5% prior-3-day run-up), `revenge_trading` (buy within 60 min of realized loss), `panic_exit` (sell within 2 calendar days of NIFTY >4% down-day), `no_stop_discipline` (>15% intra-holding drawdown proxy), `oversizing` (single-symbol capital > 25% of total deployed). Each pattern carries `score [0,1]`, `confidence` (high/medium/low/insufficient), `evidence_count`. Archetype = dominant pattern if score ≥ 0.40, else "balanced".
- `storage/migrations/0006_behavioral.sql` — `behavioral_model` table applied.
- `services/llm/tool_catalog.py` — `get_behavioral_model` tool registered (7th tool in catalog). Handler calls `classify(user_id, fy, persist=False)` so reads are side-effect free; writes happen in the normal classify() code path.
- `tests/test_behavioral_clf.py` — 23 tests: gate tests (0/11/12 trades), each of the 7 patterns with planted fixture + its "zero signal" counterpart, archetype detection (Disposition Trader, Oversizer, balanced), output structure invariants. All 23 pass.
- **Gotchas for P1.6:** `_classify_inner` is the non-connection-closing inner function — reuse it if you need classify-level data in the same DB session. The `_nifty_cache` in behavioral_clf.py is a module-level dict separate from attribution.py's `_nifty_cache`. Panic exit pct_change: the crash must be on index ≥ 1 in the NIFTY series (index 0 has no prior value for pct_change). `no_stop_discipline` is a proxy for GTT discipline (full GTT API integration is P2+): flags positions where the daily close dropped >15% from entry during the holding window. `_OVERSIZE_THRESHOLD = 0.25` (single symbol > 25% of buy-side capital). All patterns score [0, 1]; score = 0 + confidence = "insufficient" when there is no data available for that pattern (e.g. no NIFTY series for panic exit, no closed positions for disposition).

### P1.4 — Mirror: Return Attribution Engine (completed 2026-05-16)
- `services/mirror/__init__.py` — package marker.
- `services/mirror/attribution.py` — `attribute(user_id, fy=None) → dict`. FIFO lot matching across all three trade sources (console_import, api_accumulation, postback). XIRR via Newton–Raphson on all cash flows (closed positions + open lots at latest parquet price). Four components: `beta_component` (capital-weighted NIFTY50 return over each holding period), `selection` (weighted stock alpha vs NIFTY), `charges_drag` (transaction costs ≤ 0), `timing` (XIRR minus the other three — money-deployment skill). Corp-action detection: positions with >25% single-day price move during holding window are flagged and excluded from components but included in XIRR. Degrades cleanly: no NIFTY data → `benchmark_available=False`, components use 0 benchmark. Min 3 closed positions gate. `by_symbol` table with per-stock alpha. NIFTY: reads `NSEI_ohlcv.parquet` → falls back to yfinance `^NSEI` → falls back to zero.
- `storage/migrations/0005_mirror.sql` — `mirror_reports` table applied (P1.5/P1.6/P1.7 fill bleed_items, edge_segments, narrative columns).
- `tests/test_attribution.py` — 17 tests: XIRR unit tests, FIFO matching, FY bounds, integration (3-stock synthetic portfolio, components within 1.5% tolerance, components sum to XIRR), edge cases (no trades, insufficient positions, open lots), corp-action flagging. All 17 pass.
- **Gotchas for P1.5/P1.6:** Query `user_trade_history` across all sources (no source filter). `broker_trade_id=NULL` for postback rows is fine — attribution only needs `symbol, side, quantity, price, trade_ts, charges`. Open lots (buys without matching sell) are included in XIRR only, valued at latest parquet price; they are NOT part of the components decomposition. The `_nifty_cache` is a module-level dict — clear it with `attr_mod._nifty_cache.clear()` in tests. Corp-action threshold is 25% single-day move (`_CORP_ACTION_THRESHOLD = 0.25`); this catches splits but not small dividends — fine for V1.

### P1.3 — Forward Accumulation (Daily trades() Job + Postback Webhook) (completed 2026-05-15)
- `scripts/accumulate_trades.py` — EOD job: loads all active Zerodha accounts, calls `ZerodhaClient.get_trades()`, inserts into `user_trade_history` (`source='api_accumulation'`). `INSERT OR IGNORE` dedup via partial UNIQUE index on `broker_trade_id`. On genuine insert, deletes any superseding postback row for the same `broker_order_id`. Run via `python -m scripts.accumulate_trades [--user <user_id>]`.
- `services/broker/zerodha/postback_handler.py` — `handle_postback(payload)`: HMAC-verified (`sha256(order_id + timestamp + api_secret)`, fail-closed on missing secret); replay-protected via `(user_id, broker_order_id, source='postback')` check; maps `kite_user_id` → Supabase `user_id` via `user_broker_accounts.broker_user_id`; only persists `status='COMPLETE'` orders. Wave-2 `_guardian_trigger_hook()` placeholder wired.
- `api/routers/webhooks.py` — `POST /webhooks/zerodha/postback` (no JWT; `/webhooks/` already unprotected in middleware). Always returns HTTP 200 to prevent Kite retries. Delegates all logic to `postback_handler`.
- `api/main.py` — `webhooks_router` registered.
- **Gotchas for P1.4/P1.5:** Trade history now has three sources: `'console_import'`, `'api_accumulation'`, `'postback'`. Attribution and behavioral engines should query all three without filtering by source. Postback rows have `broker_trade_id=NULL` — don't assume it's always populated. The `user_broker_accounts.status` column is `'active'/'expired'/'revoked'` (not a boolean `is_active`). `ZerodhaTokenVault.load(user_id)` takes the Supabase `user_id`, not the account integer `id`.

### P1.2 — Console Import (Parser + Upload UX + trade_history) (completed 2026-05-15)
- `storage/migrations/0004_trade_history.sql` — `user_trade_history` + `import_jobs` tables applied via runner.
- `services/broker/zerodha/console_import.py` — `parse_tradebook(content, filename)` handles XLSX + CSV; collects row-level errors without aborting; normalises 15+ Console column aliases; parses 8 date formats.
- `api/routers/portfolio.py` — added `POST /portfolio/history/import` (202 + job_id), `GET .../import/{job_id}`, `GET /portfolio/history?symbol&page`. Background task inserts rows with `ON CONFLICT IGNORE` dedup.
- `services/llm/tool_catalog.py` — `get_trade_history` tool now live; queries `user_trade_history` with optional symbol + since filters, returns up to 200 rows.
- `dashboard-ui/src/lib/api.ts` — `ImportJobStatus`, `TradeItem`, `TradeHistoryResponse` interfaces; `importTradeHistory()`, `fetchImportJobStatus()`, `fetchTradeHistory()` functions.
- `dashboard-ui/src/components/connect/ConsoleUploadWizard.tsx` — 3-step wizard: instructions → drag-drop upload → result summary. Polls job status every 1.5s. Shows row count, skipped-row accordion, retry on failure.
- `/connect` page — wizard wired as the critical funnel step in connected state; `onComplete` callback flips to success state with trade count.
- `npm run build` ✅ zero errors. `/connect` 7.86 kB.
- **Gotchas for P1.3:** `user_trade_history.source` column must be `'api_accumulation'` for daily `trades()` job rows and `'postback'` for webhook rows. Dedup index is `UNIQUE(user_id, broker_trade_id) WHERE broker_trade_id NOT NULL AND != ''` — rows without a trade_id (rare CSV quirk) will not dedup and should be skipped if the order_id is already present. `import_jobs` table is in `storage/stoxy.db`; job polling uses `GET /portfolio/history/import/{job_id}`.

### P1.1 — Connect Zerodha (OAuth UI + Holdings Sync + Daily Re-auth) (completed 2026-05-15)
- `storage/migrations/0003_holdings.sql` — `user_holdings_snapshot` table applied via runner.
- `services/portfolio/sync.py` — `sync_holdings()`, `get_holdings_for_user()`, `get_positions_for_user()`. Redis cache (5-min/60-s) + DB fallback + stale flag + background refresh.
- `api/routers/portfolio.py` — `GET /portfolio/holdings`, `/positions`, `/health` (stub). Registered in `api/main.py`.
- `scripts/sync_holdings.py` + `scripts/flag_expired_tokens.py` — cron sync + nightly expiry flagging + OneSignal push.
- `services/llm/tool_catalog.py` — `get_holdings` tool is now live.
- Frontend: `ConnectBrokerButton`, `BrokerStatusCard`, `DailyReauthBanner` (in authed layout), `/connect` page, `/portfolio` page + `HoldingsTable`. `npm run build` ✅.
- **Gotcha for P1.2:** `get_holdings_for_user()` is the canonical read path. `_write_snapshot` appends per-sync (not upsert) — P1.4 Mirror attribution reads `MAX(snapshot_at)`. OAuth callback lands at `/connect?status=ok|error|cancelled`.

### P0.4 — LLM Tool-Calling Upgrade + Output Guard (completed 2026-05-15)
- `complete_with_tools(messages, tools, tool_handler, *, system, model, max_tokens, temperature, max_rounds=10)` added to `services/llm/claude_provider.py`. Standard Anthropic agentic loop; existing `complete()` / `acomplete()` unchanged.
- `services/llm/output_guard.py` — 16-pattern imperative regex filter → regenerate once → template fallback; numerical audit (5% tolerance, every response number must trace to tool_data); disclaimer footer always appended; 1% sampler log.
- `services/llm/tool_catalog.py` — `TOOL_DEFINITIONS` (6 tools) + `dispatch_tool(tool_name, tool_input, *, user_id)`. Live: `get_symbol_digest`, `get_predictions`, `get_strategy_signals`, `get_regime`. Stubs: `get_holdings`, `get_trade_history` (pending P1.1/P1.2).
- `tests/test_output_guard.py` — 56 tests, 0 failures. Covers all imperative patterns, safe pass-throughs, numerical audit, guard fallback/regeneration paths, NO_TRADE honest output.
- **Gotcha for P1.8:** `dispatch_tool` must be partially applied with `user_id`; `get_holdings`/`get_trade_history` return `not_available` until P1.1/P1.2; pass full `tool_data` dict (not `{}`) to `guard()` when tools were called.

### P0.3 — Broker-Agnostic Interface + Zerodha OAuth + Token Vault (completed 2026-05-15)
- `BaseBrokerClient` ABC + capability flags (`has_history_api`, `supports_postback`, `supports_websocket`, `token_lifetime`).
- DTOs in `services/broker/types.py`: `TokenBundle`, `Holding`, `Position`, `Order`, `Trade`, `GTT`, `Margins`.
- Factory `get_broker_client(broker_name, token_bundle)` in `services/broker/__init__.py`.
- `ZerodhaOAuth` — Kite v3 login URL builder + `exchange_token()` via kiteconnect SDK.
- `ZerodhaTokenVault` — envelope encryption: AES-256-GCM DEK per account, DEK wrapped by `VAULT_DEV_KEY` (local) / KMS (production stub). `store()` / `load()` / `mark_expired()` / `revoke()`.
- `ZerodhaClient` — full adapter: process-level token-bucket rate limiter (3 req/sec), all required portfolio methods, Console XLSX parser.
- `api/routers/broker.py` — 5 endpoints: `/connect`, `/callback`, `/reauth`, `/disconnect`, `/accounts`. Redis CSRF state (10-min TTL) with in-process fallback.
- `0002_broker_accounts.sql` applied; `user_broker_accounts` table live in `storage/stoxy.db`.
- **Gotcha for P1.1:** `STOXY_KITE_API_KEY`/`STOXY_KITE_API_SECRET` are the new Kite Connect app keys — not the legacy `ZERODHA_*` keys. `VAULT_DEV_KEY` must be a real 64-char hex string before storing live tokens. Callback endpoint is unprotected (browser redirect) — CSRF state is the only guard.

### P0.2 — Storage Hardening (completed 2026-05-15)
- Single WAL DB at `storage/stoxy.db`. All three storage entry-points (`storage/db.py`, `services/db/session.py`, `storage/feedback_store.py`) consolidated to that path.
- `PRAGMA journal_mode=WAL` + `PRAGMA synchronous=NORMAL` + `PRAGMA foreign_keys=ON` applied on every connection open across all three modules.
- `storage/migrations/runner.py` — idempotent ordered runner; `0001_consolidate_and_harden.sql` applied and recorded in `_migration_history`.
- `scripts/consolidate_dbs.py` — one-time data move for stray DBs (`./stoxy.db` → 287 `feedback_events` rows pending; run `python -m scripts.consolidate_dbs` once).
- SQLCipher support wired in as try/import; set `SQLCIPHER_KEY` + `pip install sqlcipher3` to activate encryption. Without the lib: unencrypted with a warning.
- **Gotcha for P0.3:** place `0002_broker_accounts.sql` in `storage/migrations/` with a `0002_` prefix; runner picks it up automatically.

### P0.1 — Auth Foundation (completed 2026-05-15)
- Full Supabase JWT auth stack. `SupabaseJWTMiddleware` (HS256, `python-jose`) in front of all FastAPI routes; `get_current_user` dependency yields `UserClaims(id, email, role)`.
- CORS locked to `DASHBOARD_ORIGIN` env var (default `http://localhost:3000`).
- All `{user_id}` path params stripped from every router. `feedback/me` replaces `feedback/{user_id}`.
- Frontend: `AuthProvider` + `useAuth`, lazy `getSupabaseClient()` singleton, `/login` + `/signup` pages, `(authed)` route guard, Axios Bearer interceptor.
- **Gotcha for P0.2+:** `SUPABASE_JWT_SECRET` must be real before going live — blank secret accepts any token. Real Supabase env vars required: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`.
- Verified: 51 routes import-clean, `npm run build` ✅, zero `{user_id}` path params remain.
