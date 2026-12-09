"""Tests for token-expiry detection in services/portfolio/overview.py."""
from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from services.portfolio import overview as ov

pytestmark = [pytest.mark.broker]


def test_token_keyword_is_token_error():
    assert ov._is_token_error(RuntimeError("Invalid `access_token`.")) is True


def test_unrelated_error_is_not_token_error():
    assert ov._is_token_error(ValueError("disk full")) is False


def test_403_hint_is_token_error():
    assert ov._is_token_error(RuntimeError("HTTP 403 from kite")) is True


def test_token_string_hint_is_token_error():
    assert ov._is_token_error(Exception("token expired please re-login")) is True
