# Portfolio Intelligence — Current-State Audit + "Investment DNA" Vision (2026-06-25)

**Goal:** make the Portfolio page the USP — a true *intelligence engine* that shows the DNA of a user's investments so they never need to leave for a screener, news site, or per-stock research. This doc has two parts: (1) honest audit of the page as it stands today, (2) a prioritized design vision grounded in what the backend can already deliver.

---

## PART 1 — Current-state audit (tested live on the real 27-position portfolio)

**The page is more built than I expected.** It already has a Holdings tab (gainers/laggards/movers + expandable rows), a Watchlist tab, and a Risk tab. Each expanded holding is genuinely rich: a "STOXY READ" narrative, What's-Happening plain-English, Statistical Indicators with percentile bars, Valuation-vs-NIFTY, a Sector Context relative-performance chart, Risk Contribution, Corporate Actions, Recent News, and an "Ask Stoxy" hook. That's a strong skeleton.

**But the experience is undermined by data-coverage and a few bugs that make it look broken for a real Indian retail portfolio.** This matters enormously because the page's credibility *is* the product.

### Blocking issues (these make the page look broken)

**B1 — 96.8% of the portfolio is "Unknown" sector.** Root cause confirmed: `stocks/config/sector_map.yaml` has only ~5 symbols mapped, and **none of this user's 27 holdings are in it** — not even LICI or TATASTEEL, which are obviously classifiable. So "Sector exposure: Unknown 96.8%", "Unknown-cap 84%", and the entire Risk-tab sector breakdown read as broken. For a product whose pitch is portfolio intelligence, a portfolio that's 97% "Unknown" is the single most damaging thing on the page. **This is the #1 fix.** (The `config/nse500_symbols.json` has 504 names — the classification pipeline exists but isn't applied to held symbols, especially the small/micro-caps real users hold.)

**B2 — ROE renders as 1170%.** `BulletChart.tsx` line 23 multiplies a "pct" value by 100, but ROE is already a percentage (11.7 → "1170.00%"), and the universe range shows "1140%–2400%". The Valuation block right below shows the same ROE correctly as 11.70%. A visible 1170% ROE destroys trust instantly. Display bug, easy fix.

**B3 — Most positions show "—" for beta/vol/sensitivities.** Only TATASTEEL (the one NIFTY-universe name) has beta/vol; the other 26 small-caps are blank. The Risk tab's per-position table is mostly empty dashes. Weighted beta of −0.26 and daily vol 0.04% are computed off the *one* covered stock, so the portfolio-level risk numbers are misleading (they describe 3% of the portfolio).

**B4 — Portfolio-level risk numbers are near-meaningless for this portfolio.** "1-Day VaR ₹4", "Daily vol 0.04%", "Weighted beta −0.26" — all artifacts of only TATASTEEL having risk data. A user with a ₹6,563 small-cap portfolio is being shown almost-zero risk, which is the opposite of true (small-caps are high-vol). Honest, but misleading by omission.

### Quality gaps (page works but under-delivers)

- **G-a. No top-level portfolio "story."** The header is just "₹6,563 across 27 positions." There's no single-glance DNA: no overall health grade, no "your portfolio in one line," no diversification score, no "what changed since yesterday and why."
- **G-b. No performance over time / XIRR / benchmark.** The backend HAS `xirr.py`, `performance.py`, and money-weighted-XIRR-vs-benchmark — none surfaced here. A user can't see "am I beating the NIFTY?" — the most basic portfolio question.
- **G-c. Mirror is gated behind a separate page + Console import.** Attribution, behavioral patterns, hidden edges, bleed report — the richest "DNA" intelligence — is a teaser ("Open Mirror →"), not integrated.
- **G-d. No tax intelligence on-page.** `tax/harvest.py`, `lot_ledger.py`, `holding_period.py` exist (LTCG harvesting, STCG/LTCG split per lot) — nothing on the page. This is high-value and India-specific.
- **G-e. No actionable "what should I look at" layer.** Concentration warnings are shown (good) but there's no prioritized "here are the 3 things about your portfolio that need attention" — the user has to read 27 rows to find them.
- **G-f. ML predictions / scenarios not surfaced** for Pro+ even though coverage flags are computed.
- **G-g. Per-stock news is "no recent news in our index"** — the web_search/news fix that now works in chat isn't wired into the holding card.

### What's genuinely good (keep + build on)
The expandable holding card is the right pattern — narrative + percentile bars + valuation-vs-benchmark + sector chart + corp actions is exactly "don't make me go to Screener." Concentration warnings are clear and honest. The "decision support, not advice" framing is consistent. The 52W range bar + avg-cost sparkline per holding is good.

---

## PART 2 — The "Investment DNA" vision: maximize value, grounded in what's buildable

The organizing idea: **the page should answer, in descending order, the five questions every investor actually has** — and answer them about *their* holdings so they never leave:
1. **How am I doing?** (performance, vs benchmark, attribution)
2. **What is my portfolio actually made of?** (the DNA — sector/cap/factor/quality/risk fingerprint)
3. **What needs my attention right now?** (prioritized risks, events, news, tax)
4. **Why is each holding moving?** (per-stock research, in-place)
5. **What could I do about it?** (decision-support: rebalance, harvest, trim — never "buy X")

Mapped to a layered page:

### Layer 0 — The Portfolio DNA header (the hero, net-new)
Replace "₹6,563 across 27 positions" with a **one-glance DNA strip**:
- **Total value + day change + total P&L + XIRR** (have: xirr.py, performance.py)
- **vs NIFTY badge** — "You're +4.2% vs NIFTY this year" or "−8% behind" (have: XIRR-vs-benchmark)
- **A Portfolio Health grade** (A–F or 0–100) rolled from concentration + diversification + quality + risk (have: decompose + health). One number the user checks daily.
- **"Your portfolio in one line"** — an LLM-composed DNA sentence: *"A concentrated, small-cap-heavy, high-volatility portfolio with one position (MPL) driving 37% of your risk and most of your losses."* (have: decomposition + the chat composer.)
- **"3 things to look at"** — prioritized: biggest concentration, biggest bleeder, nearest event/tax action. (have: all the inputs.)

### Layer 1 — The DNA fingerprint (upgrade the Risk tab into "Composition")
Make the portfolio's *makeup* visual and honest:
- **Sector mix** (FIX B1 first — classify all held symbols), **market-cap mix** (large/mid/small/micro — real retail portfolios are small-cap-heavy and should be *told* that), **quality mix** (how much of your money is in high-ROE vs low-ROE names), **valuation mix** (cheap vs expensive weighted), **factor tilt** (momentum/value/quality lean).
- **Risk contribution by position** (FIX B3 — compute beta/vol for small-caps too, or honestly label "high-vol micro-cap" when no model). Show *which positions drive portfolio risk*, not just weight.
- **Diversification score** + "you have 27 names but 77.6% in top-5 — effective diversification is ~3 stocks."

### Layer 2 — Performance & attribution (surface Mirror inline, don't gate it)
- **Equity curve vs NIFTY** over time (have: performance.py).
- **Return attribution** — which holdings/sectors made and lost you money (have: mirror/attribution.py).
- **Behavioral DNA** — "you tend to oversize and hold losers (disposition effect)" tied to *their* trade history (have: behavioral_clf.py). This is the moat — surface it, don't hide it behind a Console-import wall. At minimum show what's computable from holdings now, and make the import a 1-tap upgrade.
- **Bleed report** — "you're losing ~X bps/yr to [pattern]" (have: bleed_report.py).

### Layer 3 — Attention & actions (net-new orchestration of existing services)
A prioritized **"Needs attention"** feed, portfolio-scoped:
- **Guardian alerts** (have) — real-time risk interventions.
- **Tax actions** (have: harvest.py) — "₹X harvestable loss before Mar 31", "MPL crosses to LTCG in 12 days, holding now saves 7.5% tax."
- **Events** (have: portfolio_events) — earnings, ex-dividend, board meetings for *your* holdings, in one calendar.
- **Holdings-scoped news** (FIX G-g — wire the now-working news/web_search) — "2 of your holdings had news today" with the why.
- **Rebalance copilot** (have: rebalance.py) — "your portfolio drifted; here's the gap vs your target" (decision-support, no stock picks).

### Layer 4 — Per-stock depth (already strong; close the gaps)
Keep the expandable card; fix B2 (ROE), wire G-g (news), and make "Ask Stoxy" pre-loaded with that holding's context so the chat moat connects to the page.

---

## Prioritized roadmap (what to build, in order)

**P0 — credibility (the page looks broken without these):**
1. **B1 sector/cap classification for ALL held symbols** — biggest single fix; without it the DNA is "Unknown." Extend the classifier to run over held symbols at sync, including small-caps (yfinance sector + the auto-classify LLM fallback that already exists).
2. **B2 ROE display bug** (BulletChart double-×100) — trivial, high trust impact.
3. **B3/B4 risk coverage** — compute beta/vol for non-NIFTY names (or label honestly as "high-vol small-cap, no model") so portfolio risk numbers aren't driven by one stock.

**P1 — the DNA hero (the differentiator):**
4. **Layer 0 header** — value + XIRR + vs-NIFTY + health grade + one-line DNA + "3 things to look at." This is what makes the page feel like an intelligence engine on first open.
5. **Layer 1 composition fingerprint** — sector/cap/quality/valuation/factor mix + real diversification score.

**P2 — the moat, surfaced:**
6. **Performance vs benchmark + attribution** (Layer 2) inline.
7. **Behavioral DNA** surfaced (not gated) — the thing no competitor has.

**P3 — the "never leave" layer:**
8. **Attention feed** (Layer 3): tax actions + events + holdings news + guardian + rebalance, prioritized.
9. **Per-stock news wired** (G-g) + Ask-Stoxy context handoff.

---

## Why this wins (the strategic point)

Screener shows you *a stock*. Perplexity shows you *the news*. A broker shows you *your holdings as a list*. **None of them synthesize all three around YOUR money.** Stoxy's Portfolio page can be the only place that says: "Here's what your portfolio is made of, how it's really doing vs the market, the 3 things that need your attention, why each holding is moving, and what you could do — all without naming a stock to buy." That synthesis, tied to the connected broker + behavioral history, is the moat. The backend already computes ~80% of it; the work is **surfacing and orchestrating** what exists (plus the sector-classification fix that everything else depends on).

The honest gap: the intelligence engine is mostly *built* but mostly *not shown* — and the one data gap (sector classification of real holdings) makes what IS shown look broken. Fix P0, then the page goes from "broker screen with extras" to "the DNA of my investments" — which is exactly the USP.

### Method notes
- Audited live on the real 27-position portfolio (₹6,563, as of 26 May).
- B1 root cause verified: 0 of 27 holdings in `sector_map.yaml` (5 symbols); nse500 list has 504 but classification not applied to held names.
- B2 verified in `BulletChart.tsx:23` (`value*100` on already-percentage ROE).
- Capability inventory confirmed present but unsurfaced: mirror/ (attribution, behavioral, bleed, edge), tax/ (harvest, lot_ledger, holding_period), portfolio/ (xirr, performance), guardian/, rebalance, risk/decomposer, sector rotation, ML coverage flags.
