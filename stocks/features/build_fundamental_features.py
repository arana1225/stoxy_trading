import os
import numpy as np
import pandas as pd
from core.config import load_stocks_config, get_universe
from core.logging_utils import setup_logging

logger = setup_logging("stocks.features.fundamentals")

# Screener.in columns that are point-in-time constants (no date dimension).
# These are broadcast as ticker-level constants into every row.
SCREENER_COLUMNS = [
    "scrn_roce",
    "scrn_roe",
    "scrn_pe",
    "scrn_promoter_holding_pct",
    "scrn_revenue_cagr_3y",
    "scrn_profit_cagr_3y",
    # Bank-specific ratios (B05) — populated only for lenders; NaN otherwise.
    "scrn_nim",          # Net interest margin (%)
    "scrn_gross_npa",    # Gross NPA (%)
    "scrn_net_npa",      # Net NPA (%)
    "scrn_car",          # Capital adequacy ratio / CRAR (%)
    "scrn_casa",         # CASA ratio (%)
]

FUNDAMENTAL_ALIASES = {
    "revenue": ["totalRevenue", "revenue", "Total Revenue", "Operating Revenue"],
    "net_income": ["netIncome", "netIncomeLoss", "Net Income", "Net Income Common Stockholders"],
    "ebit": ["ebit", "EBIT"],
    "ebitda": ["ebitda", "EBITDA", "Normalized EBITDA"],
    "depreciation": ["depreciationAndAmortization", "Depreciation And Amortization", "Reconciled Depreciation"],
    "operating_cash_flow": ["cashFlowFromOperatingActivities", "operatingCashFlow", "netCashProvidedByUsedInOperatingActivities", "Operating Cash Flow"],
    "current_assets": ["totalCurrentAssets", "Current Assets"],
    "current_liabilities": ["totalCurrentLiabilities", "Current Liabilities"],
    "total_assets": ["totalAssets", "Total Assets"],
    "total_equity": ["totalStockholdersEquity", "stockholdersEquity", "totalEquity", "Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
    "total_debt": ["totalDebt", "shortLongTermDebtTotal", "longTermDebt", "Total Debt", "Long Term Debt"],
    "cash": ["cash", "cashAndCashEquivalents", "cashCashEquivalentsAndShortTermInvestments", "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
    "eps": ["eps", "epsBasic", "basicEPS", "Basic EPS", "Diluted EPS"],
    "metric_pe_ttm": ["metric_pe_ttm"],
    "metric_pb_annual": ["metric_pb_annual"],
    "metric_ps_ttm": ["metric_ps_ttm"],
    "metric_dividend_yield_indicated": ["metric_dividend_yield_indicated"],
}

FUNDAMENTAL_BASE_COLUMNS = [
    "fund_report_date",
    "fund_revenue",
    "fund_net_income",
    "fund_ebit",
    "fund_ebitda",
    "fund_depreciation",
    "fund_operating_cash_flow",
    "fund_current_assets",
    "fund_current_liabilities",
    "fund_total_assets",
    "fund_total_equity",
    "fund_total_debt",
    "fund_cash",
    "fund_eps",
    "fund_metric_pe_ttm",
    "fund_metric_pb_annual",
    "fund_metric_ps_ttm",
    "fund_metric_dividend_yield_indicated",
    "fund_current_ratio",
    "fund_debt_to_equity",
    "fund_return_on_assets",
    "fund_return_on_equity",
    "fund_net_margin",
    "fund_operating_cf_to_income",
    "fund_cash_to_debt",
    "fund_asset_turnover",
    "fund_ebit_margin",
    "fund_ocf_margin",
    "fund_book_value_per_unit",
    "fundamentals_available",
    "fundamentals_age_days",
    "fundamentals_feature_coverage",
    "fund_growth_feature_coverage",
]

FUNDAMENTAL_GROWTH_COLUMNS = [
    f"{column}_{suffix}"
    for column in [
        "fund_revenue",
        "fund_net_income",
        "fund_operating_cash_flow",
        "fund_total_assets",
        "fund_total_debt",
        "fund_eps",
    ]
    for suffix in ["qoq", "yoy"]
]

FUNDAMENTAL_OUTPUT_COLUMNS = FUNDAMENTAL_BASE_COLUMNS + FUNDAMENTAL_GROWTH_COLUMNS


def _normalize_date_series(series: pd.Series) -> pd.Series:
    series = pd.to_datetime(series, errors="coerce")
    tz = getattr(series.dt, "tz", None)
    if tz is not None:
        series = series.dt.tz_convert(None)
    series = series.dt.normalize()
    return series.astype("datetime64[ns]")


def _first_available(df: pd.DataFrame, aliases: list[str]) -> pd.Series:
    for alias in aliases:
        if alias in df.columns:
            return pd.to_numeric(df[alias], errors="coerce")
    return pd.Series(np.nan, index=df.index, dtype="float64")


def _safe_ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denominator = denominator.replace(0, np.nan)
    return numerator.div(denominator)


def _prepare_fundamentals_frame(fund_df: pd.DataFrame) -> pd.DataFrame:
    prepared = fund_df.copy()
    prepared["date"] = _normalize_date_series(prepared["date"])
    prepared = prepared.dropna(subset=["date"]).sort_values("date")
    numeric_cols = [
        column for column in prepared.columns
        if column not in {"date", "ticker", "symbol", "report_type", "period", "year", "quarter"}
    ]
    for column in numeric_cols:
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce")

    aggregated = prepared.groupby("date", as_index=False)[numeric_cols].agg(
        lambda series: series.dropna(
        ).iloc[0] if not series.dropna().empty else np.nan
    )

    standardized = pd.DataFrame({
        "date": aggregated["date"],
        "fund_report_date": aggregated["date"],
    })
    for output_name, aliases in FUNDAMENTAL_ALIASES.items():
        standardized[f"fund_{output_name}"] = _first_available(
            aggregated, aliases)

    standardized["fund_current_ratio"] = _safe_ratio(
        standardized["fund_current_assets"],
        standardized["fund_current_liabilities"],
    )
    standardized["fund_debt_to_equity"] = _safe_ratio(
        standardized["fund_total_debt"],
        standardized["fund_total_equity"],
    )
    standardized["fund_return_on_assets"] = _safe_ratio(
        standardized["fund_net_income"],
        standardized["fund_total_assets"],
    )
    standardized["fund_return_on_equity"] = _safe_ratio(
        standardized["fund_net_income"],
        standardized["fund_total_equity"],
    )
    standardized["fund_net_margin"] = _safe_ratio(
        standardized["fund_net_income"],
        standardized["fund_revenue"],
    )
    standardized["fund_operating_cf_to_income"] = _safe_ratio(
        standardized["fund_operating_cash_flow"],
        standardized["fund_net_income"],
    )
    standardized["fund_cash_to_debt"] = _safe_ratio(
        standardized["fund_cash"],
        standardized["fund_total_debt"],
    )
    standardized["fund_asset_turnover"] = _safe_ratio(
        standardized["fund_revenue"],
        standardized["fund_total_assets"],
    )
    standardized["fund_ebit_margin"] = _safe_ratio(
        standardized["fund_ebit"],
        standardized["fund_revenue"],
    )
    standardized["fund_ocf_margin"] = _safe_ratio(
        standardized["fund_operating_cash_flow"],
        standardized["fund_revenue"],
    )
    standardized["fund_book_value_per_unit"] = _safe_ratio(
        standardized["fund_total_equity"],
        pd.Series(1.0, index=standardized.index, dtype="float64"),
    )

    growth_columns = [
        "fund_revenue",
        "fund_net_income",
        "fund_operating_cash_flow",
        "fund_total_assets",
        "fund_total_debt",
        "fund_eps",
    ]
    for column in growth_columns:
        standardized[f"{column}_qoq"] = standardized[column].pct_change(1)
        standardized[f"{column}_yoy"] = standardized[column].pct_change(4)

    valuation_columns = [
        "fund_metric_pe_ttm",
        "fund_metric_pb_annual",
        "fund_metric_ps_ttm",
        "fund_metric_dividend_yield_indicated",
    ]
    for column in valuation_columns:
        if column not in standardized.columns:
            standardized[column] = np.nan

    standardized["fundamentals_available"] = 1.0
    return standardized


def _apply_default_fundamental_columns(features_df: pd.DataFrame) -> pd.DataFrame:
    enriched = features_df.copy()
    for column in FUNDAMENTAL_OUTPUT_COLUMNS:
        if column not in enriched.columns:
            enriched[column] = np.nan

    enriched["fund_report_date"] = pd.NaT
    enriched["fundamentals_available"] = enriched["fundamentals_available"].fillna(
        0.0)
    enriched["fundamentals_age_days"] = enriched["fundamentals_age_days"].fillna(
        -1.0)
    enriched["fundamentals_feature_coverage"] = enriched["fundamentals_feature_coverage"].fillna(
        0.0)
    enriched["fund_growth_feature_coverage"] = enriched["fund_growth_feature_coverage"].fillna(
        0.0)
    return enriched


def _extract_screener_constants(fund_df: pd.DataFrame) -> dict:
    """
    Pull scrn_* values from a ticker's fundamentals DataFrame.
    These are written by fetch_screener_fundamentals as constant columns —
    the same value appears in every row (or in a single-row DataFrame).
    Returns a dict of {col: value} for broadcasting into feature frames.
    """
    result = {}
    for col in SCREENER_COLUMNS:
        if col not in fund_df.columns:
            continue
        non_null = fund_df[col].dropna()
        if not non_null.empty:
            result[col] = float(non_null.iloc[-1])
    return result


def build_fundamental_features(fundamentals_df: pd.DataFrame = None):
    cfg = load_stocks_config()
    tickers = get_universe(cfg)

    base_dir = cfg["output_dir"]
    fundamentals_dir = os.path.join(base_dir, "fundamentals")
    features_dir = os.path.join(base_dir, "features")

    if fundamentals_df is None:
        logger.info("No fundamentals dataframe provided, reading from disk.")
        fundamentals_files = [
            os.path.join(fundamentals_dir, f)
            for f in os.listdir(fundamentals_dir)
            if f.endswith(".parquet")
        ]
        if not fundamentals_files:
            logger.warning(
                "No fundamentals files found, defaulting fundamentals features to neutral values.")
            fundamentals_df = pd.DataFrame()
        else:
            fundamentals_df = pd.concat(
                [pd.read_parquet(f) for f in fundamentals_files], ignore_index=True
            )

    if fundamentals_df is None:
        fundamentals_df = pd.DataFrame()

    for ticker in tickers:
        feature_file = os.path.join(features_dir, f"{ticker}_features.parquet")
        if not os.path.exists(feature_file):
            logger.warning(f"Feature file for {ticker} not found, skipping.")
            continue

        features_df = pd.read_parquet(feature_file)
        features_df["date"] = _normalize_date_series(features_df["date"])
        features_df = features_df.dropna(subset=["date"]).sort_values("date")

        # Drop stale fund_ and scrn_ columns before re-merge
        cols_to_drop = (
            [c for c in FUNDAMENTAL_OUTPUT_COLUMNS if c in features_df.columns]
            + [c for c in SCREENER_COLUMNS if c in features_df.columns]
        )
        features_df = features_df.drop(columns=cols_to_drop, errors="ignore")

        ticker_fund_df = fundamentals_df[fundamentals_df["ticker"]
                                         == ticker] if not fundamentals_df.empty else pd.DataFrame()

        if ticker_fund_df.empty:
            logger.info(
                f"No fundamentals data for {ticker}, writing neutral fundamentals features.")
            merged_df = _apply_default_fundamental_columns(features_df)
            # Still apply scrn_ NaN defaults
            for col in SCREENER_COLUMNS:
                merged_df[col] = np.nan
            merged_df.to_parquet(feature_file, index=False)
            continue

        # ------------------------------------------------------------------
        # Extract Screener.in constants before _prepare_fundamentals_frame
        # strips unknown columns (scrn_* have no date dimension)
        # ------------------------------------------------------------------
        screener_vals = _extract_screener_constants(ticker_fund_df)

        prepared_fund_df = _prepare_fundamentals_frame(ticker_fund_df)

        merged_df = pd.merge_asof(
            features_df,
            prepared_fund_df.sort_values("date"),
            on="date",
            direction="backward",
        )

        merged_df["fundamentals_available"] = merged_df.get(
            "fundamentals_available", 0.0).fillna(0.0)
        merged_df["fundamentals_age_days"] = (
            merged_df["date"] - merged_df["fund_report_date"]
        ).dt.days.fillna(-1).astype(float)
        merged_df["fundamentals_feature_coverage"] = merged_df.filter(
            regex=r"^fund_").notna().mean(axis=1)
        merged_df["fund_growth_feature_coverage"] = merged_df.filter(
            regex=r"^fund_.*_(qoq|yoy)$").notna().mean(axis=1)
        for column in FUNDAMENTAL_OUTPUT_COLUMNS:
            if column not in merged_df.columns:
                merged_df[column] = np.nan

        # ------------------------------------------------------------------
        # Broadcast Screener.in constants as ticker-level constant features.
        # These are static (no intra-ticker variation) — same value every row.
        # ------------------------------------------------------------------
        for col in SCREENER_COLUMNS:
            merged_df[col] = screener_vals.get(col, np.nan)

        if screener_vals:
            logger.info(
                "%s: merged %d scrn_* Screener.in features (ROCE=%.1f%%, promoter=%.1f%%)",
                ticker,
                len(screener_vals),
                screener_vals.get("scrn_roce", float("nan")),
                screener_vals.get("scrn_promoter_holding_pct", float("nan")),
            )
        else:
            logger.debug("%s: no Screener.in data found — scrn_* set to NaN", ticker)

        merged_df.to_parquet(feature_file, index=False)
        logger.info(f"{ticker}: fundamentals merged into features.")


if __name__ == "__main__":
    build_fundamental_features()
