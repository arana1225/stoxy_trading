# Stoxy QA Agent — Stage 2 Architecture

> Stage 2 deliverable. Read-only planning. No test code, no scaffolding, no installs.
> Builds on `qa-agent/discovery-report.md` (empirical ground truth for all counts and paths).
> Pre-approved decisions D-1 through D-9 are baked in. Anything that disagrees with CLAUDE.md
> defers to discovery (and is flagged in the reconciliation column below).
>
> Date: 2026-05-27 · Branch: `feature/stoxy-pro-patch`

---

## 0. Pre-approved decisions baked into this architecture

| ID | Decision | Encoded as |
|---|---|---|
| D-1 | Supabase auth → local ES256 keypair + mocked JWKS | Fixtures in §2.6 / fakes in §1 |
| D-2 | Kite → FastAPI fake server at `qa-agent/fakes/fake_kite_server.py` | §2.6 broker block |
| D-3 | `VAULT_DEV_KEY` → fresh 64-char random hex per run; verify bytes ≠ plaintext | §2.6 vault block + INV-BROKER-001 |
| D-4 | Fixture symbols → RELIANCE, TCS, HDFCBANK, ICICIBANK, ZOMATO; ~100 rows each | §2.6 features block |
| D-5 | Hypothesis depth → 100 in pre-commit (`@settings(max_examples=100)`), 10k nightly (`@pytest.mark.nightly` + `max_examples=10_000`) | §2.3 execution modes |
| D-6 | Bug write-back → CRITICAL only, `[QA]`-prefixed, appended to `CLAUDE.md ## Blockers` | §2.4 + §2.8 |
| D-7 | **NO CI.** Local only. `qa.yml` removed; Stage-3 acceptance criterion #11 dropped | §2.3 execution modes + Stage-3 acceptance update (below) |
| D-8 | 27-test adversarial gap → enumerated as a Stage-2 design deliverable in `test-plan.md`; implementation deferred to Stage 3 | `test-plan.md` §B |
| D-9 | Pytest unblocked — `./venv311/bin/pytest` runnable; 3× health-check captured | §Test health baseline (below) |

### Stage-3 acceptance criteria amendment (D-7)

Original criterion 11 ("CI workflow file committed") is **removed**. Stage 3's acceptance list becomes the 10 items below; nothing in `.github/workflows/` is created or modified by the QA agent.

1. Full invariant suite passes 10 runs in a row, zero flakes.
2. Output-guard adversarial suite green at current count (29) **and** the 27 new cases enumerated in `test-plan.md §B` are landed and green.
3. Money-math property tests run with 1k examples in <30s.
4. Each integration vertical passes 5 runs, zero flakes.
5. 2 Playwright tests pass 5 runs, zero flakes.
6. Self-heal demo logged to ledger.
7. Triage demo: invariant failure halts suite and appends to `## Blockers` (with `[QA]` prefix).
8. `qa invariants` runs in <45s.
9. `qa pre-commit` runs in <90s.
10. Ledger valid JSON, conforms to schema v2; a teammate could resume from `architecture.md` + ledger alone.

---

## 1. Test taxonomy + coverage targets

Source of truth for layer boundaries and target metrics.

| # | Layer | Framework | Where | Target |
|---|---|---|---|---|
| 1 | Invariant (gates, guards, auth, output guard, leakage guard) | pytest + hypothesis | `tests/invariants/` | 100% of invariants in `test-plan.md §A` (north-star list from discovery §1) |
| 2 | Unit (services, helpers, pure functions) | pytest | `tests/unit/` | ≥80% line coverage of `services/` and `core/` (excluding `stocks/`) |
| 3 | Money math (property-based, paisa-exact) | pytest + hypothesis | `tests/money/` | All of `services/tax/`, `services/portfolio/xirr.py`, `services/risk/position_sizer.py`, `services/assistant/rebalance.py`, `services/mirror/attribution.py` |
| 4 | Integration (router + DB + JWT) | pytest + httpx + fakes | `tests/integration/` | ≥70% of 99 active routes |
| 5 | Contract (response schemas) | pytest + pydantic models | `tests/contract/` | 100% of routes consumed by `dashboard-ui/src/lib/api.ts` |
| 6 | Broker (OAuth, vault, postback, sync) | pytest + fake Kite server | `tests/broker/` | 100% of OAuth + postback + token-expiry paths |
| 7 | LLM safety (guard, orchestrator, advice classifier) | pytest + recorded LLM cassettes | `tests/llm_safety/` | 100% of output-guard patterns (22 imperative) + 56 adversarial cases (29 existing + 27 new per D-8) |
| 8 | Pipeline smoke (training + EOD shape only) | pytest (skips heavy IO) | `tests/pipeline/` | Both pipelines import cleanly + run their pre-train sanity check against fixture symbols |
| 9 | Dashboard E2E (top-8 user flows) | Playwright | `dashboard-ui/tests/e2e/` | Top-8 flows per `test-plan.md §C` |
| 10 | Dashboard smoke (page loads + no console errors) | Playwright | `dashboard-ui/tests/smoke/` | All 25 page.tsx routes load + 1 critical chart per page renders without console error |

**Reconciliation note (vs CLAUDE.md):** the CLAUDE.md "16-pattern / 56-test / 93-route / 19-page / migrations 0001–0009" figures are stale. The correct counts (22 patterns / 29 existing adversarial tests / 99 active routes / 25 pages / migrations 0001–0016 with 0007 absent) are what this taxonomy targets. See discovery §1, §2.F, §7 (R-9, R-10, R-11, R-12).

---

## 2. Execution modes

Five modes. Each is a thin orchestration layer that picks pytest markers and node selection. The Stage-3 `qa-agent/runner.py` will implement these; here we only specify the contract.

| Mode | What it runs | Hard budget | Hypothesis depth | Trigger |
|---|---|---|---|---|
| `qa invariants` | `tests/invariants/` only | < 45 s | n/a (deterministic) | manual / pre-merge floor |
| `qa pre-commit` | invariants + unit + money (fast path) | < 90 s | `@settings(max_examples=100)` | local before commit |
| `qa pr-check` | + integration + contract + broker + llm_safety + dashboard smoke | < 10 min | 100 examples | manual before review |
| `qa nightly` | full suite + dashboard E2E + pipeline smoke + flake re-check + deep money math | < 60 min | `@settings(max_examples=10_000)` gated by `pytest.mark.nightly` | manual / scheduled by user |
| `qa on-demand <surface>` | single surface or single test path | n/a | inherits invoking mode | targeted debugging |

**No CI runner.** All five modes are local. No GitHub Actions, no CircleCI, no scheduled job. Per D-7.

---

## 3. Triage decision tree (deterministic, applied by `qa-agent/triage.py` in Stage 3)

```
1. Test failed.
   ├─ Retry 2 more times (3 total runs of just that nodeid).
   │  └─ Passes on retry → FLAKY → quarantine → ledger.known_flakes[].push → do NOT fail the suite.
   └─ Still failing → proceed to step 2.

2. Classify by test layer:
   ├─ tests/invariants/* failed → SEVERITY: CRITICAL
   │  - halt the rest of the suite
   │  - append to qa-agent/ledger.json open_bugs[] with severity=critical
   │  - append a [QA]-prefixed line to CLAUDE.md ## Blockers (D-6)
   │  - no self-heal, ever.
   ├─ tests/money/* hypothesis property failed → SEVERITY: CRITICAL
   │  - save minimised counterexample to ledger
   │  - halt, ledger, Blockers
   ├─ tests/llm_safety/* adversarial failed → SEVERITY: CRITICAL
   │  - halt, ledger, Blockers (safety boundary)
   └─ tests/broker/* failed → SEVERITY: HIGH
      - ledger, Blockers iff the broken path is on the OAuth-token-postback critical chain;
        otherwise ledger only.

3. Otherwise, match error signal:
   a. Infra signal (DB connect, port collision, OOM, Anthropic API outage,
      Playwright browser launch) → INFRA
      - halt suite, surface to user, do NOT mark as bug.
   b. Test-bug signal (selector mismatch, fixture drift, snapshot diff)
      → TEST-BUG
      - attempt self-heal per §4 whitelist ONLY.
      - if outside whitelist → ledger as TEST-BUG, do NOT auto-heal.
   c. Real-bug signal (assertion on biz logic, 5xx response, contract mismatch)
      → REAL-BUG
      - FIRST: reconcile against discovery §7 Known-Issues table (R-1 through R-15)
        AND the CLAUDE.md Known Gotchas / API Risks lists.
        ├─ If matches a known issue → ledger.known_issues_seen[] entry, action="noted, not bug"
        │   (e.g. 5 corrupted sector parquets, dir_acc_val naming lie, etc.)
        └─ If new → ledger.open_bugs[] with severity=med|high, report to user.
                    Do NOT modify any application code under any circumstances.

   d. Unmatched → UNKNOWN → quarantine, ledger, report. Honest uncertainty.
```

**Operating rule:** when classifying, the agent must call out *which step* of the tree the failure landed in, in its end-of-turn report. No fuzzy "looks like a flake" handwaving.

---

## 4. Self-heal whitelist (anything not listed is forbidden)

MAY auto-update:

- Playwright selectors **only when** role+name uniquely identify the element (single match in DOM, no ambiguity).
- Snapshot files for purely cosmetic diffs (whitespace, image hash with no pixel diff > threshold).
- Recorded fixture refresh for yfinance / Finnhub / NSE / Screener.in when schema changed but the contract test still passes against the new shape.
- Recorded LLM cassettes (Anthropic / Gemini under `qa-agent/cassettes/llm/`) when the prompt is byte-identical and the new response still passes the output guard.

MUST NOT modify (zero exceptions):

- Any file under `services/`, `api/`, `stocks/`, `pipelines/`, `storage/`, `core/`, `feature_store/`, `intraday/`, `FnO/`, `dashboard-ui/src/`.
- Any config under `stocks/config/`, `config/`, `sector_map.yaml`.
- Any migration under `storage/migrations/`.
- `services/llm/output_guard.py` or any of its regex patterns — even if a test "demands" relaxation, that requires human review.
- `CLAUDE.md` outside the `## Blockers` append path (and only for severity=critical, with `[QA]` prefix).
- `docs/session_state.md`, `docs/playbook/PROGRESS.md` — never.
- `.env`, `model_registry.json`, any `.db`, `.parquet`, `.joblib`, `.png`, `.csv` under `stocks/outputs/` or `outputs/`.
- `package.json`, `pyproject.toml`, `requirements.txt` — propose only, never install or pin.

Self-heal must always log the heal action to `ledger.fix_history[]` with `actor: "qa-agent.self_heal"`, `before`, `after`, and `reason`.

---

## 5. Fixture + mock strategy (concretised with D-1 through D-4)

### 5.1 Supabase JWT (D-1)

- Test-only ES256 keypair generated once per session (private key never written to disk; held in pytest fixture memory).
- `qa-agent/fakes/fake_supabase_jwks.py` exposes the public key at `/.well-known/jwks.json`-equivalent route, signed with the same `kid` the JWT uses.
- Module under test (`services/auth/middleware.py`) gets its `SUPABASE_URL` monkeypatched to the fake JWKS origin and `SUPABASE_JWT_SECRET` set to a non-placeholder value so dev-bypass does NOT fire (we want real verification under test).
- Helper fixtures (Stage 3):
  - `valid_jwt(tier='free' | 'pro' | 'pro_plus', sub='user-abc', exp=+1h)`
  - `expired_jwt(tier='pro', exp=-1m)`
  - `malformed_jwt()` — returns a non-JWT string.
  - `valid_jwt_for_other_user(sub='other-user-xyz')` — used in cross-user data access tests.
- A separate `dev_bypass_env` fixture sets `SUPABASE_JWT_SECRET=""` (or `"your-jwt-secret"`, or `"placeholder"`) and asserts injection of `UserClaims(id="dev-user-local", tier="pro")` per INV-AUTH-002. The placeholder set lives in `services/auth/middleware.py:62`.

### 5.2 Kite Connect (D-2)

- `qa-agent/fakes/fake_kite_server.py` — FastAPI app mimicking:
  - `GET /connect/login` (returns `request_token=<test>` redirect).
  - `POST /session/token` (returns access_token + public_token + user_id + login_time).
  - `GET /portfolio/holdings`, `GET /portfolio/positions`, `GET /orders` (return fixtures from `tests/fixtures/external/kite/`).
  - `POST /postback` simulator that emits HMAC-signed bodies for the postback handler.
- Test-only env vars `STOXY_KITE_API_KEY=test_kite_key`, `STOXY_KITE_API_SECRET=test_kite_secret`. Never the production values.
- The real `kiteconnect` SDK talks to the fake server (its `root_url` is monkeypatched), so the rate limiter, serialisation, and error paths exercise their actual code.

### 5.3 Token Vault (D-3)

- Per test run: `VAULT_DEV_KEY = secrets.token_hex(32)` (64 hex chars).
- Encryption-at-rest assertion (INV-BROKER-001): after `ZerodhaTokenVault.store(user_id, token)`:
  1. Open the test temp SQLite directly with the `sqlite3` stdlib.
  2. `SELECT access_token_enc, public_token_enc FROM user_broker_tokens WHERE user_id=?`.
  3. Assert `row["access_token_enc"] != token.encode()` and `len(row["access_token_enc"]) > len(token) + 12` (nonce + AEAD tag overhead).
  4. Assert round-trip via `vault.retrieve(user_id)` returns the original plaintext.

### 5.4 Feature parquets (D-4)

- Symbols: `RELIANCE`, `TCS`, `HDFCBANK`, `ICICIBANK`, `ZOMATO`.
  - RELIANCE: Energy/Telecom hybrid, large cap.
  - TCS: IT — exercises NO_TRADE / coverage-map EXPERIMENTAL path (per discovery, IT signal is weak by design).
  - HDFCBANK + ICICIBANK: BankNifty pair → exercises concentration warning (≥30% sector).
  - ZOMATO: New-age, currently classified as `Unknown` per session_state — exercises the sector-fallback path.
- ~100 rows each; committed under `tests/fixtures/features/`.
- Generated by Stage-3 `scripts/build_test_fixtures.py` (deterministic from a seed, NOT live yfinance).
- All sector / fundamental / corp-action columns present and labelled with deterministic test values; no future-looking columns.

### 5.5 Database (per-test isolation)

- Fixture: `tmp_db_path` resolves to `tests/.tmp/test_{worker_id}_{uuid}.db`.
- Schema bootstrap: run `storage.migrations.runner.apply_all()` (or equivalent) which applies 0001–0016, skipping the intentionally-absent 0007 gap (R-12).
- Patch strategy:
  - `storage.db.get_connection()` → factory returns connection to `tmp_db_path`.
  - `services.db.session.engine` → `create_engine("sqlite:///" + tmp_db_path)` with the WAL/synchronous/foreign_keys pragmas applied via the existing event listener.
  - Module-level constants (any module that captures the path at import time) → `monkeypatch.setattr(module, "_DB_PATH", tmp_db_path)`.
- Per-test cleanup deletes `*.db`, `*.db-wal`, `*.db-shm`.

### 5.6 LLM providers

- Mock at `services.llm.claude_provider.complete()` / `acomplete()` / `complete_with_tools()`.
- Cassette playback under `qa-agent/cassettes/llm/<test_id>/<turn_n>.json`.
- A `claude_provider=None` variant fixture exercises the graceful-degradation path (INV-LLM-006).
- A `tool_loop_forever()` fixture variant returns a tool-call that always asks to be re-called, to assert orchestrator `max_rounds=10` terminates (INV-LLM-009).
- Default posture: live network calls disabled. Live tests gated by `@pytest.mark.live`, skipped unless `--run-live` is passed.

### 5.7 Time

- `freezegun` for any test touching: market hours, tax LTCG/STCG 365-day boundary, XIRR, Kite 6 AM IST token expiry, JWT 1h expiry, JWKS 86400 s cache TTL.
- Default freeze in fixture: `freeze_time("2026-05-27T09:30:00+05:30")` (NSE open).

### 5.8 Redis

- Not started by default. Broker CSRF in-process dict fallback is the default-exercised path (R-2).
- `@pytest.mark.requires_redis` class — skipped if a localhost Redis isn't reachable.

### 5.9 External market data

- Recorded fixtures under `tests/fixtures/external/`:
  - `yfinance/{SYMBOL}_history.json` — for `yfinance.download` monkeypatch.
  - `finnhub/{SYMBOL}_news.json`.
  - `nse/fii_dii_YYYY-MM-DD.json`.
  - `screener/{SYMBOL}.html`.
- Refresh cadence: quarterly or when a contract test flags drift. Recorded fixtures live under git LFS-equivalent (raw files, since they're small).

---

## 6. Ledger schema (`qa-agent/ledger.json` — Stage 3 creates this)

```json
{
  "version": 2,
  "updated_at": "ISO-8601",
  "invariants": [
    {
      "id": "INV-AUTH-001",
      "surface": "auth",
      "description": "Every protected route returns 401 on missing/invalid/expired JWT",
      "test_id": "tests/invariants/test_auth.py::test_missing_jwt_returns_401",
      "last_pass": "2026-05-27T10:00:00Z",
      "consecutive_passes": 0
    }
  ],
  "known_flakes": [
    {
      "test_id": "...",
      "first_seen": "...",
      "occurrences": 0,
      "quarantined": true,
      "reason": "..."
    }
  ],
  "open_bugs": [
    {
      "id": "BUG-001",
      "discovered_at": "...",
      "test_id": "...",
      "surface": "broker|llm|money|ml|api|dashboard|auth|tier|db",
      "signature": "minimal failure signal",
      "severity": "low|med|high|critical",
      "is_known_issue": false,
      "claude_md_reference": null,
      "reproduction": "exact pytest nodeid + env"
    }
  ],
  "known_issues_seen": [
    {
      "issue": "R-3: 5-bad-sector-parquets",
      "test_id": "...",
      "last_hit": "...",
      "action": "noted, not bug"
    }
  ],
  "fix_history": [
    {
      "ts": "...",
      "actor": "qa-agent.self_heal | qa-agent.human | qa-agent.report",
      "test_id": "...",
      "kind": "selector_update|snapshot_refresh|cassette_refresh|fixture_refresh",
      "before": "...",
      "after": "...",
      "reason": "..."
    }
  ],
  "coverage_history": [
    {
      "date": "ISO-8601",
      "invariants_pct": 0.0,
      "by_surface": {
        "auth": 0.0, "broker": 0.0, "llm": 0.0, "money": 0.0,
        "ml": 0.0, "api": 0.0, "dashboard": 0.0, "tier": 0.0, "db": 0.0
      }
    }
  ],
  "compaction_handoff": {
    "last_qa_action": "Stage 2 planning written (architecture.md, test-plan.md)",
    "next_qa_action": "Await user approval of dependency proposal; then Stage 3 scaffold",
    "open_critical_bugs": []
  }
}
```

Ledger update contract:
- Every test run appends to `coverage_history` (one entry per `qa pr-check` or `qa nightly`).
- Every triage outcome touches exactly one of `open_bugs`, `known_flakes`, or `known_issues_seen`.
- `compaction_handoff` is updated on every Stage boundary.

---

## 7. Compaction integration (Stage 3 will wire this; defined here)

At the end of any QA stage or before any `/compact`:

1. Update `qa-agent/ledger.json` — `updated_at`, `compaction_handoff`, and the relevant arrays.
2. Append a `## QA Infrastructure` subsection (or update if it exists) under `## What Has Been Shipped` in `CLAUDE.md`. The subsection should list: which test layers are scaffolded, current invariants_pct, last known-good `qa pr-check` timestamp.
3. **Critical bugs only:** append a single line to `## Blockers` in `CLAUDE.md`, prefixed `[QA] `, with the bug id and surface. Example:
   ```
   - [QA] BUG-014 (broker): token vault writes plaintext when VAULT_DEV_KEY is empty string — see qa-agent/ledger.json BUG-014.
   ```
   Lower severities (low/med/high non-critical) stay in `qa-agent/ledger.json` and are surfaced in the agent's end-of-turn report only.
4. If QA is the active work, update `## Resume From` in `CLAUDE.md` to point at `qa-agent/ledger.json compaction_handoff.next_qa_action`.

Files that QA is NEVER allowed to write outside this protocol: `docs/session_state.md`, `docs/playbook/PROGRESS.md`, any `services/` / `api/` / `stocks/` / `dashboard-ui/src/` file.

---

## 8. Test health baseline (D-9 — pytest 3× runs)

Captured 2026-05-27 with `./venv311/bin/pytest tests/ --tb=short -q`.

| Run | Result | Runtime |
|---|---|---|
| 1 | **215 passed**, 0 failed, 3 warnings | 5.58 s |
| 2 | **215 passed**, 0 failed, 3 warnings | 5.05 s |
| 3 | **215 passed**, 0 failed, 3 warnings | 4.91 s |

**Health summary:**
- Pass rate: 645 / 645 = 100% across 3 consecutive full-suite runs.
- Flake rate: 0. No test order dependency observed.
- No hangs. All three runs completed in well under the 5 min ceiling. Mean 5.18 s, σ ≈ 0.28 s.
- Warnings (3, identical across runs):
  - `schemas/feedback.py:21` — Pydantic V1 `@validator` decorator deprecated. Pre-existing; not a QA bug.
  - `schemas/alert.py:15` — Pydantic V1 `class Config` deprecated. Pre-existing.
  - `pydantic/_internal/_config.py:386` — `orm_mode` renamed to `from_attributes`. Pre-existing.

**Tests collected per file** (`grep -cE "^def test_"`, plus parametrised cases multiplying out):
- `test_attribution.py` — 17 fns
- `test_behavioral_clf.py` — 23 fns
- `test_chat_router.py` — 24 fns
- `test_edge_finder.py` — 19 fns
- `test_news_safety.py` — 4 fns
- `test_output_guard.py` — 29 fns (which expand to many more with `@pytest.mark.parametrize`)
- `test_portfolio_overview.py` — 4 fns
- `test_position_sizer.py` — 20 fns
- `test_token_expiry.py` — 4 fns
- `test_wave1_e2e.py` — 27 fns
- **Total: 171 function bodies, 215 collected cases.**

The 215 / 171 delta is parametrised cases (mostly in `test_output_guard.py`, where the English/Hinglish/Devanagari imperative parametrize triplets multiply out).

**Implication for Stage 3:** existing tests are healthy and fast. The QA harness can safely take a hard dependency on the current passing baseline as the "0-flake floor" — any new flake introduced by scaffolding is a Stage-3 regression to fix immediately, not absorb.

---

## 9. Dependency proposal (USER APPROVAL REQUIRED before Stage 3 install)

Do not install yet. List below is the proposed dependency surface; agent will not run `pip install` or `npm install` without explicit go-ahead.

### Python (add to `requirements.txt` or a new `requirements-dev.txt`)

| Package | Version (pinned floor) | Needed for | Layers consuming |
|---|---|---|---|
| `pytest` | `>=8.0, <9` | base runner; already implicitly present via venv (running clean today) | all |
| `pytest-asyncio` | `>=0.23, <1` | `async def test_*` for FastAPI route + orchestrator | integration, llm_safety, broker |
| `httpx` | `>=0.27, <1` | `httpx.AsyncClient` against FastAPI `app=` for protected-route tests | integration, contract, broker |
| `hypothesis` | `>=6.100, <7` | property-based tests; D-5 depth toggle | money, invariants (some) |
| `pytest-xdist` | `>=3.5, <4` | parallel runs for `qa pr-check` (per-test temp DB makes this safe) | all |
| `freezegun` | `>=1.5, <2` | time freezing for tax/XIRR/token-expiry/JWKS-cache | money, broker, invariants |
| `pytest-mock` | `>=3.12, <4` | ergonomic mocker fixture; alternative to bare monkeypatch | unit, integration |
| `deepdiff` | `>=7, <9` | structured diff in contract tests + ledger comparisons | contract |
| `pyjwt[crypto]` | `>=2.8, <3` | ES256 signing for fake JWTs (D-1) | auth fixtures |
| `cryptography` | `>=46, <47` | ES256 keypair generation; AEAD test helpers; already a transitive dep | auth fixtures, broker |

Total new Python deps: **10** (a couple may already be transitive — agent will verify before install).

> **Pin correction (2026-05-28, during Stage 3.1 dependency install):** the
> original proposal pinned `cryptography>=42, <44`, but the existing
> `pyopenssl 26.0.0` in this venv requires `cryptography<47,>=46.0.0`.
> The realised install therefore landed on `cryptography>=46,<47`. No
> downstream behavior change — ES256 keypair generation and AEAD helpers
> both work identically across the 42→46 range; this note simply records
> the actual pin in flight so the install is reproducible.

### Frontend (add to `dashboard-ui/package.json` devDependencies)

| Package | Version | Needed for | Layers consuming |
|---|---|---|---|
| `playwright` | `^1.45.0` | browser automation engine (CLI + binaries) | dashboard smoke + E2E |
| `@playwright/test` | `^1.45.0` | test runner + assertions, expect.toHaveScreenshot | dashboard smoke + E2E |

Total new frontend deps: **2**. Vitest is intentionally **not** in the initial proposal — Playwright covers the smoke + E2E surface; Vitest can be added later if component-level unit testing emerges as a gap.

### What is NOT being added (deliberately)

- `pytest-cov` — coverage measurement is deferred until Stage 4; for Stage 3 the invariant pass-count + targeted assertions are the success metric, not line coverage.
- `responses` / `respx` — fake Kite + fake JWKS are full FastAPI apps (D-2 / D-1), so we don't need a separate HTTP mocking library.
- `vitest` — see above.
- Any CI tooling — per D-7, no CI.

**Action expected from user:** review the 12 packages, confirm the version floors, then explicit go-ahead before Stage 3 runs `pip install -r requirements-dev.txt` and `npm install --save-dev playwright @playwright/test`.

---

## 10. Stage boundary

Stage 2 ends here. Deliverables landed:

- `qa-agent/architecture.md` (this file).
- `qa-agent/test-plan.md` (sibling).
- 3× pytest baseline captured above.
- Dependency proposal for user review.

Do not proceed to Stage 3 until the user explicitly approves the dependency list and the 27-test adversarial enumeration in `test-plan.md §B`.
