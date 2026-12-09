#!/usr/bin/env python3
"""
Pilot test to verify new data sources are working correctly
Tests: YFinance fundamentals, NSE/BSE corporate actions, NSE insider transactions
"""

import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import load_stocks_config
from core.logging_utils import setup_logging
import pandas as pd

logger = setup_logging("pilot.source_test")


def test_yfinance_fundamentals():
    """Test YFinance fundamentals for sample ticker"""
    import yfinance as yf
    
    logger.info("=" * 60)
    logger.info("TEST 1: YFinance Fundamentals")
    logger.info("=" * 60)
    
    ticker = "RELIANCE"
    try:
        stock = yf.Ticker(f"{ticker}.NS")
        q = getattr(stock, 'quarterly_financials', None)
        q_income = getattr(stock, 'quarterly_income_stmt', None)
        
        has_data = (q is not None and not q.empty) or (q_income is not None and not q_income.empty)
        
        if has_data:
            logger.info(f"✓ YFinance FUNDAMENTALS AVAILABLE for {ticker}")
            if q is not None and not q.empty:
                logger.info(f"  quarterly_financials: {q.shape[0]} rows x {q.shape[1]} periods")
            if q_income is not None and not q_income.empty:
                logger.info(f"  quarterly_income_stmt: {q_income.shape[0]} rows x {q_income.shape[1]} periods")
            return True
        else:
            logger.error(f"✗ YFinance NO FUNDAMENTALS for {ticker}")
            return False
    except Exception as e:
        logger.error(f"✗ YFinance Error: {str(e)[:200]}")
        return False


def test_nse_corporate_actions():
    """Test NSE corporate actions feed"""
    logger.info("\n" + "=" * 60)
    logger.info("TEST 2: NSE Corporate Actions (PRIMARY)")
    logger.info("=" * 60)
    
    try:
        from stocks.data_ingestion.fetch_corporate_actions import _fetch_nse_corporate_actions_feed
        
        tickers = ["RELIANCE", "HDFCBANK", "INFY"]
        result = _fetch_nse_corporate_actions_feed(tickers)
        
        if result.get('feed_ok'):
            total = result.get('total_items', 0)
            matched = len(result.get('matched_tickers', set()))
            logger.info(f"✓ NSE FEED ACTIVE: {total} items, matched {matched}/{len(tickers)} tickers")
            for ticker in tickers:
                divs = len(result['dividends'].get(ticker, []))
                splits = len(result['splits'].get(ticker, []))
                if divs > 0 or splits > 0:
                    logger.info(f"  {ticker}: {divs} dividends, {splits} splits")
            return True
        else:
            logger.error("✗ NSE FEED NOT ACCESSIBLE")
            return False
    except Exception as e:
        logger.error(f"✗ NSE Error: {str(e)[:200]}")
        return False


def test_bse_corporate_actions():
    """Test BSE historical corporate actions (fallback)"""
    logger.info("\n" + "=" * 60)
    logger.info("TEST 3: BSE Historical Corporate Actions (FALLBACK)")
    logger.info("=" * 60)
    
    try:
        from stocks.data_ingestion.bse_adapter import fetch_bse_historical_actions
        import pandas as pd
        
        result = fetch_bse_historical_actions(
            pd.Timestamp("2025-01-01").to_pydatetime(),
            pd.Timestamp.utcnow().to_pydatetime()
        )
        
        if len(result) > 0:
            logger.info(f"✓ BSE HISTORICAL DATA AVAILABLE: {len(result)} records")
            logger.info(f"  Columns: {', '.join(result.columns[:5])}")
            logger.info(f"  Date range: {result['DT_TM'].min()} to {result['DT_TM'].max()}")
            return True
        else:
            logger.warning("⚠ BSE data returned empty")
            return False
    except Exception as e:
        logger.error(f"✗ BSE Error: {str(e)[:200]}")
        return False


def test_nse_insider_transactions():
    """Test NSE insider transactions (primary source)"""
    logger.info("\n" + "=" * 60)
    logger.info("TEST 4: NSE Insider Transactions (PRIMARY)")
    logger.info("=" * 60)
    
    try:
        from stocks.data_ingestion.fetch_insider_transactions import _fetch_nse_insider_transactions
        
        ticker = "RELIANCE"
        start = "2025-01-01"
        end = pd.Timestamp.utcnow().strftime("%Y-%m-%d")
        
        result = _fetch_nse_insider_transactions(ticker, start, end)
        
        if len(result) > 0:
            logger.info(f"✓ NSE INSIDER DATA: {len(result)} transactions for {ticker}")
            return True
        else:
            logger.warning(f"⚠ NSE insider data empty for {ticker} (might be expected)")
            return True  # Not a blocker
    except Exception as e:
        logger.error(f"✗ NSE Insider Error: {str(e)[:200]}")
        return False


def main():
    logger.info("\n" + "=" * 70)
    logger.info("STOXY PILOT SOURCE TEST - Verifying New Configuration")
    logger.info("=" * 70 + "\n")
    
    results = []
    
    # Test each source
    results.append(("YFinance Fundamentals", test_yfinance_fundamentals()))
    results.append(("NSE Corporate Actions", test_nse_corporate_actions()))
    results.append(("BSE Corp Actions (fallback)", test_bse_corporate_actions()))
    results.append(("NSE Insider Transactions", test_nse_insider_transactions()))
    
    # Summary
    logger.info("\n" + "=" * 70)
    logger.info("PILOT TEST SUMMARY")
    logger.info("=" * 70)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✓ PASS" if result else "✗ FAIL"
        logger.info(f"{status}: {name}")
    
    logger.info(f"\nTotal: {passed}/{total} tests passed")
    
    if passed == total:
        logger.info("\n✓ ALL SOURCES VALIDATED - Ready for pipeline run")
        return 0
    else:
        logger.error("\n✗ Some sources failed - Review errors above")
        return 1


if __name__ == "__main__":
    sys.exit(main())
