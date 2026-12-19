from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pandas as pd

from src.libellula.feeds.base import compare_bars
from src.libellula.feeds.oanda import PracticeFeed, parse_candle
from src.libellula.shadow import connect, poll


def api_candle(opened, *, complete=True):
    return {
        "time": opened,
        "complete": complete,
        "mid": {"o": "1.1000", "h": "1.1200", "l": "1.0800", "c": "1.1100"},
    }


class OandaShadowTest(unittest.TestCase):
    @patch("src.libellula.feeds.oanda.PAGE_SIZE", 2)
    @patch("src.libellula.feeds.oanda.HTTPSConnection")
    def test_practice_requests_and_closed_bar_pagination(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        pages = [
            [
                api_candle("2025-03-06T22:00:00.000000000Z"),
                api_candle("2025-03-09T21:00:00.000000000Z"),
            ],
            [api_candle("2025-03-10T21:00:00.000000000Z", complete=False)],
        ]
        response.read.side_effect = [
            json.dumps({"instrument": "EUR_USD", "granularity": "D", "candles": items}).encode()
            for items in pages
        ]
        candles = list(PracticeFeed("fake").closed_candles(
            datetime(2025, 3, 6, tzinfo=timezone.utc).isoformat(), include_first=True,
        ))
        connection.assert_called_once_with("api-fxpractice.oanda.com", timeout=30)
        self.assertEqual([c.date for c in candles], ["2025-03-07", "2025-03-10"])
        self.assertEqual(candles[1].aligned_close, "2025-03-10T21:00:00+00:00")
        calls = connection.return_value.request.call_args_list
        for call in calls:
            method, target = call.args
            self.assertEqual(method, "GET")
            self.assertEqual(urlsplit(target).path, "/v3/instruments/EUR_USD/candles")
            params = parse_qs(urlsplit(target).query)
            self.assertEqual(params["price"], ["M"])
            self.assertEqual(params["dailyAlignment"], ["17"])
        params = parse_qs(urlsplit(calls[-1].args[1]).query)
        self.assertEqual(params["from"], [candles[-1].opened_at])
        self.assertEqual(params["includeFirst"], ["false"])

    def test_restart_and_failed_processing_do_not_duplicate_or_advance(self):
        candles = [
            parse_candle(api_candle("2025-03-06T22:00:00Z")),
            parse_candle(api_candle("2025-03-09T21:00:00Z")),
        ]
        legacy = pd.DataFrame(
            [{"Close": 1.10, "Open": 1.10, "High": 1.12, "Low": 1.08, "Change %": 0.0}],
            index=pd.to_datetime(["2025-03-07"]),
        )
        comparison = compare_bars(legacy, candles, PracticeFeed("fake"))
        self.assertEqual(comparison["matched_dates"], 1)
        self.assertAlmostEqual(comparison["mean_absolute_difference_pips"]["Close"], 100)
        agent = {"feature_columns": []}

        class Feed(PracticeFeed):
            def closed_candles(self, start, *, include_first):
                return iter(candles if include_first else [c for c in candles if c.opened_at > start])

        with TemporaryDirectory() as temp:
            path = Path(temp) / "shadow.sqlite3"
            with closing(connect(path, "test", "oanda")) as db:
                with patch("src.libellula.shadow.calculate_stages", side_effect=ValueError("test")):
                    with self.assertRaisesRegex(ValueError, "test"):
                        poll(db, Feed("fake"), legacy, agent, None)
                self.assertEqual(db.execute("SELECT count(*) FROM candles").fetchone(), (0,))

                with (
                    patch("src.libellula.shadow.calculate_stages", return_value=(None, None)) as calculate,
                    patch("src.libellula.shadow.replay", return_value=iter([{"date": "2025-03-10"}])),
                ):
                    records = poll(db, Feed("fake"), legacy, agent, None)
                    bars = calculate.call_args.args[0]
                    self.assertAlmostEqual(bars.iloc[-1]["Change %"], 0.91)
                self.assertEqual(len(records), 1)
                self.assertEqual(json.loads(records[0])["mode"], "shadow")

            with closing(connect(path, "test", "oanda")) as restarted:
                self.assertEqual(poll(restarted, Feed("fake"), legacy, agent, None), [])
                self.assertEqual(
                    restarted.execute("SELECT count(shadow_record) FROM candles").fetchone(), (1,)
                )
