#!/bin/bash
# Run daily to refresh single trade picks
set -e
echo "[stoxy] Running daily single trade scan…"
python3 - <<'PY'
from services.db.session import SessionLocal
from services.trading.single_trade_hybrid import generate_single_trade_picks, promote_weekly_picks
from core.config import load_stocks_config

db = SessionLocal()
cfg = load_stocks_config()
symbols = cfg.get("underlyings", [])
new_picks = generate_single_trade_picks(db, symbols)
promote_weekly_picks(db, max_picks=5)
print(f"[stoxy] Generated {len(new_picks)} daily picks, promoted weekly picks.")
PY
