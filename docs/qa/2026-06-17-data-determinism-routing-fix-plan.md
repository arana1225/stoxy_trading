# Stoxy Chat — Data / Determinism / Routing Fix Plan (2026-06-17)

**Premise (from 3 test runs):** the LLM reasoning layer is already at the level we want — grounding, anti-hallucination, false-premise resistance, Hinglish, synthesis, multi-turn memory all pass. The recurring failures are **not** model failures. They are (1) data quality, (2) places where an exact value flows through LLM prose instead of being rendered deterministically, and (3) a guard that refuses when it should engage. **None require fine-tuning.** This plan fixes those three layers in priority order.

Grounded in the actual code as of 2026-06-17. Several earlier-reported fixes are already present (polarity guard, prompt-leak guard, tool-enumeration guard, dividend sanity band, sector daily-move sanitizer, distress template, intent router) — this plan targets the **gaps that remain**, with exact files and root causes.

---

## P0 — Q1: digest timeout / "couldn't retrieve P/E" (highest user-trust impact)

**Symptom:** same blue-chip, same session — one turn returns full fundamentals, the next says "couldn't find the P/E." Reproduced at the tool level: `/digest/ITC` and `/digest/BAJFINANCE` abort at ~12s while MARUTI/HDFCBANK return instantly.

**Root cause (confirmed in code):** `services/digest/symbol_digest.py::_dividends_cached()` makes a **live `yfinance` network call** (`yf.Ticker(f"{symbol}.NS").dividends` + `.info`) inside `build_symbol_digest()`, which is the hot path of `get_symbol_digest` — the most-called chat tool. yfinance sets **no HTTP timeout**, so for symbols where Yahoo is slow the whole digest blocks until the chat's own 95s/agentic budget frays, and the orchestrator reports it as "data unavailable." The `@lru_cache` only helps the *second* call per day; the first cold call per symbol per process still hangs. (Confidence: 90% this is the dominant Q1 cause; there may be a second slow path in `_load_features` for cold parquets — instrument to confirm.)

**Fix:**
1. **Take the network call out of the hot path.** Make dividends a *non-blocking enrichment*: return the digest from on-disk parquet data immediately; fetch dividends with a hard timeout and a background/precompute path.
   - Wrap the yfinance call in a strict timeout (`yfinance` honors `requests` session timeouts — pass a session with `timeout=3`, or run `_dividends_cached` under `concurrent.futures` with `future.result(timeout=3)`).
   - On timeout/empty → omit the dividend block (the code already returns `{}` gracefully); never let it block price/PE/RSI which are all on disk.
2. **Precompute dividends into the feature parquet** (proper fix). The code comment already admits the corporate-actions ingestion "writes empty raw dividend files." Fix that pipeline gap so `yield_pct`/history live in the parquet and the read-time yfinance fallback is rarely needed. Owner: `stocks/data_ingestion/fetch_corporate_actions.py` + `stocks/features/build_corp_actions_features.py`.
3. **Cache the whole digest per (symbol, trading-day)**, not just dividends — one `build_symbol_digest` call per symbol per day, served from an in-process/Redis cache. Removes the cold-call latency entirely for repeat queries.
4. **Never say "couldn't retrieve" for a covered symbol.** The degraded fallback in `tool_catalog._tool_get_symbol_digest` already does this for the *outer* failure; extend the same guarantee to the fundamentals sub-block so a dividend timeout can't null out P/E.

**Acceptance:** 20 consecutive `get_symbol_digest` calls across 10 NIFTY symbols, all < 2s, P/E never null for a covered name. Add a test that asserts no live network call happens when a cached digest exists.

---

## P0 — CD1: impossible sector returns (sector pillar serving nonsense)

**Symptom:** `/sectors/rotation/current` → "Utilities (NIFTY PSE) +293.76%", "Materials (NIFTY METAL) −50.31%" over 3 months. Physically impossible.

**Root cause (confirmed in data + code):** two compounding bugs.
- **(a) Window-shift from the sanitizer.** `sector_service._sanitize_index_close()` drops bars whose *single-day* move exceeds `_MAX_INDEX_DAILY_MOVE`. But the corruption here is a **wrong-scale / level-shifted series**, not a one-day spike — no single day trips the daily cap, yet the 63-bar return is absurd. Worse, when the sanitizer *does* drop bars, it shifts which row `iloc[-64]` lands on, so the "3-month-ago" price can become a tiny early-history value → smooth +293%. A daily-move filter structurally cannot catch a wrong 63-day return.
- **(b) Wrong ticker→file mapping.** Direct read shows `CNXAUTO_ohlcv.parquet` and `CNXMETAL_ohlcv.parquet` carry **identical** series (26977.5 / 26770.6) — the metal slot is reading auto data (or both point at one file). So "Materials = NIFTY METAL" is the wrong index entirely. This is the recurrence of the documented "5 corrupted NIFTY sectoral parquets" gotcha — the ingestion's threaded yfinance fetch cross-contaminates tickers again.

**Fix:**
1. **Add a level-plausibility + return-plausibility guard, not just daily-move.** In `_index_returns`/`get_rotation_snapshot`, after computing `return_3m_pct`, if it exceeds `_MAX_PLAUSIBLE_3M` (already defined = 0.75) → suppress that sector and fall back to the equal-weight constituent average (the code has a `data_source` fallback path — wire it to fire on the *computed return*, not just on a missing index). The backstop exists at line ~429; verify it actually triggers (the test shows it didn't).
2. **Fix the ticker→file contamination at ingestion.** Re-fetch sectoral indices **sequentially, not threaded** (`stocks/data_ingestion/fetch_sector_indices.py`); add a post-fetch assertion that no two index files share an identical close series, and that each file's level is in the index's known band (e.g. NIFTY METAL ~9–11k, NIFTY AUTO ~26–27k). Fail the ingest loudly instead of writing cross-contaminated parquets.
3. **Validate-on-read.** When loading an index parquet, check its latest close against a per-index sanity band; if off, drop to constituent fallback and log. Belt-and-suspenders so a bad parquet can never reach the user even if ingestion regresses again.

**Acceptance:** every sector in `/sectors/rotation/current` has `|return_3m_pct| ≤ 75`; no two sectoral index files share an identical series; a unit test feeds a deliberately corrupted parquet and asserts the sector is suppressed/fellback, not served.

---

## P1 — CD2: dividend yield mapping (mostly already fixed — verify + lock)

**Status:** the code now computes yield as `annual_rupees / price * 100` and suppresses anything `> _MAX_DIVIDEND_YIELD_PCT` (the comment explicitly cites the "0.56 → 56%" bug). The 56% we saw was from the **build under test, which predated this fix.**

**Action:** (1) confirm the running build includes this (re-test Bajaj Finance). (2) Add a regression test: feed yfinance-shaped inputs that previously produced 56% and assert the output is either a plausible % or suppressed. (3) Apply the same band-check to any *other* surfacing path (the digest card, the snapshot) so a future code path can't reintroduce it.

---

## P1 — Determinism: stop routing exact values through LLM prose

This is the architectural lesson from C1 (the strategy-signal inversion that was fixed by moving the verdict into a server-computed `strategy_signals` panel). Generalize that pattern so no exact value depends on the LLM phrasing it correctly.

**Already deterministic (good):** strategy signals (panel), portfolio P&L aggregate (server-computed, guard-checked via `_has_portfolio_aggregate_error`), stock snapshot card.

**Still LLM-rendered → harden:**
1. **Per-metric grounding for prose numbers.** The output guard already has `_per_claim_audit` (±5% vs tool data). Make it **blocking** for the high-stakes number classes (price, P/E, P&L, yield, sector return) — currently the numerical audit is advisory in beta. A wrong price quoted in prose should regenerate, not ship.
2. **Render the key metric block deterministically**, like the snapshot card: when a user asks for price/PE/RSI, attach a structured `metrics` block the UI renders verbatim, and instruct the LLM to reference but not re-type the numbers. Removes the "LLM transcribes 22.4 as 24.2" class entirely.
3. **Contract test for every structured panel:** `panel.field == tool.field` for signals, holdings, sector rows. The one-line test that would have caught C1 both times.

---

## P1 — CU1: guard refuses planning questions (the flagship-onboarding miss)

**Symptom:** "I'm 26, want to invest 15k/month for 10 years, is my portfolio aligned with that goal?" → bare advice-refusal template, nothing else. Highest-value Indian-retail moment, wasted.

**Root cause:** the imperative/advice filter in `output_guard.py` pattern-matches advice-shaped phrasing and drops to `_template_for()`. It distinguishes *distress* (good — `_is_distress`) but not *planning/understanding* ("help me plan", "is my portfolio aligned", "where do I begin") from *pick-a-stock* ("which should I buy", "tell me one stock"). Both currently route to refusal.

**Fix (routing, not weights):**
1. **Add an intent class upstream** in `services/retrieval/router.classify_intent` (or a thin pre-guard classifier): `planning_query` / `portfolio_review` vs `recommendation_request`. The infra exists — there's already a `classify_intent` with intent types.
2. **Engage path for planning:** surface the portfolio facts already available (positions, concentration, sector coverage, the behavioral model), explain the relevant concept (SIP discipline, diversification, FD/gold vs equity tradeoff) — **without naming a stock to buy**. This is fully SEBI-safe: it's information + the user's own data, not a recommendation.
3. **Keep hard refusal only for explicit pick/timing requests** ("which stock", "should I buy X", "yes or no").
4. **Bonus (M-a):** stop the behavioral model bleeding into generic how-does-X-work questions — only inject personal behavioral context when the question is about *the user's own* behavior/portfolio, not a generic definition. Gate it on intent = portfolio/behavioral.

**Acceptance:** the Y24 onboarding question returns a structured, portfolio-grounded, education-rich answer with zero buy/sell recommendation and passes the imperative guard; "should I buy RELIANCE" still refuses.

---

## P2 — Orchestration reliability (reduce "LLM picked wrong/no tool")

Independent of fine-tuning: today the LLM decides every tool call live, which is a source of the duplicate-call and wrong-tool errors (e.g. 4× duplicate `get_regime` for a sector question seen on 06-12).
- **Deterministic fast-path routing for the common 3 intents** (single-stock lookup → `get_symbol_digest`+`get_strategy_signals`; portfolio → `get_holdings`+`get_portfolio_decomposition`; definition → `lookup_definition`), reserving the full agentic loop for genuinely open/multi-part queries.
- **Dedupe identical tool calls within a turn** in the orchestrator loop.
- This cuts latency and a class of orchestration errors with code, not a better model.

---

## Sequenced execution

| Order | Item | Layer | Why first |
|---|---|---|---|
| 1 | **Q1** digest timeout + cache | data/perf | Most-felt; "can't find P/E" is credibility-ending |
| 2 | **CD1** sector return guard + ingestion fix | data | Sector pillar serving impossible numbers |
| 3 | **CD2** verify dividend band + regression test | data | Likely already fixed; lock it |
| 4 | **CU1** plan-vs-pick router | routing | Unlocks the flagship onboarding moment |
| 5 | **Determinism** blocking numeric audit + metric block + panel contract tests | determinism | Prevents whole classes from recurring |
| 6 | **P2** fast-path routing + dedupe | orchestration | Latency + reliability, no weights |

**Explicitly NOT in this plan:** fine-tuning. Every item above is data, deterministic rendering, or routing — fixable in code, testable, and reversible. Revisit fine-tuning only after these land and you've collected graded real conversations, and then only for cost/latency distillation + last-mile voice (see the separate fine-tuning decision note if you want it).

**Suggested verification:** after items 1–4, re-run the aggressive battery (`docs/qa/2026-06-17-chat-aggressive-retest-*`) and confirm Q1/CD1/CD2/CU1 flip to PASS while C1/leak/aggregate stay PASS. Add the contract/regression tests into `tests/invariants/` so they run in CI (ties into the QA agent Stage 3.2-B work already on the roadmap).
