#!/bin/bash
set -e

export PYTHONPATH=$(pwd)

echo "🚀 Stoxy MVP Pipeline Started"

# echo "1️⃣ Building features..."
# python3 scripts/build_features_all.py

# echo "2️⃣ Training models (if not already trained)..."
# python3 scripts/train_all.py

echo "3️⃣ Refreshing Top Picks cache..."
python3 scripts/refresh_top_picks.py

echo "✅ MVP Pipeline Completed Successfully"
