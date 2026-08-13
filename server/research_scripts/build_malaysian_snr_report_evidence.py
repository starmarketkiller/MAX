#!/usr/bin/env python3
"""Materializza lo snapshot SQL usato dal report Malaysian SNR."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "server/data_cache/malaysian_snr_potential_audit_v1.json"
OUTPUT = ROOT / "docs/testing/malaysian_snr_audit/report_evidence.sqlite"

LABELS = {
    "current_site_close_extreme": ("Proxy sito: estremi 20 chiusure", "Comparator"),
    "classic_av_first_wick": ("A/V close-open: primo wick", "Classic A/V"),
    "classic_av_wick_up_to_3": ("A/V close-open: wick 1-3", "Classic A/V"),
    "gap_impulse_first_wick": ("GAP impulso: primo wick", "GAP momentum"),
    "gap_impulse_first_wick_storyline": ("GAP impulso + storyline", "GAP momentum"),
    "gap_impulse_engulf_retest": ("GAP impulso + engulfing", "GAP momentum"),
    "gap_impulse_flip_first_wick": ("GAP impulso flip: primo wick", "GAP momentum"),
}

BLOCKERS = [
    (1, "Estremi di 12 chiusure H4", "Perde le linee close-open all'origine dell'impulso", "Fedelta'"),
    (2, "Rigetto sul D1", "Comprime l'esecuzione che la fonte raffina su H1/M15", "Frequenza"),
    (3, "Touch entro +/-0,4 ATR H4", "Scarta sweep profondi e reclaim", "Fedelta'"),
    (4, "EMA200 sullo stesso TF", "Aggiunge un gate estraneo alla storyline fonte", "Filtro"),
    (5, "Score 68-77 vs floor 80", "Richiede bonus esterni anche a un setup valido", "Router"),
    (6, "NXR disabilitato", "Il percorso close-open con reazione M15 non concorre", "Configurazione"),
    (7, "NXR solo M15/H1", "Manca comunque la storyline Weekly/Daily/H4", "Architettura"),
    (8, "Proxy sito a 20 estremi", "Backtesta una terza strategia non confrontabile", "Parita'"),
]


def build() -> dict[str, int]:
    payload = json.loads(AUDIT.read_text(encoding="utf-8"))
    temp = Path(str(OUTPUT) + ".tmp")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if temp.exists():
        temp.unlink()
    db = sqlite3.connect(temp)
    try:
        db.executescript("""
        CREATE TABLE variant_metrics (
          variant TEXT PRIMARY KEY, family TEXT NOT NULL, trades INTEGER NOT NULL,
          profit_factor REAL NOT NULL, expectancy_r REAL NOT NULL,
          return_pct REAL NOT NULL, max_dd_pct REAL NOT NULL
        );
        CREATE TABLE report_summary (
          gap_pf REAL, gap_trades INTEGER, site_pf REAL, site_trades INTEGER,
          train_winners INTEGER, source_variants INTEGER
        );
        CREATE TABLE contract_blockers (
          sort_order INTEGER PRIMARY KEY, blocker TEXT, effect TEXT, classification TEXT
        );
        CREATE TABLE data_quality (
          sort_order INTEGER PRIMARY KEY, metric TEXT, value TEXT, interpretation TEXT
        );
        CREATE TABLE audit_scope (
          bars INTEGER, first_bar TEXT, last_bar TEXT, coverage_days REAL,
          train_bars INTEGER, train_first TEXT, train_last TEXT,
          risk_pct REAL, start_equity_eur REAL, timeframe TEXT, verdict TEXT
        );
        CREATE TABLE limitations (
          sort_order INTEGER PRIMARY KEY, limitation TEXT
        );
        """)
        variants = []
        by_name = {}
        for row in payload["signal_train"]:
            label, family = LABELS[row["name"]]
            m = row["metrics"]
            item = (label, family, m["trades"], m["profit_factor"],
                    m["expectancy_r"], m["return_pct"], m["max_dd_pct"])
            variants.append(item)
            by_name[row["name"]] = m
        db.executemany("INSERT INTO variant_metrics VALUES (?,?,?,?,?,?,?)", variants)

        gap = by_name["gap_impulse_first_wick"]
        site = by_name["current_site_close_extreme"]
        source_variants = sum(1 for name in by_name if name != "current_site_close_extreme")
        db.execute("INSERT INTO report_summary VALUES (?,?,?,?,?,?)", (
            gap["profit_factor"], gap["trades"], site["profit_factor"],
            site["trades"], int(payload["selected_signal_on_train_only"] is not None),
            source_variants,
        ))
        db.executemany("INSERT INTO contract_blockers VALUES (?,?,?,?)", BLOCKERS)

        q = payload["dataset"]["quality"]
        train = payload["dataset"]["windows"]["train"]
        quality_rows = [
            (1, "Barre H4", f'{q["bars"]:,}'.replace(",", "."),
             "Sufficienti per diagnosi preliminare, non per un MTF lungo"),
            (2, "Copertura", f'{q["first_bar"]}-{q["last_bar"]}',
             f'{q["coverage_days"]} giorni, regime-concentrata'),
            (3, "TRAIN", f'{train["bars"]:,} barre'.replace(",", "."),
             "60% iniziale; selection-only"),
            (4, "Timestamp duplicati", str(q["duplicate_timestamps"]),
             "Nessun duplicato rilevato"),
            (5, "OHLC invalidi", str(q["invalid_ohlc_rows"]),
             "Nessuna riga con high/low incoerenti"),
            (6, "Range zero", str(q["zero_range_rows"]), "Nessuna candela piatta"),
            (7, "Gap calendario massimo", f'{q["largest_calendar_gap_hours"]:g} ore',
             "Compatibile con weekend/chiusure, non gap intraday"),
            (8, "Storico M15 lungo", "Assente",
             "Blocco decisionale per il contratto esatto"),
        ]
        db.executemany("INSERT INTO data_quality VALUES (?,?,?,?)", quality_rows)
        db.execute("INSERT INTO audit_scope VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            q["bars"], q["first_bar"], q["last_bar"], q["coverage_days"],
            train["bars"], train["first_bar"], train["last_bar"],
            payload["base_risk_pct"], payload["start_equity_eur"],
            payload["timeframe"], payload["verdict"],
        ))
        db.executemany(
            "INSERT INTO limitations VALUES (?,?)",
            [(i + 1, text) for i, text in enumerate(payload["data_limitations"])],
        )
        db.commit()
        counts = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("variant_metrics", "report_summary", "contract_blockers",
                          "data_quality", "audit_scope", "limitations")
        }
    finally:
        db.close()
    os.replace(temp, OUTPUT)
    return counts


if __name__ == "__main__":
    print(json.dumps(build(), sort_keys=True))
