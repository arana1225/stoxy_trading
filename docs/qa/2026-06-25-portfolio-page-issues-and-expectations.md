# Portfolio Page — Issues, Analysis & Expectations

_Date: 2026-06-25 · Audited live on the real 27-position portfolio (₹6,563, as of 26 May) · Companion to `2026-06-25-portfolio-intelligence-audit-and-vision.md`_

This doc is a standalone summary: (1) the bugs/issues found, (2) the analysis behind each, (3) what I expect this page to become. The Portfolio page is the product's USP — the goal is to show the **DNA of a user's investments** so they never need a separate screener, news site, or per-stock research portal.

---

## 1. Issues & bugs (ranked by severity)

### 🔴 P0 — Credibility-breaking (the page looks broken without these)

| ID | Issue | Where | Analysis / root cause |
|---|---|---|---|
| **B1** | **96.8% of portfolio shows "Unknown" sector** (and "Unknown-cap 84%") | Risk tab, sector exposure, market-cap mix | `stocks/config/sector_map.yaml` maps only ~5 symbols. **0 of the 27 holdings are classified** — not even LICI or TATASTEEL. `config/nse500_symbols.json` has 504 names but the classification isn't applied to held symbols, especially the small/micro-caps real users hold. Makes the entire sector/risk intelligence read as broken. **The keystone fix — most of Layer 1 depends on it.** |
| **B2** | **ROE renders as "1170%"** (range shown as "1140%–2400%") | Statistical Indicators block, per-holding card | `BulletChart.tsx:23` does `value * 100` for `unit:"pct"`, but ROE is already a percentage (11.7 → 1170%). The Valuation block right below shows the same ROE correctly as 11.70%. Pure display bug; trivial fix; outsized trust damage. |
| **B3** | **Most positions show "—" for beta / vol / sensitivities** | Risk tab, per-position table | Only TATASTEEL (the one NIFTY-universe name) has risk data; the other 26 small-caps are blank. Risk model only covers the NIFTY universe. |
| **B4** | **Portfolio-level risk numbers are misleading** ("VaR ₹4", "daily vol 0.04%", "beta −0.26") | Risk tab header | These are computed off the *one* covered stock (TATASTEEL = 3.2% of portfolio). A ₹6,563 small-cap portfolio shown as near-zero risk is the opposite of true — small-caps are high-vol. Honest, but misleading by omission. |

### 🟠 P1 — Quality gaps (works, but under-delivers vs the USP)

| ID | Gap | Analysis |
|---|---|---|
| **G-a** | No top-level portfolio "story" | Header is just "₹6,563 across 27 positions." No health grade, no one-line DNA, no "what changed and why", no "what needs attention." |
| **G-b** | No performance / XIRR / benchmark | Backend has `xirr.py`, `performance.py`, money-weighted XIRR-vs-benchmark — none surfaced. User can't answer "am I beating the NIFTY?" — the most basic portfolio question. |
| **G-c** | Mirror gated behind a separate page + Console import | Attribution, behavioral patterns, hidden edges, bleed report — the richest DNA intelligence — is a teaser link, not integrated. This is the moat, hidden. |
| **G-d** | No tax intelligence on-page | `tax/harvest.py`, `lot_ledger.py`, `holding_period.py` exist (LTCG harvest, STCG/LTCG per lot) — nothing shown. High-value, India-specific. |
| **G-e** | No prioritized "what should I look at" | Concentration warnings shown (good) but the user must read 27 rows to find what matters. No "here are the 3 things needing attention." |
| **G-f** | ML predictions / scenarios not surfaced | Coverage flags computed for Pro+ but not displayed. |
| **G-g** | Per-stock news shows "no recent news in our index" | The web_search/news fix that now works in chat isn't wired into the holding card. |

### What's already good (keep + build on)
- The **expandable holding card** is the right pattern: STOXY READ narrative + What's-Happening + percentile indicator bars + Valuation-vs-NIFTY + Sector Context chart + Corporate Actions + Ask-Stoxy. This is exactly "don't make me go to Screener."
- **Concentration warnings** are clear and honest (LICI 12.8%, MPL 37.4%, top-5 = 77.6%).
- Consistent **"decision support, not advice"** framing.
- Per-holding **52W range bar + avg-cost sparkline**.

---

## 2. Analysis — the core insight

**The intelligence engine is ~80% built but mostly not shown — and the one data gap (B1, sector classification of real holdings) makes what IS shown look broken.**

The backend already computes nearly everything needed for a best-in-class portfolio page, but it's scattered across services that the page doesn't surface:

| Capability | Service (exists) | On the page today? |
|---|---|---|
| Holdings + P&L + concentration | `portfolio/overview`, `risk/decomposer` | ✅ yes |
| XIRR + performance vs benchmark | `portfolio/xirr`, `portfolio/performance` | ❌ no |
| Return attribution | `mirror/attribution` | ❌ gated |
| Behavioral patterns (the moat) | `mirror/behavioral_clf` | ❌ gated |
| Bleed report | `mirror/bleed_report` | ❌ gated |
| Tax harvest / lot ledger / holding period | `tax/harvest`, `lot_ledger`, `holding_period` | ❌ no |
| Real-time risk alerts | `guardian/engine` | partial (overview pulls some) |
| Rebalance gap | `rebalance` | ❌ no |
| Holdings news (now working) | news pipeline + web_search | ❌ not wired to card |
| ML coverage / predictions | coverage flags | ❌ not displayed |

So the work is mostly **surfacing and orchestrating what exists**, plus the B1 classification fix that everything depends on. This is a favorable position: the hard part (the intelligence) is done; the gap is presentation.

**Why it matters strategically:** Screener shows you *a stock*. Perplexity shows you *the news*. A broker shows *your holdings as a list*. None synthesize all three around the user's actual money. This page can be the only place that does — and that synthesis, tied to the connected broker + behavioral history, is the moat a price war can't copy.

---

## 3. Expectations — what this page should become

The organizing principle: the page should answer, top to bottom, **the five questions every investor actually has**, about *their* holdings, so they never leave:

1. **How am I doing?** → performance, vs benchmark, attribution
2. **What is my portfolio made of?** → the DNA: sector / cap / quality / valuation / factor / risk fingerprint
3. **What needs my attention now?** → prioritized risks, events, news, tax actions
4. **Why is each holding moving?** → per-stock research, in-place
5. **What could I do about it?** → decision-support (rebalance, harvest, trim) — never "buy X"

### Target structure (5 layers)

- **Layer 0 — Portfolio DNA header (hero, net-new):** value + day P&L + total P&L + **XIRR + a vs-NIFTY badge** + a **health grade (0–100 / A–F)** + a one-line LLM-composed DNA sentence (_"A concentrated, small-cap-heavy, high-volatility portfolio with one position driving 37% of your risk and most of your losses"_) + **"3 things to look at."**
- **Layer 1 — DNA fingerprint (upgrade Risk tab → Composition):** sector mix (needs B1), market-cap mix, quality mix, valuation mix, factor tilt, **real diversification score** ("27 names but 77.6% in top-5 = effectively ~3 stocks"), and risk-contribution by position (needs B3).
- **Layer 2 — Performance & behavioral DNA (surface Mirror inline):** equity curve vs NIFTY, return attribution, **behavioral patterns tied to the user's own trades** (the moat — ungate it), bleed report.
- **Layer 3 — Needs-attention feed ("never leave" layer):** tax actions (harvest, LTCG timing), holdings events calendar (earnings/ex-div/board), holdings-scoped news (wire G-g), guardian alerts, rebalance gap.
- **Layer 4 — Per-stock depth (already strong):** keep the expandable card; fix B2 (ROE), wire holdings news (G-g), pre-load Ask-Stoxy with that holding's context.

### Build order

**P0 — credibility (do first):** B1 sector/cap classification for all held symbols → B2 ROE display bug → B3/B4 risk coverage (compute or honestly label small-cap risk).
**P1 — the DNA hero:** Layer 0 header → Layer 1 composition fingerprint.
**P2 — the moat, surfaced:** Layer 2 performance vs benchmark + attribution + behavioral DNA (ungated).
**P3 — the "never leave" layer:** Layer 3 attention feed (tax + events + news + guardian + rebalance) → per-stock news wired + Ask-Stoxy context handoff.

### The one-line goal
Turn the page from **"a broker screen with extras"** into **"the DNA of my investments"** — the single place a user studies their holdings, their risk, their behavior, the news that affects them, and what they could do about it, without opening another tab. Fix P0 first; it's what stands between the current page and that promise.
