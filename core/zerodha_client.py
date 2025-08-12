#!/usr/bin/env python3
# File: core/zerodha_client.py

import os
from kiteconnect import KiteConnect

# Do NOT load_dotenv here by default!
# Pipeline/scripts should load .env before calling this function.

ENV_API_KEY      = "ZERODHA_API_KEY"
ENV_ACCESS_TOKEN = "ZERODHA_ACCESS_TOKEN"

def get_kite_client(api_key: str = None, access_token: str = None) -> KiteConnect:
    """
    Returns an authenticated KiteConnect client using either
    provided arguments or environment variables.
    Only API_KEY and ACCESS_TOKEN are required for data access.

    Raises RuntimeError if required credentials are missing.
    """
    # Prefer explicit, fallback to env
    key   = api_key or os.getenv(ENV_API_KEY)
    token = access_token or os.getenv(ENV_ACCESS_TOKEN)

    if not key or not token:
        raise RuntimeError(
            f"Zerodha API_KEY and ACCESS_TOKEN must be set in env ({ENV_API_KEY}, {ENV_ACCESS_TOKEN}) "
            f"or passed via arguments"
        )

    kite = KiteConnect(api_key=key)
    kite.set_access_token(token)
    return kite

# (Optional: If you want a CLI test tool)
if __name__ == "__main__":
    import logging
    from dotenv import load_dotenv, find_dotenv
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("zerodha_client")
    dotenv_path = find_dotenv()
    if dotenv_path:
        logger.info(f"Loading .env from {dotenv_path}")
        load_dotenv(dotenv_path)
    try:
        kite = get_kite_client()
        profile = kite.profile()
        print("✅ Zerodha API key/access token valid. User:", profile.get('user_name'))
    except Exception as e:
        logger.error(f"❌ Zerodha API validation failed: {e}")
