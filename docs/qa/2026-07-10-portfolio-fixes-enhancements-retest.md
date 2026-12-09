
# Portfolio Page — Fixes + Enhancements Re-Test (2026-07-10)

Live browser re-test of the Portfolio DNA page after the bug-fix + enhancement rounds. Verified rendered UI against the `/portfolio/overview`, `/portfolio/attention`, `/scenarios/portfolio` payloads on the real 27-position portfolio.

**Headline:** Almost everything landed and the page is materially better — the enhanced hero, honest scenario card, health trend, biggest-lever, edge line, and the coverage relabel all verified. **But I found one CRITICAL new regression: the page intermittently white-screens (full crash) on load**, plus one half-applied relabel. The crash must be fixed before beta — it takes down the entire page, not one card.

> **✅ RESOLVED — re-tested 2026-07-10 (both fixes verified live).** The crash and the BUG 1 residual are both fixed. See the "Re-test resolution" section at the bottom.

---

## 🔴 CRITICAL (NEW) — the Portfolio page intermittently crashes to a white screen

On one load the page rendered a Next.js runtime error overlay and **nothing else**:

```
Runtime TypeError: Cannot read properties of undefined (reading 'length')
src/components/portfolio/ConcentrationWarnings.tsx (18:18)
  → if (warnings.length === 0)
Call stack: ConcentrationWarnings → PortfolioPage (page.tsx:547)
```

**Reproduced as intermittent:** a subsequent reload rendered fine. So it's load-dependent, not deterministic.

**Root cause (traced in code):**
- `page.tsx:326` — `const h = overview?.health`; `page.tsx:547` — `<ConcentrationWarnings warnings={h.concentration_warnings} />`.
- The render is gated by `showIntelligence` (needs `!!h`), but **`h` can be a partial/empty object that is still truthy** — the `/portfolio/overview` fan-collect degrades `health` to `{}` when `decompose_from_holdings` misses its **3.5s wall-clock deadline** (`overview.py::_DEADLINE`). Then `h = {}` (truthy → passes the guard), `h.concentration_warnings = undefined`, and `ConcentrationWarnings` (line 18) calls `.length` on `undefined` → throw → **the whole page unmounts to the error overlay.**
- I verified both states live: a warm fetch returned `health.concentration_warnings` fully populated (5 warnings); a cold load crashed. Same user, minutes apart. This is exactly the fan-collect-deadline non-determinism we've seen elsewhere, now with a hard-crash consequence because the component has no guard.

**Why it's beta-blocking:** a real user on a cold cache / slow decompose gets a blank white Portfolio page with a dev error (or a blank in prod) — the USP surface, dead, intermittently. This is the single most important fix.

**Fix (two layers):**
1. **Frontend, immediate:** default the prop — `ConcentrationWarnings({ warnings = [], ... })` and/or guard `warnings?.length`. One line; prevents any white-screen regardless of payload. **Audit every portfolio child component for the same unguarded `.length`/`.map` on a possibly-absent field** — this class of crash will recur elsewhere (positions_detail, sector_exposure, etc.) whenever health degrades.
2. **Backend, durable:** the overview fan-collect should not return a *partial* `health` that's truthy-but-missing required keys. Either return a complete health block or an explicit `health: null` / `degraded: true` flag the page checks — so "degraded" renders a graceful "computing your analysis…" state, never a half-object that crashes consumers.

---

## 🟠 BUG 1 — only HALF fixed (relabel didn't reach the positions table)

The covered/not-yet-covered relabel landed on the **mix bars**: SECTOR EXPOSURE and MARKET-CAP MIX now correctly say **"Not yet covered 68.0%"** (was "Unknown"), and the false "SECTOR CONCENTRATION: Unknown 68%" warning is **gone** (now 5 real warnings). ✓

But the **Positions table directly below still labels every out-of-universe holding's sector as "Unknown"** — `MPL Unknown 37.5%`, `MTNL Unknown`, `VIPIND Unknown`, … 23 rows. So the same page shows "Not yet covered" in the bars and "Unknown" in the table, for the identical concept. The self-contradiction is reduced but not eliminated. **Fix:** relabel the positions-table sector cell "Unknown" → "Not yet covered" (or "—") for out-of-universe symbols, matching the bars.

---

## ✅ Verified FIXED / SHIPPED (live)

| Item | Status | Evidence on page |
|---|---|---|
| **BUG 3** — Quality "Mid-cap" typo | ✅ FIXED | Quality (ROE) legend now "High 59% · **Mid** 10% · Low 32%" |
| **GAP 4** — mix-bar denominators | ✅ FIXED | All four bars normalize to % of covered (Sector 40/32/19/10, Cap 50/50, Quality, Valuation all ~100%), consistent |
| **GAP 5** — hero P&L | ✅ (partial) | Hero now shows **Total P&L −₹7,756 · Day P&L +₹185**. (XIRR/vs-NIFTY live in the attribution block, not the hero glance — acceptable, minor) |
| **GAP 6** — only 2 "worth a look" | ✅ FIXED | Now 3: ZODIACVEN (loser) · MPL (concentration) · BHAGCHEM (tax) |
| **GAP 8** — 5.2 vs 5.25 drift | ✅ FIXED | One-liner no longer cites effective_n; Composition card is the single source (5.25) |
| **V1** — scenario cone | ✅ **excellent** | "Range of outcomes · next month — Not enough of your holdings have a calibrated model yet… 27 of 27 aren't modelled… We never show a made-up range." Honest degrade, no fake 0% band (`/scenarios/portfolio` returns model_coverage 0 for this all-micro-cap book) |
| **V3** — behavioral teaser | ✅ | Mirror section renders inline (archetype Oversizer, 41 bps/yr) for this user |
| **V4** — "Your edge" | ✅ | "YOUR EDGE — sector OTHER, +2.2% avg return, 69% win rate across 143 trades" |
| **V5** — health trend | ✅ | Health badge shows sparkline + **▲6** (28→34); API `trend:{spark:[28,34],delta_7d:6}` |
| **V6** — biggest lever | ✅ | "BIGGEST LEVER — Concentration is your lowest component (6/25): top 5 are 78%… highest-impact lever." No BUY/SELL |
| **V7** — out-of-universe hook | ✅ | "…they gain full signals, scenarios and quality/valuation as they enter it. Their price and P&L are still tracked below." |
| **V9 (static)** — reference frame | ✅ | "a diversified equity book typically runs 12–15 effective names, top-5 under ~40%" |
| **V12** — "Today" line | ✅ | "TODAY — DAVANGERE −7.3%, MPL +5.4% moved most in your book" |
| **BUG 1 (bars)** — coverage relabel | ✅ | Mix bars + concentration warning fixed (positions table pending — see above) |

That's a strong hit rate — the enhancements are real and on-brand (the V1 honest-degrade and V6 lever are exactly right).

---

## Confirmed still-deferred (as decided — not bugs)

- **Attention feed is tax-only** (4× LTCG "5d") — guardian/events/news empty for this micro-cap user; events strand globally empty per the deferred V8 decision. Working as decided.
- **BUG 2 (LTCG dates)** — non-issue confirmed earlier; the "5d" is real per-lot timing (was "10d" days ago, correctly counting down).
- **XIRR/Performance panels** — "not enough trade history" despite 186 trades exist; this is the known `has_trade_history` gating inconsistency (XIRR panel says none, Mirror uses 186). Worth reconciling but not new. **→ RECONCILED 2026-07-10 (see "XIRR reconciliation" below).**

---

## Verdict & priority

**The enhancement round is a clear success on content** — the page now answers "what could happen / what to fix / how I behave / how it's trending," and does it honestly (the scenario card's "we never show a made-up range" is the honesty USP at its best). **But it is not shippable until the crash is fixed**, because that crash intermittently blanks the entire USP surface.

**Fix before beta, in order:**
1. **CRITICAL crash** — guard `ConcentrationWarnings` (+ audit siblings for the same pattern); make the overview return complete-or-null health, never a partial truthy object. This is the one true blocker.
2. **BUG 1 residual** — relabel the positions-table "Unknown" → "Not yet covered" so the page is internally consistent.

Everything else verified good. Once the crash is fixed and re-tested across ~10 cold loads (to confirm the intermittency is gone), the page is beta-ready on the portfolio surface.

### Verification notes
- Crash: `ConcentrationWarnings.tsx:18` `warnings.length` on undefined; `page.tsx:326` `h=overview?.health`, `:547` passes `h.concentration_warnings`; overview `_DEADLINE=3.5s` degrades health to partial. Reproduced crash + clean render on consecutive loads.
- `/portfolio/overview.dna`: health 34, trend {spark:[28,34],delta_7d:6}, biggest_lever (concentration), three_things [loser,concentration,tax].
- `/scenarios/portfolio`: model_coverage_pct 0, all bands 0, symbols_with_model [] → card degrades honestly.
- Positions table sector cell still "Unknown" for 23 out-of-universe rows; mix bars say "Not yet covered".

---

## Re-test resolution (2026-07-10) — both open items FIXED and verified

Re-tested live after the fixes. Both the critical crash and the BUG 1 residual are resolved, confirmed at both the code and runtime layers.

### 🔴 CRITICAL crash — FIXED (verified two layers + load-hammered)
- **Frontend guard (code):** `ConcentrationWarnings({ warnings = [], ... })` now defaults the prop, with an inline comment explaining the prior white-screen. The `.length` can no longer throw on an absent list. ✅
- **Backend durability (code + runtime):** `overview.py` now gates on a complete health shape ("graceful 'still computing'" path). **Runtime proof:** fired `/portfolio/overview` **8× rapidly — 8/8 returned complete health** (`concentration_warnings` present + array, 9 health keys, `any_partial: false`). The 3.5s-deadline partial-payload that triggered the crash no longer occurs.
- **Load hammer:** reloaded `/portfolio` **5 consecutive cold loads — 0 crashes**, every load rendered the full page (hero + health + composition). The intermittent white-screen from the prior run did not reproduce once.

### 🟠 BUG 1 residual (positions table "Unknown") — FIXED
- **Code:** `PortfolioHealthPanel.tsx` maps sector `"Unknown"` → `"Not yet covered"` (const `NOT_COVERED`, with a hover title "Outside Stoxy's current NSE-500 coverage — expanding").
- **Runtime proof:** on the rendered page, `"Not yet covered"` appears **25×** and the string `"Unknown"` appears **0×** anywhere — the positions table, mix bars, and warnings now use one consistent framing. The self-contradiction is fully gone.

### Verdict
**The portfolio surface is now beta-ready.** All prior bugs (BUG 1/3/4/5/6/8) and the enhancements (V1/V3/V4/V5/V6/V7/V9-static/V12) are verified shipped, and the one true blocker — the intermittent crash — is fixed at both layers and held across an 8× API + 5× cold-load stress test. Nothing on the portfolio page is currently blocking beta.

---

## XIRR reconciliation (2026-07-10) — the "not enough trade history" contradiction, root-caused + fixed

The deferred "XIRR/Performance panels say none while Mirror uses 186" item was root-caused to **three distinct causes**, not one:

1. **XIRR user value null (real code bug — FIXED).** `xirr.py` defaulted to the **current** financial year; the user's 186 trades are all in FY 2025-26 (0 in FY 2026-27), so it computed nothing and the panel told a user who imported 186 trades to *"import your tradebook."* **Fix:** since-inception fallback — when the default current-FY window has < 2 cashflows but the user has trade history, XIRR now widens to their full history (labelled *"Since inception (2025–26)"*). Live proof on the real user: `user_xirr_pct 22.31%`, `trade_count 186`, `since_inception true` (was `null` / 0). An explicit `fy=` is still honoured. TDD: `tests/test_portfolio_xirr.py` (5 tests).
2. **XIRR benchmark null (real code bug — FIXED).** `xirr.py` hardcoded `stocks/outputs/ohlcv_raw/NIFTY50_ohlcv.parquet` (does not exist) while NIFTY data lives at `data/ohlcv/`. **Fix:** benchmark now sources NIFTY via `price_loader` (the single normalized loader), removing the wrong path + naive parquet read.
3. **Performance panel empty (environment/data artifact — LEFT, by decision).** The seeded NIFTY series ends ~2025 while the app clock is 2026-07-10, so the recent window has zero trading days (`insufficient_history`). Not a logic bug — renders once market data is current. Benchmark XIRR is also `null` in this env for the same stale-data reason (the path fix is proven by `test_benchmark_sources_nifty_via_price_loader` against valid data).

**Frontend:** `XirrVsBenchmark.tsx` now shows the actual `window_label` (FY or "Since inception"), only prompts "import your tradebook" when the user genuinely has **zero** trades, and says "since inception"/"this FY" correctly.

