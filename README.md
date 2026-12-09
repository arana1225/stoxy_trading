# Stoxy

**An AI decision-support platform for Indian retail investors.**

Stoxy connects to a user's brokerage account (read-only), explains what their
portfolio is actually doing, and helps them think before they trade. It is
deliberately *not* a prediction engine or a tip service: every surface is built
around calibrated, sourced, auditable information, and the system is designed to
say **"I don't know"** rather than guess.

```
                      ┌──────────────────────────────┐
                      │   Next.js 15 / React 19 UI   │
                      │  26 pages · 102 components   │
                      └──────────────┬───────────────┘
                                     │ REST (JWT)
                      ┌──────────────▼───────────────┐
                      │   FastAPI · 102 routes       │
                      │   Supabase JWT middleware    │
                      └──────────────┬───────────────┘
                                     │
      ┌──────────────┬───────────────┼───────────────┬──────────────┐
      ▼              ▼               ▼               ▼              ▼
┌───────────┐  ┌───────────┐  ┌────────────┐  ┌───────────┐  ┌──────────┐
│  Broker   │  │ Portfolio │  │ Assistant  │  │    ML     │  │  Digest  │
│ Zerodha   │  │  Mirror   │  │  26 tools  │  │ XGBoost   │  │  News /  │
│ Groww     │  │  Health   │  │ agentic    │  │ quantile  │  │ Earnings │
│ Upstox    │  │  Tax/XIRR │  │ loop       │  │ + calib.  │  │ Sectors  │
└─────┬─────┘  └─────┬─────┘  └─────┬──────┘  └─────┬─────┘  └────┬─────┘
      │              │              │               │             │
      └──────────────┴──────────────┼───────────────┴─────────────┘
                                    ▼
                    ┌───────────────────────────────┐
                    │  Compliance gate (mandatory)  │
                    │  output guard + advice class. │
                    └───────────────┬───────────────┘
                                    ▼
                         SQLite / Postgres + pgvector
```

Every LLM response exits through a single compliance gate. There is no code path
that returns model text to a user without passing it.

---

## Why this project is interesting

Most portfolio apps are CRUD over a broker API. The hard parts here are the
guarantees, not the screens:

| Problem | Approach |
|---|---|
| An LLM that talks about money will eventually give advice | Single mandatory egress gate: 25 regex patterns + an advice classifier. Enforced structurally — an AST test walks every file in `services/`, finds each LLM provider call, and fails if one isn't routed through the guard. |
| ML models that look good in backtest and fail live | 6-gate promotion policy. A model ships only if it beats threshold, previous version, baseline, and a walk-forward check, with a healthy fit and a stable val/test gap. **`NO_TRADE` is a valid, honest output.** |
| Silent data corruption | Upstream feeds (yfinance, Screener.in) return duplicate or wrong-series data intermittently. Read-time sanitizers + lag-invariant duplicate detection degrade to a constituent average rather than serving a plausible-but-wrong number. |
| Feature leakage | Forbidden-column checks on `future`/`forward`/`next`/`target` patterns, mandatory lags on news/macro features, and a >95% accuracy tripwire. |
| Money math being "roughly right" | Tax lots, XIRR, and P&L are property-tested with Hypothesis under a dedicated `money` marker. |
| Regulatory lane (SEBI) | The product is information + education, never advice. The classifier and guard enforce it mechanically instead of relying on prompt wording. |

### Test suite

```
1249 passed, 29 skipped, 12 xfailed in 24s
```

Runs offline with no credentials — that's enforced in CI, which installs no
secrets. A test that needs a live key or the network is a test you can't trust.

124 test files across 10 layers. The notable tier is `tests/invariants/` — seven
files pinning properties that must hold across every change:

| File | Guarantees |
|---|---|
| `test_auth_invariants.py` | protected routes 401 without a valid JWT; expiry and `Bearer` prefix enforced |
| `test_tier_invariants.py` | paid features never leak to a free tier |
| `test_broker_invariants.py` | adapters stay read-only; tokens never logged |
| `test_llm_invariants.py` | no LLM output bypasses the compliance gate |
| `test_money_invariants.py` | money math exact; partial failures degrade, never 500 |
| `test_ml_invariants.py` | promotion gates and leakage guards cannot be loosened |
| `test_db_invariants.py` | schema/persistence contracts |

---

## Quickstart

Requires Python 3.11+ and Node 20+. **No API keys, no broker account, and no
network are needed** — the demo seed and the test suite run fully offline.

```bash
git clone https://github.com/<you>/stoxy.git && cd stoxy

python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                      # every value is optional

python -m scripts.init_sqlite             # create the DB
python -m storage.migrations.runner       # apply 24 migrations
python -m scripts.seed_demo               # seed a demo portfolio

STOXY_LOCAL_SQLITE=true uvicorn api.main:app --port 8000
```

API docs at **http://localhost:8000/docs**.

```bash
cd dashboard-ui && npm install && npm run dev    # http://localhost:3000
```

Run the tests:

```bash
pytest                       # full suite, offline, ~25s
pytest -m invariant          # just the invariant tier
```

### Docker

```bash
docker compose up --build              # API on :8000, SQLite, no credentials
docker compose --profile full up       # + Postgres (pgvector) + Redis
```

### Deployment probes

| Endpoint | Purpose |
|---|---|
| `GET /health/live` | Liveness — dependency-free; failure means "restart me" |
| `GET /health` | Readiness — **503** when the database is unreachable, so a broken instance leaves the load-balancer rotation |

Both bypass auth so an orchestrator can probe before credentials exist. Every
field is measured per request; config flags are booleans only, never values.

CI (`.github/workflows/ci.yml`) runs the suite, typechecks and builds the
frontend, builds the image, and asserts the container reports healthy.

### Demo mode

`scripts/seed_demo.py` writes a synthetic, deliberately imperfect portfolio
(IT-concentrated, one large loser) so the analysis surfaces have something real
to say. With `SUPABASE_JWT_SECRET` blank, auth falls back to a local dev user
that owns exactly this portfolio:

```bash
curl -H "Authorization: Bearer dev" localhost:8000/portfolio/holdings
curl -H "Authorization: Bearer dev" localhost:8000/portfolio/health
```

All demo prices are a fixed synthetic snapshot, not live market data.

---

## What's built

**Broker integration (read-only).** Zerodha (Kite Connect OAuth) and Groww
(API-key + TOTP) are functional; Upstox has an adapter pending app registration.
Tokens are AES-encrypted in a local vault and redacted from every log.

**Mirror** — return attribution, behavioral pattern detection, and a "bleed
report" quantifying what habits cost. **Portfolio Health** — concentration,
sector weights, volatility, and risk contribution. **Tax** — tax-lot ledger with
corporate-action replay, LTCG harvest suggestions, money-weighted XIRR vs
benchmark.

**Chat** — an agentic loop over 26 tools (holdings, fundamentals, news, sector
comparison, scenarios). Portfolio data never enters a retrieval query, and
retrieval combines SQLite FTS5 with pgvector embeddings when Postgres is
configured.

**ML** — XGBoost directional models plus quantile regressors for probabilistic
scenarios, with isotonic calibration and a coverage map so the UI only surfaces
symbols whose models actually passed governance. Nothing is hardcoded: coverage
expands as models pass.

---

## Honest scope

A portfolio repo should be clear about what is production-grade and what isn't.

**Solid:** API layer and routing; auth and tier gating; the output guard and its
adversarial suite; money math; broker adapters for Zerodha and Groww; the
invariant test tier; data-corruption guards.

**Working but rough:** ML coverage is thin — most (symbol, horizon) pairs
correctly resolve to `NO_TRADE` under the promotion gates, which is the honest
result, not a bug. Fundamentals ingestion depends on sources that throttle, so
some metrics are derived with plausibility bands and suppressed when inputs are
unreliable (see `_fundamentals` in `services/digest/symbol_digest.py`).

**Scaffolding only — not wired into anything meaningful:** `feature_store/`
(Feast), `intraday/`, `FnO/`.

**Deployable, not deployed:** there's a container, a compose stack, CI, and
readiness/liveness probes, and CI asserts the built image serves a healthy
`/health`. But this has never run in a production environment — no load
testing, no horizontal-scale validation, and no observability beyond logs.
Without Redis, broker OAuth CSRF state falls back to an in-process dict, so
multi-worker deployments need `REDIS_URL` set.

**Known constraints** are documented inline rather than hidden — e.g.
`dir_acc_val` in the model registry actually stores *test* accuracy, a naming bug
preserved for artifact compatibility.

---

## Regenerating data

The ML feature/model artifacts are build products (gigabytes) and are not in
git. Tests that need the real dataset are marked `requires_generated_data` and
auto-skip when it's absent, so a clean clone is green.

```bash
python -m pipelines.daily_eod_pipeline        # daily incremental
python -m pipelines.training_stocks_pipeline  # full retrain (long, needs network)
```

---

## Layout

```
api/              FastAPI routers (102 routes)
services/         broker, portfolio, mirror, assistant, llm, tax, risk, digest, retrieval
stocks/           ingestion, feature engineering, training, calibration, backtesting
dashboard-ui/     Next.js 15 app (26 pages, 102 components)
tests/            124 files; invariants/ contract/ integration/ unit/ money/
storage/          SQLite + 24 ordered migrations
docs/             architecture and ML notes
```

~70k lines of Python, ~20k of TypeScript.

---

## Disclaimer

Educational and informational software. Not investment advice, and not a
registered investment advisory service. Nothing here is a recommendation to buy
or sell any security. Market data comes from third-party sources and may be
delayed, incomplete, or wrong.

## License

MIT — see [LICENSE](LICENSE).
