# Stoxy — Technical & Functional Overview

> A single-document technical and functional understanding of Stoxy: what it is, how it is
> built, and how the pieces fit together. Written from the codebase, not aspiration.
> For the phase-by-phase build history see [`playbook/PROGRESS.md`](playbook/PROGRESS.md);
> for the live "what's next / gotchas" state see [`session_state.md`](session_state.md).
>
> Last reconciled to code: 2026-07-18.

---

## 1. What Stoxy Is (Functional Summary)

Stoxy is an **AI-assisted investment decision-support platform for Indian retail investors**.
It is deliberately *not* a robo-advisor and *not* a tipping service. Its stated USP is **honesty**:
calibrated, source-aware, decision-support — never "buy this / sell that".

The product helps a user:

| Capability | What it does |
|---|---|
| **Chat ("Ask Stoxy")** | Agentic AI assistant that knows the user's portfolio, trade history, and the market. Answers stock/market/portfolio questions with cited data. |
| **Mirror** | Return attribution + behavioral pattern analysis of the user's *own* trading (disposition effect, FOMO, overtrading, "bleed"). |
| **Coach** | Structured, Socratic pre-decision examination (buy-side and sell-side) — thesis, sizing, disposition nudges. |
| **Journal + Scorecard** | Records decisions (from Coach or auto-captured from broker), scores outcomes, enables reflection. |
| **Portfolio Health / Guardian** | Concentration/risk diagnostics; real-time intervention alerts. |
| **Daily Brief / Digest** | AI-synthesized per-symbol and holdings-aware market briefings. |
| **Risk & Sizing** | Volatility-matched, covariance-aware position sizing; factor decomposition. |
| **Tax Engine** | Tax-lot ledger, LTCG harvest headroom, holding-period (STCG/LTCG) classification. |
| **ML Signals** | Calibrated directional predictions and probabilistic scenarios — gated behind strict governance, surfaced only where models pass. |

**Broker integration is the flagship.** Zerodha (read-only, via Kite Connect) is live; Groww is
live via API-key + TOTP; Upstox has an adapter. Broker connectivity unlocks Mirror, Coach,
Journal, Guardian, and XIRR.

### Tier / monetization model

| | Free | Pro | Pro+ |
|---|---|---|---|
| Daily Symbol Digest | 5 symbols | 20 | unlimited |
| Chat | 3 trial sessions | unlimited | unlimited |
| Strategy signals / scenarios / risk sizing | — | ✓ | ✓ |
| Mirror / Coach / Journal | — | ✓ | ✓ |
| Web search (Tier-3) | — | — | ✓ (20/mo cap) |
| Calibrated ML predictions (where gates pass) | — | — | ✓ |

A **beta-open flag** (`STOXY_BETA_OPEN` / `NEXT_PUBLIC_BETA_OPEN`) upgrades every user to `pro+`
at runtime during beta, while keeping rate limits and cost caps enforced.

---

## 2. System Architecture (High Level)

```
                        ┌───────────────────────────────────────────────┐
                        │              dashboard-ui (Next.js 15)         │
                        │   React 19 · TS · Tailwind · Supabase client   │
                        │   /chat /portfolio /mirror /coach /journal …   │
                        └───────────────┬───────────────────────────────┘
                                        │ HTTPS (axios) + Supabase JWT
                                        ▼
             ┌────────────────────────────────────────────────────────────────┐
             │                     FastAPI backend (api/)                       │
             │   SupabaseJWTMiddleware → 33 routers → services/                 │
             └───────┬───────────────┬───────────────┬───────────────┬─────────┘
                     │               │               │               │
          ┌──────────▼───┐  ┌────────▼────────┐ ┌────▼──────────┐ ┌──▼─────────────┐
          │ Assistant /  │  │ Broker layer    │ │ Portfolio /   │ │ ML + Signals   │
          │ LLM (chat)   │  │ Zerodha/Groww/  │ │ Mirror/Coach/ │ │ stocks/ +      │
          │ orchestrator │  │ Upstox + vault  │ │ Journal/Tax   │ │ pipelines/     │
          └──────┬───────┘  └────────┬────────┘ └──────┬────────┘ └───────┬────────┘
                 │                   │                 │                  │
      ┌──────────▼─────────┐  ┌──────▼──────┐  ┌───────▼────────┐  ┌──────▼─────────┐
      │ LLM providers      │  │ Kite/Groww  │  │ SQLite         │  │ Feature/OHLCV  │
      │ Gemini / Anthropic │  │ broker APIs │  │ storage/stoxy  │  │ parquet + Feast│
      │ + output guard     │  │             │  │ .db (WAL)      │  │ + model reg.   │
      └────────────────────┘  └─────────────┘  └───────┬────────┘  └────────────────┘
                                                        │
                                          ┌─────────────▼──────────────┐
                                          │ Postgres + pgvector         │
                                          │ (SessionLocal / DATABASE_URL)│
                                          │ signal_scores · doc_chunks   │
                                          │ assistant_sessions · trades  │
                                          └──────────────────────────────┘
```

**Two datastores coexist** mid-migration (SQLite → Postgres strangler): see §6. This is the
single most important architectural nuance to keep in mind.

---

## 3. Technology Stack

### Backend
- **Language / runtime:** Python 3.11 (`venv311`).
- **Web framework:** FastAPI (`api/main.py`), `uvicorn` on port 8000.
- **ORM / DB:** SQLAlchemy 2.0 (`services/db/`), Alembic for pgvector-backed tables, `psycopg[binary]` 3.x, `pgvector`. Raw `sqlite3` for broker/portfolio tables.
- **Auth:** Supabase JWT via `python-jose[cryptography]` (ES256 JWKS + HS256 fallback).
- **Caching / state:** Redis (optional; falls back to in-process dict).
- **Data / ML:** pandas 2.0, numpy, xgboost, scikit-learn, TensorFlow/Keras, PyTorch + transformers (model zoo), TA-Lib, pyarrow/parquet, MLflow (`mlruns/`), Feast (feature store scaffolding).
- **Brokers:** `kiteconnect` (Zerodha); direct HTTP for Groww/Upstox.
- **Ingestion:** yfinance, finnhub, alpha_vantage, nasdaq-data-link, `beautifulsoup4` (Screener.in / NSE scraping), `pypdf` (concall transcripts).
- **LLM / agents:** `anthropic` SDK, `google-genai` SDK, `mcp` (Model Context Protocol server), `langgraph` (deep-research graph, Phase 7).

### Frontend (`dashboard-ui/`)
- **Framework:** Next.js 15 (App Router), React 19, TypeScript 5.8.
- **Styling:** Tailwind CSS 4 (+ co-located `<style>` blocks in some components), `tailwind-merge`.
- **Data / state:** axios, Supabase SSR + JS client. URL state via `useSearchParams`.
- **Viz / UI:** recharts, react-markdown, lucide-react (icons).
- **26 pages** under `src/app/` (login, connect, portfolio, chat, mirror, coach, journal, health, watchlist, digest, rebalance, + ML-ops dashboard).

### Infra / config
- Secrets in `.env` (never committed/printed). Config in `config/config.yaml` + `core/config.py`.
- Universe is **config-driven** (NSE-500 app universe via `core.config.get_universe()`; a focused training set via `get_training_symbols()`).

---

## 4. Component Map (Repository)

### `services/` — backend domain services (~40 modules)
| Module | Responsibility |
|---|---|
| `assistant/` | `orchestrator.py` (agentic chat loop), `chat.py` (trial gate + persistence), `coach.py`, `entry_score.py`, `rebalance.py` |
| `llm/` | `claude_provider.py` (Gemini + Anthropic), `output_guard.py` (compliance gate), `tool_catalog.py` (26 tools), `mcp/` |
| `broker/` | `base.py` (ABC), `types.py`, `zerodha/`, `groww/`, `upstox/` (OAuth/TOTP, token vault, client, postback, console import) |
| `portfolio/` | `sync.py` (broker-aware holdings/positions/trades sync + Redis cache), `overview.py` (fan-collect) |
| `mirror/` | `attribution.py`, `behavioral_clf.py`, `edge_finder.py`, `bleed_report.py`, `narrative.py` |
| `journal/` | `store.py`, `scorecard.py`, `evaluator.py` |
| `retrieval/` | `router.py` (intent classify), `tier2_search.py` (FTS5), `tier3_websearch.py`, `fusion.py` |
| `risk/` | `position_sizer.py`, `portfolio_decomposer.py` |
| `tax/` | tax-lot ledger, LTCG harvest, `holding_period.py` |
| `guardian/` | real-time intervention engine |
| `brief/`, `digest/`, `sectors/`, `strategies/`, `screener/`, `signaling/`, `news_pipeline/`, `suggestions/`, `events/`, `drift/`, `mf/`, `family/`, `learning/`, `feedback/`, `coverage/`, `embedding/` | information, signals, ingestion, and Wave-2/3 features |
| `auth/` | `middleware.py` (Supabase JWT) |
| `db/` | `session.py` (engine/SessionLocal), `models.py` (ORM tables), `__init__.py` (schema init + additive-column reconcile) |

### `api/` — FastAPI routers (33 files)
Registered in `api/main.py`. Route groups: broker, portfolio, mirror, chat, coach, journal, risk, rebalance, tax, guardian, predict/scenarios/targeted, strategies, sectors, digest, earnings, watchlist, alerts, brief, events, mf, drift, family, suggestions, metrics/dashboard/top-picks/feedback (ML-ops).

### ML background (`stocks/`, `pipelines/`, `feature_store/`, `intraday/`, `FnO/`)
- `stocks/`: `data_ingestion/`, `data_validation/`, `features/`, `models/` (xgboost, lstm, transformer, calibration, interpretation), `backtesting/`, `metrics/`, `explain/`, `observability/`.
- `pipelines/`: `daily_eod_pipeline.py`, `training_stocks_pipeline.py`, `signal_ingestion_pipeline.py`, `daily_ingestion_pipeline.py`, `data_integrity.py`.
- `intraday/` (Tier-3, not MVP), `FnO/` (Tier-3 passive info).

### `storage/`
- `storage/stoxy.db` (SQLite, WAL, SQLCipher-ready). Migration runner + 24 `.sql` migrations (`0001`–`0023`).

### Generated / noisy (not source of truth)
`stocks/outputs/`, `data/`, `output/`, `logs/`, `mlruns/`, `model_registry.json`, parquet/model artifacts, `node_modules/`, `.next/`, `venv*`.

---

## 5. The AI Assistant (Chat) — Deep Dive

This is the heart of the product. Flow of one chat turn (`services/assistant/orchestrator.py :: run_chat`):

```
user message
   │
   ▼
[1] Intent classify + retrieval  (services/retrieval/router.classify_intent → tier2_search)
   │      builds <retrieved_data>…</retrieved_data> context (FTS5 news/filings/concall/defs)
   ▼
[2] Agentic loop  (services/llm/claude_provider.complete_with_tools)
   │      system = _CHAT_SYSTEM_PROMPT_V2  (+ RA supplement if RA_REGISTERED)
   │      tools   = TOOL_DEFINITIONS (26)   handler = dispatch_tool(user_id=…)
   │      LLM plans → calls tools → observes results → composes answer
   │      tool_data accumulated for the numeric audit
   ▼
[3] Output guard  (services/llm/output_guard.guard)  ← SINGLE compliance exit
   │      regenerate once on violation, else safe template
   ▼
[4] Persist + audit  (_persist_session → assistant_sessions; _write_audit_log → chat_audit_log)
   ▼
reply + citations + factor_scores + reflection_prompts + response_type + coverage_level
```

### 5.1 LLM providers (`services/llm/claude_provider.py`)
Dual-provider, env-selected:
- **Default `gemini`** (Google `google-genai` SDK) when `GEMINI_API_KEY` is set. Default model `gemini-2.5-flash-lite` (override `GEMINI_MODEL`). Gemini 2.5 are *thinking* models — a `GEMINI_THINKING_BUDGET` (default 512) reserves reasoning tokens on top of the answer. Retry with backoff (free-tier 503s expected under load).
- **`claude`** (Anthropic SDK) when `LLM_PROVIDER=claude` or only `ANTHROPIC_API_KEY` is present. Prompt caching (`cache_control`) applied to system + tools.
- Model aliases map across providers (`claude-sonnet-4-6` → `gemini-2.0-flash`, etc.). **Degrades to `None` gracefully** when no key is set — every LLM-dependent feature has a non-LLM fallback.
- Two entrypoints: `complete(...)` (single-shot) and `complete_with_tools(messages, tools, tool_handler, …)` (agentic loop).

### 5.2 The tool catalog (`services/llm/tool_catalog.py`) — 26 tools
Each tool is `user_id`-scoped at the function boundary (raw broker tokens never reach the LLM), returns a JSON-serializable dict, and degrades cleanly.

- **Stock / market data:** `get_symbol_digest`, `get_live_price`, `get_predictions`, `get_strategy_signals`, `get_regime`, `get_coverage_level`, `get_market_summary`, `compare_symbols`, `search_fundamentals`, `screen_stocks`.
- **Sector:** `get_sector_overview`, `get_sector_rotation`.
- **Portfolio (broker-connected):** `get_holdings`, `get_trade_history`, `get_portfolio_decomposition`, `get_position_size`.
- **Behavior / decisions:** `get_decision_history`, `get_behavioral_model`.
- **Tax:** `get_tax_summary`, `get_holding_period`.
- **Retrieval (Tier-2 FTS5):** `search_news`, `search_filings`, `search_concall`, `get_guidance_scorecard`, `lookup_definition`.
- **Retrieval (Tier-3, Pro+):** `web_search`.

**Security invariant:** `dispatch_tool()` binds `user_id` from the authenticated session and
**strips any `user_id` the LLM tries to supply** in `tool_input` — a cross-user prompt-injection
attempt is logged and blocked. Portfolio data enters *tools*, never a retrieval/fetch query.

### 5.3 Retrieval tiers (`services/retrieval/`)
`classify_intent()` (regex-first, LLM fallback) decides which paths activate:
- **Tier 1 — Stoxy tools** (highest trust): every numeric claim must come from a tool result.
- **Tier 2 — Retrieved context** (`<retrieved_data>` FTS5 news / filings / concall / definitions / fundamentals; may be up to ~48h old; cited `[src:chunk_id]`). Also the pgvector `doc_chunks` semantic store.
- **Tier 3 — Web search** (Pro+, hard-capped 20/user/month; provider-pluggable, default Gemini Google-Search grounding; Tavily-free).

### 5.4 Output guard / compliance gate (`services/llm/output_guard.py`)
**Structural invariant:** *every* chat answer exits through `guard()`. It is layered and, on a
violation, regenerates once (temp 0.7) then falls back to a safe template:

1. **Prompt-leak block** — hard-blocks any system-prompt/tool-list regurgitation (no regen).
2. **Imperative-action filter** — regex blocks security-specific buy/sell/exit imperatives (incl. Hinglish), stripping quoted/reported speech first.
3. **Polarity-inversion guard** — catches a SELL-signal stock described as a "top performer" (number is right, direction inverted).
4. **Portfolio-aggregate guard** — blocks LLM-self-computed portfolio totals that disagree with the server's `total_pnl`/`total_value` (the LLM must quote server aggregates, never sum rows).
5. **Per-claim numerical audit** — every number in the answer must trace to `tool_data`.
6. **Citation audit** — retrieved claims must carry valid `[src:chunk_id]`.
7. **Distress template** — empathetic non-advisory response to distress signals.

An **advice classifier** additionally suppresses over-eager advice framing (calibrated via few-shot
so it doesn't block legitimate *data*/screener output). All guard actions are written to
`chat_audit_log` (a locally inspectable SEBI compliance trail).

### 5.5 System prompt posture
`_CHAT_SYSTEM_PROMPT_V2` encodes: the Socratic, decision-support persona; the Tier-1/2/3 trust
hierarchy; "never narrate where the news came from"; **engage** on planning/goal/portfolio-alignment
questions (don't reflexively refuse), while **never** naming a security to buy/sell, giving targets,
or predicting returns; surface `NO_TRADE` honestly; decline system/config probes cleanly.

---

## 6. Data & Storage Architecture

Stoxy is **mid-strangler** from SQLite to Postgres. Two access styles coexist and hit **different
databases** once `DATABASE_URL` is a Postgres DSN (it currently is):

- **`services.db.session.SessionLocal`** (SQLAlchemy ORM) → honours `DATABASE_URL` → **Postgres**.
  ORM tables (`services/db/models.py`): `alerts`, `feedback_events`, `assistant_sessions`,
  `chat_audit_log`, `llm_usage_log`, `user_profiles`, `user_web_search_quota`, `user_trades`,
  `signal_scores`, `doc_chunks` (pgvector), `symbol_coverage`.
- **Raw `sqlite3.connect(storage/stoxy.db)`** → **SQLite**, always. Used by broker router, token
  vaults, `portfolio/sync.py`, trade history, journal, watchlist.

> ⚠️ **Split-brain rule: one access path per table.** Any table written by one style and read by
> the other silently diverges. (Historic bug: chat sessions were written to Postgres but read from
> SQLite → "chats not saving". Fixed — reads/writes both go through `SessionLocal`.)

**Schema evolution for ORM tables:** `Base.metadata.create_all` creates missing *tables* only. Adding
a *column* to an existing ORM table must go through `_ADDITIVE_COLUMNS` in `services/db/__init__.py`
(`_ensure_additive_columns()` issues an idempotent, dialect-agnostic `ALTER TABLE … ADD COLUMN`
against the live engine) — **not** the `storage/migrations/*.sql` runner, which only patches SQLite.

**Chat v2 data contracts (locked):**
- `signal_scores` (Postgres): PK `(symbol, as_of, dimension, horizon)`; hybrid dims (core: momentum/valuation/quality/sentiment/insider; technical: trend/volatility/liquidity/coverage); daily-close staleness model; provenance invariant (`source_feature` + `source_url` + `computed_at` or it's "ungrounded").
- `doc_chunks` (pgvector): `chunk_text` + `vector(1024)` (Gemini embeddings, Matryoshka-truncated from `gemini-embedding-001`) + metadata (ticker, doc_type, published_at, event_type, safety_class); HNSW + btree(ticker). Raw docs immutable in Supabase Storage.
- Portfolio snapshot = `user_holdings_snapshot`; chat reads the latest per `(user_id, symbol)` — **never** live Kite per turn.

**Feature store:** Feast scaffolding with a local-parquet fallback (non-MVP). Model artifacts and
feature parquets live under `stocks/outputs/`.

---

## 7. Broker Integration

`services/broker/` — a `BaseBrokerClient` ABC (`base.py`) with three adapters, resolved by
`get_broker_client(name, token_bundle)`:

| Broker | Status | Auth model | Notes |
|---|---|---|---|
| **Zerodha** | Live (flagship) | Kite Connect **OAuth redirect** — one Stoxy app key (`STOXY_KITE_API_KEY`), many users just log in | Read-only holdings/positions/trades; daily-expiry access token (~6 AM IST); postback webhook |
| **Groww** | Live | **API-key + TOTP** (no redirect) — per-user key + TOTP seed, auto-refreshed daily via stored seed | RFC-6238 TOTP in stdlib; token ~6 AM IST expiry |
| **Upstox** | Adapter present | OAuth redirect (needs Stoxy dev-app registration) | Wave-3 second broker |

- **Token vault:** envelope encryption (AES via `VAULT_DEV_KEY`; per-record DEK wrapped by a master
  key) in `token_vault.py`. Raw tokens are never logged (token redaction in `core/logging_utils.py`).
- **Sync** (`portfolio/sync.py`) is broker-aware (resolves the account's `broker` column, picks the
  right vault). A benign "no connected broker" state raises `NoActiveBrokerError` (logged INFO, not
  as a failure).
- **CSRF state** for OAuth uses Redis, falling back to an in-process dict in dev.
- OAuth callbacks (`/broker/zerodha/callback`, `/broker/upstox/callback`) are **JWT-unprotected**
  (browser redirects with no auth header) — identity verified via the CSRF state from the connect flow.

---

## 8. ML System & Governance

### Models & features
- **Targets:** directional (up/down) at horizons **1 / 5 / 21 / 63** trading days; excess-return
  targeted models; probabilistic **quantile** scenarios.
- **Model zoo:** XGBoost (primary), LSTM, Transformer (`stocks/models/`), with calibration and
  interpretation (`interpretation.py`, `explain/`).
- **Features:** technicals (TA-Lib: RSI/MACD/ATR/…), fundamentals (Screener.in), 15 sector features,
  sentiment (lagged), corporate actions (point-in-time only).

### 6-gate promotion policy (non-negotiable — `stocks/`)
A `(symbol, horizon)` model is promoted only if **all** pass:
1. `meets_threshold` — `dir_acc ≥ horizon_threshold` and `≥ 0.55`.
2. `beats_previous` — beats any non-quarantined baseline.
3. `fit_healthy` — not over/under-fitting.
4. `beats_baseline` — margin over best majority baseline.
5. `stable_val_test` — `|val_acc − test_acc|` within bound.
6. `walkforward_pass` — walk-forward gate not False.

**`NO_TRADE` for a `(symbol, horizon)` is a correct, honest output** when nothing passes. Chat never
reframes `NO_TRADE` as a signal. ML predictions are additionally env-gated
(`STOXY_ML_PREDICTIONS_ENABLED`) and Pro+-only.

### Data-leakage guards
No future/target columns in features (`*_t+N`, `future`, `forward`, `next`, `ahead`, `target`,
`label`, `tomorrow`); corporate/news features lagged ≥1 day; test accuracy >95% is suspicious,
>99% a critical red flag. (`DATA_LEAKAGE_PREVENTION.md`.)

### Coverage tiers (surfaced by `get_coverage_level`)
`tier_1_full` (NIFTY-50, full data) · `tier_2_partial` (NIFTY-200 tail; digest+signals, predictions
usually NO_TRADE) · `tier_3_minimal` (OHLCV only) · `out_of_coverage`. The UI reads the **coverage
map** and never hardcodes symbols — surfaces expand automatically as models pass governance.

### Known quarantine / naming gotcha
Registry field `dir_acc_val` actually stores **test** accuracy (preserved for back-compat) — read
`dir_acc_test`.

---

## 9. Data Ingestion Pipelines (`pipelines/`, `services/news_pipeline/`)

- **EOD price/feature:** `daily_eod_pipeline.py` (incremental) / `training_stocks_pipeline.py` (full
  retrain). Kite fetch is chunked for >2000-day ranges.
- **News + concall (dual-store):** RSS/news → SQLite FTS5 store → `embed_doc_chunks` → Postgres
  `doc_chunks` (pgvector). Deterministic ticker tagger; web-search fallback; concalls via `pypdf`.
  *Any fix must touch both the SQLite and Postgres paths.*
- **Fundamentals:** Screener.in direct HTTP + freshness-aware fallback (yfinance truncates quarterly
  statements; NSE official is stale/announcements-only; Kite has no fundamentals API). Bank NIM/CAR/CASA
  deferred (Screener doesn't expose them).
- **Sector indices:** `fetch_sector_indices.py` → `build_sector_features.py`. Hardened against a
  yfinance data defect that serves duplicate/garbage history for `^CNX*` tickers (iterative sanitizer
  + lag-invariant duplicate detection → constituent-average fallback).
- **FII/DII + macro:** Screener/NSE ingestion; global snapshot cache (`global_snapshot.json`).

---

## 10. Security & Compliance

- **Auth (`services/auth/middleware.py`):** `SupabaseJWTMiddleware` verifies every request. ES256 via
  Supabase JWKS (24h cache) with HS256 fallback. **Dev-bypass** when `SUPABASE_JWT_SECRET` is
  blank/placeholder → synthetic `dev-user-local` (tier=pro). Unprotected: `/`, `/health`,
  `/suggestions`, broker OAuth callbacks, `/docs`, `/webhooks/*`.
- **Tier gating:** effective tier from JWT `app_metadata.tier`, upgraded to `pro+` when beta-open.
  Frontend must gate on `effectiveTier` from `useAuth()`, never raw `tier`.
- **Secrets:** `.env` only — `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `SUPABASE_*`, `STOXY_KITE_*`,
  `VAULT_DEV_KEY`, `SQLCIPHER_KEY`, `DATABASE_URL`. Never printed/committed/summarized.
- **Broker tokens:** envelope-encrypted at rest; redacted in logs.
- **SEBI posture (enforced in UI + output guard):** no BUY/SELL/HOLD imperatives; every number sourced;
  refusals offer alternatives; disclaimers persistent on chat surfaces. SignalBars label 5 neutral
  dimensions (0–10, no aggregate, no red/green verdict) — a scoped exception exists for the chat stock
  card's tailwinds/headwinds split.

---

## 11. API Surface (selected)

All under FastAPI, port 8000, JWT-protected unless noted.

```
Broker      GET  /broker/accounts · /broker/zerodha/connect · /callback
            POST /broker/zerodha/reauth · /disconnect · /broker/groww/connect-credentials
Portfolio   GET  /portfolio/holdings · /positions · /health · /overview · /history
Webhooks    POST /webhooks/zerodha/postback            (unprotected)
Chat        POST /chat · GET /chat/sessions · GET/PATCH/DELETE /chat/sessions/{id}
Coach       POST /coach/session · /coach/session/{id}/respond
Journal     GET  /journal · /journal/scorecard · POST /journal/{id}/revisit · /evaluate
Mirror      GET  /mirror · POST /mirror/refresh
Risk        GET  /risk/size/{symbol} · POST /risk/portfolio
Tax         GET  /tax/summary · /tax/harvest
Guardian    GET  /guardian/alerts
ML/signals  GET  /predict/{symbol} · /scenarios/{symbol}/{horizon} · /targeted/{symbol}
            GET  /strategies · /sectors · /sectors/rotation/current
Info        GET  /digest · /earnings · /suggestions (public)
Watchlist   POST/GET/DELETE /watchlist/{user_id} · /alerts/{user_id}/rules
ML-ops      GET  /metrics/* · /top-picks · POST /feedback
```

---

## 12. Deployment / How To Run

```bash
cd /Users/jigyasaraghav/stoxy-model-training
source venv311/bin/activate

# API (all env vars loaded)
nohup env $(grep -v '^#' .env | grep -v '^\s*$' | tr '\n' ' ') \
  uvicorn api.main:app --port 8000 > /tmp/stoxy_api.log 2>&1 &

# Dashboard
cd dashboard-ui && npm run dev        # port 3000
cd dashboard-ui && npm run build      # verify before merge

# DB / schema
python -m scripts.init_sqlite
python -m storage.migrations.runner   # SQLite migrations

# ML (only when explicitly requested — runtime/network/data side effects)
python -m pipelines.daily_eod_pipeline
python -m pipelines.training_stocks_pipeline
```

- Zerodha access tokens are **daily state** — refresh via `core/zerodha_generate_token.py`, update `.env`.
- Supabase JWTs expire in 1h.
- Testing: `venv311/bin/python -m pytest` (invariant + integration suites under `tests/`, `qa-agent/`).

---

## 13. Known Constraints & Tech Debt

- **DB split-brain** during the SQLite→Postgres strangler (§6) — audit any dual-access table.
- **Feast ↔ pydantic version conflict** (Feast wants 2.10.6, `mcp` wants 2.13.x) — Feast is scaffolding, don't pin pydantic down.
- **Gemini free-tier 503s** under heavy tool-calling load — retry logic wired; expected.
- **Redis optional in dev** — multi-worker prod needs it (broker CSRF state).
- Stale/unregistered routers: `api/routers/signals.py`, `health.py`, `trades.py`.
- Top-picks cache mixes `as_of` / `generated_at` — standardize before user-facing.
- `tier` claim is only as fresh as the JWT (Supabase `app_metadata` changes apply on next refresh).
- QA agent Stage 3.2-B (invariant test suite) still in progress.

---

## 14. The One Thing To Remember

Stoxy's whole design converges on **traceable honesty**: every number the user sees comes from a
tool result or a cited chunk; every chat answer exits the single output-guard compliance gate;
portfolio data never leaks into a retrieval query; models that don't pass governance say `NO_TRADE`
rather than guess. The engineering exists to make that discipline non-bypassable.
```
