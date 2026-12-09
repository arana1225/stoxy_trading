"""
Tool Catalog — P0.4
--------------------
Central registry of every tool Claude can call.

Every tool:
  - Is user_id-scoped at the function boundary (raw tokens never reach the LLM).
  - Returns a JSON-serializable dict.
  - Degrades cleanly when the underlying service is unavailable.

Usage
-----
    from services.llm.tool_catalog import TOOL_DEFINITIONS, dispatch_tool

    # Pass TOOL_DEFINITIONS to complete_with_tools() as the `tools` argument.
    # Pass dispatch_tool (partially applied with user_id) as the `tool_handler`.

    import functools
    handler = functools.partial(dispatch_tool, user_id=user_id)
    result = complete_with_tools(messages, TOOL_DEFINITIONS, handler)

Adding a new tool
-----------------
    1. Add its Anthropic-format definition to TOOL_DEFINITIONS.
    2. Add a handler function _tool_<name>(user_id, **kwargs) -> dict.
    3. Register it in _DISPATCH.
"""

import logging
from typing import Any

logger = logging.getLogger("stoxy.llm.tool_catalog")

# Imported at module level (unlike the lazily-imported service helpers below) so it
# is monkeypatchable in tests and so the holding-period tool wrapper can reference it
# directly. holding_period only depends on lot_ledger — no import cycle.
from services.tax.holding_period import compute_open_lot_holding

# ---------------------------------------------------------------------------
# Tool definitions (Anthropic tool_use format)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict] = [
    {
        "name": "get_symbol_digest",
        "description": (
            "Fetch a comprehensive snapshot for a single NSE-listed stock symbol. "
            "Returns price action, RSI, MACD, ATR, volume z-score, sentiment trend, "
            "fundamental highlights, sector-peer valuation benchmarks "
            "(fundamental_anchors.sector_pe_median/sector_roe_median), bank-specific "
            "ratios for lenders (bank_metrics: gross_npa/net_npa), corporate actions, "
            "insider activity, and ML coverage. "
            "Use this before making any analysis statement about a specific stock."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol, e.g. RELIANCE, INFY, TCS.",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_predictions",
        "description": (
            "Fetch the current ML directional prediction for a symbol. "
            "Returns direction (BUY/SELL/NEUTRAL), confidence, and horizon. "
            "May return {status: 'NO_TRADE', reason: ...} when no passing model exists. "
            "NEVER present a NO_TRADE result as a buy or sell signal."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol.",
                },
                "horizon": {
                    "type": "integer",
                    "description": "Prediction horizon in trading days: 1, 5, 21, or 63.",
                    "enum": [1, 5, 21, 63],
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_strategy_signals",
        "description": (
            "Fetch rule-based strategy signals from the Stoxy strategy library. "
            "Returns a list of {strategy, signal, reason} for each registered strategy. "
            "Optionally filtered to a single symbol."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol. Omit to get signals for all symbols.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_regime",
        "description": (
            "Get the current market regime for a symbol: HIGH_VOL, TRENDING, or SIDEWAYS. "
            "Use this to contextualise any signal or prediction — signals behave differently "
            "across regimes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol.",
                },
            },
            "required": ["symbol"],
        },
    },
    # ---------- Stubs for Wave-1+ tools (not yet implemented) ---------------
    # These are registered so the LLM can call them; they return a 'not_available'
    # placeholder until the backing services land in later phases.
    {
        "name": "get_holdings",
        "description": (
            "Fetch the user's current holdings synced from their connected broker. "
            "Returns {holdings: [{symbol, exchange, qty, avg_price, ltp, pnl, day_change}], "
            "total_pnl: float, total_value: float, n_positions: int, "
            "top_losers: [...], top_gainers: [...], as_of: str, stale: bool}. "
            "IMPORTANT: Use total_pnl and total_value directly — never sum individual "
            "pnl or qty*ltp values yourself. "
            "Requires the user to have connected a broker account (P1.1+)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_trade_history",
        "description": (
            "Fetch the user's historical trades from their broker import or Console CSV. "
            "Optionally filtered by symbol and/or a since date (ISO-8601). "
            "Returns [{symbol, side, qty, price, ts, charges}]."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Filter to a specific NSE ticker. Omit for all.",
                },
                "since": {
                    "type": "string",
                    "description": "ISO-8601 date string, e.g. 2025-01-01.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_portfolio_decomposition",
        "description": (
            "Fetch a factor decomposition of the user's current holdings. "
            "Returns sector breakdown, market-cap breakdown, NIFTY beta, "
            "USD/INR sensitivity, oil sensitivity, and concentration warnings. "
            "Use this to answer questions about portfolio exposure, diversification, "
            "or sector concentration. Requires a connected broker account with holdings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_position_size",
        "description": (
            "Compute a volatility-matched, covariance-aware position size for a stock the user "
            "is considering buying. Returns vol_matched_qty (the risk-calibrated share count), "
            "risk_contribution_pct (how much this position adds to portfolio daily vol), and a "
            "note explaining the sizing. Also shows how the user's intended_qty compares to the "
            "vol-matched size. Uses the user's live holdings to account for portfolio correlation — "
            "a stock that is highly correlated with existing holdings gets a smaller size. "
            "Use this when the user asks 'how much should I buy' or 'is this too much to buy'. "
            "NEVER frame the output as a buy recommendation — it is a risk-management tool."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol to be sized (e.g. RELIANCE, INFY).",
                },
                "intended_qty": {
                    "type": "integer",
                    "description": "Number of shares the user intends to buy.",
                },
            },
            "required": ["symbol", "intended_qty"],
        },
    },
    {
        "name": "get_decision_history",
        "description": (
            "Fetch the user's decision journal — their recorded investment decisions, including "
            "decisions examined with the Decision Coach (capture_source='coach') and impulse trades "
            "captured from their broker (capture_source='postback'). "
            "Returns [{id, decision_type, symbol, quantity, stated_reason, reason_tags, "
            "capture_source, examined_with_stoxy, created_at, outcome_pct, realized_pnl}]. "
            "Use this when the user asks about their past decisions, investment thesis history, "
            "or wants to reflect on why they made a trade. "
            "NEVER frame outcomes as success or failure — surface data only. "
            "Optionally filter by symbol or decision_type."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Filter to a specific NSE ticker symbol. Omit for all.",
                },
                "decision_type": {
                    "type": "string",
                    "description": "Filter to 'buy', 'sell', or 'hold'. Omit for all.",
                    "enum": ["buy", "sell", "hold"],
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum entries to return (default 20, max 50).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_behavioral_model",
        "description": (
            "Fetch the user's behavioral pattern model derived from their own trade history. "
            "Returns an archetype (e.g. 'Disposition Trader', 'FOMO Chaser', 'balanced') and a "
            "list of scored patterns: disposition effect, overtrading, FOMO entry, revenge trading, "
            "panic exit, no-stop discipline, oversizing. Each pattern carries a score [0–1], "
            "confidence level, and evidence count. Use this to contextualise a user's decision or "
            "to reflect their historical biases back to them in a Socratic way. "
            "Only call this when the user is asking about their OWN trading behavior, "
            "decisions, mistakes, losses, or portfolio; do NOT call it for generic or "
            "educational questions (term definitions, 'how does X work', 'SIP vs lumpsum', "
            "market/sector/stock facts), and never inject a personal behavioral label into "
            "such an answer. "
            "Never say 'you should stop doing X' — surface the data, let the user conclude. "
            "Requires ≥12 trades; returns {status: 'insufficient_data'} when the gate is not met."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fy": {
                    "type": "string",
                    "description": (
                        "Indian Financial Year, e.g. 'FY2025' (April 2024 – March 2025). "
                        "Omit to use the current FY."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_coverage_level",
        "description": (
            "Returns the coverage tier for a symbol: "
            "tier_1_full (NIFTY 50 — full data), "
            "tier_2_partial (NIFTY 200 tail — digest + signals, predictions usually NO_TRADE), "
            "tier_3_minimal (outside top-200 — basic OHLCV only), "
            "or out_of_coverage (unlisted/illiquid). "
            "Call this early to set appropriate response-depth expectations."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol, e.g. RELIANCE, SUZLON.",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "screen_stocks",
        "description": (
            "Screen the stock universe for names that match a user's stated goal/criteria and "
            "return them as DATA, not recommendations. Returns candidates ordered by closest fit "
            "to the criteria (NOT 'best to buy'), each with fit_reasons and raw evidence "
            "(volatility, ROE, P/E, dividend yield, momentum). There is no verdict, no 'top pick', "
            "no price target, and no return prediction. Use when the user asks which stocks fit a "
            "goal ('where do I begin with stocks', 'names for a safe/dividend/growth portfolio', "
            "'suggest some names for X goal'). Present results as named matches with evidence and "
            "let the user decide — never single one out as 'the one to choose'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "risk_level": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                    "description": "Risk comfort the user described. Omit if unspecified.",
                },
                "dividend_focus": {
                    "type": "boolean",
                    "description": "True if the user wants income / dividend-paying names.",
                },
                "valuation_pref": {
                    "type": "string",
                    "description": "Set to 'cheap' if the user prefers cheaper / value names.",
                },
                "growth_focus": {
                    "type": "boolean",
                    "description": "True if the user wants growth-oriented names.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of candidates to return (default 5).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_tax_summary",
        "description": (
            "Fetch the user's tax lot summary for an Indian Financial Year. "
            "Returns net LTCG P&L, STCG P&L, tax-free LTCG headroom (₹1.25L/FY), "
            "estimated STCG tax (20% flat), and flags lots requiring manual CA review. "
            "Use for tax-aware conversations: 'how much LTCG have I realised this year?', "
            "'how much headroom do I have?', 'what is my STCG liability?'. "
            "ALWAYS include the disclaimer that these are estimates and the user should consult a CA. "
            "Never say 'you should sell X to save taxes' — surface the numbers, ask Socratic questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "fy": {
                    "type": "string",
                    "description": "Indian FY e.g. '2024-25'. Defaults to current FY.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_holding_period",
        "description": (
            "For a symbol the user CURRENTLY HOLDS, compute — from their recorded trades — "
            "the earliest open-lot buy date, how long they have held it as-of today "
            "(days and months), and whether a sale TODAY would be short-term (held < 12 "
            "months → STCG/STCL) or long-term (held ≥ 12 months → LTCG/LTCL), plus "
            "days_to_ltcg. FIFO across all financial years. "
            "USE THIS — do not ask the user for their holding period — whenever they ask "
            "things like 'if I sell X, is it short or long term?', 'is my loss on X STCL or "
            "LTCL?', 'how long have I held X?', or 'how much longer until X qualifies for "
            "LTCG?'. Returns {status:'not_held'} if there is no open position — say so "
            "honestly rather than guessing. This is factual data, NOT a recommendation: "
            "state the holding-period classification, never 'you should sell/hold'. Always "
            "surface the disclaimer."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE symbol the user holds, e.g. 'MPL', 'TCS'.",
                },
            },
            "required": ["symbol"],
        },
    },
    # ---------- Sector tools (P1.8.14) ----------------------------------------
    {
        "name": "get_sector_overview",
        "description": (
            "Fetch performance data for one NSE sector or all sectors. Returns sector "
            "index returns (1d/1w/1m/3m), breadth, dispersion, regime, and top/bottom "
            "movers for the day. "
            "Use this when the user asks about a sector's performance, compares sectors "
            "('how is IT doing vs Banking?', 'IT vs banks', 'which sectors are up today?', "
            "'technology sector performance', 'banking vs IT'), or asks how a sector is "
            "trending. Pass sector_name to get detail for one sector; omit it to get a "
            "summary of all sectors at once. "
            "Valid sector names: Technology (= IT/tech/software), Financials (= banks/banking/NBFC), "
            "Healthcare (= pharma/hospitals), Consumer Staples (= FMCG), "
            "Consumer Discretionary (= auto/retail), Energy, Materials (= metals/chemicals), "
            "Industrials (= infra/capital goods), Communication (= telecom/media), Utilities."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sector_name": {
                    "type": "string",
                    "description": (
                        "NSE sector name. Use: Technology, Financials, Healthcare, "
                        "Consumer Staples, Consumer Discretionary, Energy, Materials, "
                        "Industrials, Communication, Utilities. "
                        "Omit to get a summary of all sectors."
                    ),
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_sector_rotation",
        "description": (
            "Fetch the current sector rotation snapshot: all sectors ranked by 3-month "
            "return with BUY/HOLD/AVOID signals (top-3 sectors BUY, bottom-3 AVOID). "
            "Use this when the user asks 'which sectors are trending?', 'what is sector "
            "rotation showing?', 'which sectors are leading/lagging?', 'sector rotation "
            "update', or wants to compare how multiple sectors are doing relative to each "
            "other over the past quarter."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    # ---------- Market summary (Q41 gap: "did the market go up today?") --------
    {
        "name": "get_market_summary",
        "description": (
            "Fetch a broad market summary for the Indian equity market (NIFTY 50 + SENSEX). "
            "Returns today's index levels, change, and direction; sector breadth (how many "
            "sectors advanced vs declined); top and bottom performing sectors; and global "
            "context (Gift Nifty, Dow Jones, S&P 500, Nikkei). "
            "Use this whenever the user asks about the market overall: 'did the market go up "
            "today?', 'how is NIFTY doing?', 'what happened in the market today?', 'is it a "
            "good day for markets?', 'market update', 'how are markets?', 'SENSEX today'. "
            "Do NOT use this for questions about a specific stock — use get_symbol_digest instead."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    # ---------- Multi-symbol comparison (B04) --------------------------------
    {
        "name": "compare_symbols",
        "description": (
            "Compare 2–5 NSE stocks side by side on a fixed, reliable metric set: "
            "last close, 1-day change, P/E, ROE, net margin, and debt/equity. "
            "Returns a structured comparison table that is RENDERED IN A PANEL beside "
            "your message — do NOT hand-type the table in prose. "
            "Use this whenever the user asks to compare, contrast, or rank specific "
            "named stocks ('compare TCS, INFY and HCLTECH', 'TCS vs INFY', 'which of "
            "these is cheaper / more profitable'). One call replaces fetching each "
            "stock separately. "
            "Each metric flags the factual extremum (lowest P/E, highest ROE) as data — "
            "NOT a verdict. In your text, interpret the differences in plain language "
            "(e.g. 'TCS earns a higher ROE while INFY trades at a slightly lower P/E') "
            "and point the user to the panel for the exact figures. NEVER declare an "
            "overall 'winner' or a buy/sell."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "2–5 NSE ticker symbols, e.g. ['TCS', 'INFY', 'HCLTECH'].",
                },
            },
            "required": ["symbols"],
        },
    },
    # ---------- Tier-3 Web Search (P1.8.9, Pro+ only) ------------------------
    {
        "name": "web_search",
        "description": (
            "Search the live web for current Indian financial news and market information. "
            "Pro+ only. Hard-capped at 20 searches per user per month. "
            "Use this ONLY when Tier-1 (symbol digest, predictions) and Tier-2 (FTS5 news/filings) "
            "cannot answer the user's question — e.g., breaking news not yet in the database, "
            "regulatory updates from SEBI/RBI, or company announcements posted in the last hour. "
            "Returns up to 5 web results with title, excerpt, and source URL. "
            "ALWAYS cite the source URL. NEVER present web content as verified Stoxy data."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query optimized for Indian financial news, e.g. 'HDFC Bank RBI penalty 2026'.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Number of results (default 5, max 5).",
                },
            },
            "required": ["query"],
        },
    },
    # ---------- Tier-2 FTS5 Retrieval tools (P1.8.8) -------------------------
    {
        "name": "search_news",
        "description": (
            "Search recent Indian financial news from Tier-2 FTS5 storage. "
            "Covers MoneyControl, ET Markets, LiveMint, BusinessLine RSS (last 48h by default). "
            "Use this when the user asks about recent market news, announcements, price moves, "
            "RBI/SEBI decisions, or anything time-sensitive that may not be in the symbol digest. "
            "Returns up to 6 ranked news chunks with title, excerpt, source, published_at."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Free-text search query, e.g. 'HDFC Bank dividend announcement'.",
                },
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional NSE ticker symbols to boost relevance (e.g. ['HDFCBANK']).",
                },
                "since_hours": {
                    "type": "integer",
                    "description": "Look back this many hours (default 48, max 168).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_filings",
        "description": (
            "Search NSE corporate filings and announcements from Tier-2 FTS5 storage. "
            "Covers official NSE corporate announcements (last 90 days by default). "
            "Use this for earnings results, dividends, board meetings, AGMs, demergers, "
            "or any corporate event tied to a specific stock. "
            "Returns up to 6 ranked filing chunks with title, excerpt, event_type, published_at."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Free-text search query, e.g. 'RELIANCE Q4 results'.",
                },
                "ticker": {
                    "type": "string",
                    "description": "NSE ticker symbol to filter results (e.g. 'RELIANCE').",
                },
                "since_days": {
                    "type": "integer",
                    "description": "Look back this many days (default 90, max 365).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_concall",
        "description": (
            "Search a company's earnings-call (concall) transcripts — what management "
            "actually SAID. Use for 'management commentary', 'guidance', 'has management "
            "delivered on guidance', 'what did they say about margins/demand/capex', or any "
            "question about management's own words. Returns ranked transcript passages with "
            "[src:chunk_id] citations and the call date. Quote management; never invent quotes. "
            "If nothing is returned, say transcripts aren't available for that stock yet."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol (e.g. TCS, INFY, RELIANCE).",
                },
                "query": {
                    "type": "string",
                    "description": "What was asked, e.g. 'margin guidance', 'demand commentary', 'capex'.",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_guidance_scorecard",
        "description": (
            "For 'has management delivered on guidance', 'guidance vs actual', 'did they "
            "meet/beat their guidance', or 'are they on track': returns management's stated "
            "guidance from earnings-call transcripts (cited [src:concall:…]) alongside the "
            "company's reported actuals (ROE, ROCE, revenue & profit 3y CAGR, net margin). "
            "Present it as a factual 'guided X … reported Y' comparison and let the user "
            "judge — never a verdict. Transcript guidance is qualitative, so compare in prose; "
            "if transcripts or actuals are missing, say so plainly."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "NSE ticker (e.g. TCS, INFY)."},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "lookup_definition",
        "description": (
            "Look up the definition of a financial term in the Stoxy definitions database. "
            "Covers Indian stock market terminology: P/E ratio, EBITDA, PCR, OI, circuit breaker, "
            "futures, options, beta, ATR, RSI, MACD, LTCG, STCG, F&O, and more. "
            "Use this when the user asks 'what is X?' or 'explain Y' for a financial term. "
            "Returns the term's definition and category."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "term": {
                    "type": "string",
                    "description": "Financial term to look up, e.g. 'PCR', 'EBITDA', 'upper circuit'.",
                },
            },
            "required": ["term"],
        },
    },
    {
        "name": "search_fundamentals",
        "description": (
            "Search fundamental data for an NSE stock — P/E, revenue, ROE, EPS, "
            "market cap, debt/equity, 52-week range, sector. Use when the user asks "
            "about a stock's financials, valuation, or 'show me the numbers'. "
            "Returns the most recent fundamental snapshot."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol (e.g. TCS, RELIANCE, HDFCBANK)",
                },
                "query": {
                    "type": "string",
                    "description": "What aspect of fundamentals is needed (e.g. 'PE ratio revenue ROE')",
                },
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_live_price",
        "description": (
            "Fetch the current market price for a single NSE-listed stock symbol. "
            "Tries Zerodha LTP first (live, intraday); falls back to the last EOD close "
            "from the feature parquet when Zerodha is unavailable. "
            "Use this when the user explicitly asks what a stock is trading at right now, "
            "or when a fresh price is needed (e.g. position sizing, entry/exit context). "
            "Returns {symbol, price, source, as_of} where source is 'live_zerodha' or 'eod_parquet'. "
            "NEVER present the price as a buy or sell recommendation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "NSE ticker symbol, e.g. RELIANCE, TCS, HDFCBANK.",
                },
            },
            "required": ["symbol"],
        },
    },
]

# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------

def _tool_get_symbol_digest(user_id: str, symbol: str) -> dict:
    sym = symbol.upper()
    # include_summary=False: the chat LLM writes its own answer from the
    # structured data, so the nested digest-summary LLM call is pure cost/latency
    # and an extra failure point under load (Gemini 503). Skipping it makes this
    # tool fast and deterministic.
    try:
        from services.digest.symbol_digest import build_symbol_digest
        result = build_symbol_digest(sym, include_summary=False)
        if isinstance(result, dict):
            return result
        return {"raw": str(result)}
    except Exception as exc:
        logger.error("get_symbol_digest(%s) failed: %s", sym, exc, exc_info=True)

    # Degrade, don't fail: a covered symbol's fundamentals/price live on disk in
    # the feature parquet. Never tell the user "couldn't retrieve the P/E" for a
    # covered NIFTY large-cap — return whatever is on disk.
    try:
        from core.config import load_stocks_config
        from services.digest.symbol_digest import (
            _load_features, _fundamentals, _price_action, _fundamental_anchors,
        )
        cfg = load_stocks_config()
        df = _load_features(sym, cfg)
        if df is not None and not df.empty:
            return {
                "symbol": sym,
                "coverage_tier": "covered",
                "degraded": True,
                "fundamentals": _fundamentals(df),
                "fundamental_anchors": _fundamental_anchors(df),
                "price_action": _price_action(df, cfg),
            }
    except Exception as exc2:
        logger.error("get_symbol_digest(%s) degraded fallback failed: %s", sym, exc2, exc_info=True)
    return {"error": "digest_unavailable", "symbol": sym}


def _tool_get_predictions(user_id: str, symbol: str, horizon: int = 5) -> dict:
    import os
    if not os.getenv("STOXY_ML_PREDICTIONS_ENABLED", "false").lower() == "true":
        return {
            "status": "NO_TRADE",
            "reason": "ml_predictions_disabled",
            "symbol": symbol,
            "note": "ML predictions are not enabled in this environment.",
        }
    try:
        from stocks.models.predict_xgboost import predict_for_symbol
        result = predict_for_symbol(symbol.upper(), horizons=[horizon])
        if isinstance(result, dict):
            return result
        return {"raw": str(result)}
    except Exception as exc:
        logger.error("get_predictions(%s, h=%d) failed: %s", symbol, horizon, exc)
        return {"status": "NO_TRADE", "reason": f"service_error: {exc}", "symbol": symbol}


def _tool_get_strategy_signals(user_id: str, symbol: str = "") -> dict:
    try:
        from services.strategies.runner import get_all_strategy_signals
        # Cross-sectional strategies (momentum, quality, mean-reversion) assign
        # BUY/SELL by RELATIVE rank within the supplied universe. Passing a
        # filtered universe degenerates the ranking — a single symbol always
        # lands in the "top decile" → BUY, even for a clear faller, contradicting
        # the authoritative full-universe ranking served by GET /strategies.
        # Always rank the FULL universe, then filter to the requested symbol so
        # the chat panel agrees with the engine.
        signals = get_all_strategy_signals(symbols=None)
        if symbol:
            sym = symbol.upper()
            signals = [
                {
                    **block,
                    "signals": [
                        s for s in (block.get("signals") or [])
                        if str(s.get("symbol", "")).upper() == sym
                    ],
                }
                for block in signals
            ]
        return {"signals": signals}
    except Exception as exc:
        logger.error("get_strategy_signals(%s) failed: %s", symbol, exc)
        return {"error": str(exc)}


def _tool_get_regime(user_id: str, symbol: str) -> dict:
    try:
        import os
        import pandas as pd
        from core.config import load_stocks_config
        from stocks.models.predict_xgboost import detect_regime

        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        sym = symbol.upper()

        # Try with-sentiment parquet first, fall back to plain features
        for fname in (f"{sym}_with_sentiment.parquet", f"{sym}_features.parquet"):
            fpath = os.path.join(features_dir, fname)
            if os.path.exists(fpath):
                df = pd.read_parquet(fpath)
                if not df.empty:
                    regime = detect_regime(df)
                    return {"regime": regime, "symbol": sym}

        return {"regime": "UNKNOWN", "symbol": sym, "reason": "no_feature_data"}
    except Exception as exc:
        logger.error("get_regime(%s) failed: %s", symbol, exc)
        return {"regime": "UNKNOWN", "symbol": symbol, "error": str(exc)}


def _auth_expired_response() -> dict:
    """Structured response for an expired Kite token (F-044)."""
    from datetime import datetime, timezone
    return {
        "status": "auth_expired",
        "action_required": "reconnect",
        "expires_at": datetime.now(timezone.utc).isoformat(),
        "reason": "Kite access token has expired. Please reconnect your broker account.",
    }


def _tool_get_portfolio_decomposition(user_id: str) -> dict:
    try:
        from services.portfolio.sync import get_holdings_for_user
        from services.risk.portfolio_decomposer import decompose_from_holdings
        rows, as_of, stale = get_holdings_for_user(user_id)
        if not rows:
            return {"status": "no_holdings", "reason": "No holdings found for this user."}
        result = decompose_from_holdings(rows)
        # Inject holdings count + freshness so the LLM can surface them
        result["n_positions"] = len(rows)
        result["as_of"] = as_of
        result["stale"] = stale
        return result
    except Exception as exc:
        if _is_auth_error(exc):
            return _auth_expired_response()
        logger.warning(
            "get_portfolio_decomposition(%s) failed: %s — "
            "check holdings sync and feature parquet availability",
            user_id, exc, exc_info=True,
        )
        return {
            "status": "not_available",
            "reason": "Sector decomposition is temporarily unavailable.",
        }


def _tool_get_holdings(user_id: str) -> dict:
    try:
        from services.portfolio.sync import get_holdings_for_user
        rows, as_of, stale = get_holdings_for_user(user_id)

        # Server-computed aggregates — the LLM must quote these directly and must
        # NEVER re-compute portfolio totals by summing rows (see Q14: LLM arithmetic
        # produced -₹6,310 vs actual -₹7,756, 18.6% off).
        total_pnl = sum((r.get("pnl") or 0.0) for r in rows)
        total_value = sum((r.get("qty") or 0) * (r.get("ltp") or 0.0) for r in rows)
        n_positions = len(rows)
        sorted_rows = sorted(rows, key=lambda r: (r.get("pnl") or 0.0))
        top_losers = sorted_rows[:3]
        top_gainers = list(reversed(sorted_rows[-3:]))

        return {
            "holdings": rows,
            "as_of": as_of,
            "stale": stale,
            "total_pnl": round(total_pnl, 2),
            "total_value": round(total_value, 2),
            "n_positions": n_positions,
            "top_losers": top_losers,
            "top_gainers": top_gainers,
        }
    except Exception as exc:
        if _is_auth_error(exc):
            return _auth_expired_response()
        logger.warning("get_holdings(%s) failed: %s", user_id, exc)
        return {"status": "not_available", "reason": str(exc)}


def _is_auth_error(exc: Exception) -> bool:
    """Check if an exception is an auth/token expiry error."""
    return (
        "AuthExpiredError" in type(exc).__name__
        or "auth_expired" in str(exc).lower()
        or "tokenexception" in type(exc).__name__.lower()
    )


def _tool_get_behavioral_model(user_id: str, fy: str = "") -> dict:
    try:
        from services.mirror.behavioral_clf import classify
        result = classify(user_id, fy or None, persist=False)
        return result
    except Exception as exc:
        logger.warning("get_behavioral_model(%s) failed: %s", user_id, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_position_size(user_id: str, symbol: str, intended_qty: int = 0) -> dict:
    try:
        from services.risk.position_sizer import size_for_user
        return size_for_user(user_id, symbol, int(intended_qty))
    except Exception as exc:
        logger.warning("get_position_size(%s, %s) failed: %s", user_id, symbol, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_decision_history(
    user_id: str,
    symbol: str = "",
    decision_type: str = "",
    limit: int = 20,
) -> dict:
    try:
        from services.journal.store import get_entries
        entries, total = get_entries(
            user_id,
            limit=min(int(limit), 50),
            offset=0,
            symbol=symbol or None,
            decision_type=decision_type or None,
        )
        # Strip heavy context_snapshot from LLM payload to save tokens
        slim = []
        for e in entries:
            slim.append({
                "id": e.get("id"),
                "decision_type": e.get("decision_type"),
                "symbol": e.get("symbol"),
                "quantity": e.get("quantity"),
                "stated_reason": e.get("stated_reason"),
                "reason_tags": e.get("reason_tags"),
                "capture_source": e.get("capture_source"),
                "examined_with_stoxy": bool(e.get("examined_with_stoxy")),
                "created_at": (e.get("created_at") or "")[:10],
                "outcome_pct": e.get("outcome_pct"),
                "realized_pnl": e.get("realized_pnl"),
            })
        return {"decisions": slim, "count": total}
    except Exception as exc:
        logger.warning("get_decision_history(%s) failed: %s", user_id, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_trade_history(
    user_id: str,
    symbol: str = "",
    since: str = "",
) -> dict:
    try:
        import os
        import sqlite3
        from pathlib import Path
        db_path = Path(__file__).parent.parent.parent / "storage" / "stoxy.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            where = "WHERE user_id = ?"
            params: list = [user_id]
            if symbol:
                where += " AND symbol = ?"
                params.append(symbol.upper())
            if since:
                where += " AND trade_ts >= ?"
                params.append(since)
            rows = conn.execute(
                f"SELECT symbol, exchange, side, quantity AS qty, price, trade_ts AS ts "
                f"FROM user_trade_history {where} ORDER BY trade_ts DESC LIMIT 200",
                params,
            ).fetchall()
        finally:
            conn.close()
        trades = [dict(r) for r in rows]
        return {"trades": trades, "count": len(trades)}
    except Exception as exc:
        logger.warning("get_trade_history(%s) failed: %s", user_id, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_tax_summary(user_id: str, fy: str = "") -> dict:
    try:
        from services.tax.lot_ledger import get_tax_summary
        return get_tax_summary(user_id, fy or None)
    except Exception as exc:
        logger.warning("get_tax_summary(%s) failed: %s", user_id, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_holding_period(user_id: str, symbol: str) -> dict:
    """Holding-period status of an OPEN position as-of today (STCG/LTCG if sold now)."""
    try:
        return compute_open_lot_holding(user_id, symbol)
    except Exception as exc:
        logger.warning("get_holding_period(%s, %s) failed: %s", user_id, symbol, exc)
        return {"status": "not_available", "reason": str(exc)}


# ---------------------------------------------------------------------------
# Tier-2 FTS5 Retrieval handlers (P1.8.8)
# ---------------------------------------------------------------------------

def _tool_web_search(
    user_id: str,
    query: str,
    max_results: int = 5,
) -> dict:
    try:
        from services.retrieval.tier3_websearch import web_search
        result = web_search(user_id, query, max_results=max_results)
        return {
            "available": result.available,
            "query": result.query,
            "chunks": result.results,
            "count": len(result.results),
            "used_this_month": result.used_this_month,
            "remaining_quota": result.remaining_quota,
            "requires_upgrade": result.requires_upgrade,
            "error": result.error,
        }
    except Exception as exc:
        logger.warning("web_search tool failed: %s", exc)
        return {"available": False, "chunks": [], "count": 0, "error": str(exc)}


def _tool_search_news(
    user_id: str,
    query: str,
    tickers: list | None = None,
    since_hours: int = 48,
) -> dict:
    try:
        from services.retrieval.tier2_search import search_news
        from services.retrieval.fusion import fuse_results
        raw = search_news(query, tickers or [], min(int(since_hours), 168))
        ranked = fuse_results(raw, user_tickers=[], top_k=6)
        return {"chunks": ranked, "count": len(ranked), "query": query}
    except Exception as exc:
        logger.warning("search_news failed: %s", exc)
        return {"chunks": [], "count": 0, "error": str(exc)}


def _tool_search_filings(
    user_id: str,
    query: str,
    ticker: str = "",
    since_days: int = 90,
) -> dict:
    try:
        from services.retrieval.tier2_search import search_filings
        from services.retrieval.fusion import fuse_results
        raw = search_filings(query, ticker.upper() if ticker else None, min(int(since_days), 365))
        ranked = fuse_results(raw, user_tickers=[], top_k=6)
        return {"chunks": ranked, "count": len(ranked), "query": query}
    except Exception as exc:
        logger.warning("search_filings failed: %s", exc)
        return {"chunks": [], "count": 0, "error": str(exc)}


def _tool_search_concall(
    user_id: str,
    symbol: str,
    query: str = "",
) -> dict:
    try:
        from services.retrieval.tier2_search import search_concall
        from services.retrieval.fusion import fuse_results
        raw = search_concall(query or symbol, ticker=symbol.upper() if symbol else None)
        ranked = fuse_results(raw, user_tickers=[], top_k=6)
        return {"chunks": ranked, "count": len(ranked), "symbol": symbol.upper() if symbol else ""}
    except Exception as exc:
        logger.warning("search_concall failed: %s", exc)
        return {"chunks": [], "count": 0, "error": str(exc)}


def _tool_get_guidance_scorecard(user_id: str, symbol: str) -> dict:
    try:
        from services.signaling.guidance_scorecard import build_guidance_scorecard
        return build_guidance_scorecard(symbol)
    except Exception as exc:
        logger.warning("get_guidance_scorecard failed: %s", exc)
        return {"symbol": (symbol or "").upper(), "has_transcripts": False,
                "guidance_passages": [], "actuals": {}, "error": str(exc)}


def _tool_lookup_definition(user_id: str, term: str) -> dict:
    try:
        from services.retrieval.tier2_search import lookup_definition
        results = lookup_definition(term)
        return {"definitions": results, "count": len(results), "term": term}
    except Exception as exc:
        logger.warning("lookup_definition failed: %s", exc)
        return {"definitions": [], "count": 0, "error": str(exc)}


def _tool_search_fundamentals(user_id: str, symbol: str, query: str = "") -> dict:
    try:
        from services.retrieval.tier2_search import search_fundamentals
        results = search_fundamentals(query or symbol, symbol=symbol)
        return {"results": results, "count": len(results), "symbol": symbol}
    except Exception as exc:
        logger.warning("search_fundamentals tool failed: %s", exc)
        return {"results": [], "count": 0, "error": str(exc)}


# ---------------------------------------------------------------------------
# Market summary handler (get_market_summary)
# ---------------------------------------------------------------------------

# CNX sectoral indices stored as OHLCV parquets under ohlcv_raw/
_CNX_SECTORS: dict[str, str] = {
    "CNXIT": "Technology",
    "CNXPHARMA": "Healthcare",
    "CNXFMCG": "Consumer Staples",
    "CNXAUTO": "Consumer Discretionary",
    "CNXMETAL": "Materials",
    "CNXENERGY": "Energy",
    "CNXREALTY": "Industrials",
    "CNXINFRA": "Industrials (Infra)",
    "CNXMEDIA": "Communication",
    "CNXPSE": "Public Sector",
}


def _tool_get_live_price(user_id: str, symbol: str) -> dict:
    sym = symbol.upper()
    try:
        from core.market_live_data import get_live_price
        live = get_live_price(sym)
        if live is not None:
            from datetime import datetime
            return {
                "symbol": sym,
                "price": live,
                "source": "live_zerodha",
                "as_of": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "note": "Intraday last traded price from Zerodha.",
            }
    except Exception as exc:
        logger.warning("get_live_price Zerodha path failed for %s: %s", sym, exc)

    # EOD parquet fallback
    try:
        import os
        import pandas as pd
        from pathlib import Path
        features_dir = (
            Path(__file__).parent.parent.parent / "stocks" / "outputs" / "features"
        )
        for fname in (f"{sym}_features.parquet", f"{sym}_with_sentiment.parquet"):
            fpath = features_dir / fname
            if fpath.exists():
                df = pd.read_parquet(fpath, columns=["date", "close"])
                if not df.empty:
                    row = df.dropna(subset=["close"]).iloc[-1]
                    return {
                        "symbol": sym,
                        "price": round(float(row["close"]), 2),
                        "source": "eod_parquet",
                        "as_of": str(row["date"])[:10],
                        "note": "Last available EOD close — not an intraday price.",
                    }
    except Exception as exc:
        logger.warning("get_live_price EOD fallback failed for %s: %s", sym, exc)

    return {
        "symbol": sym,
        "error": "price_unavailable",
        "note": "Could not fetch live price or EOD close for this symbol.",
    }


def _fetch_index_from_yfinance(ticker: str) -> dict | None:
    """Return {value, change, change_pct, direction, as_of} or None on failure."""
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period="5d", auto_adjust=True)
        if hist is None or len(hist) < 2:
            return None
        last = hist.iloc[-1]
        prev = hist.iloc[-2]
        value = float(last["Close"])
        change = round(value - float(prev["Close"]), 2)
        change_pct = round(change / float(prev["Close"]) * 100, 2)
        return {
            "value": round(value, 2),
            "change": change,
            "change_pct": change_pct,
            "direction": "up" if change >= 0 else "down",
            "as_of": str(hist.index[-1].date()),
        }
    except Exception as exc:
        logger.debug("yfinance %s failed: %s", ticker, exc)
        return None


def _sector_breadth_from_parquets() -> dict:
    """Read CNX* parquets and return breadth + top/bottom 3 sectors."""
    import os
    import pandas as pd
    from pathlib import Path

    ohlcv_dir = Path(__file__).parent.parent.parent / "stocks" / "outputs" / "ohlcv_raw"
    advances, declines = 0, 0
    sector_moves: list[dict] = []

    for ticker, sector_name in _CNX_SECTORS.items():
        fpath = ohlcv_dir / f"{ticker}_ohlcv.parquet"
        if not fpath.exists():
            continue
        try:
            df = pd.read_parquet(fpath)
            if len(df) < 2:
                continue
            last_close = float(df["close"].iloc[-1])
            prev_close = float(df["close"].iloc[-2])
            if prev_close <= 0:
                continue
            chg_pct = round((last_close - prev_close) / prev_close * 100, 2)
            if chg_pct >= 0:
                advances += 1
            else:
                declines += 1
            sector_moves.append({"sector": sector_name, "change_pct": chg_pct})
        except Exception as exc:
            logger.debug("sector parquet %s failed: %s", ticker, exc)

    sector_moves.sort(key=lambda s: s["change_pct"], reverse=True)
    return {
        "advances": advances,
        "declines": declines,
        "top_sectors": sector_moves[:3],
        "bottom_sectors": sector_moves[-3:][::-1] if len(sector_moves) >= 3 else sector_moves[::-1],
    }


def _tool_get_market_summary(user_id: str) -> dict:
    import json
    from pathlib import Path

    result: dict = {}

    # 1. NIFTY 50 and SENSEX via yfinance
    nifty = _fetch_index_from_yfinance("^NSEI")
    sensex = _fetch_index_from_yfinance("^BSESN")
    if nifty:
        result["nifty50"] = nifty
    if sensex:
        result["sensex"] = sensex

    # 2. Global context from cached snapshot (Gift Nifty + Dow/S&P/Nikkei)
    snapshot_path = (
        Path(__file__).parent.parent.parent / "stocks" / "outputs" / "macro" / "global_snapshot.json"
    )
    if snapshot_path.exists():
        try:
            with open(snapshot_path) as f:
                snap = json.load(f)
            result["gift_nifty"] = snap.get("gift_nifty")
            result["global_indices"] = snap.get("global_indices") or []
        except Exception as exc:
            logger.debug("global snapshot read failed: %s", exc)

    # 3. Sector breadth from CNX parquets (offline, always available)
    breadth = _sector_breadth_from_parquets()
    result["sector_breadth"] = {
        "advances": breadth["advances"],
        "declines": breadth["declines"],
    }
    result["top_sectors"] = breadth["top_sectors"]
    result["bottom_sectors"] = breadth["bottom_sectors"]

    # 4. Derive as_of and overall market direction summary
    as_of = (nifty or {}).get("as_of") or (sensex or {}).get("as_of") or "unknown"
    result["as_of"] = as_of

    # Simple verdict for the LLM to anchor on
    if nifty:
        result["market_direction"] = "up" if nifty["change"] >= 0 else "down"
    elif breadth["advances"] != breadth["declines"]:
        result["market_direction"] = "up" if breadth["advances"] > breadth["declines"] else "down"
    else:
        result["market_direction"] = "mixed"

    result["data_note"] = (
        "NIFTY 50 / SENSEX sourced from yfinance (end-of-day). "
        "Sector breadth computed from NSE sectoral indices. "
        "This is informational — not a buy or sell signal."
    )
    return result


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

_SECTOR_NAME_ALIASES: dict[str, str] = {
    "it": "Technology",
    "tech": "Technology",
    "software": "Technology",
    "banking": "Financials",
    "banks": "Financials",
    "bank": "Financials",
    "nbfc": "Financials",
    "finance": "Financials",
    "financial": "Financials",
    "pharma": "Healthcare",
    "pharmacy": "Healthcare",
    "hospitals": "Healthcare",
    "fmcg": "Consumer Staples",
    "staples": "Consumer Staples",
    "auto": "Consumer Discretionary",
    "automobile": "Consumer Discretionary",
    "retail": "Consumer Discretionary",
    "discretionary": "Consumer Discretionary",
    "metal": "Materials",
    "metals": "Materials",
    "chemicals": "Materials",
    "infra": "Industrials",
    "infrastructure": "Industrials",
    "capital goods": "Industrials",
    "telecom": "Communication",
    "media": "Communication",
    "power": "Utilities",
    "realty": "Industrials",
}


def _normalise_sector_name(raw: str) -> str:
    """Map user-friendly sector aliases to canonical taxonomy names."""
    return _SECTOR_NAME_ALIASES.get(raw.lower().strip(), raw)


def _tool_get_sector_overview(user_id: str, sector_name: str = "") -> dict:
    try:
        from services.sectors.sector_service import get_sector_detail, get_all_sectors_summary
        if sector_name:
            canonical = _normalise_sector_name(sector_name)
            result = get_sector_detail(canonical)
            if result is None:
                from core.sector_taxonomy import list_sectors
                valid = [s for s in list_sectors() if s != "Unknown"]
                return {
                    "error": f"Sector '{sector_name}' not found.",
                    "valid_sectors": valid,
                }
            return result
        return {"sectors": get_all_sectors_summary()}
    except Exception as exc:
        logger.error("get_sector_overview(%s) failed: %s", sector_name, exc)
        return {"error": str(exc)}


def _tool_get_sector_rotation(user_id: str) -> dict:
    try:
        from services.sectors.sector_service import get_rotation_snapshot
        rotation = get_rotation_snapshot()
        return {"rotation": rotation, "count": len(rotation)}
    except Exception as exc:
        logger.error("get_sector_rotation failed: %s", exc)
        return {"error": str(exc)}


def _tool_compare_symbols(user_id: str, symbols: list | None = None) -> dict:
    """Deterministic multi-symbol comparison (B04). Server-side parallel fan-out,
    on-disk first — replaces the fragile per-symbol agentic fan-out that returned
    'unable to retrieve' at N≥3."""
    try:
        from services.signaling.comparison import build_comparison
        result = build_comparison(list(symbols or []))
        if result is None:
            return {
                "status": "insufficient_symbols",
                "reason": "Provide at least two NSE symbols to compare.",
            }
        return result
    except Exception as exc:
        logger.error("compare_symbols(%s) failed: %s", symbols, exc)
        return {"status": "not_available", "reason": str(exc)}


def _tool_get_coverage_level(user_id: str, symbol: str) -> dict:
    try:
        from services.coverage.coverage_levels import get_coverage_level
        return get_coverage_level(symbol.upper())
    except Exception as exc:
        logger.error("get_coverage_level(%s) failed: %s", symbol, exc)
        return {"tier": "out_of_coverage", "symbol": symbol, "error": str(exc)}


def _tool_screen_stocks(user_id: str, risk_level: str = "", dividend_focus: bool = False,
                        valuation_pref: str = "", growth_focus: bool = False,
                        max_results: int = 5) -> dict:
    try:
        from services.screener import screen_stocks
        return screen_stocks({
            "risk_level": risk_level or None,
            "dividend_focus": bool(dividend_focus),
            "valuation_pref": valuation_pref or None,
            "growth_focus": bool(growth_focus),
            "max_results": max_results,
        })
    except Exception as exc:
        logger.error("screen_stocks tool failed: %s", exc)
        return {"candidates": [], "note": "Screener temporarily unavailable.", "universe_size": 0}


_DISPATCH: dict[str, Any] = {
    "get_market_summary": _tool_get_market_summary,
    "get_sector_overview": _tool_get_sector_overview,
    "get_sector_rotation": _tool_get_sector_rotation,
    "get_coverage_level": _tool_get_coverage_level,
    "compare_symbols": _tool_compare_symbols,
    "screen_stocks": _tool_screen_stocks,
    "get_decision_history": _tool_get_decision_history,
    "get_symbol_digest": _tool_get_symbol_digest,
    "get_predictions": _tool_get_predictions,
    "get_strategy_signals": _tool_get_strategy_signals,
    "get_regime": _tool_get_regime,
    "get_holdings": _tool_get_holdings,
    "get_trade_history": _tool_get_trade_history,
    "get_behavioral_model": _tool_get_behavioral_model,
    "get_portfolio_decomposition": _tool_get_portfolio_decomposition,
    "get_position_size": _tool_get_position_size,
    "get_tax_summary": _tool_get_tax_summary,
    "get_holding_period": _tool_get_holding_period,
    # Tier-2 FTS5 retrieval (P1.8.8)
    "search_news": _tool_search_news,
    "search_filings": _tool_search_filings,
    "search_concall": _tool_search_concall,
    "get_guidance_scorecard": _tool_get_guidance_scorecard,
    "lookup_definition": _tool_lookup_definition,
    "search_fundamentals": _tool_search_fundamentals,
    # Tier-3 web search (P1.8.9)
    "web_search": _tool_web_search,
    # Live price (Zerodha LTP → EOD parquet fallback)
    "get_live_price": _tool_get_live_price,
}


def dispatch_tool(tool_name: str, tool_input: dict, *, user_id: str) -> dict:
    """
    Route a tool call from Claude to the correct handler.

    This is the function to pass as `tool_handler` to `complete_with_tools()`:

        handler = functools.partial(dispatch_tool, user_id=user_id)

    Raises KeyError if the tool is not registered (the LLM should only call
    tools from TOOL_DEFINITIONS, so this indicates an SDK/config mismatch).
    """
    fn = _DISPATCH.get(tool_name)
    if fn is None:
        raise KeyError(f"Unknown tool: {tool_name!r}")
    # user_id is always bound from the authenticated session, never from the
    # LLM-supplied tool_input. Strip it explicitly so a prompt-injection attempt
    # that coerces the model to include user_id in the call arguments cannot
    # produce a TypeError that leaks into the model's next turn as a confusing
    # error message.
    safe_input = {k: v for k, v in tool_input.items() if k != "user_id"}
    if len(safe_input) != len(tool_input):
        logger.warning(
            "dispatch_tool(%s): stripped user_id from tool_input — cross-user injection attempt blocked",
            tool_name,
        )
    return fn(user_id=user_id, **safe_input)
