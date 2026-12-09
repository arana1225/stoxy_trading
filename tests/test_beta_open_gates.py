"""Beta-open flag — one switch disables every Pro/Pro+ gate.

For beta we ship everything free, gather feedback, then enable paid tiers later by
flipping STOXY_BETA_OPEN to false. This locks: (1) the central is_beta_open() helper,
(2) tier resolution → pro+, and (3) the previously-bypassing web_search gate
(is_pro_plus) now honours the flag.
"""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.unit]


def test_is_beta_open_reads_env(monkeypatch):
    from core.config import is_beta_open
    monkeypatch.setenv("STOXY_BETA_OPEN", "true")
    assert is_beta_open() is True
    monkeypatch.setenv("STOXY_BETA_OPEN", "false")
    assert is_beta_open() is False
    monkeypatch.delenv("STOXY_BETA_OPEN", raising=False)
    assert is_beta_open() is False


def test_resolve_tier_upgrades_under_beta(monkeypatch):
    from services.auth.middleware import _resolve_tier
    monkeypatch.setenv("STOXY_BETA_OPEN", "true")
    assert _resolve_tier("free") == "pro+"
    monkeypatch.setenv("STOXY_BETA_OPEN", "false")
    assert _resolve_tier("free") == "free"


def test_web_search_gate_opens_under_beta(monkeypatch):
    """is_pro_plus must honour the beta flag — otherwise web search stays locked
    even when every other feature is open."""
    from services.retrieval import tier3_websearch as t3
    monkeypatch.setenv("STOXY_BETA_OPEN", "true")
    assert t3.is_pro_plus("any-user") is True
