# 00 — Architecture Reference

> **The single source of truth for all interfaces. Every phase conforms to this.**
> If a phase and this file disagree, **this file wins** — fix the phase.
> Section numbers (`§2.1` … `§2.10`) are stable — phases cite them.

---

# PART 2 — ARCHITECTURE REFERENCE

## 2.1 System architecture & data flow

```
┌─────────────────────────────────────────────────────┐
│  dashboard-ui (Next.js 15 / React 19)                │
│  /connect /mirror /chat /coach /journal /health      │
│  /portfolio  — Supabase Auth (JWT cookie + biometric)│
└───────────────┬─────────────────────────────────────┘
                │ HTTPS, Authorization: Bearer <JWT>
                ▼
┌─────────────────────────────────────────────────────────────┐
│  FastAPI (api/main.py)                                        │
│   AuthN/AuthZ middleware (Supabase JWT verify) — user_id      │
│     from request.state.user.id, NEVER the path.               │
│   Routers: /broker /portfolio /mirror /chat /coach /journal   │
│            /webhooks  + existing /predict /metrics /...        │
└──┬────────────┬─────────────┬──────────────┬─────────────────┘
   ▼            ▼             ▼              ▼
┌────────┐ ┌──────────────┐ ┌──────────┐ ┌──────────────────┐
│services│ │services/     │ │services/ │ │services/llm/      │
│/mirror/│ │ assistant/   │ │ journal/ │ │ claude_provider   │
│        │ │ (chat+coach) │ │          │ │ +output_guard     │
└───┬────┘ └──────┬───────┘ └────┬─────┘ │ +tool_catalog     │
    │             │              │       └────────┬──────────┘
    │   consume tools ↓          │                ▼
    ▼             ▼              ▼        ┌──────────────┐
┌──────────────────────┐ ┌──────────────┐│ Anthropic     │
│ STOXY MODEL CORE      │ │ services/    ││ Claude        │
│ (UNCHANGED, Ph 2–5):  │ │ broker/      ││ Sonnet/Haiku  │
│ predictions, scenarios│ │  base.py     │└──────────────┘
│ strategy signals,     │ │  zerodha/    │
│ regime, digest,       │ │  →upstox/... │
│ portfolio_decomposer  │ └──────┬───────┘
└──────────────────────┘        ▼
┌──────────────────────┐ ┌──────────────────┐
│ SQLite (WAL+SQLCipher)│ │ Kite Connect API  │
│ + Redis (TTL cache)   │ │ +Postback +WS     │
│ → Postgres (triggered)│ │ (ap-south-1)      │
└──────────────────────┘ └──────────────────┘
```

**Data flow — three loops:**
1. **Sync loop** (scheduled): broker adapter → `services/portfolio/sync.py` → `user_holdings_snapshot` /
   `user_trade_history` → Redis cache.
2. **Real-time loop** (event): Kite Postback → `/webhooks/zerodha/postback` →
   `services/broker/zerodha/postback_handler.py` → `decision_journal` (auto-capture) + (Wave 2) Guardian
   trigger.
3. **Assistant loop** (request): UI → `/chat` or `/coach` → `services/assistant/orchestrator.py` → tool
   calls (broker data + model core + behavioral model) → Claude → output-guard → response + journal write.

## 2.2 Broker-agnostic design

Zerodha is the **first** adapter. No code above `services/broker/` imports Zerodha directly.

- **`services/broker/base.py`** — `BaseBrokerClient` ABC. Methods: `get_oauth_url(state) -> str`,
  `exchange_token(request_token) -> TokenBundle`, `refresh_token(account) -> TokenBundle`,
  `get_holdings() -> list[Holding]`, `get_positions() -> list[Position]`, `get_orders() -> list[Order]`,
  `get_trades() -> list[Trade]`, `get_margins() -> Margins`, `get_gtts() -> list[GTT]`,
  `parse_history_export(file) -> list[Trade]`. **Capability flags:** `has_history_api: bool`,
  `supports_postback: bool`, `supports_websocket: bool`, `token_lifetime: timedelta | None`.
- **`services/broker/zerodha/`** — adapter package: `oauth.py`, `client.py`, `token_vault.py`,
  `postback_handler.py`, `console_import.py`. All Zerodha quirks here: daily token death, no Console API,
  manual XLSX export.
- **DTOs** — `services/broker/types.py`: `Holding`, `Position`, `Order`, `Trade`, `GTT`, `Margins`,
  `TokenBundle` — broker-neutral dataclasses. Adapters map vendor payloads → DTOs.
- **Factory** — `services/broker/__init__.py::get_broker_client(broker_name, account) -> BaseBrokerClient`.
- Where a capability flag is false, the dependent feature degrades (no Postback → poll; no history API →
  require manual export).

## 2.3 Auth & token lifecycle

**Stoxy user auth:** Supabase Auth (hosted, `ap-south-1`). Email + Google + Apple. Frontend holds the
Supabase session; every API call sends `Authorization: Bearer <supabase_jwt>`. FastAPI middleware
(`services/auth/middleware.py`) verifies the JWT (Supabase JWKS), sets `request.state.user`. **All routers
read `user_id` from `request.state.user.id` — path-param `user_id` is removed everywhere.**

**Broker (Kite) per-user OAuth:** `POST /broker/zerodha/connect` → backend builds
`https://kite.zerodha.com/connect/login?api_key=<STOXY_KITE_API_KEY>&v=3` with a CSRF `state` (stored in
Redis, 10-min TTL) → user authenticates on Kite → Kite redirects to
`GET /broker/zerodha/callback?request_token=…&state=…` → backend verifies `state`, computes
`SHA256(api_key + request_token + api_secret)`, calls Kite `generate_session` → receives `access_token`
(valid until ~06:00 IST next day), `public_token`.

**Token vault** (`services/broker/zerodha/token_vault.py`): envelope encryption — generate a per-account
DEK, encrypt the token with the DEK (AES-256-GCM), encrypt the DEK with a KMS master key (AWS KMS / Vault
Transit). Store ciphertext + wrapped DEK in `user_broker_accounts`. Raw token: never plaintext at rest,
never logged, never sent to the LLM.

**Daily re-auth:** cron 06:05 IST flags expired tokens (`status='expired'`). 06:15 IST OneSignal push:
"Reconnect your Stoxy session." Tap → biometric → `POST /broker/zerodha/reauth` returns a fresh `oauth_url`
→ same callback flow → new token. Server-side jobs needing a token while expired: queue, run on reconnect.

## 2.4 Data ingestion & sync

| Data | Mode | Cadence | Notes |
|---|---|---|---|
| Holdings | Pull | connect + every 30 min (market hrs) + post-close | `user_holdings_snapshot` |
| Trade history | Manual Console XLSX/CSV upload (onboarding) + daily `trades()` accumulation | one-shot + daily EOD | **No historical-trades API, no Console API** (verified). `user_trade_history`, append-only, `source` column |
| Orders (incl. rejections) | Postback webhook + 5-min poll fallback | real-time | powers Journal auto-capture + Guardian |
| Positions | Pull | every 5 min (market hrs) | |
| Margins | Pull on-demand | 1-min cache | |
| GTT orders | Pull | connect + on order webhook | stop/target discipline |
| Tick data | Kite WebSocket (single multiplexed) | real-time | Wave 2 only |
| MF/Coin | Pull | daily | Wave 3 |

**Rate-limit budget** (Kite: 3 req/sec per *app*, not per user): token-bucket limiter in
`services/broker/zerodha/client.py`, shared across all per-user clients. Allocation: 60% reactive
(user-triggered), 30% scheduled (EOD/sync), 10% retry buffer. History backfill throttled + queued.

## 2.5 LLM orchestration & tool catalog

**Models:** Mirror narrative & Chat/Coach = Claude Sonnet 4.6 + tool-calling; alerts/nudges = Haiku 4.5;
monthly deep review (Wave 2+) = Opus 4.7.

**`services/llm/claude_provider.py`** gains `complete_with_tools(messages, tools, tool_handler, system) ->
Response` (the existing `complete()` stays). **`services/llm/output_guard.py`:** (a) regex imperative
filter ("buy now", "you should sell" → regenerate, then template-fallback); (b) numerical audit — every
numeric claim must trace to a tool result, else regenerate; (c) auto-append disclaimer footer; (d) log 1%
sample for human review.

**Tool catalog** (`services/llm/tool_catalog.py`) — every tool is `user_id`-scoped at the function
boundary; tools return JSON-serializable dicts; the LLM never sees raw tokens.

| Tool | Signature | Source |
|---|---|---|
| `get_holdings` | `(user_id) -> [{symbol, exchange, qty, avg_price, ltp, pnl, day_change}]` | `services/portfolio/sync.py` |
| `get_trade_history` | `(user_id, symbol?, since?) -> [{symbol, side, qty, price, ts, charges}]` | `user_trade_history` |
| `get_symbol_digest` | `(symbol) -> {price, rsi, macd, vol, sentiment, fundamentals, …}` | `services/digest/symbol_digest.py` (existing) |
| `get_predictions` | `(symbol, horizon?) -> {horizon, direction, confidence} \| {status: "NO_TRADE", reason}` | **model core** — `stocks/models/predict_xgboost.py` |
| `get_scenarios` | `(symbol, horizon) -> {bands: {q10,q25,q50,q75,q90}, prob_up_2pct}` | **model core** — Phase-2 quantile (Wave 3 / when available) |
| `get_strategy_signals` | `(symbol?) -> [{strategy, signal, reason}]` | `services/strategies/` (existing) |
| `get_regime` | `(symbol) -> {regime}` | `detect_regime()` (existing) |
| `get_portfolio_decomposition` | `(user_id) -> {sector{}, market_cap{}, nifty_beta, usdinr_sens, oil_sens, warnings[]}` | `services/risk/portfolio_decomposer.py` |
| `get_position_size` | `(user_id, symbol, intended_qty) -> {vol_matched_qty, risk_contribution_pct, note}` | `services/risk/position_sizer.py` |
| `get_behavioral_model` | `(user_id) -> {archetype, patterns: [{name, score, confidence}]}` | `behavioral_model` table |
| `get_decision_history` | `(user_id, symbol?) -> [{decision_type, symbol, reason, outcome}]` | `decision_journal` |
| `get_tax_lots` | `(user_id, symbol?) -> [{lot_buy_date, qty, cost_basis, ltcg_eligible_date}]` | `user_tax_lots` (Wave 2) |

**System prompt rules (all assistant calls):** information-only; Socratic; never an imperative; surface
NO_TRADE honestly; cite tool data; one disclaimer footer (added by middleware, not the model).

## 2.6 Database schema (master)

SQLite (WAL + SQLCipher) for MVP via SQLAlchemy ORM (`services/db/models.py`) — Postgres-compatible types
so the triggered migration is config-only. **Single DB file** after P0.2 consolidation: `storage/stoxy.db`.
All new tables below; existing tables (`user_profiles`, `user_watchlist`, `alert_rule`, `alert_history`,
`feedback_events`, `user_trades`, `paper_orders`) are retained.

```
user_broker_accounts
  id PK · user_id FK→supabase user (str) · broker (enum: zerodha|upstox|groww|dhan)
  broker_user_id (str) · access_token_enc (blob) · wrapped_dek (blob)
  public_token_enc (blob, null) · token_expires_at (ts) · status (enum: active|expired|revoked)
  scopes (json) · connected_at (ts) · last_synced_at (ts, null)
  UNIQUE(user_id, broker)

user_holdings_snapshot
  id PK · user_id FK · broker_account_id FK · symbol · exchange · isin (null)
  quantity (num) · avg_price (num) · last_price (num) · pnl (num) · day_change (num)
  snapshot_at (ts)  · INDEX(user_id, snapshot_at)

user_trade_history
  id PK · user_id FK · broker_account_id FK · broker_trade_id (str, null) · broker_order_id (str, null)
  symbol · exchange · side (enum: buy|sell) · quantity (num) · price (num) · trade_ts (ts)
  brokerage (num) · stt (num) · stamp_duty (num) · gst (num) · other_charges (num)
  source (enum: console_import|api_accumulation|postback) · created_at (ts)
  UNIQUE(user_id, broker_trade_id) where broker_trade_id not null · INDEX(user_id, symbol, trade_ts)

decision_journal   (extends the spirit of feedback_events; new table)
  id PK · user_id FK · decision_type (enum: buy|sell|hold) · symbol · quantity (num, null)
  intended_price (num, null) · stated_reason (text, null) · reason_tags (json, null)
  context_snapshot (json)  -- holdings/regime/predictions/behavioral snapshot at decision time
  capture_source (enum: coach|chat|postback) · examined_with_stoxy (bool)
  assistant_session_id FK→assistant_sessions (null) · created_at (ts)
  -- outcome (filled later by evaluator job):
  realized_pnl (num, null) · outcome_pct (num, null) · outcome_evaluated_at (ts, null)
  INDEX(user_id, created_at) · INDEX(user_id, examined_with_stoxy)

behavioral_model   (per-user, recomputed)
  id PK · user_id FK · archetype (str) · patterns (json: [{name, score, confidence, evidence_count}])
  trade_count_basis (int) · model_version (str) · computed_at (ts)
  INDEX(user_id, computed_at)

mirror_reports   (cache of the generated audit)
  id PK · user_id FK · attribution (json) · bleed_items (json) · total_bleed (num)
  edge_segments (json) · narrative (text) · trade_count_basis (int) · generated_at (ts)
  INDEX(user_id, generated_at)

assistant_sessions   (chat + coach)
  id PK · user_id FK · mode (enum: chat|coach) · messages (json) · tool_calls (json)
  decision_journal_id FK (null) · created_at (ts) · updated_at (ts)
  INDEX(user_id, created_at)

user_tax_lots   (Wave 2)
  id PK · user_id FK · symbol · lot_buy_date (date) · quantity_remaining (num)
  cost_basis (num) · ltcg_eligible_date (date) · corp_action_adjustments (json)
  grandfathered_basis (num, null) · created_at · updated_at
  INDEX(user_id, symbol)

portfolio_events   (Wave 2)  ·  daily_briefs (Wave 2)  ·  guardian_events (Wave 2)
  -- provisional; define at wave entry
```

**Migrations:** `storage/migrations/` — additive SQL files, idempotent, applied in order. P0.2 creates
`0001_consolidate_and_harden.sql`; P0.3 `0002_broker_accounts.sql`; Wave 1 phases add their tables as they
land.

## 2.7 API contract (master)

All endpoints require a valid Supabase JWT (except `/webhooks/*`, which use HMAC). `user_id` is always
derived from the JWT. Standard error envelope: `{ "error": { "code": str, "message": str } }`. Tier gating
returns `403 {code: "tier_required", message, required_tier}`.

**Broker** (`api/routers/broker.py`)
```
POST   /broker/{broker}/connect        → 200 {oauth_url, state}
GET    /broker/{broker}/callback?request_token&state  → 302 redirect to UI /connect?status=ok|err
POST   /broker/{broker}/reauth         → 200 {oauth_url, state}
DELETE /broker/{broker}/disconnect     → 200 {deleted: true}   (hard-deletes tokens + snapshots)
GET    /broker/accounts                → 200 [{broker, broker_user_id, status, token_expires_at, last_synced_at}]
```
**Portfolio** (`api/routers/portfolio.py`)
```
GET    /portfolio/holdings             → 200 {holdings: [...], as_of, stale: bool}
GET    /portfolio/positions            → 200 {positions: [...], as_of}
GET    /portfolio/health               → 200 {sector{}, market_cap{}, nifty_beta, usdinr_sens, oil_sens, warnings[], tier_gated: bool}
POST   /portfolio/history/import       → 202 {job_id}   (multipart XLSX/CSV; async parse)
GET    /portfolio/history/import/{job_id} → 200 {status, rows_imported, errors[]}
GET    /portfolio/history?symbol&page  → 200 {trades: [...], page, total}
```
**Mirror** (`api/routers/mirror.py`)
```
GET    /mirror                         → 200 (Pro) full report | (Free) {teaser: {total_bleed, section_titles[]}}
POST   /mirror/refresh                 → 202 {job_id}
GET    /mirror/refresh/{job_id}        → 200 {status}
```
**Chat** (`api/routers/chat.py`)
```
POST   /chat                           → 200 {reply, session_id, tool_calls_summary[]}  (SSE stream variant: text/event-stream)
GET    /chat/sessions                  → 200 [{session_id, preview, created_at}]
GET    /chat/sessions/{id}             → 200 {messages: [...]}
```
**Coach** (`api/routers/coach.py`)
```
POST   /coach/session                  → 200 {session_id, first_response}   body: {decision_type, symbol, quantity?}
POST   /coach/session/{id}/respond      → 200 {response, complete: bool, journal_id?}   body: {user_message}
```
**Journal** (`api/routers/journal.py`)
```
GET    /journal?symbol&page            → 200 {decisions: [...], page, total}
POST   /journal/{id}/revisit           → 200 {prompt}   (returns the thesis-revisit question)
POST   /journal/{id}/revisit/respond   → 200 {ok}
GET    /journal/scorecard              → 200 {examined: {count, avg_pct, total_pnl}, impulse: {...}, delta_pct, delta_inr}
```
**Webhooks** (`api/routers/webhooks.py`)
```
POST   /webhooks/zerodha/postback      → 200 {ok}   (HMAC-verified; no JWT)
```
Existing routers (`/predict`, `/digest`, `/earnings`, `/strategies`, `/watchlist`, `/metrics`,
`/feedback`, `/alerts`) — refactored in P0.1 to JWT-derived `user_id`; otherwise unchanged.

## 2.8 Frontend architecture

**Stack (existing):** Next.js 15 (App Router), React 19, Recharts, Axios.
`dashboard-ui/src/app/page.tsx` + `dashboard-ui/src/components/dashboard-shell.tsx`. Design intent: dense,
operational, scannable.

**New routes (App Router):** `/connect`, `/portfolio`, `/mirror`, `/chat`, `/coach`, `/journal`,
`/health`. Add to `dashboard-shell.tsx` nav.

**Auth integration:** add `@supabase/supabase-js` + `@supabase/ssr`. `src/lib/supabase.ts` (client),
`src/lib/auth-context.tsx` (React context — session, user). Protected routes via a layout guard
(`src/app/(authed)/layout.tsx`) that redirects to `/login` when no session. Axios interceptor
(`src/lib/api.ts`) injects `Authorization: Bearer`.

**Server state:** add `@tanstack/react-query`. Query keys: `['holdings']`, `['mirror']`, `['journal']`,
`['health']`, `['chat', sessionId]`. Mutations for connect/disconnect/import/chat.

**New components** (`dashboard-ui/src/components/`):
```
connect/  ConnectBrokerButton · ConsoleUploadWizard · DailyReauthBanner · BrokerStatusCard
mirror/   MirrorTeaser · MirrorFullReport · ReturnAttributionChart · BleedReportTable · HiddenEdgeCards · BehavioralFingerprint
chat/     ChatWindow · ChatMessage · ToolCallChip · ChatComposer
coach/    CoachFlow · CoachStepCard · DecisionIntentForm · ReasonCapture
journal/  JournalList · JournalEntry · ThesisRevisitModal · ImpactScorecard
portfolio/ HoldingsTable · PortfolioHealthPanel · ConcentrationWarnings
common/   TierGate · DisclaimerFooter · StaleDataBanner
```
**Key UX rules:** every AI surface renders the `DisclaimerFooter`; tier-gated content renders `TierGate`
with an upgrade CTA; stale broker data renders `StaleDataBanner` with the `as_of` timestamp; the Mirror
teaser leads with the single bleed number.

## 2.9 Infrastructure, environment & config

**Region:** AWS `ap-south-1` (Mumbai) — all user financial data stays in India. **Backend:** FastAPI via
`uvicorn` (existing), multiple workers on one node (SQLite = single-node for MVP). **Cache:** Redis
(Elasticache). **Webhook:** dedicated `webhooks.stoxy.app` subdomain, HMAC-verified, replay-protected.
**Push:** OneSignal. **DB:** `storage/stoxy.db` (SQLite WAL+SQLCipher); Postgres is a *triggered* migration
(write-contention warnings or ~2K concurrent connections).

**New env vars** (`.env`, loaded via `core/config.py`; never commit values):
```
SUPABASE_URL · SUPABASE_ANON_KEY · SUPABASE_SERVICE_KEY · SUPABASE_JWT_SECRET
STOXY_KITE_API_KEY · STOXY_KITE_API_SECRET · KITE_POSTBACK_HMAC_SECRET
KMS_KEY_ID  (or VAULT_TRANSIT_KEY) · SQLCIPHER_KEY
REDIS_URL · ONESIGNAL_APP_ID · ONESIGNAL_API_KEY
ANTHROPIC_API_KEY (existing)
```
**New config keys** (`stocks/config/stocks_config.yaml` or a new `config/app_config.yaml`):
`broker.rate_limit_per_sec: 3`, `broker.reauth_push_time: "06:15"`, `assistant.chat_free_trial: 3`,
`assistant.monthly_cost_cap_usd: 5`, `mirror.min_trades: 20`, `behavioral.min_trades_v1: 12`.

**New dependencies** (`requirements.txt`): `supabase`, `kiteconnect`, `cryptography`, `redis`, `pandas`
(already present — used for Console parse), `openpyxl` (XLSX parse). Frontend: `@supabase/supabase-js`,
`@supabase/ssr`, `@tanstack/react-query`.

## 2.10 Cross-cutting: security, compliance, observability

- **Tokens:** envelope-encrypted, never logged (redact `access_token`/`public_token`/`request_token` in
  any request-body logging), never sent to the LLM.
- **LLM data:** receives *derived* data via tool calls only — no raw tokens, no raw account IDs.
- **SEBI:** information + education, not RA/IA. Output-guard enforces "no imperatives." Regulatory
  gradient: Mirror = low risk; Coach = medium; Chat = medium-high (invites "what should I do"); Guardian =
  medium-high. Counsel sign-off (Open Q5) before P1.8 ship.
- **Kite ToS:** §4(b) no cross-user data pooling/redistribution without counsel sign-off (gates P1.5.2);
  §3(b) ship an end-user privacy policy + DPDP consent; §5(a) retain compliance logs ≥5 years; §2(a)
  don't display Kite market data publicly.
- **DPDP Act 2023:** explicit consent at connect; "Disconnect" hard-deletes within 30 days;
  data-portability export of journal + Mirror.
- **Observability:** structured logs (token fields redacted); per-request LLM token-usage logging for
  billing + the $5/user/mo cap; Kite rate-budget metrics; Postback delivery metrics; 1% LLM-output
  human-review sample.
- **Failure modes:** Kite 5xx → serve last cache + `StaleDataBanner`, disable order-dependent features;
  token expired mid-session → re-auth banner; LLM hallucination → tool-only data + numerical audit +
  template fallback; missed Postback → EOD `trades()` reconciliation.
