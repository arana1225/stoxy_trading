#!/bin/bash
set -e

PROJECT_ROOT="/Users/jigyasaraghav/Documents/stoxy-model-training"

cd $PROJECT_ROOT || exit 1

echo "📥 [1/5] Fetching DAILY EOD OHLCV..."
python3 stocks/data_ingestion/fetch_stocks_ohlcv_daily.py

echo "🧮 [2/5] Updating technical features..."
python3 stocks/features/calculate_indicators.py
python3 stocks/features/build_stock_features.py

echo "📊 [3/5] Evaluating due predictions..."
python3 storage/evaluation/evaluate_predictions.py

echo "🧠 [4/5] Running diagnosis aggregation..."
python3 diagnosis/run_diagnosis.py

echo "🔮 [5/5] Generating next-day predictions..."
python3 daily_predict.py

echo "✅ DAILY EOD PIPELINE COMPLETED SUCCESSFULLY"
