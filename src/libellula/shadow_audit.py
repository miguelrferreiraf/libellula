"""Auditoria de barras e outputs persistidos pelo worker em sombra."""

from datetime import date
import json


def audit_calendar(db, provider):
    """Conta sessões e decisões usando a data da barra no fornecedor."""
    counts = {
        "weekdays": {"bars": 0, "sacred_outputs": 0},
        "weekends": {"bars": 0, "sacred_outputs": 0},
    }
    weekend_dates = []
    weekend_output_dates = []

    # Uma barra de auditoria tem cotação armazenada mesmo sem registro de decisão.
    for candle_json, record_json in db.execute(
        "SELECT candle, shadow_record FROM candles ORDER BY opened_at"
    ):
        session = json.loads(candle_json)["date"]
        weekend = date.fromisoformat(session).weekday() >= 5
        calendar = counts["weekends" if weekend else "weekdays"]
        calendar["bars"] += 1
        if weekend:
            weekend_dates.append(session)
        if record_json is not None and json.loads(record_json).get("sacred_outputs") is not None:
            calendar["sacred_outputs"] += 1
            if weekend:
                weekend_output_dates.append(session)

    return {
        "provider": provider,
        **counts,
        "weekend_dates": weekend_dates,
        "weekend_output_dates": weekend_output_dates,
    }
