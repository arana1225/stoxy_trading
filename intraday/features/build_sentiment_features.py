import os
import pandas as pd
from core.logging_utils import setup_logging

logger = setup_logging("intraday.build_sentiment")

def merge_sentiment_with_features(sent_dir, feats_dir, out_dir):
    for fn in os.listdir(feats_dir):
        if not fn.endswith("_features.parquet"):
            continue
        ticker = fn.split("_")[0]
        feats_fp = os.path.join(feats_dir, fn)
        sent_fp  = os.path.join(sent_dir, f"{ticker}_sentiment.csv")
        if not os.path.exists(sent_fp):
            logger.warning(f"No sentiment for {ticker}, skipping")
            continue
        df_feat = pd.read_parquet(feats_fp)
        df_sent = pd.read_csv(sent_fp)
        emb_cols = [c for c in df_sent.columns if c.startswith("emb_")]
        # average embeddings
        avg_emb = df_sent[emb_cols].mean(axis=0).to_numpy()
        # expand into columns
        for i, v in enumerate(avg_emb):
            df_feat[f"emb_{i}"] = v
        out_fp = os.path.join(out_dir, f"{ticker}_with_sentiment.parquet")
        df_feat.to_parquet(out_fp)
        logger.info(f"Wrote {out_fp}")
