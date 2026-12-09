#!/usr/bin/env python3
import sys, json
from stocks.models.predict_xgboost import predict_xgboost
from stocks.models.predict_lstm import predict_lstm
from stocks.models.predict_transformer import predict_transformer
from services.learning.ensembling import ensemble_direction_conf, ensemble_multi_close, ensemble_next_day_close

def run(sym):
    models = {
        "xgb": predict_xgboost(sym) or {},
        "lstm": predict_lstm(sym) or {},
        "transformer": predict_transformer(sym) or {},
    }
    preds = [v for v in models.values() if v]
    label, conf = ensemble_direction_conf(preds)
    nd = ensemble_next_day_close(preds)
    md = ensemble_multi_close(preds)
    return {"symbol": sym, "individual": models, "ensemble": {
        "direction": label, "confidence_score": conf,
        "next_day_close": nd, "multi_day_close": md
    }}

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.ensemble_predict <SYMBOL>"); sys.exit(1)
    print(json.dumps(run(sys.argv[1]), indent=2))
