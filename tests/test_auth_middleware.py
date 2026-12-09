"""Tests for SupabaseJWTMiddleware and beta-open tier resolution."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from services.auth.middleware import _resolve_tier


class TestBetaOpenTier:
    def test_beta_open_upgrades_free_to_pro_plus(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "true"}, clear=False):
            assert _resolve_tier("free") == "pro+"

    def test_beta_open_upgrades_pro_to_pro_plus(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "true"}, clear=False):
            assert _resolve_tier("pro") == "pro+"

    def test_beta_open_passthrough_when_disabled(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "false"}, clear=False):
            assert _resolve_tier("free") == "free"

    def test_beta_open_passthrough_when_unset(self):
        env = {k: v for k, v in os.environ.items() if k != "STOXY_BETA_OPEN"}
        with patch.dict(os.environ, env, clear=True):
            assert _resolve_tier("pro") == "pro"

    def test_beta_open_accepts_1_as_truthy(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "1"}, clear=False):
            assert _resolve_tier("free") == "pro+"

    def test_beta_open_accepts_yes_as_truthy(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "yes"}, clear=False):
            assert _resolve_tier("free") == "pro+"

    def test_beta_open_pro_plus_stays_pro_plus(self):
        with patch.dict(os.environ, {"STOXY_BETA_OPEN": "true"}, clear=False):
            assert _resolve_tier("pro+") == "pro+"
