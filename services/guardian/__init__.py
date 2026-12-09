"""
Real-Time Guardian — P2.1

Postback-driven live intervention. Called after every COMPLETE trade persisted
by the Zerodha postback handler. Evaluates rules, generates Socratic intervention
messages (never prescriptive), persists guardian_events, and sends OneSignal push.

Public API:
    evaluate_trade(user_id, order_id, trade_payload)
"""

from services.guardian.engine import evaluate_trade

__all__ = ["evaluate_trade"]
