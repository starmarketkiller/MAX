#!/usr/bin/env python3
"""
04/08 (11-12) - "abbiamo bisogno di una finestra piu' ampia" / "scarica
piu' storico possibile": scarica storico tick XAUUSD via Dukascopy
(gratuito, senza API key) e lo aggrega a candele M15 - la risoluzione
piu' fine che serve al motore, da cui si ricampiona H1/H4/M30 (stesso
schema di _resample_4h in backtest.py). Yahoo limita H1/H4 a ~1.74 anni
osservati.

Punta a 10 anni (2016-01-01 -> oggi, stessa profondita' di Yahoo su
D1/W1) per coprire piu' regimi di mercato reali (COVID, ciclo rialzi
tassi 2022, ecc.) - non solo "piu' dati", dati che attraversano regimi
diversi, l'unico modo per sapere se un edge e' reale o un artefatto del
singolo periodo (vedi lezioni #10/#18 sul confondimento di regime).

Verificato (04/08): non esiste un muro netto per anno - 2010/2015/2020
hanno risposto, 2018/2021/2023 hanno avuto errori 503/timeout
transitori sulla stessa ora testata. Non e' un limite dei dati, e' rete
instabile via il proxy di questo ambiente - per questo il fetch procede
giorno per giorno con cache persistente e tollera ore/giorni persi
(dukascopy_fetch.fetch_day_ticks logga e continua, non solleva piu').

A differenza della versione precedente (chiamava fetch_range_ohlc in un
colpo solo, senza risultati fino alla fine), qui il loop e' manuale e
scrive uno snapshot incrementale ogni SNAPSHOT_EVERY giorni - un fetch
di questa durata (stimate 15-20+ ore per 10 anni) puo' essere letto o
interrotto in qualunque momento senza perdere il lavoro fatto finora.

Ogni giorno scaricato resta anche in cache locale separata su disco
(server/data_cache/dukascopy/XAUUSD/*.json) - un rilancio riprende da
dove era arrivato, non ri-scarica nulla.

Esegui dalla root del repo (pensato per girare in background per ore):
python3 server/research_scripts/fetch_dukascopy_history.py
"""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import dukascopy_fetch as dk

SYMBOL = "XAUUSD"
DEFAULT_YEARS = 3
TF_MINUTES = 15
SNAPSHOT_EVERY = 20   # giorni fra uno snapshot incrementale e il successivo
OUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data_cache", "dukascopy_xauusd_m15.json")
PROGRESS_PATH = os.path.join(os.path.dirname(__file__), "..", "data_cache", "dukascopy_fetch_progress.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", type=int, default=DEFAULT_YEARS)
    parser.add_argument("--end", help="data finale YYYY-MM-DD, default oggi UTC")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    end = (datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
           if args.end else datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))
    start = end - timedelta(days=365 * args.years)
    t0 = time.time()
    n_days = (end - start).days + 1
    print(f"[fetch] {SYMBOL} {start.date()} -> {end.date()} ({n_days} giorni), "
          f"TF={TF_MINUTES}m, snapshot ogni {SNAPSHOT_EVERY} giorni", flush=True)

    all_ohlc = []
    day = start
    i = days_with_data = 0
    if os.path.exists(PROGRESS_PATH) and os.path.exists(OUT_PATH):
        try:
            progress = json.load(open(PROGRESS_PATH, encoding="utf-8"))
            if progress.get("start_date") == str(start.date()) and progress.get("end_date") == str(end.date()):
                all_ohlc = json.load(open(OUT_PATH, encoding="utf-8"))
                day = datetime.strptime(progress["last_day_done"], "%Y-%m-%d").replace(
                    tzinfo=timezone.utc) + timedelta(days=1)
                i = progress["days_done"]
                days_with_data = progress["days_with_data"]
                print(f"[fetch] ripresa dal checkpoint {day.date()}, {len(all_ohlc)} candele", flush=True)
        except (OSError, ValueError, KeyError, TypeError):
            all_ohlc, day, i, days_with_data = [], start, 0, 0
    while day <= end:
        i += 1
        try:
            ticks = (dk.fetch_day_ticks(SYMBOL, day, max_workers=args.workers)
                     if day.weekday() < 5 else [])
            if ticks:
                days_with_data += 1
                all_ohlc.extend(dk.ticks_to_ohlc(ticks, TF_MINUTES))
        except Exception as e:
            print(f"[fetch] STOP fail-closed {day.date()}: {str(e)[:140]}", flush=True)
            raise
        if i % SNAPSHOT_EVERY == 0 or day >= end:
            encoded = json.dumps(all_ohlc, sort_keys=True, separators=(",", ":")).encode("utf-8")
            with open(OUT_PATH, "w", encoding="utf-8") as f:
                json.dump(all_ohlc, f)
            with open(PROGRESS_PATH, "w", encoding="utf-8") as f:
                json.dump({
                    "start_date": str(start.date()), "end_date": str(end.date()),
                    "last_day_done": day.strftime("%Y-%m-%d"),
                    "days_done": i, "days_total": n_days,
                    "days_with_data": days_with_data,
                    "m15_candles_so_far": len(all_ohlc),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                    "elapsed_s": round(time.time() - t0),
                }, f, indent=2)
            print(f"[fetch] {i}/{n_days} giorni ({day.date()}), {days_with_data} con dati, "
                  f"{len(all_ohlc)} candele M15 finora, {time.time()-t0:.0f}s trascorsi", flush=True)
        day += timedelta(days=1)

    print(f"[fetch] completato: {len(all_ohlc)} candele M15 su {days_with_data} giorni con dati "
          f"({time.time()-t0:.0f}s totali)", flush=True)


if __name__ == "__main__":
    main()
