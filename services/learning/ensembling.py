from typing import Dict, Any, List, Tuple

def ensemble_direction_conf(preds: List[Dict[str, Any]]) -> Tuple[str, float]:
    probs = []
    for p in preds:
        c = p.get("confidence_score")
        if c is None: continue
        if p.get("direction") == "DOWN":
            c = 1.0 - c
        probs.append(c)
    if not probs: return ("UNKNOWN", 0.5)
    avg_up = sum(probs) / len(probs)
    label = "UP" if avg_up >= 0.5 else "DOWN"
    conf  = avg_up if label == "UP" else (1.0 - avg_up)
    return label, conf

def ensemble_multi_close(preds: List[Dict[str, Any]]) -> Dict[str, float]:
    acc, cnt = {}, {}
    for p in preds:
        md = p.get("multi_day_close") or {}
        for h, v in md.items():
            acc[h] = acc.get(h, 0.0) + float(v)
            cnt[h] = cnt.get(h, 0) + 1
    return {h: acc[h]/cnt[h] for h in acc if cnt[h] > 0}

def ensemble_next_day_close(preds: List[Dict[str, Any]]) -> float:
    vals = [float(p.get("next_day_close")) for p in preds if p.get("next_day_close") is not None]
    return sum(vals)/len(vals) if vals else None
