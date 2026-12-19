from contextlib import closing, redirect_stdout
from datetime import date, datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch
from urllib.parse import parse_qs, urlsplit

import pandas as pd

from src.libellula.feeds.base import Candle, FeedUnavailable
from src.libellula.feeds.twelvedata import TwelveDataFeed, boundary
from src.libellula.shadow import connect, main, poll


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        # 00:01 on 6 October in Sydney, after the DST change.
        return cls(2025, 10, 5, 13, 1, tzinfo=timezone.utc).astimezone(tz)


def response_for(*dates):
    return json.dumps({
        "meta": {"symbol": "EUR/USD", "interval": "1day"},
        "values": [{
            "datetime": day, "open": "1.1", "high": "1.12", "low": "1.08", "close": "1.11",
        } for day in dates],
        "status": "ok",
    }).encode()


class TwelveDataShadowTest(unittest.TestCase):
    @patch("src.libellula.feeds.twelvedata.datetime", Clock)
    @patch("src.libellula.feeds.twelvedata.WINDOW_DAYS", 2)
    @patch("src.libellula.feeds.twelvedata.HTTPSConnection")
    def test_daily_windows_close_cutoff_and_resume(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [
            response_for("2025-10-03", "2025-10-02"),
            response_for("2025-10-04", "2025-10-05", "2025-10-06"),
            response_for("2025-10-04"),
        ]
        feed = TwelveDataFeed("test-secret")
        start = feed.initial_cursor(date(2025, 10, 2))
        candles = list(feed.closed_candles(start, include_first=True))
        self.assertEqual([candle.date for candle in candles], ["2025-10-02", "2025-10-03", "2025-10-04"])
        self.assertEqual(candles[-1].aligned_close, "2025-10-04T14:00:00+00:00")
        self.assertEqual(
            list(feed.closed_candles(candles[1].opened_at, include_first=False)), candles[2:],
        )
        self.assertEqual(list(feed.closed_candles(candles[-1].opened_at, include_first=False)), [])
        self.assertEqual(connection.call_args_list, [call("api.twelvedata.com", timeout=30)] * 2)
        calls = connection.return_value.request.call_args_list
        for request in calls:
            method, target = request.args
            path = urlsplit(target)
            params = parse_qs(path.query)
            self.assertEqual((method, path.path), ("GET", "/time_series"))
            self.assertEqual(params["symbol"], ["EUR/USD"])
            self.assertEqual(params["interval"], ["1day"])
            self.assertNotIn("test-secret", target)
            self.assertEqual(request.kwargs["headers"]["Authorization"], "apikey test-secret")
        resume_params = parse_qs(urlsplit(calls[-1].args[1]).query)
        self.assertEqual(resume_params["start_date"], ["2025-10-04"])
        self.assertEqual(resume_params["end_date"], ["2025-10-05"])

    @patch("src.libellula.feeds.twelvedata.datetime", Clock)
    @patch("src.libellula.feeds.twelvedata.HTTPSConnection")
    def test_rate_limit_in_successful_http_response(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"status":"error","code":429}'
        feed = TwelveDataFeed("fake")
        with self.assertRaises(FeedUnavailable):
            list(feed.closed_candles(feed.initial_cursor(date(2025, 10, 1)), include_first=True))

    def test_existing_oanda_db_cannot_be_reused_by_twelvedata(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                db.execute("INSERT INTO config VALUES ('inputs', 'same-assets')")
            with self.assertRaisesRegex(ValueError, "outro fornecedor"):
                connect(path, "same-assets", "twelvedata")
            with closing(connect(path, "same-assets", "oanda")):
                pass
            with self.assertRaisesRegex(ValueError, "outro fornecedor"):
                connect(path, "same-assets", "twelvedata")

    def test_cli_selects_provider_db_and_credential(self):
        with (
            patch.dict(os.environ, {"TWELVEDATA_API_KEY": "fake"}, clear=True),
            patch("src.libellula.shadow.connect") as connect_db,
            patch("src.libellula.shadow.load_agent"),
            patch("src.libellula.shadow.poll", return_value=['{"source":"twelvedata"}']) as poll,
            redirect_stdout(StringIO()) as stdout,
        ):
            main(["--provider", "twelvedata", "--once"])
        self.assertEqual(connect_db.call_args.args[0], Path(".libellula/twelvedata-shadow.sqlite3"))
        self.assertEqual(connect_db.call_args.args[2], "twelvedata")
        self.assertIsInstance(poll.call_args.args[1], TwelveDataFeed)
        self.assertEqual(json.loads(stdout.getvalue()), {"source": "twelvedata"})

    def test_weekend_bars_are_auditable_but_never_enter_model_input(self):
        saturday = date(2025, 10, 4)
        sunday = date(2025, 10, 5)
        monday = date(2025, 10, 6)
        tuesday = date(2025, 10, 7)
        weekend = [
            Candle(boundary(saturday).isoformat(), boundary(sunday).isoformat(), saturday.isoformat(),
                   {"Open": 1.10, "High": 1.50, "Low": 1.09, "Close": 1.40}),
            Candle(boundary(sunday).isoformat(), boundary(monday).isoformat(), sunday.isoformat(),
                   {"Open": 1.40, "High": 1.50, "Low": 1.39, "Close": 1.45}),
        ]
        next_bar = Candle(
            boundary(monday).isoformat(), boundary(tuesday).isoformat(), monday.isoformat(),
            {"Open": 1.10, "High": 1.13, "Low": 1.09, "Close": 1.11},
        )
        legacy = pd.DataFrame(
            [{"Close": 1.10, "Open": 1.10, "High": 1.12, "Low": 1.08, "Change %": 0.0}],
            index=pd.to_datetime(["2025-10-03"]),
        )
        feed = TwelveDataFeed("fake")
        agent = {"feature_columns": []}

        with TemporaryDirectory() as directory:
            path = Path(directory) / "shadow.sqlite3"
            with (
                closing(connect(path, "test", "twelvedata")) as db,
                patch.object(feed, "closed_candles", return_value=iter(weekend)),
                patch("src.libellula.shadow.calculate_stages") as calculate,
            ):
                self.assertEqual(poll(db, feed, legacy, agent, None), [])
                calculate.assert_not_called()
                self.assertEqual(
                    db.execute("SELECT count(*), count(shadow_record) FROM candles").fetchone(), (2, 0)
                )

            with (
                closing(connect(path, "test", "twelvedata")) as db,
                patch.object(feed, "closed_candles", return_value=iter([next_bar])) as fetch,
                patch("src.libellula.shadow.calculate_stages", return_value=(None, None)) as calculate,
                patch("src.libellula.shadow.replay", return_value=iter([
                    {"date": monday.isoformat(), "sacred_outputs": {"direction": 1}},
                ])),
            ):
                self.assertEqual(len(poll(db, feed, legacy, agent, None)), 1)
                fetch.assert_called_once_with(weekend[-1].opened_at, include_first=False)
                bars = calculate.call_args.args[0]
                self.assertEqual(bars.index.strftime("%Y-%m-%d").tolist(), ["2025-10-03", "2025-10-06"])
                self.assertEqual(bars.iloc[-1]["Change %"], 0.91)

            with redirect_stdout(StringIO()) as stdout:
                main(["--provider", "twelvedata", "--db", str(path), "--export", "candles"])
            self.assertEqual(
                [json.loads(line)["date"] for line in stdout.getvalue().splitlines()],
                ["2025-10-04", "2025-10-05", "2025-10-06"],
            )
            with redirect_stdout(StringIO()) as stdout:
                main(["--provider", "twelvedata", "--db", str(path), "--audit-calendar"])
            audit = json.loads(stdout.getvalue())
            self.assertEqual(audit["weekdays"], {"bars": 1, "sacred_outputs": 1})
            self.assertEqual(audit["weekends"], {"bars": 2, "sacred_outputs": 0})
            self.assertEqual(audit["weekend_dates"], ["2025-10-04", "2025-10-05"])
            self.assertEqual(audit["weekend_output_dates"], [])
