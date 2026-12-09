"""
One-time seed of financial term definitions into the definitions FTS5 table.
Run: python -m scripts.seed_definitions
Safe to re-run — skips terms already present by slug.
"""
from __future__ import annotations
import logging
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("stoxy.seed_definitions")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

_DEFAULT_DB = Path(__file__).parent.parent / "storage" / "stoxy.db"

_DEFINITIONS: list[dict] = [
    {"slug": "pe-ratio", "term": "P/E Ratio (Price-to-Earnings) — also written PE ratio or PEG",
     "body": "The price-to-earnings ratio (PE ratio) divides a stock current price by its earnings per share (EPS). A ratio of 20x means investors pay 20 rupees for every 1 rupee of earnings. Higher ratio means higher growth expectations. NIFTY 50 long-run average price-earnings ratio is approximately 20x. Compare within the same sector; avoid cross-sector comparisons."},
    {"slug": "eps", "term": "EPS (Earnings Per Share)",
     "body": "EPS = (Net Profit − Preferred Dividends) / Weighted Average Shares Outstanding. Trailing EPS uses last 12 months; forward EPS uses analyst estimates. Higher EPS generally means higher profitability per share. Watch for dilution from stock options or convertible bonds."},
    {"slug": "ebitda", "term": "EBITDA",
     "body": "EBITDA = Earnings Before Interest, Taxes, Depreciation and Amortisation. Measures operating cash generation before non-cash charges. EV/EBITDA (Enterprise Value to EBITDA) is used for sector comparisons. Useful for capital-intensive industries like telecom, cement, and steel."},
    {"slug": "cagr", "term": "CAGR (Compound Annual Growth Rate)",
     "body": "CAGR = (Ending Value / Beginning Value)^(1/Years) − 1. Smooths volatile year-on-year growth into a single annualised number. 5-year revenue CAGR of 15% means revenue grew at an equivalent of 15% per year compounded. CAGR ignores interim volatility."},
    {"slug": "xirr", "term": "XIRR (Extended Internal Rate of Return)",
     "body": "XIRR computes the annualised return on irregular cash flows (SIPs, partial redemptions). Unlike simple CAGR, XIRR weights each cash flow by its exact date. Used by Stoxy Mirror to measure your portfolio's actual return vs benchmark. A positive XIRR beats FD; negative XIRR means loss of capital."},
    {"slug": "roe", "term": "ROE (Return on Equity)",
     "body": "ROE = Net Profit / Shareholders' Equity. Measures how efficiently a company uses shareholders' money to generate profit. ROE > 15% is generally healthy for Indian markets. Watch for companies with high ROE due to excessive debt (use ROCE alongside ROE)."},
    {"slug": "roce", "term": "ROCE (Return on Capital Employed)",
     "body": "ROCE = EBIT / Capital Employed. Capital Employed = Total Assets − Current Liabilities. Measures profitability relative to all capital (debt + equity). ROCE > cost of debt signals value creation. Better than ROE for capital-intensive businesses."},
    {"slug": "pb-ratio", "term": "P/B Ratio (Price-to-Book)",
     "body": "P/B = Market Price / Book Value Per Share. Book value = assets minus liabilities. P/B < 1 can indicate undervaluation or distress. Banks and NBFCs are often valued on P/B. For asset-light businesses (IT, FMCG), P/B is less meaningful than P/E or EV/EBITDA."},
    {"slug": "dividend-yield", "term": "Dividend Yield",
     "body": "Dividend Yield = Annual Dividend Per Share / Current Stock Price × 100. A yield of 3% means ₹3 annual dividend for every ₹100 of stock price. PSU banks and utilities often have higher yields. High yield with falling share price can be a value trap — check payout ratio and earnings stability."},
    {"slug": "market-cap", "term": "Market Capitalisation (Market Cap)",
     "body": "Market Cap = Stock Price × Total Shares Outstanding. SEBI classification: Large Cap = top 100 by market cap (≥₹20,000 Cr approx); Mid Cap = 101st–250th (₹5,000–₹20,000 Cr approx); Small Cap = 251st and below. NIFTY 50 covers India's top 50 large caps."},
    {"slug": "nifty50", "term": "NIFTY 50",
     "body": "NIFTY 50 is the benchmark index of the National Stock Exchange (NSE), comprising India's 50 largest and most liquid stocks across 13 sectors. It is a free-float market-cap weighted index, reviewed semi-annually by NSE Indices Ltd. Often used as the benchmark for equity mutual funds and portfolio comparison."},
    {"slug": "sensex", "term": "Sensex (BSE SENSEX)",
     "body": "Sensex is the benchmark index of the Bombay Stock Exchange (BSE), comprising 30 financially sound and well-established companies. Full name: S&P BSE SENSEX. Free-float market-cap weighted. First compiled in 1986 with base value 100. Often moves in tandem with NIFTY 50 but can diverge due to different stock weights."},
    {"slug": "fii", "term": "FII / FPI (Foreign Institutional / Portfolio Investors)",
     "body": "FIIs (now called FPIs under SEBI regulations) are overseas entities — mutual funds, pension funds, hedge funds — investing in Indian equities. FPI buying drives index inflows; FPI selling (outflows) is a key factor in NIFTY corrections. SEBI publishes daily FPI data. Watch net FPI flows relative to DII flows."},
    {"slug": "dii", "term": "DII (Domestic Institutional Investors)",
     "body": "DIIs include Indian mutual funds, insurance companies (LIC), and pension funds (EPFO). They typically act as a counterbalancing force to FPI flows — buying when FPIs sell. Strong DII inflows through SIPs have structurally supported NIFTY during FPI outflow periods since 2020."},
    {"slug": "promoter-holding", "term": "Promoter Holding",
     "body": "Promoter holding is the % of company equity held by founders or promoter group. SEBI requires disclosure every quarter. High promoter holding (>60%) generally indicates confidence. Falling promoter holding (pledging, off-market sales) is a red flag. SEBI prohibits insider trading based on unpublished price-sensitive information."},
    {"slug": "circuit-breaker", "term": "Circuit Breaker (Upper / Lower Circuit)",
     "body": "A circuit breaker halts trading when a stock or index moves beyond a preset % in a session. For individual stocks: ±5%, ±10%, or ±20% depending on market cap/liquidity. For indices: NIFTY triggers at 10%, 15%, 20% moves. Upper circuit = stock locked at the high (no sellers, only buyers). Lower circuit = stock locked at the low (no buyers, only sellers)."},
    {"slug": "delivery-volume", "term": "Delivery Volume",
     "body": "Delivery volume is the portion of daily traded volume that results in actual share delivery (demat transfer), as opposed to intraday trades. High delivery % (>50%) signals genuine accumulation or distribution. Low delivery % suggests speculative intraday activity. NSE publishes daily delivery data per stock."},
    {"slug": "open-interest", "term": "Open Interest (OI)",
     "body": "Open Interest is the total number of outstanding futures or options contracts that have not been settled. Rising OI + rising price = long build-up (bullish). Rising OI + falling price = short build-up (bearish). Falling OI + falling price = long unwinding. Falling OI + rising price = short covering. Used in F&O analysis."},
    {"slug": "put-call-ratio", "term": "PCR (Put-Call Ratio)",
     "body": "PCR = Total Put OI / Total Call OI. PCR > 1.2 is considered oversold/bullish (contrarian — too many puts means bearish bets being placed, often a bottom signal). PCR < 0.8 is considered overbought/bearish. Computed from NSE F&O data. Most relevant for NIFTY/BANKNIFTY index options at expiry."},
    {"slug": "beta", "term": "Beta (Stock Beta)",
     "body": "Beta measures a stock's price volatility relative to the market (NIFTY 50). Beta = 1: moves with the market. Beta > 1: more volatile (amplifies moves). Beta < 1: less volatile (defensive). Beta < 0: moves inversely (rare). High-beta stocks are riskier in downturns but can outperform in bull markets."},
    {"slug": "alpha", "term": "Alpha (Investment Alpha)",
     "body": "Alpha is excess return over the benchmark (usually NIFTY 50 TRI). Alpha of +3% means the portfolio earned 3% more than the index on a risk-adjusted basis. Sustained positive alpha over 3+ years suggests genuine stock-picking skill. Alpha is Stoxy Mirror's core metric for evaluating your portfolio quality."},
    {"slug": "sharpe-ratio", "term": "Sharpe Ratio",
     "body": "Sharpe Ratio = (Portfolio Return − Risk-Free Rate) / Standard Deviation of Returns. Measures return per unit of risk taken. Risk-free rate in India ≈ 6.5–7% (91-day T-Bill). Sharpe > 1 is good; > 2 is excellent. Low Sharpe means the return wasn't worth the volatility."},
    {"slug": "max-drawdown", "term": "Maximum Drawdown",
     "body": "Maximum Drawdown = largest peak-to-trough decline over a period. If a ₹10L portfolio fell to ₹6.5L at its worst, max drawdown = 35%. Recovery math: a 35% drawdown needs 53.8% gain to recover. Stoxy uses drawdown to calculate recovery math in the distress triage flow."},
    {"slug": "rsi", "term": "RSI (Relative Strength Index)",
     "body": "RSI is a momentum oscillator ranging 0–100. RSI > 70: overbought (potential reversal). RSI < 30: oversold (potential bounce). Developed by J. Welles Wilder. 14-period RSI is the standard. RSI divergence (price makes new high but RSI doesn't) is a stronger signal than RSI level alone. Used by Stoxy strategy signals."},
    {"slug": "macd", "term": "MACD (Moving Average Convergence Divergence)",
     "body": "MACD = 12-day EMA − 26-day EMA. Signal line = 9-day EMA of MACD. Histogram = MACD − Signal. Bullish crossover: MACD crosses above signal line. Bearish crossover: MACD crosses below signal line. MACD is a lagging indicator — confirm with volume. Used for trend-following, not standalone trade timing."},
    {"slug": "sma-ema", "term": "Moving Average (SMA / EMA)",
     "body": "Simple Moving Average (SMA): average price over N days, equal weight. Exponential Moving Average (EMA): more weight to recent prices, responds faster. Common periods: 20-day (short-term), 50-day (medium), 200-day (long-term trend). Price above 200-day SMA = long-term uptrend. Death cross (50 DMA crosses below 200 DMA) = bearish signal."},
    {"slug": "ipo", "term": "IPO (Initial Public Offering)",
     "body": "An IPO is when a private company offers shares to the public for the first time. SEBI mandates a DRHP (Draft Red Herring Prospectus) filed 30+ days before opening. Grey market premium (GMP) is an informal pre-IPO sentiment indicator. Allotment is via lottery if oversubscribed. Listing gain = listing price minus issue price."},
    {"slug": "rights-issue", "term": "Rights Issue",
     "body": "A rights issue offers existing shareholders the right to buy additional shares at a discounted price, proportional to their holding (e.g., 1 share for every 5 held at ₹200 vs market price ₹250). The stock typically trades ex-rights after record date. Shareholders can renounce rights (sell them) on the exchange."},
    {"slug": "bonus-share", "term": "Bonus Share",
     "body": "A bonus issue is a free share allotment to existing shareholders from the company's retained earnings. Ratio: 1:1 (1 bonus per share held), 2:1, 3:2 etc. Share price adjusts proportionally (no change in market cap or wealth). Ex-bonus date: shares trade without the bonus entitlement."},
    {"slug": "stock-split", "term": "Stock Split",
     "body": "A stock split divides existing shares into multiple smaller shares. A 5:1 split turns 1 share at ₹1,000 into 5 shares at ₹200. Total market cap unchanged. Improves liquidity and affordability. Reverse split (consolidation): multiple shares merged into one. SEBI requires record date announcement 15 days in advance."},
    {"slug": "agm", "term": "AGM (Annual General Meeting)",
     "body": "AGM is the mandatory yearly meeting where a company's board presents audited financials to shareholders and gets approval for dividends, auditor appointment, director elections, and material resolutions. SEBI requires listed companies to hold AGM within 6 months of financial year-end (FY ends March 31 → AGM by September 30)."},
    {"slug": "dividend", "term": "Dividend (Interim / Final)",
     "body": "A dividend is the company's cash distribution to shareholders from profits. Interim dividend: paid during the financial year. Final dividend: approved at AGM. Record date: must own shares on this date to receive dividend. Ex-dividend date: first day shares trade without dividend entitlement (typically 1 trading day before record date). Tax: ₹5,000+ dividend is taxed as income (post-2020 DDT abolition)."},
    {"slug": "ltcg", "term": "LTCG (Long-Term Capital Gains)",
     "body": "LTCG on listed equity is taxed at 12.5% (Budget 2024, effective July 2024) for gains above ₹1.25L per year. Holding period > 12 months qualifies as long-term for equity. Grandfathering: gains accrued before Jan 31, 2018 are exempt. STT must have been paid on purchase and sale. Debt MF LTCG = slab rate (no indexation post March 2023 budget change)."},
    {"slug": "stcg", "term": "STCG (Short-Term Capital Gains)",
     "body": "STCG on listed equity is taxed at 20% (Budget 2024, effective July 2024). Holding period ≤ 12 months. STT must be paid. STCG from debt funds taxed at slab rate. Intraday equity is treated as speculative business income — taxed at slab rate, losses can only offset speculative gains."},
    {"slug": "buyback-tax", "term": "Buyback Taxation (Share Buyback Tax)",
     "body": "Since 1 October 2024 (Finance Act 2024), a share buyback is taxed in the SHAREHOLDER's hands, NOT the company. The entire buyback consideration received is treated as a DEEMED DIVIDEND — taxed as 'Income from Other Sources' at the shareholder's income-tax slab rate, with 10% TDS (Section 194) for residents above the threshold. The earlier company-level buyback tax under Section 115QA — under which buybacks were tax-free in the shareholder's hands — has been ABOLISHED. Separately, the cost of acquisition of the tendered shares becomes a CAPITAL LOSS (the capital-gains sale value is deemed nil), which can be set off against other capital gains and carried forward up to 8 years. Do NOT say a buyback is taxed only at the company level or is tax-free for shareholders — that is the pre-Oct-2024 rule. Consult a CA; Budget specifics can change."},
    {"slug": "tax-loss-harvesting", "term": "Tax-Loss Harvesting / Wash Sale (India)",
     "body": "Tax-loss harvesting means selling a holding at a loss to book a capital loss that offsets capital gains and lowers your tax. In INDIA there is NO WASH-SALE RULE for shares or equity mutual funds — you can sell at a loss and BUY BACK THE SAME stock (even the same day) and still claim the capital loss. This is legitimate and common. The 30-day wash-sale rule that disallows the loss on a quick rebuy is a UNITED STATES rule and does NOT apply in India. Short-term losses offset STCG or LTCG; long-term losses offset only LTCG; unused losses carry forward up to 8 assessment years if the return is filed on time. The only genuine caveat: the sale must be a real, bona-fide market transaction — normal harvest-and-rebuy is fine; only artificial same-price circular trades created purely to manufacture a loss could be questioned. Do NOT warn a user off a legitimate rebuy by invoking a 'wash-sale' rule."},
    {"slug": "stt", "term": "STT (Securities Transaction Tax)",
     "body": "STT is levied on every equity trade on Indian exchanges. Delivery purchase: 0.1%. Delivery sale: 0.1%. Intraday (non-delivery): 0.025% (sell side only). F&O options sell: 0.0625% on premium. STT is auto-deducted by the broker and is non-refundable. It is not deductible as a business expense if you are a non-trader investor."},
    {"slug": "sip", "term": "SIP (Systematic Investment Plan)",
     "body": "SIP is a method of investing fixed amounts into a mutual fund at regular intervals (monthly, weekly). Rupee cost averaging: buy more units when NAV is low, fewer when high. SIP XIRR accounts for each instalment's exact date and amount. SIP returns on equity funds historically beat lump sum on a 10+ year horizon due to volatility smoothing."},
    {"slug": "nav", "term": "NAV (Net Asset Value)",
     "body": "NAV = (Total Fund Assets − Liabilities) / Total Units Outstanding. Declared daily by mutual funds after market close. Unlike stocks, NAV-based mutual fund transactions execute at forward pricing (next NAV after cut-off, typically 3 PM IST). NAV is not a price indicator of quality — a fund with NAV ₹500 is not necessarily better than one with ₹10 NAV."},
    {"slug": "demat-account", "term": "Demat Account",
     "body": "A Demat (Dematerialised) account holds shares in electronic form. CDSL and NSDL are India's two depositories. A Demat account is linked to a trading account (with a broker) and a bank account. BSDA (Basic Services Demat Account) has lower charges for holdings under ₹2L. POA (Power of Attorney) given to broker allows them to debit shares for settlement."},
    {"slug": "nse", "term": "NSE (National Stock Exchange)",
     "body": "NSE is India's largest stock exchange by volume, established in 1992. It introduced electronic order matching to India. Key segments: Capital Market (CM) for equities, F&O for futures and options, Currency Derivatives, Debt Market. NSE operates NIFTY 50, NIFTY Bank, NIFTY Midcap 100, NIFTY IT, and 40+ other indices. Settlement: T+1 for equities."},
    {"slug": "bse", "term": "BSE (Bombay Stock Exchange)",
     "body": "BSE is Asia's oldest stock exchange (1875), now the world's largest by number of listed companies (5,000+). Key index: Sensex (30 stocks). Most large-cap stocks are dual-listed on both NSE and BSE; prices are nearly identical due to arbitrage. BSE has higher representation of SME stocks."},
    {"slug": "upper-circuit", "term": "Upper Circuit",
     "body": "A stock hits its upper circuit when buyers overwhelm sellers and the price reaches the regulatory daily price limit (+5%, +10%, or +20% depending on the stock). Trading halts (only buy orders, no sellers). The circuit can open if the exchange permits it after a cooldown, or the stock remains locked for the session. Consecutive upper circuits indicate extremely strong demand."},
    {"slug": "lower-circuit", "term": "Lower Circuit",
     "body": "A stock hits its lower circuit when sellers overwhelm buyers and the price reaches the regulatory daily lower limit (−5%, −10%, or −20%). Only sell orders queue, no buyers execute. Often triggered by bad news (earnings miss, regulatory action, promoter pledging). Beware: lower circuit stocks can be hard to exit, creating liquidity risk."},
    {"slug": "debt-to-equity", "term": "Debt-to-Equity Ratio",
     "body": "D/E = Total Debt / Shareholders' Equity. Measures financial leverage. D/E < 1 is generally conservative (more equity than debt). D/E > 2 is high leverage — company earns more but is fragile in downturns. Capital-intensive industries (infra, real estate, steel) typically run higher D/E. Banks use D/E differently due to the nature of deposits as liabilities."},
    {"slug": "free-cashflow", "term": "Free Cash Flow (FCF)",
     "body": "FCF = Operating Cash Flow − Capital Expenditure. Represents cash a company actually generates after maintaining and expanding its asset base. FCF yield = FCF / Market Cap. High FCF with low P/FCF = potentially undervalued. Negative FCF in growth companies (investing phase) is not automatically bad — context matters."},
    {"slug": "enterprise-value", "term": "Enterprise Value (EV)",
     "body": "EV = Market Cap + Total Debt − Cash & Equivalents. Represents the theoretical takeover price. Used in EV/EBITDA and EV/Revenue multiples. EV is more complete than market cap for comparing companies with different capital structures. Cash-rich companies have lower EV than market cap."},
    {"slug": "holding-company-discount", "term": "Holding Company Discount",
     "body": "Holding companies (like Tata Investment, Bajaj Holdings) that own stakes in listed subsidiaries often trade at a 20–60% discount to their Net Asset Value (NAV of underlying stakes). This discount persists due to structural illiquidity, management opaqueness, and the cost of unlocking value. Investors track SOTP (Sum of Parts) valuation for these stocks."},
    {"slug": "t1-settlement", "term": "T+1 Settlement",
     "body": "India moved to T+1 settlement for equity by January 2023 (phased rollout). This means shares bought today are credited to your Demat and funds are released to the seller the very next trading day. Previously T+2. T+1 reduces counterparty risk and reduces the time your money is locked in transit. Most Asian markets still use T+2 or T+3."},
]


def upsert_definition(
    slug: str,
    term: str,
    body: str,
    db_path: str | None = None,
) -> None:
    """Upsert a single definition (delete-then-insert for FTS5 tables)."""
    db = db_path or str(_DEFAULT_DB)
    now = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(db)
    try:
        conn.execute("DELETE FROM definitions WHERE slug = ?", (slug,))
        conn.execute(
            "INSERT INTO definitions (id, slug, source_id, source_url, term, body, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), slug, "stoxy_definitions", "", term, body, now),
        )
        conn.commit()
    finally:
        conn.close()


def seed_definitions(db_path: str | None = None) -> int:
    """Insert definitions into the FTS5 definitions table. Returns count written.

    Stable definitions (conceptual terms) are skipped if already present.
    Volatile definitions (tax rates, regulatory figures) are always upserted
    so that updates from refresh_definitions.py are applied.
    """
    from scripts.refresh_definitions import _VOLATILE  # avoid circular at module level
    volatile_slugs = {v["slug"] for v in _VOLATILE}

    db = db_path or str(_DEFAULT_DB)
    conn = sqlite3.connect(db)
    try:
        now = datetime.now(timezone.utc).isoformat()
        written = 0
        for d in _DEFINITIONS:
            is_volatile = d["slug"] in volatile_slugs
            if not is_volatile:
                existing = conn.execute(
                    "SELECT COUNT(*) FROM definitions WHERE slug = ?",
                    (d["slug"],),
                ).fetchone()[0]
                if existing:
                    continue
            else:
                # Always refresh volatile definitions to keep rates current
                conn.execute("DELETE FROM definitions WHERE slug = ?", (d["slug"],))
            conn.execute(
                "INSERT INTO definitions (id, slug, source_id, source_url, term, body, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    d["slug"],
                    "stoxy_definitions",
                    "",
                    d["term"],
                    d["body"],
                    now,
                ),
            )
            written += 1
        conn.commit()
        return written
    finally:
        conn.close()


def main() -> int:
    logger.info("Seeding financial term definitions...")
    written = seed_definitions()
    logger.info("Wrote %d new definitions (skipped existing)", written)
    return 0


if __name__ == "__main__":
    sys.exit(main())
