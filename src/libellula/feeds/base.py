"""Contrato de barras diárias para o worker em sombra."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Protocol

import pandas as pd

OHLC = ("Open", "High", "Low", "Close")


@dataclass(frozen=True)
class Candle:
    opened_at: str
    aligned_close: str
    date: str
    prices: dict[str, float]


class FeedUnavailable(RuntimeError):
    """Falha temporária na API de mercado."""


class DailyFeed(Protocol):
    name: str
    source: str
    close_alignment: str

    def initial_cursor(self, first_day: date) -> str: ...

    def closed_candles(self, start: str, *, include_first: bool) -> Iterator[Candle]: ...


def compare_bars(legacy, candles, feed: DailyFeed):
    """Compara OHLC por dia de fechamento dentro do intervalo sobreposto."""
    market = pd.DataFrame(
        [candle.prices for candle in candles],
        index=pd.DatetimeIndex([candle.date for candle in candles]),
        columns=list(OHLC),
    ).sort_index()
    first = legacy.index.min().date().isoformat()
    last = legacy.index.max().date().isoformat()
    market = market.loc[first:last]
    dates = legacy.index.intersection(market.index)
    feed_only = market.index.difference(legacy.index)
    # Restringe as lacunas à janela efetivamente coberta por ambas as fontes.
    in_scope = legacy.loc[market.index.min():market.index.max()] if not market.empty else legacy.iloc[:0]
    legacy_only = in_scope.index.difference(market.index)
    differences = (market.loc[dates] - legacy.loc[dates, list(OHLC)]) * 10_000
    absolute = differences.abs()
    return {
        "instrument": "EUR_USD",
        "source": feed.source,
        "price": "mid",
        "close_alignment": feed.close_alignment,
        "matched_dates": len(dates),
        "first_match": dates[0].date().isoformat() if len(dates) else None,
        "last_match": dates[-1].date().isoformat() if len(dates) else None,
        "legacy_only_dates": legacy_only.strftime("%Y-%m-%d").tolist(),
        f"{feed.name}_only_dates": feed_only.strftime("%Y-%m-%d").tolist(),
        "mean_absolute_difference_pips": absolute.mean().to_dict() if len(dates) else None,
        "max_absolute_difference_pips": absolute.max().to_dict() if len(dates) else None,
        "bars": [
            {"date": date.date().isoformat(), f"{feed.name}_minus_legacy_pips": row.to_dict()}
            for date, row in differences.iterrows()
        ],
    }
