"""Barras diárias de EUR/USD pelo endpoint time_series da Twelve Data."""

from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
import json
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from ..rl_policy import validate_bar
from .base import Candle, FeedUnavailable, OHLC

HOST = "api.twelvedata.com"
ALIGNMENT_ZONE = "Australia/Sydney"
WINDOW_DAYS = 1000
PUBLICATION_DELAY = timedelta(minutes=2)


def boundary(day):
    return datetime.combine(day, time.min, ZoneInfo(ALIGNMENT_ZONE)).astimezone(timezone.utc)


class TwelveDataFeed:
    name = "twelvedata"
    source = "twelvedata"
    close_alignment = f"Fim do dia em {ALIGNMENT_ZONE}"

    def __init__(self, api_key):
        self._api_key = api_key

    def initial_cursor(self, first_day):
        return boundary(first_day).isoformat()

    def closed_candles(self, start, *, include_first):
        now = datetime.now(timezone.utc)
        last = (now - PUBLICATION_DELAY).astimezone(ZoneInfo(ALIGNMENT_ZONE)).date() - timedelta(days=1)
        first = datetime.fromisoformat(start).astimezone(ZoneInfo(ALIGNMENT_ZONE)).date()
        if not include_first:
            first += timedelta(days=1)
        if first > last:
            return

        connection = HTTPSConnection(HOST, timeout=30)
        try:
            while first <= last:
                end = min(last, first + timedelta(days=WINDOW_DAYS - 1))
                next_day = end + timedelta(days=1)
                params = urlencode({
                    "symbol": "EUR/USD", "interval": "1day", "order": "ASC",
                    "start_date": first.isoformat(), "end_date": next_day.isoformat(),
                    "outputsize": WINDOW_DAYS + 1,
                })
                connection.request(
                    "GET", f"/time_series?{params}",
                    headers={"Authorization": f"apikey {self._api_key}"},
                )
                response = connection.getresponse()
                body = response.read()
                if response.status == 429 or response.status >= 500:
                    raise FeedUnavailable(f"Twelve Data respondeu HTTP {response.status}.")
                payload = json.loads(body)
                if payload.get("status") == "error":
                    code = payload.get("code", response.status)
                    if isinstance(code, int) and (code == 429 or code >= 500):
                        raise FeedUnavailable(f"Twelve Data retornou código {code}.")
                    if code == 404 and "no data" in payload.get("message", "").lower():
                        first = next_day
                        continue
                    raise ValueError(f"Twelve Data retornou erro {code}.")
                if response.status != 200:
                    raise ValueError(f"Twelve Data respondeu HTTP {response.status}.")
                meta = payload["meta"]
                if meta["symbol"] != "EUR/USD" or meta["interval"] != "1day":
                    raise ValueError("Instrumento ou periodicidade divergente na Twelve Data.")
                if meta.get("exchange_timezone", ALIGNMENT_ZONE) != ALIGNMENT_ZONE:
                    raise ValueError("Fuso diário divergente na Twelve Data.")

                for row in sorted(payload["values"], key=lambda item: item["datetime"]):
                    day = date.fromisoformat(row["datetime"])
                    if not first <= day <= end:
                        continue
                    prices = {field: float(row[field.lower()]) for field in OHLC}
                    validate_bar(prices)
                    yield Candle(
                        boundary(day).isoformat(), boundary(day + timedelta(days=1)).isoformat(),
                        day.isoformat(), prices,
                    )
                first = next_day
        except (OSError, HTTPException) as error:
            raise FeedUnavailable(f"Falha de conexão com a Twelve Data ({type(error).__name__}).") from error
        finally:
            connection.close()
