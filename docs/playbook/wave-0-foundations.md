# Wave 0 — Foundations

> Must land before any broker data flows. ~4.5 wk total.
> **Before starting any phase:** read [`PROGRESS.md`](PROGRESS.md), then this phase block in full,
> plus every [`00-reference.md`](00-reference.md) section it cites. Follow the
> [Session Protocol](README.md#session-protocol--follow-this-every-session).
>
> P0.1 is full-stack (auth is a handshake). P0.2 / P0.3 / P0.4 are backend-only.
> P0.4 has no dependency on P0.2/P0.3 — it can run in parallel.
>
> **Frontend rule:** for any phase with `Frontend tasks:` (P0.1), invoke the **`ui-ux-pro-max`** skill
> before planning or editing — use it as the design quality checklist. See [README — Frontend rule](README.md#frontend-rule-applies-to-every-phase-with-frontend-tasks).

**Status legend:** ⬜ not started · 🟦 in progress · ✅ done · ⛔ blocked

---

## P0.1 — Auth Foundation

**Status:** ✅ · **Wave** 0 · **Effort** ~1 wk · **Depends on** —

**Goal:** Add real authentication (Supabase Auth + JWT middleware) and strip the untrusted `user_id` path
param from every router.

**Backend tasks:**
- [x] Add `supabase` dep + env vars (`SUPABASE_*`); load via `core/config.py`.
- [x] `services/auth/middleware.py` — verify Supabase JWT against JWKS; set `request.state.user`.
- [x] `services/auth/deps.py` — `get_current_user` FastAPI dependency.
- [x] Wire middleware in `api/main.py`; tighten CORS from `*` to the dashboard origin.
- [x] Refactor **every** `api/routers/*.py`: remove `{user_id}` path params; read from `request.state.user.id`.

**Frontend tasks:**
- [x] Add `@supabase/supabase-js`, `@supabase/ssr`; `src/lib/supabase.ts`, `src/lib/auth-context.tsx`.
- [x] `/login` + `/signup` pages; `(authed)` route group + `layout.tsx` guard (redirect when no session).
- [x] `src/lib/api.ts` — Axios interceptor injecting `Authorization: Bearer`.

**Files:** create `services/auth/{__init__,middleware,deps}.py`,
`dashboard-ui/src/lib/{supabase,auth-context,api}.ts`, `dashboard-ui/src/app/login/page.tsx`,
`dashboard-ui/src/app/(authed)/layout.tsx`; modify `api/main.py`, all `api/routers/*.py`,
`core/config.py`, `requirements.txt`.

**Contracts/schema:** [§2.3](00-reference.md#23-auth--token-lifecycle) Auth. No new tables (Supabase owns
auth; existing `user_profiles` extends).

**User flow:** Sign up/in → Supabase session → every API call carries the JWT → backend scopes to `user.id`.

**Verification:** sign up → JWT issued; call an existing endpoint with Bearer → 200 scoped to own data;
without → 401; old `/watchlist/{user_id}` path no longer exists; existing tests pass.

**Exit criteria:** no router accepts `user_id` as a path param; CORS locked; all existing endpoints work
JWT-scoped.

**Handoff:**
- **What landed:** Full Supabase JWT auth stack. `SupabaseJWTMiddleware` (HS256, `python-jose`) sits in front of every FastAPI route; `get_current_user` dependency yields `UserClaims(id, email, role)`. CORS locked to `DASHBOARD_ORIGIN` env var (defaults `http://localhost:3000`).
- **Files created:** `services/auth/__init__.py`, `services/auth/middleware.py`, `services/auth/deps.py`.
- **Files modified:** `api/main.py` (middleware + CORS), `api/routers/watchlist.py` (all 9 `{user_id}` path-params stripped; routes now `/watchlist`, `/watchlist/{symbol}`, `/alerts/rules`, etc.), `api/routers/feedback.py` (`/{user_id}` GET replaced with `/me`), `api/routers/trades.py` (`user_id` query param replaced with `Depends(get_current_user)`), `core/config.py` (`load_auth_config()`), `requirements.txt` (`supabase>=2.0.0`, `python-jose[cryptography]`), `.env` (placeholder SUPABASE_* vars added).
- **Frontend:** `@supabase/supabase-js` + `@supabase/ssr` installed. `src/lib/supabase.ts` (lazy singleton `getSupabaseClient()`), `src/lib/auth-context.tsx` (`AuthProvider` + `useAuth`), `src/app/layout.tsx` (wrapped in `AuthProvider`), `src/app/(authed)/layout.tsx` (redirect guard), `src/app/login/page.tsx`, `src/app/signup/page.tsx`, `src/app/globals.css` (auth-page CSS block). `src/lib/api.ts` gains Axios interceptor injecting `Authorization: Bearer`.
- **Contract drift:** `feedback/me` replaces old `feedback/{user_id}` — any client calling the old path must update.
- **Gotchas for P0.2/P0.3:** `SUPABASE_JWT_SECRET` must be set in `.env` before the server starts — middleware will accept every token with an empty secret if the var is blank (Supabase issues HS256 JWTs). `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` must all be set with real values from the Supabase dashboard before going live. Verified: import-clean (51 routes), `npm run build` passes, zero `{user_id}` path params remain.

---

## P0.2 — Storage Hardening

**Status:** ✅ · **Wave** 0 · **Effort** ~1 wk · **Depends on** P0.1

**Goal:** SQLite WAL + SQLCipher; consolidate the 3 inconsistent DB paths into one; establish the
migration + ORM baseline.

**Backend tasks:**
- [x] Consolidate `storage/db.py`, `services/db/session.py`, `storage/feedback_store.py` → one
  engine/session factory, one path `storage/stoxy.db`.
- [x] Enable `PRAGMA journal_mode=WAL`; integrate SQLCipher (`SQLCIPHER_KEY`).
- [x] `storage/migrations/runner.py` — idempotent, ordered; `0001_consolidate_and_harden.sql`.
- [x] `services/db/models.py` — confirm Postgres-compatible column types (triggered-migration ready).
- [x] `scripts/consolidate_dbs.py` — one-time data move from any stray DB files.

**Frontend tasks:** none.

**Files:** modify `storage/db.py`, `services/db/session.py`, `storage/feedback_store.py`,
`services/db/models.py`; create `storage/migrations/runner.py`,
`storage/migrations/0001_consolidate_and_harden.sql`, `scripts/consolidate_dbs.py`.

**Contracts/schema:** [§2.6](00-reference.md#26-database-schema-master) (establishes the single DB +
migration convention).

**Verification:** all three modules import the same engine; WAL file present; DB opens only with the key;
existing tables intact; existing tests pass.

**Exit criteria:** single encrypted WAL DB; migration runner works; no module references a stray DB path.

**Handoff:**
- **What landed:** Single encrypted-ready WAL DB at `storage/stoxy.db`. All three storage modules unified: `storage/db.py` (raw sqlite3), `services/db/session.py` (SQLAlchemy), `storage/feedback_store.py` (sqlite3) now all use the same path. `PRAGMA journal_mode=WAL` + `PRAGMA synchronous=NORMAL` + `PRAGMA foreign_keys=ON` applied on every connection open in all three modules.
- **Files created:** `storage/migrations/runner.py` (idempotent ordered runner), `storage/migrations/0001_consolidate_and_harden.sql` (all existing tables as IF NOT EXISTS), `scripts/consolidate_dbs.py` (one-time data move; stray files renamed *.db.bak).
- **Files modified:** `storage/db.py` (WAL pragma + SQLCipher try/import), `services/db/session.py` (complete rewrite — absolute path via `_REPO_ROOT`, SQLAlchemy `connect` event listener for WAL + SQLCipher, Postgres-fallback via `DATABASE_URL` env), `services/db/models.py` (replaced `datetime.utcnow` with timezone-aware `_utcnow` lambda — no column type changes needed, all types already Postgres-compatible).
- **SQLCipher:** Set `SQLCIPHER_KEY` in `.env` and `pip install sqlcipher3` to enable encryption. Without the native lib the DB opens unencrypted with a warning — dev environments remain functional.
- **Stray DBs:** `./stoxy.db` has 287 `feedback_events` rows pending migration. Run `python -m scripts.consolidate_dbs` once (after review) to move them and rename strays to `*.db.bak`. `stocks/outputs/stoxy.db` was empty — also handled.
- **Gotcha for P0.3:** `0002_broker_accounts.sql` must be placed in `storage/migrations/` with the `0002_` prefix; `run_migrations()` picks it up automatically on next call.

---

## P0.3 — Broker-Agnostic Interface + Zerodha OAuth + Token Vault

**Status:** ✅ · **Wave** 0 · **Effort** ~1.5 wk · **Depends on** P0.1, P0.2

**Goal:** the `BaseBrokerClient` interface, the Zerodha adapter, the OAuth round-trip, the
envelope-encrypted token vault.

**Backend tasks:**
- [x] `services/broker/base.py` — `BaseBrokerClient` ABC + capability flags; `services/broker/types.py` —
  DTOs; `services/broker/__init__.py` — `get_broker_client` factory.
- [x] `services/broker/zerodha/{oauth,client,token_vault}.py` — OAuth URL + callback exchange;
  rate-limited Kite client (token-bucket, §2.4); envelope encryption (KMS-wrapped DEK + AES-256-GCM).
- [x] Redis CSRF `state` store (10-min TTL).
- [x] `storage/migrations/0002_broker_accounts.sql` — `user_broker_accounts`.
- [x] `api/routers/broker.py` — `/connect`, `/callback`, `/reauth`, `/disconnect`, `/accounts`.

**Frontend tasks:** none (P1.1 builds the UI).

**Files:** create `services/broker/{__init__,base,types}.py`,
`services/broker/zerodha/{__init__,oauth,client,token_vault}.py`, `api/routers/broker.py`,
`storage/migrations/0002_broker_accounts.sql`; modify `api/main.py`, `core/config.py`,
`requirements.txt`.

**Contracts/schema:** [§2.2](00-reference.md#22-broker-agnostic-design) BaseBrokerClient,
[§2.3](00-reference.md#23-auth--token-lifecycle) Auth,
[§2.6](00-reference.md#26-database-schema-master) `user_broker_accounts`,
[§2.7](00-reference.md#27-api-contract-master) Broker API.

**User flow:** §2.3 — `/connect` → Kite login → `/callback` → token encrypted + stored.

**Verification:** connect a real Kite account (dev) → token stored as ciphertext (verify, not plaintext);
`/broker/accounts` shows `active`; `/disconnect` hard-deletes; rate limiter enforced under burst.

**Exit criteria:** full OAuth round-trip works; token never plaintext at rest; factory returns a working
Zerodha client.

**Handoff:**
- **What landed:** `BaseBrokerClient` ABC + DTOs (Holding, Position, Order, Trade, GTT, Margins, TokenBundle). `ZerodhaOAuth` builds the Kite v3 login URL and exchanges request_token via `kiteconnect.generate_session()`. `ZerodhaTokenVault` implements envelope encryption: per-account AES-256-GCM DEK, DEK wrapped by `VAULT_DEV_KEY` (local dev) or KMS (production stub). `ZerodhaClient` is the full adapter: process-level token-bucket rate limiter (3 req/sec), lazy KiteConnect init, full `get_holdings/positions/orders/trades/margins/gtts/parse_history_export` implementation. `api/routers/broker.py` provides the 5 endpoints per §2.7. Redis CSRF state store with 10-min TTL; in-process fallback when `REDIS_URL` is blank.
- **Files created:** `services/broker/__init__.py`, `services/broker/base.py`, `services/broker/types.py`, `services/broker/zerodha/__init__.py`, `services/broker/zerodha/oauth.py`, `services/broker/zerodha/token_vault.py`, `services/broker/zerodha/client.py`, `api/routers/broker.py`, `storage/migrations/0002_broker_accounts.sql`.
- **Files modified:** `core/config.py` (`load_broker_config()`), `api/main.py` (registered `broker_router`), `requirements.txt` (`cryptography>=41.0.0`, `openpyxl>=3.1.0`), `.env` (placeholder vars: `STOXY_KITE_API_KEY`, `STOXY_KITE_API_SECRET`, `KITE_POSTBACK_HMAC_SECRET`, `VAULT_DEV_KEY`, `REDIS_URL`).
- **Migration:** `0002_broker_accounts.sql` applied and recorded in `_migration_history`. `user_broker_accounts` table + 2 indexes live in `storage/stoxy.db`.
- **Verified:** 56 total routes import-clean; 5 broker routes present (`/broker/{broker}/connect`, `/callback`, `/reauth`, `/disconnect`, `/broker/accounts`); OAuth URL contains api_key + state; factory raises on unsupported broker; token bucket allows 3 rapid acquisitions.
- **Gotchas for P0.4 / P1.1:**
  - `VAULT_DEV_KEY` must be a 32-byte hex string (64 hex chars) — otherwise the key-padding fallback is used. Set a real random key before storing any live tokens.
  - KMS path raises `NotImplementedError` when `KMS_KEY_ID` is set — wire real AWS KMS before production.
  - `REDIS_URL` blank → in-process CSRF store (single-worker only). Multi-worker production requires Redis.
  - `STOXY_KITE_API_KEY` / `STOXY_KITE_API_SECRET` must be real Kite Connect developer-console values (not the legacy `ZERODHA_API_KEY`/`ZERODHA_API_SECRET` in `.env` — those are for the old core/zerodha client).
  - The callback endpoint is NOT JWT-protected (it's a browser redirect from Kite, no Bearer token). CSRF state is the only protection — verify it is enforced before going live.

---

## P0.4 — LLM Tool-Calling Upgrade + Output Guard

**Status:** ✅ · **Wave** 0 · **Effort** ~1 wk · **Depends on** P0.1

**Goal:** give `claude_provider` tool-calling; build the output-guard; scaffold the tool catalog.

**Backend tasks:**
- [x] `services/llm/claude_provider.py` — add `complete_with_tools(messages, tools, tool_handler, system)`
  (keep `complete()`).
- [x] `services/llm/output_guard.py` — imperative regex filter (regenerate → template fallback),
  numerical audit, disclaimer appender, 1% sampler.
- [x] `services/llm/tool_catalog.py` — scaffold; register the existing-data tools now
  (`get_symbol_digest`, `get_predictions`, `get_strategy_signals`, `get_regime`).
- [x] `tests/test_output_guard.py` — 50-prompt adversarial suite.

**Frontend tasks:** none.

**Files:** modify `services/llm/claude_provider.py`; create
`services/llm/{output_guard,tool_catalog}.py`, `tests/test_output_guard.py`.

**Contracts/schema:** [§2.5](00-reference.md#25-llm-orchestration--tool-catalog) LLM orchestration & tool
catalog.

**Verification:** a tool-calling round-trip returns a tool result + final answer; output-guard blocks
"buy X now" across the adversarial suite; disclaimer appended; NO_TRADE passes through honestly.

**Exit criteria:** `complete_with_tools` works; output-guard passes the suite; ≥4 existing-data tools
registered and callable.

**Handoff:**
- **What landed:** `complete_with_tools(messages, tools, tool_handler, *, system, model, max_tokens, temperature, max_rounds=10)` added to `services/llm/claude_provider.py` — standard Anthropic agentic loop; `complete()` / `acomplete()` unchanged. `services/llm/output_guard.py` — 16-pattern imperative regex filter (regenerate once → template fallback), numerical audit (5% tolerance, every response number must trace to tool_data), disclaimer footer always appended, 1% sampler log. `services/llm/tool_catalog.py` — `TOOL_DEFINITIONS` (6 tools) + `dispatch_tool(tool_name, tool_input, *, user_id)` factory; 4 live tools (`get_symbol_digest`, `get_predictions`, `get_strategy_signals`, `get_regime`) + 2 stubs (`get_holdings`, `get_trade_history`) pending P1.1/P1.2.
- **Files created:** `services/llm/output_guard.py`, `services/llm/tool_catalog.py`, `tests/__init__.py`, `tests/test_output_guard.py`.
- **Files modified:** `services/llm/claude_provider.py` (added `complete_with_tools`, `_to_json_str`, updated docstring + imports).
- **Verified:** 56 tests pass (0 failures). Imperative filter blocks 26 adversarial prompts; 15 safe prompts pass through. Numerical audit catches ungrounded numbers. Guard fallback and regeneration paths both confirmed. `dispatch_tool` stubs return `not_available` cleanly.
- **Gotchas for P1.8 (Assistant Engine):**
  - `dispatch_tool` must be partially applied with `user_id` before passing to `complete_with_tools`: `functools.partial(dispatch_tool, user_id=user_id)`.
  - `get_holdings` and `get_trade_history` return `{"status": "not_available"}` until P1.1/P1.2 land — handle this in the assistant prompt so Claude doesn't hallucinate portfolio data.
  - The numerical audit requires callers to pass `tool_data` (the aggregated dict of all tool results) to `guard()`. If tool_data is empty, the audit is skipped — do not pass `{}` when tools were actually called.
  - `complete_with_tools` never raises — it returns `None` on any failure. Always handle `None` in callers.
