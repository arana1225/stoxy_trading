#!/bin/bash
# [patch_23] Add script to select best models from monthly_walkforward metrics
set -e

cat > scripts/select_best_models.py <<'PYCODE'
#!/usr/bin/env python3
"""
Select best-performing models from monthly_walkforward evaluation.

- Reads:  output/monthly_walkforward/metrics.json
- Picks:  top regime per symbol based on direction accuracy
- Saves:  scripts/best_models.json (to guide actual training scripts)
"""

import os, json
import pandas as pd

metrics_file = "output/monthly_walkforward/metrics.json"
out_file     = "scripts/best_models.json"

if not os.path.exists(metrics_file):
    raise FileNotFoundError(f"Evaluator output not found: {metrics_file}")

# Load all metrics
with open(metrics_file, "r") as f:
    rows = json.load(f)

df = pd.DataFrame(rows)

if df.empty:
    raise RuntimeError("metrics.json is empty — run monthly_walkforward_eval first.")

# Group by symbol, pick best regime by dir_acc (then fallback to dir_bal_acc)
best = (
    df.sort_values(["dir_acc", "dir_bal_acc"], ascending=False)
      .groupby("symbol")
      .first()
      .reset_index()
)

# Build final dict
result = {}
for _, row in best.iterrows():
    result[row["symbol"]] = {
        "model": row["model"],
        "regime": row["regime"],
        "train_start": row["train_start"],
        "train_end": row["train_end"],
        "test_start": row["test_start"],
        "test_end": row["test_end"],
        "dir_acc": row["dir_acc"],
        "dir_bal_acc": row["dir_bal_acc"],
    }

os.makedirs("scripts", exist_ok=True)
with open(out_file, "w") as f:
    json.dump(result, f, indent=2)

print(f"✅ Best models written → {out_file}")
PYCODE

chmod +x scripts/select_best_models.py
echo "[patch_23] scripts/select_best_models.py created."
