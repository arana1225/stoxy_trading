import os
import requests
from dotenv import load_dotenv
from kiteconnect import KiteConnect

# Always point to root .env, one directory above this script (adjust if needed)
ROOT_ENV_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))

def deduplicate_env_var(env_path, var_name, new_value):
    """
    Ensures that only one line for var_name exists in .env and it's set to new_value.
    """
    if not os.path.exists(env_path):
        # Create the file if missing
        with open(env_path, "w") as f:
            f.write(f"{var_name}={new_value}\n")
        return
    # Read all lines, filter out old lines for var_name
    with open(env_path, "r") as f:
        lines = f.readlines()
    lines = [line for line in lines if not line.strip().startswith(f"{var_name}=")]
    lines.append(f"{var_name}={new_value}\n")
    with open(env_path, "w") as f:
        f.writelines(lines)

def check_zerodha(logger):
    """
    Checks if Zerodha API keys/tokens are present and valid.
    If missing or invalid, prompts user to paste a new request token and updates root .env cleanly.
    """
    load_dotenv(ROOT_ENV_PATH)
    api_key = os.getenv("ZERODHA_API_KEY")
    api_secret = os.getenv("ZERODHA_API_SECRET")
    access_token = os.getenv("ZERODHA_ACCESS_TOKEN")

    if not api_key or not api_secret:
        logger.error("ZERODHA_API_KEY or ZERODHA_API_SECRET missing in .env")
        return False

    kite = KiteConnect(api_key=api_key)

    def get_and_save_access_token():
        print("\n❗ Login to https://kite.trade/ and authorize your app to get a request token.")
        print("After login, you'll be redirected to your app's redirect URL like:")
        print("  http://localhost:8000/?request_token=XXXXX&...")
        request_token = input("\nPaste your Zerodha request_token (from browser URL after login): ").strip()
        if not request_token:
            logger.error("Request token not provided. Cannot proceed.")
            return None
        try:
            session_data = kite.generate_session(request_token, api_secret=api_secret)
            access_token = session_data["access_token"]
            print("\nCopy and paste this ACCESS TOKEN into your .env as:\nZERODHA_ACCESS_TOKEN=" + access_token)
            logger.info("Fetched new Zerodha access token.")
            # Deduplicate and update the ROOT .env file
            deduplicate_env_var(ROOT_ENV_PATH, "ZERODHA_ACCESS_TOKEN", access_token)
            return access_token
        except Exception as e:
            logger.error(f"Failed to generate Zerodha access token: {e}")
            return None

    # Try with the existing access_token first (if present)
    if access_token:
        try:
            kite.set_access_token(access_token)
            profile = kite.profile()
            logger.info("✅ Zerodha API key/access token valid")
            return True
        except Exception as e:
            logger.warning(f"Zerodha API token invalid/expired: {e}")
            logger.info("Please re-authenticate Zerodha session below.")
            access_token = get_and_save_access_token()
            if not access_token:
                logger.error("❌ Zerodha access_token could not be refreshed.")
                return False
            try:
                kite.set_access_token(access_token)
                profile = kite.profile()
                logger.info("✅ Zerodha API key/access token valid (new session)")
                return True
            except Exception as e:
                logger.error(f"❌ Zerodha API failed with new token: {e}")
                return False
    else:
        # No access_token at all; prompt immediately
        logger.info("No Zerodha access token found. Please authenticate below.")
        access_token = get_and_save_access_token()
        if not access_token:
            logger.error("❌ Zerodha access_token could not be obtained.")
            return False
        try:
            kite.set_access_token(access_token)
            profile = kite.profile()
            logger.info("✅ Zerodha API key/access token valid (fresh session)")
            return True
        except Exception as e:
            logger.error(f"❌ Zerodha API failed with new token: {e}")
            return False

def check_finnhub(logger):
    api_key = os.getenv("FINNHUB_API_KEY")
    if not api_key:
        logger.error("❌ FINNHUB_API_KEY missing in .env")
        return False
    url = f"https://finnhub.io/api/v1/stock/symbol?exchange=US&token={api_key}"
    try:
        resp = requests.get(url, timeout=5)
        if resp.status_code == 200:
            logger.info("✅ Finnhub API healthy")
            return True
        else:
            logger.error(f"❌ Finnhub API unhealthy: {resp.status_code}, {resp.text}")
            return False
    except Exception as e:
        logger.error(f"❌ Finnhub API exception: {e}")
        return False

def check_openai(logger):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        logger.error("❌ OPENAI_API_KEY missing in .env")
        return False
    url = "https://api.openai.com/v1/models"
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        resp = requests.get(url, headers=headers, timeout=5)
        if resp.status_code == 200:
            logger.info("✅ OpenAI API healthy")
            return True
        else:
            logger.error(f"❌ OpenAI API unhealthy: {resp.status_code}, {resp.text[:100]}")
            return False
    except Exception as e:
        logger.error(f"❌ OpenAI API exception: {e}")
        return False

def check_api_keys(logger=None):
    """
    Returns True if all endpoints are healthy, else False.
    """
    load_dotenv(ROOT_ENV_PATH)
    results = [
        check_zerodha(logger),
        check_finnhub(logger),
        check_openai(logger)
    ]
    return all(results)

if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("envcheck")
    healthy = check_api_keys(logger)
    if healthy:
        logger.info("✅ All APIs healthy! You are ready to run the pipeline.")
    else:
        logger.error("❌ One or more API endpoints failed! Fix your .env, then rerun.")
        exit(1)
