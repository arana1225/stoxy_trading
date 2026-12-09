import os
import pandas as pd
from glob import glob

FEATURE_DIR = "output/features"
MIN_ROWS = 200
MAX_NAN_FRAC = 0.3
HORIZONS = [1, 5, 21, 63]

def check_feature_health():
    all_files = glob(os.path.join(FEATURE_DIR, "*.csv"))
    summary = []
    for f in sorted(all_files):
        sym = os.path.basename(f).replace(".csv", "")
        try:
            df = pd.read_csv(f)
            n_rows = len(df)
            cols = [f"close_t+{h}" for h in HORIZONS if f"close_t+{h}" in df.columns]
            nan_report = {c: df[c].isna().mean() for c in cols}
            ok = (n_rows >= MIN_ROWS) and all(v < MAX_NAN_FRAC for v in nan_report.values())
            summary.append({
                "symbol": sym,
                "rows": n_rows,
                "ok": ok,
                "nan_rates": nan_report,
                "missing_cols": [h for h in HORIZONS if f"close_t+{h}" not in df.columns]
            })
        except Exception as e:
            summary.append({"symbol": sym, "error": str(e)})
    df_sum = pd.DataFrame(summary)
    print("\n=== Feature Coverage Report ===")
    print(df_sum[["symbol", "rows", "ok"]])
    df_sum.to_csv("output/feature_coverage_report.csv", index=False)
    return df_sum

if __name__ == "__main__":
    df = check_feature_health()
    bad = df[df["ok"] == False]["symbol"].tolist()
    if bad:
        print(f"\n⚠️ The following symbols have incomplete data and will be skipped: {bad}")
    else:
        print("\n✅ All symbols have valid feature coverage!")
