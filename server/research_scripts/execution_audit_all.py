#!/usr/bin/env python3
"""
04/08 (17) - Estende execution_audit.py a TUTTE le strategie del motore
(non solo il pilota TURTLE_SOUP), su richiesta esplicita dell'utente
("Estendiamo"). Stesso metodo, stessa disciplina - un audit per
strategia x timeframe, salvato su file JSON per non perdere il lavoro se
il run viene interrotto.

Esegui dalla root del repo: python3 server/research_scripts/execution_audit_all.py
"""
import json
import os
import sys
import time
from collections import Counter

sys.path.insert(0, "server")
sys.path.insert(0, "server/research_scripts")
import backtest as bt
from execution_audit import execution_audit

TFS = ["4h", "1h", "1d", "1wk"]
OUT_PATH = "server/data_cache/execution_audit_all.json"


def _json_safe(r):
    out = dict(r)
    out["reasons"] = dict(r["reasons"])
    out["fresh_reasons"] = dict(r.get("fresh_reasons", {}))
    out["entry_quality_dist"] = {str(k): v for k, v in r["entry_quality_dist"].items()}
    out.pop("entries", None)   # dettaglio per-trade non serve nel riepilogo, tenerlo gonfierebbe il file
    return out


def summarize(results, min_signals=15):
    """Riepilogo derivato dai conteggi univoci, salvabile con l'artefatto."""
    rows = []
    for strategy, by_tf in results.items():
        for tf, result in by_tf.items():
            if "error" in result:
                continue
            signals = result.get("fresh_theoretical_signals", 0)
            if signals >= min_signals:
                rows.append({
                    "strategy": strategy,
                    "tf": tf,
                    "signals": signals,
                    "opened": result.get("fresh_trades_opened", 0),
                    "opportunity_loss_pct": result.get("fresh_opportunity_loss_pct", 0.0),
                })
    losses = sorted(row["opportunity_loss_pct"] for row in rows)
    median = 0.0
    if losses:
        mid = len(losses) // 2
        median = losses[mid] if len(losses) % 2 else round((losses[mid - 1] + losses[mid]) / 2, 1)
    return {
        "eligible_combinations": len(rows),
        "median_opportunity_loss_pct": median,
        "at_least_20_pct": sum(v >= 20 for v in losses),
        "at_least_30_pct": sum(v >= 30 for v in losses),
        "at_least_40_pct": sum(v >= 40 for v in losses),
        "rows": rows,
    }


def main():
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    strategies = sorted(bt.STRATEGIES.keys())
    results = {}
    if os.path.exists(OUT_PATH):
        try:
            previous = json.load(open(OUT_PATH, encoding="utf-8"))
            results = previous.get("results", previous)
        except (OSError, ValueError, TypeError):
            results = {}
    t0 = time.time()
    for si, strat in enumerate(strategies, 1):
        if strat in results and all(tf in results[strat] for tf in TFS):
            print(f"[{si}/{len(strategies)}] {strat} gia' presente, salto", flush=True)
            continue
        results[strat] = {}
        for tf in TFS:
            try:
                r = execution_audit(strat, tf)
                results[strat][tf] = _json_safe(r)
            except Exception as e:
                results[strat][tf] = {"error": str(e)[:200]}
        artifact = {"schema_version": 2, "results": results, "summary": summarize(results)}
        with open(OUT_PATH, "w") as f:
            json.dump(artifact, f, indent=2)
        print(f"[{si}/{len(strategies)}] {strat} fatto ({time.time()-t0:.0f}s)", flush=True)
    print(f"Completato in {time.time()-t0:.0f}s, scritto {OUT_PATH}", flush=True)


if __name__ == "__main__":
    main()
