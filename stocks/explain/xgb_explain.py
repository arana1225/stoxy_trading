import numpy as np

def friendly_explanation_from_importances(feature_names, importances, top_k=3):
    if importances is None or len(importances) == 0:
        return "No strong drivers detected."
    idx = np.argsort(importances)[::-1][:top_k]
    tops = [feature_names[i] for i in idx if importances[i] > 0]
    if not tops:
        return "No strong drivers detected."
    pretty = []
    for f in tops:
        fl = f.lower()
        if "rsi" in fl:
            pretty.append("RSI momentum")
        elif "macd" in fl:
            pretty.append("MACD trend")
        elif "sentiment" in fl:
            pretty.append("Sentiment signals")
        elif "vol" in fl or "volat" in fl:
            pretty.append("Volatility pattern")
        else:
            pretty.append(f)
    return "Key drivers: " + ", ".join(pretty)
