import datetime
from storage.db import execute


def log_data_quality(symbol, rows, last_candle, anomalies, drift, score):

    query = """
    INSERT INTO data_quality_metrics
    (symbol, run_date, rows, last_candle, anomalies, drift, quality_score)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """

    execute(query, (
        symbol,
        datetime.date.today(),
        rows,
        last_candle,
        anomalies,
        drift,
        score
    ))
