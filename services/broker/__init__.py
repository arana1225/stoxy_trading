"""
Broker factory.  Import path for all callers:

    from services.broker import get_broker_client

No caller above this package should import adapter classes directly.
"""

from __future__ import annotations

from services.broker.base import BaseBrokerClient

_SUPPORTED = ("zerodha", "upstox", "groww")


def get_broker_client(broker_name: str, token_bundle=None) -> BaseBrokerClient:
    """Return the adapter for *broker_name*, optionally initialised with a live token.

    token_bundle is a decrypted TokenBundle from the vault; pass None when
    you only need OAuth-URL generation (no live API calls yet).
    """
    name = broker_name.lower()
    if name == "zerodha":
        from services.broker.zerodha.client import ZerodhaClient
        return ZerodhaClient(token_bundle=token_bundle)
    if name == "upstox":
        from services.broker.upstox.client import UpstoxClient
        return UpstoxClient(token_bundle=token_bundle)
    if name == "groww":
        from services.broker.groww.client import GrowwClient
        return GrowwClient(token_bundle=token_bundle)
    raise ValueError(
        f"Unsupported broker: {broker_name!r}. Supported: {_SUPPORTED}"
    )
