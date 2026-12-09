from typing import Dict

THRESHOLDS_OFFLINE = {"1d": 0.55, "5d": 0.56, "21d": 0.58, "63d": 0.60}
THRESHOLDS_ONLINE  = {"1d": 0.57, "5d": 0.58, "21d": 0.60, "63d": 0.62}

def get_thresholds(mode: str = "offline") -> Dict[str, float]:
    return THRESHOLDS_OFFLINE if mode == "offline" else THRESHOLDS_ONLINE

def is_pass(metrics: Dict[str, float], mode: str = "offline") -> bool:
    th = get_thresholds(mode)
    for k, v in metrics.items():
        if k in th and v < th[k]:
            return False
    return True
