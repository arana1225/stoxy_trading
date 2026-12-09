CREATE TABLE IF NOT EXISTS prediction_snapshot (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL,
  prediction_date DATE NOT NULL,
  target_date DATE NOT NULL,
  horizon_days INTEGER NOT NULL,
  base_price REAL NOT NULL,
  expected_price REAL NOT NULL,
  predicted_return_pct REAL NOT NULL,
  predicted_direction TEXT NOT NULL,
  confidence_pct REAL NOT NULL,
  prob_up REAL NOT NULL,
  model_name TEXT NOT NULL,
  model_version TEXT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS prediction_evaluation (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  prediction_id INTEGER NOT NULL,
  actual_price REAL NOT NULL,
  realized_return_pct REAL NOT NULL,
  direction_correct BOOLEAN NOT NULL,
  abs_error_pct REAL NOT NULL,
  evaluated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_model_metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date DATE NOT NULL,
  horizon_days INTEGER NOT NULL,
  total_predictions INTEGER NOT NULL,
  directional_accuracy REAL NOT NULL,
  avg_realized_return REAL NOT NULL,
  median_realized_return REAL NOT NULL,
  mean_abs_error REAL NOT NULL,
  worst_loss REAL NOT NULL,
  confidence_accuracy_corr REAL NOT NULL,
  no_signal_rate REAL NOT NULL,
  UNIQUE(date, horizon_days)
);

CREATE TABLE IF NOT EXISTS model_diagnosis (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date DATE NOT NULL,
  horizon_days INTEGER NOT NULL,
  issue_type TEXT NOT NULL,
  severity TEXT NOT NULL,
  recommended_action TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_price_cache (
    symbol TEXT PRIMARY KEY,
    price REAL NOT NULL,
    source TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

