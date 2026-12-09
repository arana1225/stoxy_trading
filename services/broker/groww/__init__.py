"""Groww broker adapter (P-broker-3).

Groww is NOT a browser OAuth-redirect broker. The user creates an API key on
Groww's Cloud API keys page; the daily access token is generated server-side
from that key + a TOTP seed (TOTP mode, auto-refreshable) via the Groww token
endpoint. See services/broker/groww/oauth.py for the token contract.
"""
