"""
Stoxy MCP Server
-----------------
Exposes Stoxy domain data as MCP (Model Context Protocol) tools so that
Claude agents (e.g. Market Researcher, Earnings Reviewer) can call into
the Stoxy data layer directly from a conversation.

Tools exposed:
  - get_symbol_snapshot  : latest price/sentiment/regime/fundamentals for a symbol
  - get_predictions      : latest multi-horizon XGBoost predictions
  - get_earnings_calendar: upcoming earnings events for the watchlist
  - get_insider_activity : recent insider transactions for a symbol
  - get_corporate_actions: recent dividends / splits / buybacks
  - get_strategy_signals : active rule-based strategy signals
  - get_regime           : current market regime label

Usage (standalone, for testing):
  python -m services.mcp.stoxy_mcp_server

Usage (as a long-running server, e.g. from Claude Desktop):
  Configured in claude_desktop_config.json:
    {
      "mcpServers": {
        "stoxy": {
          "command": "python",
          "args": ["-m", "services.mcp.stoxy_mcp_server"]
        }
      }
    }

The server uses the `mcp` Python SDK (pip install mcp).
All tools degrade gracefully when the underlying data is unavailable.
"""

import json
import logging
import os
import sys
from typing import Any, Optional

logger = logging.getLogger("stoxy.mcp")


# ---------------------------------------------------------------------------
# MCP SDK import (optional — server only runs if mcp is installed)
# ---------------------------------------------------------------------------
try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp import types as mcp_types
    _MCP_AVAILABLE = True
except ImportError:
    _MCP_AVAILABLE = False
    logger.warning(
        "mcp package not installed. Run: pip install mcp. "
        "Stoxy MCP server will not start."
    )


# ---------------------------------------------------------------------------
# Internal data accessors
# ---------------------------------------------------------------------------

def _get_symbol_snapshot(symbol: str) -> dict:
    """Pull the latest feature snapshot for a symbol from parquet."""
    try:
        from core.config import load_stocks_config
        import pandas as pd

        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        candidates = [
            os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
            os.path.join(features_dir, f"{symbol}_features.parquet"),
        ]
        path = next((p for p in candidates if os.path.exists(p)), None)
        if path is None:
            return {"error": f"No features found for {symbol}"}

        df = pd.read_parquet(path)
        df = df.sort_values(cfg["date_column"]).reset_index(drop=True)
        row = df.iloc[-1]

        snapshot = {
            "symbol": symbol,
            "date": str(row.get(cfg["date_column"])),
            "close": float(row.get("close", 0)),
            "rsi": float(row.get("rsi", 0)),
            "macd": float(row.get("macd", 0)),
            "volatility": float(row.get("volatility", 0)),
            "zscore": float(row.get("zscore_close", 0)),
            "momentum": float(row.get("momentum", 0)),
        }
        # Sentiment fields (optional — only if sentiment pipeline ran)
        for field in ["sentiment_score", "sentiment_label", "news_count_7d"]:
            if field in df.columns:
                val = row.get(field)
                snapshot[field] = None if val != val else str(val)  # NaN → None

        return snapshot
    except Exception as exc:
        return {"error": str(exc)}


def _get_predictions(symbol: str) -> dict:
    """Run XGBoost predictor for a symbol and return horizon results."""
    try:
        from stocks.models.predict_xgboost import predict_xgboost_core
        return predict_xgboost_core(symbol)
    except Exception as exc:
        return {"error": str(exc)}


def _get_earnings_calendar(symbols: list[str], days_ahead: int = 30) -> list[dict]:
    """Stub: returns upcoming earnings events. Full impl in Phase 1 Week 2."""
    return [{"status": "not_implemented", "note": "Earnings calendar ships in Phase 1 Week 2"}]


def _get_insider_activity(symbol: str, days: int = 30) -> list[dict]:
    """Pull recent insider transactions from the feature parquet."""
    try:
        from core.config import load_stocks_config
        import pandas as pd

        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        path = os.path.join(features_dir, f"{symbol}_features.parquet")
        if not os.path.exists(path):
            return [{"error": f"No features for {symbol}"}]

        df = pd.read_parquet(path)
        date_col = cfg["date_column"]
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        df = df.sort_values(date_col)
        cutoff = df[date_col].max() - pd.Timedelta(days=days)
        recent = df[df[date_col] >= cutoff]

        insider_cols = [c for c in df.columns if "insider" in c.lower()]
        if not insider_cols:
            return [{"note": "No insider columns in feature set"}]

        rows = recent[insider_cols + [date_col]].dropna(how="all").tail(10)
        return rows.to_dict(orient="records")
    except Exception as exc:
        return [{"error": str(exc)}]


def _get_corporate_actions(symbol: str, days: int = 30) -> list[dict]:
    """Pull recent corporate action flags from features."""
    try:
        from core.config import load_stocks_config
        import pandas as pd

        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        path = os.path.join(features_dir, f"{symbol}_features.parquet")
        if not os.path.exists(path):
            return [{"error": f"No features for {symbol}"}]

        df = pd.read_parquet(path)
        date_col = cfg["date_column"]
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        df = df.sort_values(date_col)
        cutoff = df[date_col].max() - pd.Timedelta(days=days)
        recent = df[df[date_col] >= cutoff]

        ca_cols = [c for c in df.columns if any(t in c.lower() for t in ["dividend", "split", "buyback", "bonus"])]
        if not ca_cols:
            return [{"note": "No corporate action columns in feature set"}]

        rows = recent[ca_cols + [date_col]].dropna(how="all").tail(10)
        return rows.to_dict(orient="records")
    except Exception as exc:
        return [{"error": str(exc)}]


def _get_strategy_signals() -> list[dict]:
    """Stub: returns active rule-based strategy signals. Full impl in Phase 1 Week 3."""
    return [{"status": "not_implemented", "note": "Strategy signals ship in Phase 1 Week 3"}]


def _get_regime(symbol: str) -> dict:
    """Return the current regime label for a symbol."""
    try:
        from core.config import load_stocks_config
        from stocks.models.predict_xgboost import detect_regime
        import pandas as pd

        cfg = load_stocks_config()
        features_dir = os.path.join(cfg["output_dir"], "features")
        candidates = [
            os.path.join(features_dir, f"{symbol}_with_sentiment.parquet"),
            os.path.join(features_dir, f"{symbol}_features.parquet"),
        ]
        path = next((p for p in candidates if os.path.exists(p)), None)
        if path is None:
            return {"error": f"No features for {symbol}"}

        df = pd.read_parquet(path).sort_values(cfg["date_column"])
        regime = detect_regime(df)
        return {"symbol": symbol, "regime": regime}
    except Exception as exc:
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# MCP Server definition
# ---------------------------------------------------------------------------

def build_server() -> "Server":
    server = Server("stoxy")

    @server.list_tools()
    async def list_tools():
        return [
            mcp_types.Tool(
                name="get_symbol_snapshot",
                description="Get the latest price, technical indicators, sentiment, and regime snapshot for an NSE symbol.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "NSE ticker (e.g. RELIANCE, TCS)"}
                    },
                    "required": ["symbol"],
                },
            ),
            mcp_types.Tool(
                name="get_predictions",
                description="Get multi-horizon XGBoost predictions (t+1, t+5, t+21, t+63) for an NSE symbol.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "NSE ticker"}
                    },
                    "required": ["symbol"],
                },
            ),
            mcp_types.Tool(
                name="get_earnings_calendar",
                description="Get upcoming earnings events for a list of symbols.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbols": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of NSE tickers",
                        },
                        "days_ahead": {"type": "integer", "default": 30},
                    },
                    "required": ["symbols"],
                },
            ),
            mcp_types.Tool(
                name="get_insider_activity",
                description="Get recent insider transactions for an NSE symbol.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "days": {"type": "integer", "default": 30},
                    },
                    "required": ["symbol"],
                },
            ),
            mcp_types.Tool(
                name="get_corporate_actions",
                description="Get recent corporate actions (dividends, splits, buybacks) for an NSE symbol.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "days": {"type": "integer", "default": 30},
                    },
                    "required": ["symbol"],
                },
            ),
            mcp_types.Tool(
                name="get_strategy_signals",
                description="Get active rule-based strategy signals (momentum, mean-reversion, etc.).",
                inputSchema={"type": "object", "properties": {}, "required": []},
            ),
            mcp_types.Tool(
                name="get_regime",
                description="Get the current market regime (HIGH_VOL / TRENDING / SIDEWAYS) for an NSE symbol.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"}
                    },
                    "required": ["symbol"],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        if name == "get_symbol_snapshot":
            result = _get_symbol_snapshot(arguments["symbol"])
        elif name == "get_predictions":
            result = _get_predictions(arguments["symbol"])
        elif name == "get_earnings_calendar":
            result = _get_earnings_calendar(
                arguments["symbols"],
                arguments.get("days_ahead", 30),
            )
        elif name == "get_insider_activity":
            result = _get_insider_activity(
                arguments["symbol"],
                arguments.get("days", 30),
            )
        elif name == "get_corporate_actions":
            result = _get_corporate_actions(
                arguments["symbol"],
                arguments.get("days", 30),
            )
        elif name == "get_strategy_signals":
            result = _get_strategy_signals()
        elif name == "get_regime":
            result = _get_regime(arguments["symbol"])
        else:
            result = {"error": f"Unknown tool: {name}"}

        return [mcp_types.TextContent(type="text", text=json.dumps(result, indent=2, default=str))]

    return server


def main() -> None:
    if not _MCP_AVAILABLE:
        print(
            "ERROR: mcp package not installed. Run: pip install mcp",
            file=sys.stderr,
        )
        sys.exit(1)

    import asyncio

    server = build_server()

    async def _run():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
