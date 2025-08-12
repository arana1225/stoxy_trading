#!/usr/bin/env python3
# File: stoxy/FnO/pipeline_FnO.py
# MLflow autolog (XGB & Keras)
from core.setup_mlflow import init_mlflow
init_mlflow()
import os
import datetime

from FnO.data_ingestion.fetch_ohlcv             import fetch_fno_ohlcv
from FnO.data_ingestion.build_continuous_series import build_continuous_ohlcv
from FnO.data_ingestion.collect_sentiment       import batch_collect_sentiment

from FnO.features.build_features_aggregated     import build_FnO_features
from FnO.features.build_features_granular       import build_fno_features_granular
from FnO.features.build_sentiment_features      import merge_sentiment_with_features

from FnO.models.train_direction                 import train_direction_model
from FnO.backtesting.backtest_fno               import backtest_fno

from core.config                                import load_fno_config
from core.instruments                           import load_fo_instruments, contracts_for_underlying
from core.logging_utils                         import setup_logging
from feature_store.feast_client import fetch_fno_features

logger = setup_logging("fno.pipeline")

def ensure_dirs(base_dir):
    for sub in (
        "ohlcv_raw",
        "continuous",
        "option_chains",
        "orderbooks",
        "features",
        "models",
        "backtests",
        "sentiment",
    ):
        os.makedirs(os.path.join(base_dir, sub), exist_ok=True)

def main():
    # 1) Load config
    cfg      = load_fno_config()
    master   = cfg["master_csv_path"]
    interval = cfg["interval"]
    dr       = cfg["date_range"]
    frm      = datetime.datetime.strptime(dr["from"], "%Y-%m-%d").date()
    to       = datetime.datetime.strptime(dr["to"],   "%Y-%m-%d").date()
    out      = cfg["output_dir"]
    ftype    = cfg.get("feature_type", "aggregated").lower()
    ntom     = cfg.get("num_otm_strikes", 3)

    ensure_dirs(out)

    # 2) Data Ingestion: sentiment up front
    logger.info("Step 2a: Fetching sentiment data")
    batch_collect_sentiment()
    logger.info(f"Config loaded; processing {interval} from {frm} → {to}")

    # 3) Master file → get underlyings
    df_fo      = load_fo_instruments(master)
    underlyings = cfg.get("underlyings") or df_fo["underlying"].unique().tolist()
    logger.info(f"→ Underlyings to process: {underlyings}")

    for underlying in underlyings:
        logger.info(f"--- {underlying} ---")
        contracts = contracts_for_underlying(df_fo, underlying)
        if contracts.empty:
            logger.warning(f"No contracts for {underlying}, skipping.")
            continue

        # 4) Fetch raw OHLCV per contract
        for _, r in contracts.iterrows():
            sym     = r["tradingsymbol"]
            expiry  = r["expiry"].strftime("%Y-%m-%d")
            raw_dir = os.path.join(out, "ohlcv_raw")
            raw_fp  = os.path.join(raw_dir, f"{sym}_{interval}.parquet")

            if not os.path.exists(raw_fp):
                df = fetch_fno_ohlcv(sym, interval, frm, to)
                if df is not None and not df.empty:
                    df["underlying"] = underlying
                    df["contract"]   = sym
                    df["expiry"]     = expiry
                    df.to_parquet(raw_fp)
                    logger.info(f"Saved raw OHLCV → {raw_fp}")
                else:
                    logger.warning(f"No data for {sym}")

        # 5) Stitch continuous series
        cont_fp = os.path.join(out, "continuous", f"{underlying}_{interval}.parquet")
        build_continuous_ohlcv(
            contracts_dir=os.path.join(out, "ohlcv_raw"),
            underlying=underlying,
            save_path=cont_fp
        )
        logger.info(f"Built continuous → {cont_fp}")

        # 6) Locate latest option_chain + orderbook
        oc_dir = os.path.join(out, "option_chains")
        ob_dir = os.path.join(out, "orderbooks")
        oc_files = sorted(f for f in os.listdir(oc_dir) if f.startswith(f"{underlying}_option_chain_"))
        ob_files = sorted(f for f in os.listdir(ob_dir) if f.startswith(f"{underlying}_orderbook"))
        if not oc_files or not ob_files:
            logger.warning("Missing option_chain/orderbook → skipping features.")
            continue

        oc_fp = os.path.join(oc_dir, oc_files[-1])
        ob_fp = os.path.join(ob_dir, ob_files[-1])

        # 7) Build features
        feat_dir = os.path.join(out, "features")
        if ftype == "aggregated":
            build_FnO_features(underlying, cont_fp, oc_fp, ob_fp, feat_dir)
            logger.info("Aggregated features done.")
        elif ftype == "granular":
            build_fno_features_granular(underlying, cont_fp, oc_fp, ob_fp, feat_dir, ntom)
            logger.info("Granular features done.")
        else:
            logger.error(f"Unknown feature_type '{ftype}'")
            return

        # 8) Merge sentiment embeddings
        logger.info("Step 8: Merging sentiment into F&O features")
        merge_sentiment_with_features(
            os.path.join(out, "sentiment"),
            feat_dir,
            feat_dir
        )
        logger.info("Sentiment merge complete.")

        # 9) Train & backtest
        feat_filename = f"{underlying}_{'features' if ftype=='aggregated' else 'features_granular'}"
        # With sentiment, file becomes `<underlying>_with_sentiment.parquet`
        train_fp = os.path.join(feat_dir, f"{feat_filename}_with_sentiment.parquet")
        # Fallback if sentiment file missing:
        if not os.path.exists(train_fp):
            train_fp = os.path.join(feat_dir, f"{feat_filename}.parquet")

        train_direction_model(underlying, train_fp)
        logger.info("Direction model trained.")

        back_fp = os.path.join(out, "backtests", f"{underlying}_backtest.txt")
        backtest_fno(underlying, train_fp, back_fp)
        logger.info(f"Backtest saved → {back_fp}\n")

    logger.info("===== F&O Pipeline Complete =====")

     # 9) 🔥 SMOKE‐TEST: fetch online features via Feast
    try:
        demo_underlying = underlyings[0]
        online_fo = fetch_fno_features(demo_underlying)
        logger.info(
            f"🔥 F&O online features for {demo_underlying}: "
            f"{online_fo.to_dict(orient='records')}"
        )
    except Exception as e:
        logger.error(f"Failed to fetch F&O online features demo: {e}")
   

if __name__ == "__main__":
    main()
