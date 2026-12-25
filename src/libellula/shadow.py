"""Acompanha barras diárias fechadas e registra decisões em sombra."""

import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

import pandas as pd

from .feeds.base import Candle, DailyFeed, FeedUnavailable, compare_bars
from .feeds.oanda import PracticeFeed
from .feeds.twelvedata import TwelveDataFeed
from .replay import DEFAULT_CHECKPOINT, DEFAULT_CSV, DEFAULT_TFT, calculate_stages, load_bars, replay
from .rl_policy import load_agent
from .shadow_audit import audit_calendar
from .run_history import stage


PROVIDERS = {
    "oanda": (PracticeFeed, "OANDA_PRACTICE_TOKEN", 60),
    "twelvedata": (TwelveDataFeed, "TWELVEDATA_API_KEY", 300),
}


def check_provider(db, provider):
    saved = db.execute("SELECT value FROM config WHERE key = 'provider'").fetchone()
    legacy = db.execute("SELECT 1 FROM config WHERE key = 'inputs'").fetchone()
    if (saved and saved[0] != provider) or (not saved and legacy and provider != "oanda"):
        raise ValueError("O banco SQLite pertence a outro fornecedor.")


def connect(path, fingerprint, provider):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS candles (
                    opened_at TEXT PRIMARY KEY,
                    candle TEXT NOT NULL,
                    shadow_record TEXT
                )
            """)
            check_provider(db, provider)
            db.execute("INSERT OR IGNORE INTO config VALUES ('provider', ?)", (provider,))
            db.execute("INSERT OR IGNORE INTO config VALUES ('inputs', ?)", (fingerprint,))
            saved, = db.execute("SELECT value FROM config WHERE key = 'inputs'").fetchone()
            if saved != fingerprint:
                raise ValueError("Os insumos mudaram. Use outro banco para iniciar uma nova simulação.")
    except BaseException:
        db.close()
        raise
    return db


def poll(db, feed: DailyFeed, legacy, agent, tft_path, *, bundle=None, model_revision=None):
    cursor, = db.execute("SELECT max(opened_at) FROM candles").fetchone()
    first_day = legacy.index.min().date()
    stage("Consulta de cotações")
    incoming = list(feed.closed_candles(cursor or feed.initial_cursor(first_day), include_first=cursor is None))
    if not incoming:
        stage("Nenhuma barra nova")
        return []

    # O lock faz a retomada e a publicação atômicas, inclusive com dois workers.
    with db:
        db.execute("BEGIN IMMEDIATE")
        saved = [
            Candle(**json.loads(payload))
            for payload, in db.execute("SELECT candle FROM candles ORDER BY opened_at")
        ]
        last_opened = saved[-1].opened_at if saved else ""
        fresh = [candle for candle in incoming if candle.opened_at > last_opened]
        if not fresh:
            stage("Nenhuma barra nova")
            return []

        last_legacy = legacy.index.max().date().isoformat()
        fresh_dates = {candle.date for candle in fresh}
        live = [
            candle for candle in saved + fresh
            if candle.date > last_legacy
            and (feed.name != "twelvedata" or date.fromisoformat(candle.date).weekday() < 5)
        ]
        new_dates = {candle.date for candle in live} & fresh_dates
        records = {}
        if new_dates:
            prices = pd.DataFrame(
                [candle.prices for candle in live],
                index=pd.DatetimeIndex([candle.date for candle in live], name=legacy.index.name),
            ).reindex(columns=legacy.columns)
            if prices.index.has_duplicates:
                raise ValueError("Mais de uma barra para a mesma sessão diária.")
            bars = pd.concat([legacy, prices]).sort_index()
            change = bars["Close"].pct_change(fill_method=None).mul(100).round(2)
            bars.loc[prices.index, "Change %"] = change.loc[prices.index]
            stage("Indicadores e previsão TFT")
            features, stages = calculate_stages(bars, tft_path, agent["feature_columns"], bundle=bundle)
            stage("Simulação e gestão de banca RL")
            records = {
                record["date"]: record
                for record in replay(bars, features, agent, stages=stages)
                if record["date"] in new_dates
            }

        stage("Gravação das barras no SQLite")
        output = []
        for candle in fresh:
            record = records.get(candle.date)
            record_json = None
            if record is not None:
                record.update(mode="shadow", source=feed.source, candle=asdict(candle))
                if model_revision is not None:
                    record["model_revision"] = model_revision
                record_json = json.dumps(record, allow_nan=False)
                output.append(record_json)
            db.execute(
                "INSERT INTO candles VALUES (?, ?, ?)",
                (candle.opened_at, json.dumps(asdict(candle), allow_nan=False), record_json),
            )
        if not saved:
            report = compare_bars(legacy, fresh, feed)
            db.execute(
                "INSERT INTO config VALUES ('comparison', ?)", (json.dumps(report, allow_nan=False),)
            )
    stage(f"Gravadas {len(fresh)} barras · {len(output)} registros de simulação")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--tft", type=Path)
    parser.add_argument("--hub-v1", action="store_true", help="Usa a revisão fixada dos modelos no Hugging Face.")
    parser.add_argument("--provider", choices=PROVIDERS, default="oanda")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--poll-seconds", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Executa uma consulta e sai.")
    mode.add_argument("--compare-only", action="store_true", help="Emite a comparação em JSON.")
    mode.add_argument("--export", choices=("decisions", "comparison", "candles"), help="Lê os registros do SQLite.")
    mode.add_argument("--audit-calendar", action="store_true", help="Audita barras e outputs por dia da semana.")
    args = parser.parse_args(argv)
    if args.poll_seconds is not None and args.poll_seconds <= 0:
        parser.error("--poll-seconds deve ser positivo.")
    if args.hub_v1 and (args.tft is not None or args.checkpoint is not None):
        parser.error("--hub-v1 é incompatível com --tft e --checkpoint.")
    feed_class, credential_name, default_interval = PROVIDERS[args.provider]
    interval = args.poll_seconds or default_interval
    suffix = "-hub-v1" if args.hub_v1 else ""
    db_path = args.db or Path(f".libellula/{args.provider}-shadow{suffix}.sqlite3")

    try:
        if args.export or args.audit_calendar:
            with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                check_provider(db, args.provider)
                if args.audit_calendar:
                    print(json.dumps(audit_calendar(db, args.provider), indent=2))
                    return
                queries = {
                    "comparison": "SELECT value FROM config WHERE key = 'comparison'",
                    "decisions": "SELECT shadow_record FROM candles WHERE shadow_record IS NOT NULL ORDER BY opened_at",
                    "candles": "SELECT candle FROM candles ORDER BY opened_at",
                }
                for payload, in db.execute(queries[args.export]):
                    print(payload)
            return

        token = os.environ.get(credential_name, "").strip()
        if not token:
            raise ValueError(f"Defina {credential_name} para acessar o fornecedor {args.provider}.")
        feed = feed_class(token)
        stage("Leitura do histórico de preços")
        legacy = load_bars(args.csv, include_change=True)
        if args.compare_only:
            start = feed.initial_cursor(legacy.index.min().date())
            candles = list(feed.closed_candles(start, include_first=True))
            print(json.dumps(compare_bars(legacy, candles, feed), indent=2, allow_nan=False))
            return

        import torch

        torch.set_num_threads(min(4, torch.get_num_threads()))
        bundle = None
        model_revision = None
        tft_path = args.tft or DEFAULT_TFT
        checkpoint = args.checkpoint or DEFAULT_CHECKPOINT
        if args.hub_v1:
            from .hub_bundle import REVISION, download_bundle

            bundle = download_bundle(db_path.parent / "hf-cache")
            tft_path, checkpoint = bundle.tft_checkpoint, bundle.rl_checkpoint
            model_revision = REVISION
        hashes = [sha256(path.read_bytes()).hexdigest() for path in (args.csv, tft_path, checkpoint)]
        fingerprint = json.dumps([*hashes, model_revision] if bundle else hashes)
        stage("Carregamento do agente RL")
        agent = load_agent(checkpoint)
        if bundle and bundle.feature_columns != agent["feature_columns"]:
            raise ValueError("As colunas de RL divergem do manifesto do pacote.")
        stage("Abertura e validação do SQLite")
        with closing(connect(db_path, fingerprint, args.provider)) as db:
            while True:
                try:
                    for record in poll(
                        db, feed, legacy, agent, tft_path, bundle=bundle, model_revision=model_revision,
                    ):
                        print(record, flush=True)
                except FeedUnavailable as error:
                    if args.once:
                        raise
                    print(error, file=sys.stderr, flush=True)
                if args.once:
                    return
                time.sleep(interval)
    except KeyboardInterrupt:
        if args.once:
            raise
        return
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Falha no modo sombra: {error}\n")


if __name__ == "__main__":
    main()
