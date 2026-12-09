import pandas as pd


def detect_regime(df):

    vol = df["volatility"].iloc[-1]
    zscore = abs(df["zscore_close"].iloc[-1])

    vol_threshold = df["volatility"].quantile(0.75)

    if vol > vol_threshold:
        return "HIGH_VOL"

    if zscore > 1:
        return "TRENDING"

    return "SIDEWAYS"
