"""Leitura de barras diárias de EUR/USD na OANDA fxTrade Practice."""

from datetime import datetime, time, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
import json
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from ..rl_policy import validate_bar
from .base import Candle, FeedUnavailable, OHLC

HOST = "api-fxpractice.oanda.com"
INSTRUMENT = "EUR_USD"
ALIGNMENT_ZONE = "America/New_York"
ALIGNMENT_HOUR = 17
PAGE_SIZE = 5000


def session_boundary(day):
    return datetime.combine(day, time(ALIGNMENT_HOUR), ZoneInfo(ALIGNMENT_ZONE))


def parse_candle(item):
    opened = datetime.fromisoformat(item["time"])
    if opened.utcoffset() is None:
        raise ValueError("Timestamp da OANDA sem fuso horário.")
    opened_local = opened.astimezone(ZoneInfo(ALIGNMENT_ZONE))
    if opened_local.time() != time(ALIGNMENT_HOUR):
        raise ValueError("Barra da OANDA fora do alinhamento diário solicitado.")
    day = opened_local.date() + timedelta(days=1)
    prices = {name: float(item["mid"][name[0].lower()]) for name in OHLC}
    validate_bar(prices)
    return Candle(
        opened.astimezone(timezone.utc).isoformat(),
        session_boundary(day).astimezone(timezone.utc).isoformat(),
        day.isoformat(),
        prices,
    )


class PracticeFeed:
    name = "oanda"
    source = "oanda_fxpractice"
    close_alignment = f"{ALIGNMENT_HOUR}:00 {ALIGNMENT_ZONE}"

    def initial_cursor(self, first_day):
        return session_boundary(first_day - timedelta(days=1)).astimezone(timezone.utc).isoformat()

    def __init__(self, token):
        self._token = token

    def closed_candles(self, start, *, include_first):
        connection = HTTPSConnection(HOST, timeout=30)
        try:
            cursor = start
            include = include_first
            while True:
                params = urlencode({
                    "from": cursor,
                    "count": PAGE_SIZE,
                    "granularity": "D",
                    "price": "M",
                    "smooth": "false",
                    "includeFirst": str(include).lower(),
                    "dailyAlignment": ALIGNMENT_HOUR,
                    "alignmentTimezone": ALIGNMENT_ZONE,
                })
                connection.request(
                    "GET", f"/v3/instruments/{INSTRUMENT}/candles?{params}",
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Accept-Datetime-Format": "RFC3339",
                    },
                )
                response = connection.getresponse()
                body = response.read()
                if response.status == 429 or response.status >= 500:
                    raise FeedUnavailable(f"OANDA Practice respondeu HTTP {response.status}.")
                if response.status != 200:
                    raise ValueError(f"OANDA Practice respondeu HTTP {response.status}.")
                payload = json.loads(body)
                if payload["instrument"] != INSTRUMENT or payload["granularity"] != "D":
                    raise ValueError("Instrumento ou periodicidade divergente na resposta da OANDA.")
                page = payload["candles"]
                closed = [parse_candle(item) for item in page if item["complete"] is True]
                for candle in sorted(closed, key=lambda item: item.opened_at):
                    if candle.opened_at > cursor or (include and candle.opened_at == cursor):
                        yield candle
                        cursor = candle.opened_at
                        include = False
                if len(page) < PAGE_SIZE or len(closed) < len(page):
                    return
                if cursor == start:
                    raise ValueError("A paginação de barras da OANDA não avançou.")
                start = cursor
        except (OSError, HTTPException) as error:
            raise FeedUnavailable(f"Falha temporária de conexão com a OANDA ({type(error).__name__}).") from error
        finally:
            connection.close()
