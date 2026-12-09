import datetime
from sqlalchemy.orm import Session
from services.db.single_trade_models import SingleTradePick
from stocks.models.predict_xgboost import predict_xgboost
from core.config import load_stocks_config

def generate_single_trade_picks(db: Session, symbols: list[str]):
    cfg = load_stocks_config()
    horizon = max(cfg["multi_horizon"])  # longest horizon (e.g. 63 days)

    picks = []
    for sym in symbols:
        preds = predict_xgboost(sym)
        if not preds: 
            continue
        conf = preds.get("confidence_score", 0)
        if conf < cfg["interpretation_params"]["balanced"]["confidence_threshold"]:
            continue
        next_close = preds.get("next_day_close")
        if not next_close: 
            continue
        pick = SingleTradePick(
            symbol=sym,
            confidence=conf,
            entry_price=next_close,
            horizon_days=horizon,
            predicted_exit=preds["multi_day_close"].get(f"{horizon}d"),
            created_at=datetime.date.today(),
            valid_until=datetime.date.today() + datetime.timedelta(days=1),
            is_weekly=False
        )
        db.add(pick)
        picks.append(pick)

    db.commit()
    return picks

def promote_weekly_picks(db: Session, max_picks: int = 5):
    """Rotate top 5 confident trades weekly."""
    today = datetime.date.today()
    top = (
        db.query(SingleTradePick)
        .filter(SingleTradePick.created_at == today)
        .order_by(SingleTradePick.confidence.desc())
        .limit(max_picks)
        .all()
    )
    for p in top:
        p.is_weekly = True
        p.valid_until = today + datetime.timedelta(days=7)
    db.commit()
    return top
