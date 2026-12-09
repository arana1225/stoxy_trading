#!/usr/bin/env python3
import sys, json
from stocks.models.predict_xgboost import predict_xgboost

if __name__ == "__main__":
    sym = sys.argv[1] if len(sys.argv)>1 else "TCS"
    out = predict_xgboost(sym)
    print(json.dumps(out, indent=2, default=str))
    if not out or "multi_day_close" not in out:
        raise SystemExit(1)
