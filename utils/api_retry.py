
import time
import logging

def retry_api_call(api_func, retries=3, wait=5):
    for i in range(retries):
        try:
            result = api_func()
            if result is not None:
                return result
        except Exception as e:
            logging.warning(f"Retry {i+1}/{retries} failed: {str(e)}")
        time.sleep(wait * (2 ** i))  # exponential backoff
    logging.error("API call failed after retries")
    return None
