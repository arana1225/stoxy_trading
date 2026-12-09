#!/usr/bin/env python3

"""
Daily Zerodha Access Token Generator
-----------------------------------

Usage:
1. Ensure ZERODHA_API_KEY and ZERODHA_API_SECRET are set in env or .env
2. Run this script
3. Open the printed login URL in browser
4. Login to Zerodha
5. Paste request_token when prompted
6. Script prints ACCESS TOKEN (valid for today only)

This script does NOT automate login (by Zerodha design).
"""

import os
from kiteconnect import KiteConnect
from dotenv import load_dotenv, find_dotenv

# Load .env if present
dotenv_path = find_dotenv()
if dotenv_path:
    load_dotenv(dotenv_path)

API_KEY = os.getenv("ZERODHA_API_KEY")
API_SECRET = os.getenv("ZERODHA_API_SECRET")

if not API_KEY or not API_SECRET:
    raise RuntimeError(
        "ZERODHA_API_KEY and ZERODHA_API_SECRET must be set in env or .env"
    )

kite = KiteConnect(api_key=API_KEY)

print("\n🔐 ZERODHA LOGIN URL (open in browser):\n")
print(kite.login_url())
print("\nAfter successful login, Zerodha will redirect you to a URL.")
print("Copy the value of `request_token` from that URL.\n")

request_token = input("Paste request_token here: ").strip()

if not request_token:
    raise RuntimeError("request_token cannot be empty")

data = kite.generate_session(
    request_token=request_token,
    api_secret=API_SECRET
)

access_token = data["access_token"]

print("\n✅ ACCESS TOKEN GENERATED SUCCESSFULLY\n")
print("--------------------------------------------------")
print(access_token)
print("--------------------------------------------------\n")

print("👉 Add this to your .env file as:")
print(f"ZERODHA_ACCESS_TOKEN={access_token}\n")

print("⚠️ Note: This token is valid ONLY for today (trading day).")
