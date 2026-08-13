#!/usr/bin/env python3
"""
NEXUS — motore di backtest reale (pure Python, nessuna dipendenza extra).

- Scarica OHLC storici REALI (Stooq, daily) con fallback sintetico se la rete
  non è disponibile (flag `data_source`).
- Implementa strategie REALI in Python (re-implementazioni standard dei nomi
  usati dall'EA — non copia 1:1 del MQL5 proprietario).
- Esegue un backtest event-driven con SL/TP basati su ATR e sizing a rischio %,
  e calcola metriche reali (net P&L, profit factor, win rate, max DD, Sharpe,
  expectancy, equity curve, lista trade).

NB: dati daily. L'intraday (M15) richiede un feed dati a pagamento; il motore
accetta il parametro `timeframe` ma lavora sui dati disponibili.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import time
import urllib.request
from collections import Counter
from typing import Optional
from datetime import datetime, timedelta, timezone
from strategy_registry import LIVE_STRATEGY_IDS, require_strategies

# ----------------------------------------------------------------------------- #
# Dati storici
# ----------------------------------------------------------------------------- #
_CACHE: dict = {}          # ticker -> (timestamp, candles)
_CACHE_TTL = 3600

# Profili di costo XAUUSD (31/07) - VERIFICATI via ricerca web, non stimati:
# "1 pip su gold = $0.10, spread retail standard tipico 20-50 pip ($2-5),
# ECN 15-25 pip ($1.5-2.5) + commissione $4-8/lotto round-trip" (fonti:
# DailyForex, ForexSpreadCompare, Tradingpedia - confrontate il 31/07/2026).
# "none" = comportamento di sempre (nessun costo, invariato). Gli altri due
# vanno passati esplicitamente a run_backtest/optimize via **COST_PRESETS[x]
# - MAI applicati di default, per non cambiare risultati gia' salvati altrove
# senza che sia una scelta esplicita di chi chiama.
#
# Nota onesta sulla commissione ECN ($4-8/lotto round-trip): NON e' inclusa
# come commission_r qui. commission_r e' un costo FISSO in R, ma una
# commissione per lotto va convertita in R dividendo per risk_dist (identico
# a come si fa per spread_price) - varia da trade a trade in base alla
# distanza dello stop, non e' una costante. Approssimarla con un numero
# fisso avrebbe richiesto un valore inventato, non derivato. Il preset "ecn"
# qui sotto quindi SOTTOSTIMA il costo reale di un conto ECN di quella parte
# di commissione - i risultati con questo preset sono un limite superiore
# ottimistico, non il costo ECN vero e proprio.
COST_PRESETS = {
    "none": {"spread_price": 0.0, "commission_r": 0.0, "slippage_price": 0.0},
    "retail_standard": {"spread_price": 2.50, "commission_r": 0.0, "slippage_price": 0.50},
    "ecn": {"spread_price": 0.90, "commission_r": 0.0, "slippage_price": 0.15},
    # 04/08 - "stress": costi aumentati per il gate Fase 4 (NQROS v3.1) -
    # spread al limite superiore del range retail gia' verificato ($2-5,
    # non un valore inventato) + slippage raddoppiato rispetto a
    # retail_standard, per simulare esecuzione peggiore (news/bassa
    # liquidita') senza uscire dal range reale osservato.
    "stress": {"spread_price": 4.00, "commission_r": 0.0, "slippage_price": 1.00},
}


STOOQ_MAP = {
    "EURUSD": "eurusd", "GBPUSD": "gbpusd", "USDJPY": "usdjpy", "USDCHF": "usdchf",
    "AUDUSD": "audusd", "USDCAD": "usdcad", "NZDUSD": "nzdusd", "XAUUSD": "xauusd",
    "BTCUSD": "btcusd", "ETHUSD": "ethusd", "US30": "^dji", "NAS100": "^ndq",
    "SPX500": "^spx", "GER40": "^dax",
}


def _fetch_stooq(symbol: str, bars: int) -> Optional[list]:
    ticker = STOOQ_MAP.get(symbol.upper())
    if not ticker:
        return None
    url = f"https://stooq.com/q/d/l/?s={ticker}&i=d"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 NEXUS"})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read().decode("utf-8", "replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        candles = []
        for row in rows:
            try:
                candles.append({
                    "time": row["Date"], "open": float(row["Open"]),
                    "high": float(row["High"]), "low": float(row["Low"]),
                    "close": float(row["Close"]),
                })
            except (ValueError, KeyError):
                continue
        return candles[-bars:] if len(candles) > bars else candles or None
    except Exception:
        return None


def _synthetic(symbol: str, bars: int) -> list:
    """Serie deterministica con momentum/trend persistenti (fallback se no rete)."""
    base = {"XAUUSD": 2300.0, "BTCUSD": 65000.0, "US30": 39000.0,
            "NAS100": 18000.0}.get(symbol.upper(), 1.10)
    vol = base * 0.008
    candles, price, mom = [], base, 0.0
    rng = sum(ord(c) for c in symbol) + 1

    def rnd():
        nonlocal rng
        rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
        return rng / 0x7FFFFFFF - 0.5

    for i in range(bars):
        mom = mom * 0.93 + rnd() * vol * 0.55     # momentum → trend con pullback
        shock = rnd() * vol
        o = price
        c = max(price + mom + shock, base * 0.1)
        h = max(o, c) + abs(shock) * 0.7
        low = min(o, c) - abs(shock) * 0.7
        candles.append({"time": f"d{i}", "open": round(o, 5), "high": round(h, 5),
                        "low": round(low, 5), "close": round(c, 5)})
        price = c
    return candles


def get_ohlc(symbol: str, bars: int = 800):
    """Ritorna (candles, data_source)."""
    key = symbol.upper()
    now = time.time()
    if key in _CACHE and now - _CACHE[key][0] < _CACHE_TTL:
        return _CACHE[key][1], "stooq-cache"
    candles = _fetch_stooq(symbol, bars)
    src = "stooq"
    if not candles or len(candles) < 60:
        candles = _synthetic(symbol, bars)
        src = "synthetic"
    else:
        _CACHE[key] = (now, candles)
    return candles, src


# Mappa timeframe UI -> (intervallo Yahoo, range). 4h non è nativo: prendo 1h
# e ricampiono ×4. Gli intraday Yahoo hanno limiti di range (60g per <1h).
_YF_INTERVAL = {
    "1d": ("1d", "10y"), "1wk": ("1wk", "10y"),
    "4h": ("1h", "2y"),  "1h": ("1h", "2y"),
    "30m": ("30m", "60d"), "15m": ("15m", "60d"), "5m": ("5m", "60d"),
}
_REAL_BARS_CAP = 2500  # tieni le ultime N barre (equilibrio realismo/velocità)


def _resample_4h(candles):
    out = []
    n = len(candles) - (len(candles) % 4)
    for i in range(0, n, 4):
        g = candles[i:i + 4]
        out.append({
            "time": g[0]["time"], "open": g[0]["open"],
            "high": max(x["high"] for x in g), "low": min(x["low"] for x in g),
            "close": g[-1]["close"],
        })
    return out


_REAL_CACHE: dict = {}   # (symbol, interval) -> (ts, candles, src)
_SNAPSHOT_DIR = os.path.join(os.path.dirname(__file__), "data_cache", "ohlc_snapshots")
_DUKASCOPY_M15_PATH = os.path.join(
    os.path.dirname(__file__), "data_cache", "dukascopy_xauusd_m15.json")
_DUKASCOPY_CACHE = {}
_CSV_CACHE = {}
_RESAMPLE_CACHE = {}
_PREP_CACHE = {}
_PREP_CACHE_MAX = 24


def _snapshot_path(symbol, interval):
    safe = f"{symbol.upper()}_{interval}".replace("/", "_").replace("\\", "_")
    return os.path.join(_SNAPSHOT_DIR, safe + ".json")


def _load_snapshot(symbol, interval):
    path = _snapshot_path(symbol, interval)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        candles = payload.get("candles", [])
        if len(candles) < 60:
            return None
        return candles, f"snapshot:{payload.get('sha256', 'unknown')[:12]}"
    except (OSError, ValueError, TypeError):
        return None


def _save_snapshot(symbol, interval, candles):
    os.makedirs(_SNAPSHOT_DIR, exist_ok=True)
    encoded = json.dumps(candles, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = {
        "schema_version": 1, "symbol": symbol.upper(), "timeframe": interval,
        "sha256": hashlib.sha256(encoded).hexdigest(), "candles": candles,
    }
    path = _snapshot_path(symbol, interval)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    os.replace(tmp_path, path)
    return f"snapshot:{payload['sha256'][:12]}"


def _resample_minutes(candles, minutes):
    if minutes == 15:
        return list(candles)
    if minutes < 15 or minutes % 15:
        raise ValueError(f"timeframe Dukascopy non supportato: {minutes} minuti")
    buckets = {}
    bucket_seconds = minutes * 60
    for candle in candles:
        dt = datetime.fromisoformat(str(candle["time"]).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        key = int(dt.timestamp()) // bucket_seconds * bucket_seconds
        buckets.setdefault(key, []).append(candle)
    out = []
    for key in sorted(buckets):
        group = buckets[key]
        out.append({
            "time": datetime.fromtimestamp(key, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": group[0]["open"],
            "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group), "close": group[-1]["close"],
        })
    return out


def _timeframe_minutes(timeframe):
    return {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240,
            "1d": 1440, "1wk": 10080}.get(timeframe)


def _resample_timeframe(candles, source_timeframe, target_timeframe, source_id="memory"):
    source_minutes = _timeframe_minutes(source_timeframe)
    target_minutes = _timeframe_minutes(target_timeframe)
    if source_minutes is None or target_minutes is None:
        raise ValueError(f"timeframe non supportato: {source_timeframe}->{target_timeframe}")
    if target_minutes < source_minutes:
        raise ValueError(f"upsampling vietato: {source_timeframe}->{target_timeframe}")
    if target_minutes == source_minutes:
        return list(candles)
    cache_key = (source_id, target_timeframe)
    if cache_key in _RESAMPLE_CACHE:
        return _RESAMPLE_CACHE[cache_key]
    buckets = {}
    for candle in candles:
        dt = datetime.fromisoformat(str(candle["time"]).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if target_timeframe == "1wk":
            start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
            key = int((start - timedelta(days=start.weekday())).timestamp())
        elif target_timeframe == "1d":
            key = int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        else:
            bucket_seconds = target_minutes * 60
            key = int(dt.timestamp()) // bucket_seconds * bucket_seconds
        buckets.setdefault(key, []).append(candle)
    out = []
    for key in sorted(buckets):
        group = buckets[key]
        row = {
            "time": datetime.fromtimestamp(key, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": group[0]["open"], "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group), "close": group[-1]["close"],
        }
        # Quote-aware CSVs retain the executable opening quote when they are
        # resampled (M5 -> M15/H1).  Distribution fields are conservative
        # summaries; exact percentiles cannot be reconstructed from bars.
        for field in ("bid_open", "ask_open", "spread_open"):
            if field in group[0]:
                row[field] = group[0][field]
        if any("tick_count" in item for item in group):
            row["tick_count"] = sum(
                float(item.get("tick_count", 0.0)) for item in group)
        for field in ("spread_p95", "spread_max"):
            values = [float(item[field]) for item in group if field in item]
            if values:
                row[field] = max(values)
        for field in ("spread_mean", "spread_median"):
            weighted = [
                (float(item[field]), float(item.get("tick_count", 1.0)))
                for item in group if field in item
            ]
            if weighted:
                denominator = sum(weight for _, weight in weighted)
                row[field] = sum(
                    value * weight for value, weight in weighted) / denominator
        out.append(row)
    _RESAMPLE_CACHE[cache_key] = out
    return out


def _fetch_dukascopy_snapshot(symbol, interval):
    if symbol.upper() != "XAUUSD":
        raise RuntimeError(f"snapshot Dukascopy non disponibile per {symbol}")
    tf_minutes = {"15m": 15, "30m": 30, "1h": 60, "4h": 240}.get(interval)
    if tf_minutes is None:
        raise RuntimeError(f"timeframe Dukascopy non supportato: {interval}")
    key = (symbol.upper(), interval)
    if key in _DUKASCOPY_CACHE:
        return _DUKASCOPY_CACHE[key]
    if not os.path.exists(_DUKASCOPY_M15_PATH):
        raise RuntimeError("snapshot Dukascopy M15 non ancora scaricato")
    with open(_DUKASCOPY_M15_PATH, encoding="utf-8") as f:
        m15 = json.load(f)
    if len(m15) < 100:
        raise RuntimeError("snapshot Dukascopy M15 incompleto")
    candles = _resample_minutes(m15, tf_minutes)
    encoded = json.dumps(m15, sort_keys=True, separators=(",", ":")).encode("utf-8")
    source = f"dukascopy:{hashlib.sha256(encoded).hexdigest()[:12]}"
    _DUKASCOPY_CACHE[key] = (candles, source)
    return candles, source


def _fetch_csv_snapshot(path):
    if not path or not os.path.exists(path):
        raise RuntimeError(f"dataset CSV non trovato: {path}")
    stat = os.stat(path)
    cache_key = (os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
    if cache_key in _CSV_CACHE:
        return _CSV_CACHE[cache_key]
    with open(path, "rb") as f:
        raw = f.read()
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise RuntimeError("CSV senza intestazione")
    names = {name.strip().lower(): name for name in reader.fieldnames}
    time_col = next((names[k] for k in ("time", "datetime", "date", "timestamp")
                     if k in names), None)
    required = {k: names.get(k) for k in ("open", "high", "low", "close")}
    if time_col is None or any(v is None for v in required.values()):
        raise RuntimeError("CSV richiede time/date, open, high, low, close")
    candles = []
    seen = set()
    for line, row in enumerate(reader, 2):
        ts = str(row[time_col]).strip()
        if not ts or ts in seen:
            if ts in seen:
                raise RuntimeError(f"timestamp duplicato nel CSV: {ts}")
            continue
        try:
            o, h, l, c = (float(row[required[k]]) for k in ("open", "high", "low", "close"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"OHLC non numerico alla riga {line}") from exc
        if min(o, h, l, c) <= 0 or h < max(o, l, c) or l > min(o, h, c):
            raise RuntimeError(f"OHLC invalido alla riga {line}")
        seen.add(ts)
        candle = {"time": ts, "open": o, "high": h, "low": l, "close": c}
        for optional in (
                "bid_open", "ask_open", "spread_open", "spread_mean",
                "spread_median", "spread_p95", "spread_max", "tick_count"):
            column = names.get(optional)
            if column is None or str(row.get(column, "")).strip() == "":
                continue
            try:
                value = float(row[column])
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    f"{optional} non numerico alla riga {line}") from exc
            if value < 0:
                raise RuntimeError(f"{optional} negativo alla riga {line}")
            candle[optional] = value
        if ("bid_open" in candle and "ask_open" in candle
                and candle["ask_open"] < candle["bid_open"]):
            raise RuntimeError(f"ask_open sotto bid_open alla riga {line}")
        candles.append(candle)
    candles.sort(key=lambda x: x["time"])
    if len(candles) < 100:
        raise RuntimeError(f"CSV incompleto: solo {len(candles)} candele")
    result = (candles, f"csv:{digest[:12]}")
    _CSV_CACHE[cache_key] = result
    return result


def _fetch_real(symbol: str, interval: str = "1d", bars: int = 800,
                require_real: bool = False):
    """Dati OHLC reali via Yahoo (riusa sweep.fetch_yahoo, che passa dal proxy).
    Converte {t,o,h,l,c} -> {time,open,high,low,close}. Fallback su get_ohlc.
    Cache per (symbol, interval): l'ottimizzazione multi-TF fa migliaia di run
    sullo stesso feed -> senza cache ri-scaricherebbe ogni volta."""
    ckey = (symbol, interval)
    hit = _REAL_CACHE.get(ckey)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        return hit[1], hit[2]
    frozen = _load_snapshot(symbol, interval)
    if frozen:
        candles, src = frozen
        _REAL_CACHE[ckey] = (time.time(), candles, src)
        return candles, src
    try:
        import sweep
        yf_int, yf_rng = _YF_INTERVAL.get(interval, ("1d", "10y"))
        raw, src = sweep.fetch_yahoo(symbol, yf_int, yf_rng)
        candles = [{
            "time": time.strftime("%Y-%m-%d %H:%M", time.gmtime(c["t"])),
            "open": c["o"], "high": c["h"], "low": c["l"], "close": c["c"],
        } for c in raw]
        if interval == "4h":
            candles = _resample_4h(candles)
        if len(candles) < 60:
            raise ValueError("troppe poche barre reali")
        out = candles[-_REAL_BARS_CAP:]
        if src == "synthetic":
            if require_real:
                raise RuntimeError(f"dataset reale non disponibile per {symbol}/{interval}")
            return out, src
        frozen_src = _save_snapshot(symbol, interval, out)
        _REAL_CACHE[ckey] = (time.time(), out, frozen_src)
        return out, frozen_src
    except Exception as e:
        print(f"[backtest] real fetch fallita {symbol}/{interval}: {str(e)[:80]}")
        if require_real:
            raise RuntimeError(
                f"dataset reale congelato non disponibile per {symbol}/{interval}"
            ) from e
        return get_ohlc(symbol, bars)


# ----------------------------------------------------------------------------- #
# Indicatori (pure Python)
# ----------------------------------------------------------------------------- #
def sma(vals, n, i):
    if i + 1 < n:
        return None
    return sum(vals[i - n + 1:i + 1]) / n


def ema_series(vals, n):
    out = [None] * len(vals)
    if len(vals) < n:
        return out
    k = 2 / (n + 1)
    e = sum(vals[:n]) / n
    out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1 - k)
        out[i] = e
    return out


def atr_series(candles, n=14):
    trs = [0.0]
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    out = [None] * len(candles)
    if len(candles) <= n:
        return out
    a = sum(trs[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(candles)):
        a = (a * (n - 1) + trs[i]) / n
        out[i] = a
    return out


def psar_series(candles, af_step=0.02, af_max=0.2):
    """Vero Parabolic SAR (AF/extreme-point/flip standard). Sostituisce il
    vecchio proxy sig_sar() che era in realta' un incrocio EMA20/EMA50
    identico a sig_ema_pullback() (bug trovato e corretto il 15/07 - vedi
    vault NEXUS EA - Motore Sito: Audit e Confronto 10Y)."""
    n = len(candles)
    psar = [None] * n
    trend = [0] * n
    if n < 3:
        return psar, trend
    trend[1] = 1 if candles[1]["close"] > candles[0]["close"] else -1
    psar[1] = candles[0]["low"] if trend[1] == 1 else candles[0]["high"]
    ep = candles[1]["high"] if trend[1] == 1 else candles[1]["low"]
    af = af_step
    for i in range(2, n):
        p = psar[i - 1] + af * (ep - psar[i - 1])
        if trend[i - 1] == 1:
            p = min(p, candles[i - 1]["low"], candles[i - 2]["low"])
            if candles[i]["low"] < p:
                trend[i] = -1; p = ep; ep = candles[i]["low"]; af = af_step
            else:
                trend[i] = 1
                if candles[i]["high"] > ep:
                    ep = candles[i]["high"]; af = min(af + af_step, af_max)
        else:
            p = max(p, candles[i - 1]["high"], candles[i - 2]["high"])
            if candles[i]["high"] > p:
                trend[i] = 1; p = ep; ep = candles[i]["high"]; af = af_step
            else:
                trend[i] = -1
                if candles[i]["low"] < ep:
                    ep = candles[i]["low"]; af = min(af + af_step, af_max)
        psar[i] = p
    return psar, trend


def dmi_series(candles, period=14):
    """ADX/+DI/-DI di Wilder, allineati agli indici delle barre.

    Il primo ADX usa i `period` DX da indice `period` a `2*period-1` e
    appartiene a quest'ultimo indice. La vecchia versione lo scriveva una
    barra dopo e saltava del tutto il DX intermedio `2*period`: un errore di
    seed che riappariva all'inizio di ogni finestra TRAIN/holdout.
    """
    n = len(candles)
    plus_dm = [0.0] * n; minus_dm = [0.0] * n; tr = [0.0] * n
    for i in range(1, n):
        up = candles[i]["high"] - candles[i - 1]["high"]
        dn = candles[i - 1]["low"] - candles[i]["low"]
        plus_dm[i] = up if (up > dn and up > 0) else 0.0
        minus_dm[i] = dn if (dn > up and dn > 0) else 0.0
        tr[i] = max(candles[i]["high"] - candles[i]["low"],
                    abs(candles[i]["high"] - candles[i - 1]["close"]),
                    abs(candles[i]["low"] - candles[i - 1]["close"]))

    def _wilder_smooth(vals, p):
        out = [None] * len(vals)
        out[p] = sum(vals[1:p + 1])
        for i in range(p + 1, len(vals)):
            out[i] = out[i - 1] - out[i - 1] / p + vals[i]
        return out

    tr_s = _wilder_smooth(tr, period)
    pdm_s = _wilder_smooth(plus_dm, period)
    mdm_s = _wilder_smooth(minus_dm, period)
    adx = [None] * n
    plus_di = [None] * n
    minus_di = [None] * n
    dx = [None] * n
    for i in range(period, n):
        if tr_s[i] and tr_s[i] > 0:
            pdi = 100 * pdm_s[i] / tr_s[i]
            mdi = 100 * mdm_s[i] / tr_s[i]
            plus_di[i] = pdi
            minus_di[i] = mdi
            dx[i] = 100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) > 0 else 0
    first = period * 2 - 1
    if first < n:
        vals = [x for x in dx[period:first + 1] if x is not None]
        if len(vals) == period:
            adx[first] = sum(vals) / len(vals)
            for i in range(first + 1, n):
                if dx[i] is not None and adx[i - 1] is not None:
                    adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / period
    return adx, plus_di, minus_di


def adx_series(candles, period=14):
    """Compatibilita': restituisce la sola main line ADX."""
    return dmi_series(candles, period)[0]


def rsi_series(vals, n=14):
    out = [None] * len(vals)
    if len(vals) <= n:
        return out
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):
        d = vals[i] - vals[i - 1]
        gains += max(d, 0); losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = 100 - 100 / (1 + (ag / al if al else 999))
    for i in range(n + 1, len(vals)):
        d = vals[i] - vals[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100 - 100 / (1 + (ag / al if al else 999))
    return out


# ----------------------------------------------------------------------------- #
# Strategie (signal: +1 long, -1 short, 0 nessun segnale al bar i)
# ----------------------------------------------------------------------------- #
def _std(vals, n, i):
    if i + 1 < n:
        return None
    m = sum(vals[i - n + 1:i + 1]) / n
    return math.sqrt(sum((x - m) ** 2 for x in vals[i - n + 1:i + 1]) / n)


def _hh(candles, n, i):
    return max(x["high"] for x in candles[i - n + 1:i + 1]) if i + 1 >= n else None


def _ll(candles, n, i):
    return min(x["low"] for x in candles[i - n + 1:i + 1]) if i + 1 >= n else None


def _macd_signal_series(ema12, ema26, period=9):
    """SMA della linea MACD, come il buffer SIGNAL_LINE di MT5 iMACD.

    MetaQuotes definisce ``SIGNAL = SMA(MACD, signal_period)``.  Usare una
    EMA qui riproduce il MACD classico di Appel/TradingView, non il valore
    letto da ``CopyBuffer(g_hMACD, 1, ...)`` nell'EA.
    """
    n = len(ema12)
    macd_line = [None] * n
    for i in range(n):
        if ema12[i] is not None and ema26[i] is not None:
            macd_line[i] = ema12[i] - ema26[i]
    sig = [None] * n
    valid = []
    for i, value in enumerate(macd_line):
        if value is None:
            valid.clear()
            continue
        valid.append(value)
        if len(valid) > period:
            valid.pop(0)
        if len(valid) == period:
            sig[i] = sum(valid) / period
    return macd_line, sig


def range_fade_series(candles, adx_values, atr_values, lookback=40,
                      adx_persist_pct=70.0, max_width_drift=0.35,
                      min_touches=2, min_bars_between_touches=3,
                      no_breakout_bars=5):
    """Port fedele della macchina a stati ``NXS_Strat_RangeFade``.

    L'indice ``i`` rappresenta la barra MQL chiusa a shift 1. Gli estremi del
    range usano gli shift 2..41, mentre ADX/tocchi/no-breakout includono shift
    1 come nel sorgente live. La persistenza MQL serve soltanto a riusare lo
    stato sui tick della stessa barra; nel replay bar-by-bar lo stato viene
    ricalcolato esattamente una volta per indice.
    """
    n = len(candles)
    signal = [0] * n
    range_hi = [None] * n
    range_lo = [None] * n
    range_mid = [None] * n
    rejection = [None] * n
    for i in range(lookback, n):
        atr = atr_values[i]
        if atr is None or atr <= 0:
            rejection[i] = "ATR_WARMUP"
            continue

        # CopyBuffer(g_hADX, 0, 1, N): shift 1..N -> i-N+1..i.
        if adx_persist_pct is not None:
            adx_window = adx_values[i - lookback + 1:i + 1]
            if len(adx_window) < lookback or any(v is None for v in adx_window):
                rejection[i] = "ADX_WARMUP"
                continue
            below = sum(v < 20.0 for v in adx_window)
            if 100.0 * below / lookback < adx_persist_pct:
                rejection[i] = "ADX_PERSISTENCE"
                continue

        # iHighest/iLowest count=N,start=2 -> le 40 barre prima del segnale.
        prior = candles[i - lookback:i]
        rng_hi = max(c["high"] for c in prior)
        rng_lo = min(c["low"] for c in prior)
        rng_size = rng_hi - rng_lo
        if rng_size < atr * 1.5:
            rejection[i] = "RANGE_TOO_NARROW"
            continue

        half = lookback // 2
        older, newer = prior[:half], prior[half:]
        width_a = max(c["high"] for c in older) - min(c["low"] for c in older)
        width_b = max(c["high"] for c in newer) - min(c["low"] for c in newer)
        max_width = max(width_a, width_b)
        if max_width <= 0 or abs(width_a - width_b) / max_width > max_width_drift:
            rejection[i] = "WIDTH_DRIFT"
            continue

        edge_band = atr * 0.4
        upper_touches = lower_touches = 0
        last_upper = last_lower = -1000
        above_mid = 0
        mid = (rng_hi + rng_lo) * 0.5
        # MQL scorre shift 1..N, quindi dalla barra nuova verso la vecchia.
        for shift in range(1, lookback + 1):
            idx = i - shift + 1
            candle = candles[idx]
            if (candle["high"] >= rng_hi - edge_band
                    and shift - last_upper >= min_bars_between_touches):
                upper_touches += 1
                last_upper = shift
            if (candle["low"] <= rng_lo + edge_band
                    and shift - last_lower >= min_bars_between_touches):
                lower_touches += 1
                last_lower = shift
            if candle["close"] > mid:
                above_mid += 1
        if upper_touches < min_touches or lower_touches < min_touches:
            rejection[i] = "TOUCHES"
            continue
        above_mid_pct = 100.0 * above_mid / lookback
        if above_mid_pct < 30.0 or above_mid_pct > 70.0:
            rejection[i] = "MID_OCCUPANCY"
            continue

        break_buffer = atr * 0.3
        recent = candles[max(0, i - no_breakout_bars + 1):i + 1]
        if any(c["close"] > rng_hi + break_buffer
               or c["close"] < rng_lo - break_buffer for c in recent):
            rejection[i] = "ACCEPTED_BREAKOUT"
            continue

        range_hi[i], range_lo[i], range_mid[i] = rng_hi, rng_lo, mid
        cur = candles[i]
        body = abs(cur["close"] - cur["open"])
        if body < atr * 0.25:
            rejection[i] = "BODY_TOO_SMALL"
            continue
        if (cur["low"] <= rng_lo + 0.4 * atr
                and cur["close"] > cur["open"] and cur["close"] > rng_lo):
            signal[i] = 1
            rejection[i] = "RAW_BUY"
        elif (cur["high"] >= rng_hi - 0.4 * atr
              and cur["close"] < cur["open"] and cur["close"] < rng_hi):
            signal[i] = -1
            rejection[i] = "RAW_SELL"
        else:
            rejection[i] = "NO_EDGE_REJECTION"
    return signal, range_hi, range_lo, range_mid, rejection


def _prep(candles):
    closes = [c["close"] for c in candles]
    psar, psar_trend = psar_series(candles)
    ema12 = ema_series(closes, 12)
    ema26 = ema_series(closes, 26)
    macd_line, macd_sig = _macd_signal_series(ema12, ema26)
    atr_s = atr_series(candles, 14)
    sess = _session_amd_series(candles)
    weekly_pwh, weekly_pwl, weekly_open = _weekly_levels_series(candles)
    monthly_pmh, monthly_pml = _monthly_levels_series(candles)
    sb_signal, sb_sweep_level = _silver_bullet_series(
        candles, sess, atr_s, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml)
    ob_signal = _ob_series(candles, atr_s)
    shbms_signal, shbms_ref = _shbms_series(
        candles, sess, atr_s, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml)
    tsi_vals = tsi_series(closes, r=25, s=13)
    tsi_sig = _tsi_signal_series(tsi_vals, period=7)
    adx_vals, plus_di, minus_di = dmi_series(candles, 14)
    range_fade_signal, range_fade_hi, range_fade_lo, range_fade_mid, range_fade_rejection = (
        range_fade_series(candles, adx_vals, atr_s))
    return {
        "candles": candles,
        "close": closes,
        "ema5": ema_series(closes, 5),
        "ema9": ema_series(closes, 9),
        "ema20": ema_series(closes, 20),
        "ema21": ema_series(closes, 21),
        "ema50": ema_series(closes, 50),
        "ema12": ema12,
        "ema26": ema26,
        "ema200": ema_series(closes, 200),
        "macd_line": macd_line,
        "macd_signal": macd_sig,
        "rsi": rsi_series(closes, 14),
        "rsi7": rsi_series(closes, 7),
        "atr": atr_s,
        "psar": psar,
        "psar_trend": psar_trend,
        "adx": adx_vals,
        "plus_di": plus_di,
        "minus_di": minus_di,
        "sess": sess,
        "choch_int": _fractal_choch_series(candles, wing=3),
        "choch_ext": _external_choch_series(candles, factor=4, wing=3),  # (trend, up, down)
        "swing_ext": _external_swing_price_series(candles, factor=4, wing=3),  # (hi, lo) su TF esterno reale
        "sb_signal": sb_signal, "sb_sweep_level": sb_sweep_level,  # precalcolato, vedi _silver_bullet_series
        "ob_signal": ob_signal,  # precalcolato, vedi _ob_series
        "shbms_signal": shbms_signal, "shbms_ref": shbms_ref,  # precalcolato, vedi _shbms_series
        "weekly_pwh": weekly_pwh, "weekly_pwl": weekly_pwl, "weekly_open": weekly_open,
        "monthly_pmh": monthly_pmh, "monthly_pml": monthly_pml,  # precalcolato, vedi _monthly_levels_series
        "tsi": tsi_vals, "tsi_signal": tsi_sig,
        "range_fade_signal": range_fade_signal,
        "range_fade_hi": range_fade_hi, "range_fade_lo": range_fade_lo,
        "range_fade_mid": range_fade_mid,
        "range_fade_rejection": range_fade_rejection,
    }


def _prep_for_run(candles, source, timeframe, bar_range):
    """Riusa indicatori costosi soltanto per dataset content-addressed.

    Snapshot, CSV e Dukascopy portano una fingerprint del contenuto nella
    stringa ``source``. Fixture, feed sintetici e fonti non identificate non
    vengono mai messi in cache, evitando contaminazioni tra test o mutazioni.
    La finestra e il timeframe fanno parte della chiave perche' il resampling e
    il warm-up cambiano tutte le serie derivate.
    """
    source_s = str(source or "")
    if not source_s.startswith(("snapshot:", "csv:", "dukascopy:")):
        return _prep(candles)
    range_key = tuple(bar_range) if bar_range is not None else None
    key = (
        source_s, str(timeframe), range_key, len(candles),
        str(candles[0]["time"]) if candles else None,
        str(candles[-1]["time"]) if candles else None,
    )
    hit = _PREP_CACHE.get(key)
    if hit is not None:
        return hit
    prepared = _prep(candles)
    _PREP_CACHE[key] = prepared
    while len(_PREP_CACHE) > _PREP_CACHE_MAX:
        _PREP_CACHE.pop(next(iter(_PREP_CACHE)))
    return prepared


def sig_ema_pullback(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_EMAPullback
    # (MQL5 reale): era un semplice cross-back su EMA20 (esattamente il
    # "cross istantaneo" che l'MQL5 stesso documenta di aver sostituito il
    # 17/07 - "non dimostrava un trend persistente ne' un vero impulso
    # precedente ne' una rejection"). Mancavano: (1) trend persistente 5
    # barre (non solo l'istante attuale), (2) un impulso precedente (prezzo
    # allontanato >=1.0xATR da EMA20 nelle 2-12 barre prima), (3) pullback
    # con vera rejection (tocco EMA20 + chiusura in direzione, non un cross),
    # (4) niente entry se EMA50 viene rotta.
    e20, e50 = ind["ema20"][i], ind["ema50"][i]
    atr = ind["atr"][i]
    if e20 is None or e50 is None or not atr or i < 13:
        return 0
    up = e20 > e50
    TREND_PERSIST, MIN_DIST_ATR, TOUCH_TOL_ATR = 5, 1.0, 0.15
    for k in range(TREND_PERSIST):
        idx, idx_p = i - k, i - k - 1
        e20k, e50k, e20kp = ind["ema20"][idx], ind["ema50"][idx], ind["ema20"][idx_p]
        if e20k is None or e50k is None or e20kp is None:
            return 0
        trend_ok = (e20k > e50k and e20k >= e20kp) if up else (e20k < e50k and e20k <= e20kp)
        if not trend_ok:
            return 0
    had_impulse = False
    # MQL5 controlla gli shift 2..12: lo shift 1 e' la stessa barra di
    # pullback/rejection e non puo' anche dimostrare l'impulso precedente.
    for k in range(2, 13):
        idx = i - k
        e20k = ind["ema20"][idx]
        if e20k is None:
            continue
        pxk = c[idx]["high"] if up else c[idx]["low"]
        dist = (pxk - e20k) if up else (e20k - pxk)
        if dist >= atr * MIN_DIST_ATR:
            had_impulse = True
            break
    if not had_impulse:
        return 0
    c1, o1, l1, h1 = c[i]["close"], c[i]["open"], c[i]["low"], c[i]["high"]
    tol = atr * TOUCH_TOL_ATR
    if up:
        if l1 <= e20 + tol and c1 > e20 and c1 > o1 and c1 > e50:
            return 1
    else:
        if h1 >= e20 - tol and c1 < e20 and c1 < o1 and c1 < e50:
            return -1
    return 0


def sig_macd(c, ind, i):
    # v2.5.1 - era un incrocio MACD-line/zero (bug trovato il 16/07): la vera
    # NXS_Strat_MACD() MQL5 e' MACD-line vs SIGNAL-line (9-SMA della MACD-
    # line, come MT5 iMACD) + MACD dallo stesso lato dello zero + prezzo vs EMA200 - tre
    # condizioni, non una. Il proxy vecchio non testava mai la vera
    # strategia (stesso tipo di bug di SAR/BJORGUM). Vedi vault NEXUS EA -
    # Ricerca Esterna e Test A-B per Strategia.
    macd, sig = ind["macd_line"][i], ind["macd_signal"][i]
    e200, px = ind["ema200"][i], ind["close"][i]
    if None in (macd, sig, e200):
        return 0
    if macd > sig and macd > 0 and px > e200:
        return 1
    if macd < sig and macd < 0 and px < e200:
        return -1
    return 0


def sig_rsi_div(c, ind, i):
    # v2.5.1 - era un semplice rientro RSI da ipercomprato/ipervenduto (bug
    # trovato il 16/07): la vera NXS_Strat_RSIDiv() MQL5 e' una divergenza
    # reale prezzo/RSI su una finestra di 8 barre (minimo di prezzo piu'
    # basso ma RSI piu' alto = divergenza rialzista, e viceversa) - non
    # testava mai la vera divergenza. Stesso tipo di bug di SAR/BJORGUM/MACD.
    rsi = ind["rsi"]
    if i < 8 or rsi[i] is None or rsi[i - 7] is None:
        return 0
    l1, l8 = c[i]["low"], c[i - 7]["low"]
    h1, h8 = c[i]["high"], c[i - 7]["high"]
    if l1 < l8 and rsi[i] > rsi[i - 7] and rsi[i] < 40:
        return 1
    if h1 > h8 and rsi[i] < rsi[i - 7] and rsi[i] > 60:
        return -1
    return 0


def sig_breakout(c, ind, i, n=20):
    if i < n:
        return 0
    hh = max(x["high"] for x in c[i - n:i])
    ll = min(x["low"] for x in c[i - n:i])
    px = c[i]["close"]
    if px > hh:
        return 1
    if px < ll:
        return -1
    return 0


def _weekly_levels_series(candles):
    """Per ogni barra: (PWH, PWL della settimana civile PRECEDENTE gia'
    completata, apertura della settimana CORRENTE) - nessun look-ahead,
    la settimana precedente e' sempre gia' conclusa quando la si legge."""
    from datetime import datetime
    n = len(candles)
    week_key = [None] * n
    for i, cd in enumerate(candles):
        d = datetime.strptime(cd["time"].split(" ")[0], "%Y-%m-%d")
        week_key[i] = d.isocalendar()[:2]   # (iso_year, iso_week)

    week_hi, week_lo, week_open = {}, {}, {}
    for i, cd in enumerate(candles):
        wk = week_key[i]
        week_hi[wk] = max(week_hi.get(wk, -1e18), cd["high"])
        week_lo[wk] = min(week_lo.get(wk, 1e18), cd["low"])
        if wk not in week_open:
            week_open[wk] = cd["open"]

    weeks_sorted = sorted(week_hi.keys())
    prev_week = {wk: weeks_sorted[idx - 1] for idx, wk in enumerate(weeks_sorted) if idx > 0}

    pwh, pwl, wopen = [None] * n, [None] * n, [None] * n
    for i in range(n):
        wk = week_key[i]
        pw = prev_week.get(wk)
        if pw is not None:
            pwh[i], pwl[i] = week_hi.get(pw), week_lo.get(pw)
        wopen[i] = week_open.get(wk)
    return pwh, pwl, wopen


def _monthly_levels_series(candles):
    """Stesso principio di _weekly_levels_series ma per il mese civile
    PRECEDENTE gia' completato - fedele a NXS_DetectSweepExt (pmh/pml =
    iHigh/iLow(PERIOD_MN1, shift1), il mese precedente, non quello in
    corso). Nessun look-ahead."""
    from datetime import datetime
    n = len(candles)
    month_key = [None] * n
    for i, cd in enumerate(candles):
        d = datetime.strptime(cd["time"].split(" ")[0], "%Y-%m-%d")
        month_key[i] = (d.year, d.month)

    month_hi, month_lo = {}, {}
    for i, cd in enumerate(candles):
        mk = month_key[i]
        month_hi[mk] = max(month_hi.get(mk, -1e18), cd["high"])
        month_lo[mk] = min(month_lo.get(mk, 1e18), cd["low"])

    months_sorted = sorted(month_hi.keys())
    prev_month = {mk: months_sorted[idx - 1] for idx, mk in enumerate(months_sorted) if idx > 0}

    pmh, pml = [None] * n, [None] * n
    for i in range(n):
        mk = month_key[i]
        pm = prev_month.get(mk)
        if pm is not None:
            pmh[i], pml[i] = month_hi.get(pm), month_lo.get(pm)
    return pmh, pml


def sig_london_bo(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_LondonBO
    # (MQL5 reale): prima "LONDON_BO" e "WEEKLY_EXP" condividevano lo
    # stesso proxy generico sig_breakout() (rottura di un massimo/minimo a
    # 20 barre qualsiasi, nessun gate sessione, nessun filtro) - le due
    # strategie MQL5 vere sono completamente diverse (vedi sig_weekly_exp
    # sotto), la "collisione" era un artefatto del motore, non della realta'.
    # Vera logica: gate sessione LONDON, rottura del range ASIATICO (non un
    # massimo/minimo qualsiasi a 20 barre), corpo minimo 0.5xATR, buffer
    # 0.15xATR oltre il livello, Close Location Value >= 0.6 (chiusura
    # vicina all'estremo della barra = convinzione, non un tocco marginale).
    sess = ind["sess"]
    if sess["session"][i] != "LONDON":
        return 0
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    if ah is None or al is None:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    cur = c[i]
    o1, c1, h1, l1 = cur["open"], cur["close"], cur["high"], cur["low"]
    body1 = abs(c1 - o1)
    range1 = h1 - l1
    if body1 < atr * 0.5 or range1 <= 0:
        return 0
    clv_up = (c1 - l1) / range1
    clv_down = (h1 - c1) / range1
    if c1 > ah + atr * 0.15 and clv_up >= 0.6:
        return 1
    if c1 < al - atr * 0.15 and clv_down >= 0.6:
        return -1
    return 0


def sig_weekly_exp(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_WeeklyRangeExp
    # (MQL5 reale, girato su H4): sconto/premio rispetto al midpoint della
    # settimana PRECEDENTE (PWH/PWL), displacement H4 (corpo>=0.8xATR H4)
    # che rompe uno swing H4 a 15 barre (BOS), reclaim dell'apertura della
    # settimana CORRENTE, CHoCH di conferma - non un semplice breakout a 20
    # barre come faceva il proxy condiviso con LONDON_BO prima.
    pwh, pwl, wopen = ind["weekly_pwh"][i], ind["weekly_pwl"][i], ind["weekly_open"][i]
    if pwh is None or pwl is None or wopen is None:
        return 0
    atr = ind["atr"][i]
    if not atr or i < 15:
        return 0
    cur = c[i]
    o1, c1 = cur["open"], cur["close"]
    if abs(c1 - o1) < atr * 0.8:
        return 0
    window = c[i - 15:i]
    swing_hi = max(x["high"] for x in window)
    swing_lo = min(x["low"] for x in window)
    w_mid = (pwh + pwl) / 2.0
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    if c1 < w_mid and c1 > o1 and c1 > swing_hi and c1 > wopen and choch_up:
        return 1
    if c1 > w_mid and c1 < o1 and c1 < swing_lo and c1 < wopen and choch_down:
        return -1
    return 0


def _weekly_exp_sl_tp(c, ind, i, direction, entry, atr):
    pwh, pwl = ind["weekly_pwh"][i], ind["weekly_pwl"][i]
    if pwh is None or pwl is None:
        return None
    leg = pwh - pwl
    if direction == 1:
        sl = min(pwl, entry - 1.5 * atr)
        risk = entry - sl
        if risk <= 0:
            return None
        fib1272 = pwh + 0.272 * leg
        tp = max(pwh, fib1272, entry + 2.6 * risk)
        return sl, tp
    sl = max(pwh, entry + 1.5 * atr)
    risk = sl - entry
    if risk <= 0:
        return None
    fib1272 = pwl - 0.272 * leg
    tp = min(pwl, fib1272, entry - 2.6 * risk)
    return sl, tp


def sig_breakout_acc(c, ind, i, n=20):
    # v2.5.1 - bug trovato il 16/07 (stesso tipo di SAR/BJORGUM/MACD/RSI_DIV):
    # BREAKOUT_ACC usava sig_breakout() generico (1 sola chiusura oltre il
    # range) mentre la vera NXS_Strat_BreakoutAcc() richiede ACCEPTANCE -
    # DUE chiusure consecutive oltre il range, non una - e' il concetto
    # stesso nel nome ("Acc" = Acceptance), non solo un dettaglio. Trovato
    # controllando sistematicamente le altre strategie su richiesta
    # dell'utente dopo i 4 bug gia' trovati su SAR/BJORGUM/MACD/RSI_DIV.
    if i < n + 2:
        return 0
    hh = max(x["high"] for x in c[i - n - 1:i - 1])
    ll = min(x["low"] for x in c[i - n - 1:i - 1])
    c1, c2 = c[i]["close"], c[i - 1]["close"]
    if c1 > hh and c2 > hh:
        return 1
    if c1 < ll and c2 < ll:
        return -1
    return 0


def sig_adx_rsi(c, ind, i):
    # v2.5.1 - aggiunto filtro ADX reale (prima non veniva mai calcolato,
    # nonostante il nome: bug trovato e corretto il 15/07, vedi vault NEXUS
    # EA - Ricerca Esterna e Test A-B per Strategia). Soglia 20, non 25 "da
    # manuale": testato in A/B su XAUUSD D1 10y, ADX>25 peggiora PF e DD,
    # ADX>20 dimezza circa il drawdown mantenendo PF e campione.
    e50 = ind["ema50"][i]
    r = ind["rsi"][i]
    a = ind["adx"][i]
    if None in (e50, r, ind["ema50"][i - 1]) or a is None or a < 20.0:
        return 0
    trend_up = e50 > ind["ema50"][i - 1]
    if trend_up and 45 < r < 65 and ind["close"][i] > e50:
        return 1
    if not trend_up and 35 < r < 55 and ind["close"][i] < e50:
        return -1
    return 0


def sig_bollinger(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_Bollinger
    # (MQL5 reale, gia' corretto li' il 17/07 per lo stesso bug qui trovato
    # nel motore Python): le bande vanno lette a shift1 E shift2
    # SEPARATAMENTE (prezzo di ogni shift confrontato con la banda di QUEL
    # preciso shift) - il proxy calcolava la banda una sola volta alla
    # barra corrente e la usava per confrontare sia il prezzo attuale che
    # quello precedente, la stessa imprecisione ("prezzo storico
    # confrontato con una banda temporalmente diversa") gia' corretta in
    # MQL5.
    closes = ind["close"]
    sd, mid = _std(closes, 20, i), sma(closes, 20, i)
    sd_p, mid_p = _std(closes, 20, i - 1), sma(closes, 20, i - 1)
    if None in (sd, mid, sd_p, mid_p) or sd == 0 or sd_p == 0:
        return 0
    upper, lower = mid + 2 * sd, mid - 2 * sd
    upper_p, lower_p = mid_p + 2 * sd_p, mid_p - 2 * sd_p
    px, ppx = closes[i], closes[i - 1]
    if ppx <= lower_p and lower < px:          # rientro dalla banda inferiore
        return 1
    if ppx >= upper_p and upper > px:          # rientro dalla banda superiore
        return -1
    return 0


def sig_range_fade(c, ind, i):
    """Range persistente + rigetto del bordo, non un alias Bollinger."""
    series = ind.get("range_fade_signal")
    if series is None or i >= len(series):
        return 0
    return series[i]


def _bb_squeeze_from_bands(closes, bandwidth, upper, lower, lookback=150,
                           percentile_max=20.0, min_squeeze_bars=5):
    """Macchina a stati di ``NXS_Strat_BBSqueeze`` su barre chiuse.

    Per la barra ``i`` il percentile confronta ``i`` con ``i-2..i-151``:
    la barra precedente e' esclusa esattamente come gli indici MQL5 2..151
    dell'array series che parte dallo shift 1. Il segnale e' one-shot finche'
    una barra non-squeeze non resetta l'episodio.
    """
    out = [0] * len(closes)
    squeeze_bars = 0
    consumed = False
    first_i = lookback + 1
    for i in range(first_i, len(closes)):
        bw = bandwidth[i]
        bw_prev = bandwidth[i - 1]
        history = bandwidth[i - lookback - 1:i - 1]
        if (bw is None or bw_prev is None or bw <= 0
                or len(history) != lookback
                or any(value is None for value in history)):
            continue
        percentile = 100.0 * sum(value < bw for value in history) / lookback
        is_squeeze = percentile <= percentile_max
        if is_squeeze:
            squeeze_bars += 1
        else:
            squeeze_bars = 0
            consumed = False
            continue
        if squeeze_bars < min_squeeze_bars or consumed or bw <= bw_prev:
            continue
        if closes[i] > upper[i]:
            out[i] = 1
        elif closes[i] < lower[i]:
            out[i] = -1
        if out[i] != 0:
            consumed = True
    return out


def bb_squeeze_series(candles, period=20, deviations=2.0, lookback=150,
                      percentile_max=20.0, min_squeeze_bars=5):
    """Serie BB squeeze fedele al contratto MQL5 corrente."""
    closes = [bar["close"] for bar in candles]
    middle = [sma(closes, period, i) for i in range(len(closes))]
    std = [_std(closes, period, i) for i in range(len(closes))]
    upper = [None] * len(closes)
    lower = [None] * len(closes)
    bandwidth = [None] * len(closes)
    for i, (mid, dev) in enumerate(zip(middle, std)):
        if mid is None or dev is None or mid <= 0:
            continue
        upper[i] = mid + deviations * dev
        lower[i] = mid - deviations * dev
        bandwidth[i] = (upper[i] - lower[i]) / mid
    return _bb_squeeze_from_bands(
        closes, bandwidth, upper, lower, lookback=lookback,
        percentile_max=percentile_max,
        min_squeeze_bars=min_squeeze_bars)


def sig_bb_squeeze(c, ind, i):
    key = "_bb_squeeze_live_signal"
    if key not in ind:
        ind[key] = bb_squeeze_series(c)
    return ind[key][i]


def sig_tsi(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga: la nota precedente qui
    # ("ne' qui ne' in MQL5 e' il vero TSI, e' un proxy RSI/EMA") era
    # riferita a una versione MQL5 piu' vecchia - il codice MQL5 ATTUALE
    # (NXS_Strat_TSI, struct SNXSTSIState) calcola il vero True Strength
    # Index a doppio smoothing (Blau: doppio-EMA(momentum)/doppio-
    # EMA(|momentum|), periodi 25/13 = InpTSI_LongPeriod/ShortPeriod) con
    # una signal line (EMA(TSI, InpTSI_SignalPeriod=7)) e segnala sul
    # CROSS TSI/signal - non su una soglia fissa di RSI. tsi_series() gia'
    # calcolava il TSI vero (stessi periodi) ma sig_tsi() non lo usava,
    # deliberatamente, in attesa di una decisione esplicita sul trade-off
    # frequenza/qualita' gia' documentato nel test A/B citato sotto -
    # decisione presa oggi nel giro di verifica fedelta' completo.
    # MQL5 non emette segnali finche' lo stato ricorsivo non ha osservato
    # LongPeriod*3 barre. Senza questo gate il motore research prendeva cross
    # precoci che l'EA non puo' generare, soprattutto a ogni nuova finestra
    # train/validation/test dove gli indicatori vengono reinizializzati.
    if i < 25 * 3:
        return 0
    tsi, sig = ind["tsi"], ind["tsi_signal"]
    if tsi[i] is None or sig[i] is None or tsi[i - 1] is None or sig[i - 1] is None:
        return 0
    if tsi[i - 1] <= sig[i - 1] and tsi[i] > sig[i]:
        return 1
    if tsi[i - 1] >= sig[i - 1] and tsi[i] < sig[i]:
        return -1
    return 0


def tsi_series(closes, r=25, s=13):
    """Vero True Strength Index (doppio smoothing EMA del momentum, William
    Blau) - periodi di default = InpTSI_LongPeriod/ShortPeriod MQL5."""
    n = len(closes)
    mom = [0.0] * n
    for i in range(1, n):
        mom[i] = closes[i] - closes[i - 1]

    def _ema(vals, period):
        out = [None] * len(vals)
        k = 2.0 / (period + 1)
        seed_i = next((idx for idx, v in enumerate(vals) if v is not None), None)
        if seed_i is None:
            return out
        out[seed_i] = vals[seed_i]
        for i in range(seed_i + 1, len(vals)):
            prev = out[i - 1] if out[i - 1] is not None else vals[i]
            out[i] = vals[i] * k + prev * (1 - k)
        return out

    ema2_mom = _ema(_ema(mom, r), s)
    ema2_abs = _ema(_ema([abs(x) for x in mom], r), s)
    tsi = [None] * n
    for i in range(n):
        if ema2_mom[i] is not None and ema2_abs[i] not in (None, 0):
            tsi[i] = 100.0 * ema2_mom[i] / ema2_abs[i]
    return tsi


def _tsi_signal_series(tsi_vals, period=7):
    """EMA(TSI, InpTSI_SignalPeriod) con stato iniziale zero come MQL5."""
    n = len(tsi_vals)
    sig = [None] * n
    k = 2.0 / (period + 1)
    seed_i = next((idx for idx, v in enumerate(tsi_vals) if v is not None), None)
    if seed_i is None:
        return sig
    # SNXSTSIState.signal nasce a zero e il primo update applica subito alpha.
    # Inizializzare al primo TSI (seed classico di molte librerie) cambia i
    # cross del warm-up e non e' la state machine dell'EA.
    e = 0.0
    for i in range(seed_i, n):
        if tsi_vals[i] is None:
            continue
        e = tsi_vals[i] * k + e * (1 - k)
        sig[i] = e
    return sig


def sig_ichimoku(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_Ichimoku
    # (MQL5 reale - il commento nel codice MQL5 stesso documenta un bug
    # gia' corretto li' il 17/07, mai riportato qui nel motore Python): le
    # Senkou Span A/B sono "shiftate in avanti" di 26 barre (comportamento
    # nativo Ichimoku/MT5, il buffer indicatore di MT5 lo gestisce da solo)
    # - la nuvola confrontata col prezzo alla barra i e' calcolata con
    # tenkan/kijun/senkouB di 26 barre PRIMA (i-26), non quelli correnti
    # come faceva il proxy. Tenkan/Kijun per il confronto di trend restano
    # invece quelli CORRENTI (non shiftati, coerente con MQL5: tenkan[0]/
    # kijun[0] letti a shift1 = i).
    shift = 26
    if i < 52 + shift + 1:
        return 0

    def tenkan_at(k):
        return (_hh(c, 9, k) + _ll(c, 9, k)) / 2

    def kijun_at(k):
        return (_hh(c, 26, k) + _ll(c, 26, k)) / 2

    def span_a_at(k):
        return (tenkan_at(k) + kijun_at(k)) / 2

    def span_b_at(k):
        return (_hh(c, 52, k) + _ll(c, 52, k)) / 2

    span_a1, span_b1 = span_a_at(i - shift), span_b_at(i - shift)
    span_a2, span_b2 = span_a_at(i - shift - 1), span_b_at(i - shift - 1)
    kumo_top1, kumo_bot1 = max(span_a1, span_b1), min(span_a1, span_b1)
    kumo_top2, kumo_bot2 = max(span_a2, span_b2), min(span_a2, span_b2)
    tenkan1, kijun1 = tenkan_at(i), kijun_at(i)
    price, prev = c[i]["close"], c[i - 1]["close"]
    if prev <= kumo_top2 and price > kumo_top1 and tenkan1 > kijun1:
        return 1
    if prev >= kumo_bot2 and price < kumo_bot1 and tenkan1 < kijun1:
        return -1
    return 0


# ---------------------------------------------------------------------------- #
# Strategie strutturali / SMC (implementazioni su OHLC daily). Le session/AMD/
# Elliott vere (JUDAS, SILVER_BULLET, PO3, ...) servono dati intraday -> MT5.
# ---------------------------------------------------------------------------- #
def _body(cd): return abs(cd["close"] - cd["open"])
def _bull(cd): return cd["close"] > cd["open"]
def _bear(cd): return cd["close"] < cd["open"]


def sig_sar(c, ind, i):
    # v2.5.1 - prima era un proxy EMA20/EMA50 identico, trade per trade, a
    # sig_ema_pullback() (bug trovato il 15/07, vedi vault NEXUS EA - Motore
    # Sito: Audit e Confronto 10Y): non testava mai Parabolic SAR.
    #
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_SAR (MQL5
    # reale): non e' un trigger di FLIP (solo il bar in cui il trend PSAR
    # cambia lato, come faceva la versione precedente qui) - e' una
    # condizione di STATO: SAR sotto/sopra il prezzo (valore vero, non solo
    # il segno del trend) E allineamento EMA9/EMA21 (non EMA20 da sola),
    # vera OGNI barra in cui entrambe reggono, non solo al cambio di lato.
    if i < 21:
        return 0
    sar = ind["psar"][i]
    e9, e21 = ind["ema9"][i], ind["ema21"][i]
    if sar is None or e9 is None or e21 is None:
        return 0
    px = ind["close"][i]
    if sar < px and e9 > e21:
        return 1
    if sar > px and e9 < e21:
        return -1
    return 0


def sig_bjorgum(c, ind, i):
    # v2.5.1 - era un proxy EMA ribbon (12/26/50), bug trovato il 16/07: la
    # vera NXS_Strat_Bjorgum() in MQL5 e' un rimbalzo su pivot a 30 barre
    # (mean-reversion agli estremi), non un trigger trend-following con EMA -
    # concetti opposti. Non testava mai la vera strategia (stesso tipo di bug
    # gia' trovato su SAR il 15/07). Vedi vault NEXUS EA - Ricerca Esterna e
    # Test A-B per Strategia.
    #
    # 04/08 - fedelta' verificata riga-per-riga: off-by-one trovato. MQL5 usa
    # shift1 (barra appena chiusa) per la close E la finestra pivot parte da
    # shift2 (iHighest/iLowest con start=2, count=30 -> shift2..31). In
    # questo motore shift1 MQL5 == indice i (stessa convenzione gia' usata
    # per AMD_CONT/SILVER_BULLET/IFVG/LONDON_BO/WEEKLY_EXP) - qui invece
    # c1 usava c[i-1] e la finestra c[i-32:i-2], entrambi spostati indietro
    # di una barra in piu' del dovuto. Corretto: c1=c[i], finestra=c[i-30:i].
    atr = ind["atr"][i]
    if not atr or i < 30:
        return 0
    window = c[i - 30:i]
    if not window:
        return 0
    piv_hi = max(x["high"] for x in window)
    piv_lo = min(x["low"] for x in window)
    c1 = c[i]["close"]
    dist = atr * 0.5
    if abs(c1 - piv_lo) <= dist and c1 > piv_lo:
        return 1
    if abs(c1 - piv_hi) <= dist and c1 < piv_hi:
        return -1
    return 0


def sig_order_block(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_OB_UpdateSide (MQL5
    # reale, condivisa da ORDER_BLOCK e OB_MIT - vedi sotto): il proxy
    # precedente confondeva "candela impulso" con "zona d'origine" (usava
    # il body dell'impulso come zona di retest) e non richiedeva un vero
    # BOS (rottura di uno swing pre-impulso), solo un impulso qualsiasi.
    # La vera logica e' una state machine su piu' barre (zona attiva,
    # attesa fino a InpOB_MaxWaitBars barre di un ritorno + rejection) -
    # precalcolata in ind["ob_signal"] (vedi _ob_series), come sb_signal.
    return ind["ob_signal"][i]


def sig_order_block_ext(c, ind, i):
    # Challenger research su un TF SUPERIORE sintetico. Non va confuso con
    # g_structH1.trend del vero MQL5: _external_choch_series aggrega il TF
    # corrente x4 (per esempio D1 -> 4D), mentre il contratto production usa
    # H1 fisso anche quando la strategia gira su D1. Tenuto per A/B, ma non
    # registrato come implementazione canonica di ORDER_BLOCK/OB_MIT.
    sig = ind["ob_signal"][i]
    if sig == 0:
        return 0
    ext_trend = ind["choch_ext"][0][i]
    if sig == 1 and ext_trend != 1:
        return 0
    if sig == -1 and ext_trend != -1:
        return 0
    return sig


def sig_ob_mit(c, ind, i):
    # Fedele a NXS_Strat_OB_Mitigation_Structural: nel vero MQL5 OB_MIT e'
    # un wrapper che RIUSA NXS_Strat_OrderBlock() cosi' com'e' (stesso dir,
    # solo score/reason/nome diversi) - non una logica propria diversa
    # come implementava il proxy precedente (BOS a 5 barre inline, diverso
    # da quello vero a 15 barre di ORDER_BLOCK).
    return sig_order_block(c, ind, i)


def sig_ob_mit_ext(c, ind, i):
    return sig_order_block_ext(c, ind, i)


def sig_fvg_cont(c, ind, i):
    # Proxy storico usato da LIQ_VOID: FVG (gap a 3 candele) nel senso
    # dell'EMA50 locale. Non e' il contratto production di FVG_CONT.
    e50 = ind["ema50"][i]
    if i < 2 or e50 is None:
        return 0
    if c[i]["low"] > c[i - 2]["high"] and c[i]["close"] > e50:
        return 1
    if c[i]["high"] < c[i - 2]["low"] and c[i]["close"] < e50:
        return -1
    return 0


def _fvg_directional_reaction(candle, direction):
    """Replica la parte OHLC di NXS_HasPriceReaction().

    Il secondo gate di NXS_SMCReactionOK dipende invece da g_reaction e dal
    ciclo di vita globale di swing/OB/FVG: non va simulato con un proxy senza
    dichiararlo. Il confronto usa la barra di segnale gia' chiusa.
    """
    o = candle["open"]
    close = candle["close"]
    high = candle["high"]
    low = candle["low"]
    body = abs(close - o)
    candle_range = max(high - low, 1e-12)
    upper_wick = high - max(o, close)
    lower_wick = min(o, close) - low
    if direction > 0:
        pin = lower_wick > body * 1.5 and lower_wick > candle_range * 0.5
        return pin or close > o
    if direction < 0:
        pin = upper_wick > body * 1.5 and upper_wick > candle_range * 0.5
        return pin or close < o
    return False


def sig_fvg_cont_core(c, ind, i):
    """Core FVG_CONT riproducibile senza inventare contesto cross-TF.

    Parita' MQL: la barra chiusa `i` corrisponde a shift 1 e `i-2` a shift 3.
    Include la prima condizione obbligatoria di NXS_SMCReactionOK. Restano
    deliberatamente fuori il trend H1 fisso e l'eventuale contraddizione di
    g_reaction, che richiedono serie/stato esterni al dataset standard.
    """
    if i < 2:
        return 0
    if (c[i]["low"] > c[i - 2]["high"]
            and _fvg_directional_reaction(c[i], 1)):
        return 1
    if (c[i]["high"] < c[i - 2]["low"]
            and _fvg_directional_reaction(c[i], -1)):
        return -1
    return 0


def sig_fvg_cont_ext(c, ind, i):
    # Variante di ricerca storica, NON parita' production: choch_ext aggrega
    # 4 barre del TF di ingresso (H4 -> circa H16), mentre il vero MQL legge
    # sempre g_structH1. Conservata per confrontare i risultati precedenti,
    # ma non registrata come implementazione canonica di FVG_CONT.
    if i < 2:
        return 0
    ext_trend = ind["choch_ext"][0][i]
    if c[i]["low"] > c[i - 2]["high"] and ext_trend == 1:
        return 1
    if c[i]["high"] < c[i - 2]["low"] and ext_trend == -1:
        return -1
    return 0


def _fvg_mit_base_zone(c, ind, i):
    """Zona base a eta' fissa visibile alla chiusura della barra ``i``.

    Alla successiva apertura MQL shift1 corrisponde a Python ``i``, shift5 a
    ``i-4`` e shift7 a ``i-6``. Il vecchio proxy mescolava invece il range
    della barra di rigetto con il BID della giornata successiva.
    """
    atr = ind["atr"][i]
    if not atr or i < 6:
        return None
    h2, l2 = c[i - 4]["high"], c[i - 4]["low"]
    h0, l0 = c[i - 6]["high"], c[i - 6]["low"]
    if l0 > h2 + atr * 0.15:
        return 1, h2, l0
    if h0 < l2 - atr * 0.15:
        return -1, h0, l2
    return None


def sig_fvg_mit(c, ind, i):
    # 06/08 - contratto base causale: il segnale usa soltanto informazioni
    # della D1 chiusa. Il prezzo live della D1 successiva NON puo' essere
    # sostituito col range di questa stessa candela; viene verificato al fill
    # da _fvg_mit_entry_gate tramite STRATEGY_ENTRY_GATES_ALWAYS.
    zone = _fvg_mit_base_zone(c, ind, i)
    if zone is None:
        return 0
    direction, _, _ = zone
    atr = ind["atr"][i]
    c1, o1 = c[i]["close"], c[i]["open"]
    body_abs = abs(c1 - o1)
    rejection_bull = (c1 > o1) and (body_abs > atr * 0.35)
    rejection_bear = (c1 < o1) and (body_abs > atr * 0.35)
    if direction == 1 and rejection_bull:
        return 1
    if direction == -1 and rejection_bear:
        return -1
    return 0


def _fvg_mit_entry_gate(c, ind, i, direction, entry):
    """Proxy conservativo del BID live: solo snapshot all'open successivo.

    Il live puo' entrare nella zona piu' tardi durante la D1. Con sole OHLC D1
    non conosciamo ordine e prezzo intrabar, quindi il motore accetta soltanto
    il caso riproducibile in cui il primo prezzo di esecuzione e' gia' dentro.
    """
    zone = _fvg_mit_base_zone(c, ind, i)
    if zone is None or zone[0] != direction:
        return False
    _, lower, upper = zone
    return lower <= entry <= upper


def _fvg_mit_sl_tp(c, ind, i, direction, entry, atr):
    zone = _fvg_mit_base_zone(c, ind, i)
    if zone is None or zone[0] != direction:
        return None
    _, lower, upper = zone
    if direction == 1:
        return lower - 0.4 * atr, entry + 2.5 * atr
    return upper + 0.4 * atr, entry - 2.5 * atr


def sig_ifvg(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_IFVG_Reversal
    # (MQL5 reale): il concetto di base (gap violato -> flip) era gia'
    # presente, ma mancavano: buffer ATR sul gap (0.2xATR, non un tocco
    # marginale), filtro di forza sulla candela di reazione (corpo>0.3xATR),
    # e la conferma CHoCH - senza queste il proxy prendeva flip deboli che
    # la vera strategia scarta. Mappatura shift MQL5->indice Python (shift1
    # = barra appena chiusa = i): h2/l2=c[i-1], h4/l4=c[i-3], c1/o1=c[i].
    if i < 4:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    h2, l2 = c[i - 1]["high"], c[i - 1]["low"]
    h4, l4 = c[i - 3]["high"], c[i - 3]["low"]
    c1, o1 = c[i]["close"], c[i]["open"]
    body1 = abs(c1 - o1)
    reaction_bear = (c1 < o1) and (body1 > atr * 0.3)
    reaction_bull = (c1 > o1) and (body1 > atr * 0.3)
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    if l2 > h4 + atr * 0.2 and c1 < h4 and reaction_bear and choch_down:
        return -1
    if h2 < l4 - atr * 0.2 and c1 > l4 and reaction_bull and choch_up:
        return 1
    return 0


def _ifvg_sl_tp(c, ind, i, direction, entry, atr):
    h2, l2 = c[i - 1]["high"], c[i - 1]["low"]
    if direction == 1:
        return h2 - 0.5 * atr, entry + 2.4 * atr
    return l2 + 0.5 * atr, entry - 2.4 * atr


def sig_liq_sweep(c, ind, i):
    # sweep del max/min a 20 barre + chiusura di rientro (reversal)
    # NOTA: superata da sig_liq_sweep_ext() il 16/07 - tenuta per riferimento.
    if i < 21:
        return 0
    ph, pl = _hh(c, 20, i - 1), _ll(c, 20, i - 1)
    cur = c[i]
    if ph and cur["high"] > ph and cur["close"] < ph:
        return -1
    if pl and cur["low"] < pl and cur["close"] > pl:
        return 1
    return 0


def sig_liq_sweep_ext(c, ind, i):
    # 16/07 - bug trovato: era l'unica strategia rimasta sul generico
    # "estremo di 20 barre qualsiasi" (sig_liq_sweep sopra) mentre
    # TURTLE_SOUP/SH_BMS_RTO/JUDAS_SWING/LDN_REVERSAL/PO3/AMD_REVERSAL/
    # SILVER_BULLET usano gia' NXS_DetectSweepExt() (PDH/PDL/Asia High-Low),
    # i veri riferimenti di liquidita' ICT. Riusa _sweep_ext_at() (stessa
    # funzione scritta per le 7 strategie a sessione). Test A/B: su 4h senza
    # HTF, PF 0.86->1.32 e DD quasi dimezzato; su D1+HTF (config profilo)
    # il campione cresce 14->141 trade restando positivo - risolve il
    # problema di campione troppo piccolo di LIQ_SWEEP (26 trade reali in
    # 8 anni). Non uniforme su ogni TF, vedi vault per il dettaglio.
    #
    # 16/07 seguito: l'utente ha mostrato 2 esempi reali di trader ICT (screenshot)
    # - in entrambi lo sweep coincide SEMPRE con una vera candela Order Block
    # (corpo forte, "delivery candle"), non un rimbalzo qualsiasi. Aggiunto
    # lo stesso filtro corpo>=0.7xATR gia' usato da TURTLE_SOUP (li' 0.4x,
    # qui serve piu' forte). Test A/B sulla config reale (D1+HTF): PF
    # 1.27->1.63, DD quasi dimezzato (14.25%->6.62%). Migliora su 3 config
    # su 4, peggiora solo sulla combinazione 4h-no-HTF (gia' la migliore
    # trovata prima del fix) - vedi vault per il dettaglio completo.
    # 12/08 audit D1: sess["pdh/pdl"] e' il giorno precedente rispetto alla
    # barra i. E' il contratto causale corretto del fix MQL (D1 shift2 contro
    # la barra-segnale shift1), non il vecchio confronto impossibile fra la
    # barra D1 e il proprio high/low. L'Asia M15 live non e' ricostruibile da
    # questo snapshot D1 e resta una limitazione dichiarata dell'audit.
    sess = ind["sess"]
    sw = _sweep_ext_at(c, ind, i)
    if not sw or not sw["confirmed"]:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    c1, o1 = c[i]["close"], c[i]["open"]
    if abs(c1 - o1) < 0.7 * atr:
        return 0
    if sw["dir"] == 1 and c1 > o1:
        return 1
    if sw["dir"] == -1 and c1 < o1:
        return -1
    return 0


def _liq_sweep_target(c, ind, i, direction, entry, atr, min_rr=1.2, sl_mult=1.5, pick="nearest"):
    """TP dinamico sulla liquidita' OPPOSTA (PDH/PDL/Asia High-Low + ultimo
    swing esterno confermato) invece di un multiplo fisso di ATR - come
    mostrato negli screenshot dell'utente (setup ICT reali: sweep+OB,
    target sul pool di liquidita' del lato opposto). Ritorna None se non
    c'e' un livello valido -> fallback al TP ATR fisso normale.
    16/07: aggiunto swing_ext (ultimo massimo/minimo confermato su TF
    esterno) - PDH/PDL da solo e' spesso troppo vicino su D1 (e' il giorno
    subito prima, non un vero pool di liquidita' distante) e la condizione
    di RR minimo lo scartava quasi sempre."""
    sess = ind["sess"]
    pdh, pdl = sess["pdh"][i], sess["pdl"][i]
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    swing_hi, swing_lo = ind["swing_ext"][0][i], ind["swing_ext"][1][i]
    risk = atr * sl_mult
    if direction == 1:
        cands = [x for x in (pdh, ah, swing_hi) if x is not None and x > entry]
        if not cands:
            return None
        target = min(cands) if pick == "nearest" else max(cands)
        if (target - entry) < min_rr * risk:
            return None
    else:
        cands = [x for x in (pdl, al, swing_lo) if x is not None and x < entry]
        if not cands:
            return None
        target = max(cands) if pick == "nearest" else min(cands)
        if (entry - target) < min_rr * risk:
            return None
    return target


def _judas_swing_target(c, ind, i, direction, entry, atr, min_rr=0, sl_mult=1.5, pick=None):
    # Fedele a NXS_Strat_JudasSwing: tp = MAX(asianHigh, entry+2.5xrisk) per
    # buy / MIN(asianLow, entry-2.5xrisk) per sell - prende il piu' ambizioso.
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    risk = atr * sl_mult
    if direction == 1:
        fixed = entry + 2.5 * risk
        return max(ah, fixed) if ah is not None else fixed
    fixed = entry - 2.5 * risk
    return min(al, fixed) if al is not None else fixed


def _ldn_reversal_target(c, ind, i, direction, entry, atr, min_rr=0, sl_mult=1.5, pick=None):
    # Fedele a NXS_Strat_LondonReversal: tp = MAX(asianHigh, entry+2.0xrisk)
    # per buy / MIN(asianLow, entry-2.0xrisk) per sell.
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    risk = atr * sl_mult
    if direction == 1:
        fixed = entry + 2.5 * risk
        tgt = ah if ah is not None else fixed
        return max(tgt, entry + 2.0 * risk)
    fixed = entry - 2.5 * risk
    tgt = al if al is not None else fixed
    return min(tgt, entry - 2.0 * risk)


def _po3_target(c, ind, i, direction, entry, atr, min_rr=0, sl_mult=1.5, pick=None):
    # Fedele a NXS_Strat_PO3: tp = MAX(asianHigh, entry+2.6xrisk) per buy /
    # MIN(asianLow, entry-2.6xrisk) per sell.
    # 04/08 (15): SUPERATA da _po3_sl_tp - qui il rischio usava il
    # multiplo ATR generico (sl_mult) perche' la vera formula SL non era
    # ancora stata trovata. Ora e' nota (vedi sotto), _po3_sl_tp calcola
    # SL *e* TP insieme sul rischio REALE. Funzione lasciata per
    # compatibilita', non piu' usata di default (vedi STRATEGY_TARGETS_ALWAYS).
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    risk = atr * sl_mult
    if direction == 1:
        fixed = entry + 2.6 * risk
        return max(ah, fixed) if ah is not None else fixed
    fixed = entry - 2.6 * risk
    return min(al, fixed) if al is not None else fixed


def _po3_sl_tp(c, ind, i, direction, entry, atr):
    # 04/08 (15) - trovata la formula SL reale di NXS_Strat_PO3 (prima
    # segnata come backlog aperto, "non trovata durante questo giro" -
    # era in NXS_Strategies_Institutional.mqh, non ancora letto quando fu
    # scritta quella nota): SL da sw.refLow/refHigh (livello dello sweep)
    # +-0.4xATR, TP = il piu' ambizioso tra il livello asiatico opposto e
    # 2.6xR dalla distanza di rischio REALE (non il multiplo ATR generico
    # che usava _po3_target finora).
    sw = _sweep_ext_at(c, ind, i)
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    if not sw:
        return None
    if direction == 1:
        if sw["refLow"] is None:
            return None
        sl = sw["refLow"] - 0.4 * atr
        risk = entry - sl
        if risk <= 0:
            return None
        tgt = ah if ah is not None else (entry + 2.6 * risk)
        return sl, max(tgt, entry + 2.6 * risk)
    if sw["refHigh"] is None:
        return None
    sl = sw["refHigh"] + 0.4 * atr
    risk = sl - entry
    if risk <= 0:
        return None
    tgt = al if al is not None else (entry - 2.6 * risk)
    return sl, min(tgt, entry - 2.6 * risk)


# TP dinamico (livello di liquidita' opposta invece di ATR fisso), due gruppi:
#
# STRATEGY_TARGETS_ALWAYS - e' cosi' che la vera NXS_Strat_* MQL5 calcola
# il TP di queste strategie (MAX/MIN tra target dinamico e multiplo fisso,
# gia' nel codice reale) - applicato SEMPRE, per fedelta', non come test.
# Il primo giro di test del 16/07 sulle 7 strategie a sessione usava per
# errore lo stesso SL/TP ATR generico per tutte, omettendo questa parte
# gia' presente in MQL5 per queste 3.
STRATEGY_TARGETS_ALWAYS = {}
# JUDAS_SWING/LDN_REVERSAL/PO3: tutte superate dalle formule SL+TP complete
# in STRATEGY_SLTP_ALWAYS (_judas_swing_sl_tp/_ldn_reversal_sl_tp/
# _po3_sl_tp, 04/08) - _judas_swing_target/_ldn_reversal_target/
# _po3_target restano definite ma inutilizzate qui (il guard
# "if target_fn and not sltp_fn" le avrebbe comunque saltate).
# STRATEGY_TARGETS_OPTIN - ipotesi TESTATA ma NON presente nel vero
# NXS_Strat_LiqSweep() MQL5 (che usa solo NXS_DefaultSLTP, ATR fisso) -
# testata su richiesta dell'utente (16/07), risultato misto/non decisivo
# (vedi vault Liq Sweep), quindi resta opt-in (use_dynamic_tp=True),
# NON applicata di default.
STRATEGY_TARGETS_OPTIN = {
    "LIQ_SWEEP": _liq_sweep_target,
}


def sig_turtle_soup(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_TurtleSoup
    # (MQL5 reale): usava un falso-breakout su estremo GENERICO a 20 barre,
    # ma la vera strategia (SNXSSweepExt &sw nella firma MQL5) usa il
    # rilevatore di sweep ESTESO gia' disponibile in questo motore via
    # _sweep_ext_at() e gia' usato da altre strategie - TURTLE_SOUP
    # semplicemente non lo riusava. Corretto.
    # 04/08 (15) - secondo giro: il vero MQL5 controlla
    # "sw.sweptPDH || sw.sweptEQH" / "sw.sweptPDL || sw.sweptEQL", non solo
    # PDH/PDL da soli - EQH/EQL (massimi/minimi uguali) mancava del tutto
    # prima di questa sessione, aggiunto ora al rilevatore condiviso.
    atr = ind["atr"][i]
    if not atr:
        return 0
    c1, o1 = c[i]["close"], c[i]["open"]
    body = abs(c1 - o1)
    if body < atr * 0.4:
        return 0
    sw = _sweep_ext_at(c, ind, i)
    if not sw:
        return 0
    if (sw["sweptPDH"] or sw["sweptEQH"]) and c1 < o1 and sw["refHigh"] is not None and c1 < sw["refHigh"]:
        return -1
    if (sw["sweptPDL"] or sw["sweptEQL"]) and c1 > o1 and sw["refLow"] is not None and c1 > sw["refLow"]:
        return 1
    return 0


def _turtle_soup_sl_tp(c, ind, i, direction, entry, atr):
    sw = _sweep_ext_at(c, ind, i)
    if not sw:
        return None
    if direction == 1:
        if sw["refLow"] is None:
            return None
        sl = sw["refLow"] - 0.5 * atr
        risk = entry - sl
        if risk <= 0:
            return None
        return sl, entry + 2.0 * risk
    if sw["refHigh"] is None:
        return None
    sl = sw["refHigh"] + 0.5 * atr
    risk = sl - entry
    if risk <= 0:
        return None
    return sl, entry - 2.0 * risk


def sig_struct_react(c, ind, i):
    # reazione (rifiuto con ombra) su un livello di swing a 20 barre
    atr = ind["atr"][i]
    if not atr or i < 22:
        return 0
    ph, pl = _hh(c, 20, i - 1), _ll(c, 20, i - 1)
    cur = c[i]
    tol = 0.4 * atr
    lw = min(cur["open"], cur["close"]) - cur["low"]
    uw = cur["high"] - max(cur["open"], cur["close"])
    if pl and abs(cur["low"] - pl) < tol and _bull(cur) and lw > _body(cur):
        return 1
    if ph and abs(cur["high"] - ph) < tol and _bear(cur) and uw > _body(cur):
        return -1
    return 0


def sig_malaysian_snr(c, ind, i):
    # rifiuto su S/R basati su chiusura (swing close a 20)
    atr = ind["atr"][i]
    if not atr or i < 22:
        return 0
    closes = ind["close"]
    hi, lo = max(closes[i - 20:i]), min(closes[i - 20:i])
    cur = c[i]
    tol = 0.5 * atr
    if abs(cur["low"] - lo) < tol and _bull(cur):
        return 1
    if abs(cur["high"] - hi) < tol and _bear(cur):
        return -1
    return 0


def sig_ote_cont(c, ind, i):
    # optimal trade entry: ritracciamento 62-79% dell'ultimo swing, nel trend
    if i < 30:
        return 0
    e50, e50p = ind["ema50"][i], ind["ema50"][i - 1]
    if None in (e50, e50p):
        return 0
    shi, slo = _hh(c, 20, i - 1), _ll(c, 20, i - 1)
    if None in (shi, slo) or shi <= slo:
        return 0
    rng, px = shi - slo, c[i]["close"]
    if e50 > e50p and 0.62 <= (shi - px) / rng <= 0.79 and _bull(c[i]):
        return 1
    if e50 < e50p and 0.62 <= (px - slo) / rng <= 0.79 and _bear(c[i]):
        return -1
    return 0


def sig_disp_rebal(c, ind, i):
    # displacement (>2 ATR) poi pullback che la ribilancia -> continuazione
    atr = ind["atr"][i]
    if not atr or i < 6:
        return 0
    for k in range(1, 5):
        cd = c[i - k]
        if _body(cd) <= 2 * atr:
            continue
        mid = (cd["open"] + cd["close"]) / 2
        cur = c[i]
        if _bull(cd) and cur["low"] <= mid and cur["close"] > mid and _bull(cur):
            return 1
        if _bear(cd) and cur["high"] >= mid and cur["close"] < mid and _bear(cur):
            return -1
    return 0


def sig_cisd(c, ind, i):
    # change in state of delivery: rottura dell'estremo dell'ultima serie di 3
    if i < 5:
        return 0
    recent = c[i - 3:i]
    cur = c[i]
    if all(_bear(x) for x in recent) and cur["close"] > max(x["high"] for x in recent):
        return 1
    if all(_bull(x) for x in recent) and cur["close"] < min(x["low"] for x in recent):
        return -1
    return 0


# ---------------------------------------------------------------------------- #
# Strategie a sessione (16/07) - AMD_CONT, AMD_REVERSAL, JUDAS_SWING,
# LDN_REVERSAL, NY_REVERSAL, PO3, SILVER_BULLET. Prima assenti dal motore
# sito ("non testabile", si pensava per limite strutturale dei dati). In
# realta' _fetch_real() scarica gia' candele intraday con timestamp GMT
# reali (vedi sweep multi-TF di TURTLE_SOUP) - il pezzo mancante erano
# queste funzioni, non il dato. Richiedono candele intraday (1h/4h/15m);
# su D1 le sessioni non si distinguono e semplicemente non generano segnali
# (comportamento corretto, non un bug).
#
# Sessioni GMT fedeli a NXS_Sessions.mqh: ASIAN 00-07, LONDON 07-12,
# OVERLAP 12-15, NY 15-20, AFTERNY 20-24.
# AMD fedele a NXS_AMDModel.mqh: state machine per-giorno accumulation ->
# manipulation -> continuation_distribution (2+ close oltre lo stesso lato)
# / reversal_distribution (chiusura di rientro dopo la manipolazione).
# CHoCH: stesso proxy failure-swing gia' usato per TURTLE_SOUP/IFVG (non è
# il vero g_struct fractal-based di MQL5 - approssimazione dichiarata).
def _session_amd_series(candles):
    n = len(candles)
    hour = [None] * n
    date = [None] * n
    for i, cd in enumerate(candles):
        d, hm = cd["time"].split(" ")
        date[i] = d
        hour[i] = int(hm.split(":")[0])

    def _sess(h):
        if h is None:
            return None
        if 0 <= h < 7:
            return "ASIAN"
        if 7 <= h < 12:
            return "LONDON"
        if 12 <= h < 15:
            return "OVERLAP"
        if 15 <= h < 20:
            return "NY"
        return "AFTERNY"

    session = [_sess(h) for h in hour]

    asian_hi_by_date, asian_lo_by_date = {}, {}
    day_hi, day_lo = {}, {}
    for i in range(n):
        d = date[i]
        day_hi[d] = max(day_hi.get(d, -1e18), candles[i]["high"])
        day_lo[d] = min(day_lo.get(d, 1e18), candles[i]["low"])
        if session[i] == "ASIAN":
            asian_hi_by_date[d] = max(asian_hi_by_date.get(d, -1e18), candles[i]["high"])
            asian_lo_by_date[d] = min(asian_lo_by_date.get(d, 1e18), candles[i]["low"])

    dates_sorted = sorted(day_hi.keys())
    pdh_by_date, pdl_by_date = {}, {}
    for idx in range(1, len(dates_sorted)):
        prev = dates_sorted[idx - 1]
        pdh_by_date[dates_sorted[idx]] = day_hi[prev]
        pdl_by_date[dates_sorted[idx]] = day_lo[prev]

    asian_hi = [asian_hi_by_date.get(date[i]) for i in range(n)]
    asian_lo = [asian_lo_by_date.get(date[i]) for i in range(n)]
    pdh = [pdh_by_date.get(date[i]) for i in range(n)]
    pdl = [pdl_by_date.get(date[i]) for i in range(n)]

    amd_phase = [None] * n
    phase, manip_dir, beyond_count, cur_day = None, 0, 0, None
    for i in range(n):
        ah, al = asian_hi[i], asian_lo[i]
        if ah is None or al is None:
            continue
        if date[i] != cur_day:
            cur_day = date[i]
            phase, manip_dir, beyond_count = "ACCUMULATION", 0, 0
        c1 = candles[i]["close"]
        beyond_high, beyond_low = c1 > ah, c1 < al
        if phase == "ACCUMULATION":
            if beyond_high:
                phase, manip_dir, beyond_count = "MANIPULATION", 1, 1
            elif beyond_low:
                phase, manip_dir, beyond_count = "MANIPULATION", -1, 1
        elif phase in ("MANIPULATION", "CONTINUATION_DISTRIBUTION"):
            still_beyond = beyond_high if manip_dir == 1 else beyond_low
            if still_beyond:
                beyond_count += 1
                phase = "CONTINUATION_DISTRIBUTION" if beyond_count >= 2 else "MANIPULATION"
            else:
                phase = "REVERSAL_DISTRIBUTION"
        elif phase == "REVERSAL_DISTRIBUTION":
            opp_beyond = beyond_low if manip_dir == 1 else beyond_high
            if opp_beyond:
                manip_dir, phase, beyond_count = -manip_dir, "MANIPULATION", 1
        amd_phase[i] = (phase, manip_dir)

    return {"hour": hour, "date": date, "session": session,
            "asian_hi": asian_hi, "asian_lo": asian_lo, "pdh": pdh, "pdl": pdl,
            "amd_phase": amd_phase}


def _is_swing_high_at(candles, p, wing):
    if p - wing < 0 or p + wing >= len(candles):
        return False
    h = candles[p]["high"]
    for k in range(1, wing + 1):
        if candles[p + k]["high"] >= h or candles[p - k]["high"] >= h:
            return False
    return True


def _is_swing_low_at(candles, p, wing):
    if p - wing < 0 or p + wing >= len(candles):
        return False
    lo = candles[p]["low"]
    for k in range(1, wing + 1):
        if candles[p + k]["low"] <= lo or candles[p - k]["low"] <= lo:
            return False
    return True


def _find_equal_high(candles, i, wing, tol):
    # Fedele a NXS_FindEqualHigh: la coppia PIU' RECENTE di swing high
    # confermati (wing=3, InpSwingWing) entro tol l'uno dall'altro - non il
    # massimo generico su una finestra. shift wing+1..59 -> python
    # p = i-(shift-1), fino a 8 swing raccolti (nearest-first).
    vals = []
    for s in range(wing + 1, 60):
        if len(vals) >= 8:
            break
        p = i - s + 1
        if p - wing < 0:
            continue
        if _is_swing_high_at(candles, p, wing):
            vals.append(candles[p]["high"])
    for a in range(len(vals)):
        for b in range(a + 1, len(vals)):
            if abs(vals[a] - vals[b]) <= tol:
                return max(vals[a], vals[b])
    return None


def _find_equal_low(candles, i, wing, tol):
    vals = []
    for s in range(wing + 1, 60):
        if len(vals) >= 8:
            break
        p = i - s + 1
        if p - wing < 0:
            continue
        if _is_swing_low_at(candles, p, wing):
            vals.append(candles[p]["low"])
    for a in range(len(vals)):
        for b in range(a + 1, len(vals)):
            if abs(vals[a] - vals[b]) <= tol:
                return min(vals[a], vals[b])
    return None


def _sweep_ext_at_raw(candles, sess, i, atr, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml):
    # 04/08 (15) - fedelta' verificata riga-per-riga con NXS_DetectSweepExt
    # (MQL5 reale, NXS_MarketAnalysis.mqh): il proxy precedente controllava
    # SOLO Asia+PDH/PDL, con una logica di priorita' "vince il livello piu'
    # estremo" che il vero MQL5 non ha - la' l'ordine e' fisso e SEQUENZIALE
    # (Asia -> daily -> weekly -> monthly, ogni blocco sovrascrive
    # INCONDIZIONATAMENTE se scatta, quindi in pratica vince l'ultimo/il piu'
    # raro se piu' livelli scattano sulla stessa barra), con EQH/EQL
    # (massimi/minimi uguali, cluster REALE di 2+ swing entro 0.2xATR, non
    # un proxy) come fallback SOLO se nessun altro livello e' scattato.
    # Livelli settimanali/mensili mancavano del tutto (mai implementati) -
    # aggiunti qui (weekly gia' calcolato altrove per WEEKLY_EXP, monthly
    # nuovo). Questo e' il rilevatore di sweep condiviso da 10+ strategie
    # (TURTLE_SOUP, SILVER_BULLET, SH_BMS_RTO, JUDAS_SWING, LDN_REVERSAL,
    # AMD_REVERSAL, PO3, LIQ_SWEEP...) - la correzione si propaga a tutte.
    if i < 1:
        return None
    h1, l1, c1 = candles[i]["high"], candles[i]["low"], candles[i]["close"]
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    pdh, pdl = sess["pdh"][i], sess["pdl"][i]
    pwh = weekly_pwh[i] if weekly_pwh else None
    pwl = weekly_pwl[i] if weekly_pwl else None
    pmh = monthly_pmh[i] if monthly_pmh else None
    pml = monthly_pml[i] if monthly_pml else None

    d, level, ref_hi, ref_lo, confirmed = 0, 0, None, None, False
    swept_asia_hi = swept_asia_lo = swept_pdh = swept_pdl = False
    swept_pwh = swept_pwl = swept_pmh = swept_pml = swept_eqh = swept_eql = False

    if ah is not None and h1 > ah and c1 < ah:
        swept_asia_hi = True
        d, level, ref_hi, confirmed = -1, ah, ah, True
    if al is not None and l1 < al and c1 > al:
        swept_asia_lo = True
        d, level, ref_lo, confirmed = 1, al, al, True
    if pdh is not None and h1 > pdh and c1 < pdh:
        swept_pdh = True
        d, level, ref_hi, confirmed = -1, pdh, pdh, True
    if pdl is not None and l1 < pdl and c1 > pdl:
        swept_pdl = True
        d, level, ref_lo, confirmed = 1, pdl, pdl, True
    if pwh is not None and h1 > pwh and c1 < pwh:
        swept_pwh = True
        d, level, ref_hi, confirmed = -1, pwh, pwh, True
    if pwl is not None and l1 < pwl and c1 > pwl:
        swept_pwl = True
        d, level, ref_lo, confirmed = 1, pwl, pwl, True
    if pmh is not None and h1 > pmh and c1 < pmh:
        swept_pmh = True
        d, level, ref_hi, confirmed = -1, pmh, pmh, True
    if pml is not None and l1 < pml and c1 > pml:
        swept_pml = True
        d, level, ref_lo, confirmed = 1, pml, pml, True

    a = atr[i] if atr else None
    if a:
        tol = a * 0.2
        eqh = _find_equal_high(candles, i, 3, tol)
        eql = _find_equal_low(candles, i, 3, tol)
        if eqh is not None and h1 > eqh and c1 < eqh:
            swept_eqh = True
            if d == 0:
                d, level, ref_hi, confirmed = -1, eqh, eqh, True
        if eql is not None and l1 < eql and c1 > eql:
            swept_eql = True
            if d == 0:
                d, level, ref_lo, confirmed = 1, eql, eql, True

    if ref_hi is None and (pdh is not None or ah is not None):
        ref_hi = max(x for x in (pdh, ah) if x is not None)
    if ref_lo is None and (pdl is not None or al is not None):
        ref_lo = min(x for x in (pdl, al) if x is not None)

    return {"dir": d, "level": level, "refHigh": ref_hi, "refLow": ref_lo,
            "confirmed": confirmed,
            "sweptAsiaHigh": swept_asia_hi, "sweptAsiaLow": swept_asia_lo,
            "sweptPDH": swept_pdh, "sweptPDL": swept_pdl,
            "sweptPWH": swept_pwh, "sweptPWL": swept_pwl,
            "sweptPMH": swept_pmh, "sweptPML": swept_pml,
            "sweptEQH": swept_eqh, "sweptEQL": swept_eql}


def _sweep_ext_at(candles, ind, i):
    return _sweep_ext_at_raw(candles, ind["sess"], i, ind["atr"],
                              ind["weekly_pwh"], ind["weekly_pwl"],
                              ind["monthly_pmh"], ind["monthly_pml"])


def _choch_at(c, i, look=10):
    # Proxy "grezzo" (rolling-extreme) - lasciato per compatibilita' dov'era
    # gia' usato (TURTLE_SOUP/IFVG test A/B del 16/07 mattina). Superato da
    # _fractal_choch_series()/choch_int-choch_ext per i test successivi.
    if i < 2 * look:
        return (False, False)
    hi_recent = max(x["high"] for x in c[i - look:i])
    hi_older = max(x["high"] for x in c[i - 2 * look:i - look])
    lo_recent = min(x["low"] for x in c[i - look:i])
    lo_older = min(x["low"] for x in c[i - 2 * look:i - look])
    return (lo_recent > lo_older, hi_recent < hi_older)  # (chochUp, chochDown)


# ---------------------------------------------------------------------------- #
# Struttura interna/esterna (16/07) - su richiesta dell'utente: "interna" =
# swing minori sul timeframe di ingresso, "esterna" = swing maggiori su un
# timeframe superiore reale (non solo una finestra piu' larga sullo stesso
# TF). Fedele a NXS_ComputeStructureCore (fractal swing simmetrico, HH+HL/
# LH+LL con isteresi) invece del proxy a rolling-extreme usato finora -
# g_struct/g_structH1 in MQL5 fanno esattamente questo, ma g_structH1 non
# viene mai letta da nessuna strategia (infrastruttura pronta, mai
# collegata - vedi vault NEXUS EA - Audit Fedelta Trigger).
def _fractal_choch_series(candles, wing=3):
    n = len(candles)
    trend = [0] * n
    choch_up = [False] * n
    choch_down = [False] * n
    last_hi = prev_hi = last_lo = prev_lo = None
    cur_trend = 0
    for i in range(n):
        idx = i - wing
        if idx - wing >= 0:
            h, l = candles[idx]["high"], candles[idx]["low"]
            is_hi = all(candles[idx - k]["high"] < h for k in range(1, wing + 1)) and \
                    all(candles[idx + k]["high"] < h for k in range(1, wing + 1))
            is_lo = all(candles[idx - k]["low"] > l for k in range(1, wing + 1)) and \
                    all(candles[idx + k]["low"] > l for k in range(1, wing + 1))
            if is_hi:
                prev_hi, last_hi = last_hi, h
            if is_lo:
                prev_lo, last_lo = last_lo, l
        trend_before = cur_trend
        if None not in (last_hi, prev_hi, last_lo, prev_lo):
            if last_hi > prev_hi and last_lo > prev_lo:
                cur_trend = 1
            elif last_hi < prev_hi and last_lo < prev_lo:
                cur_trend = -1
        c1 = candles[i]["close"]
        cu = last_hi is not None and c1 > last_hi and trend_before == -1
        cd = last_lo is not None and c1 < last_lo and trend_before == 1
        trend[i], choch_up[i], choch_down[i] = cur_trend, cu, cd
    return trend, choch_up, choch_down


def _swing_price_series(candles, wing=3):
    """Prezzo dell'ultimo swing high/low CONFERMATO come di ogni barra
    (stessa logica fractal di _fractal_choch_series, ma qui serve il
    livello di prezzo, non solo il trend/CHoCH) - usato come pool di
    liquidita' piu' significativo di PDH/PDL per il TP dinamico."""
    n = len(candles)
    last_hi_s = [None] * n
    last_lo_s = [None] * n
    last_hi = last_lo = None
    for i in range(n):
        idx = i - wing
        if idx - wing >= 0:
            h, l = candles[idx]["high"], candles[idx]["low"]
            if all(candles[idx - k]["high"] < h for k in range(1, wing + 1)) and \
               all(candles[idx + k]["high"] < h for k in range(1, wing + 1)):
                last_hi = h
            if all(candles[idx - k]["low"] > l for k in range(1, wing + 1)) and \
               all(candles[idx + k]["low"] > l for k in range(1, wing + 1)):
                last_lo = l
        last_hi_s[i], last_lo_s[i] = last_hi, last_lo
    return last_hi_s, last_lo_s


def _external_swing_price_series(candles, factor=4, wing=3):
    """Prezzo dell'ultimo swing high/low su timeframe superiore reale
    (ricampionato), mappato indietro su ogni barra originale con
    forward-fill sull'ultima barra esterna GIA' completata (stesso
    schema di _external_choch_series, niente look-ahead)."""
    n = len(candles)
    resampled = _resample_ohlc(candles, factor)
    r_hi, r_lo = _swing_price_series(resampled, wing=wing)
    ext_hi = [None] * n
    ext_lo = [None] * n
    for i in range(n):
        r_idx = i // factor - 1
        if 0 <= r_idx < len(r_hi):
            ext_hi[i] = r_hi[r_idx]
            ext_lo[i] = r_lo[r_idx]
    return ext_hi, ext_lo


def _resample_ohlc(candles, factor):
    out = []
    n = len(candles) - (len(candles) % factor)
    for i in range(0, n, factor):
        g = candles[i:i + factor]
        out.append({"time": g[0]["time"], "open": g[0]["open"],
                     "high": max(x["high"] for x in g), "low": min(x["low"] for x in g),
                     "close": g[-1]["close"]})
    return out


def _external_choch_series(candles, factor=4, wing=3):
    """CHoCH/trend su timeframe superiore reale (resample di `factor`
    candele), mappato indietro su ogni barra originale con forward-fill
    (solo l'ultima barra esterna GIA' completata, niente look-ahead).
    Ritorna (trend, chochUp, chochDown) come _fractal_choch_series()."""
    n = len(candles)
    resampled = _resample_ohlc(candles, factor)
    r_trend, r_up, r_down = _fractal_choch_series(resampled, wing=wing)
    ext_trend = [0] * n
    ext_up = [False] * n
    ext_down = [False] * n
    for i in range(n):
        r_idx = i // factor - 1   # ultima barra esterna completata prima di i
        if 0 <= r_idx < len(r_up):
            ext_trend[i] = r_trend[r_idx]
            ext_up[i] = r_up[r_idx]
            ext_down[i] = r_down[r_idx]
    return ext_trend, ext_up, ext_down


def sig_amd_cont(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_AMD_Continuation
    # (MQL5 reale): il retest usava la CLOSE per entrambe le condizioni
    # (rottura E retest) - la stessa imprecisione che l'MQL5 aveva gia'
    # corretto il 17/07 ("mescolava close della barra 1 con bid live - due
    # punti temporali diversi"). MQL5 usa il LOW della barra per il retest
    # (l1 <= asianHigh+atr*0.6), non la close - un vero "tocco" della
    # fascia, non "la chiusura e' rimasta vicina". Corretto qui.
    sess = ind["sess"]
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    if ah is None or al is None or i < 1:
        return 0
    ph = sess["amd_phase"][i]
    if ph is None or ph[0] != "CONTINUATION_DISTRIBUTION":
        return 0
    if sess["session"][i] not in ("LONDON", "OVERLAP", "NY"):
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    e200, e200p = ind["ema200"][i], ind["ema200"][i - 1] if i > 0 else None
    htf_bull_or_neutral = e200 is None or e200p is None or c[i]["close"] >= e200 or e200 >= e200p
    htf_bear_or_neutral = e200 is None or e200p is None or c[i]["close"] <= e200 or e200 <= e200p
    c1, l1, h1 = c[i]["close"], c[i]["low"], c[i]["high"]
    if c1 > ah and l1 <= ah + atr * 0.6 and htf_bull_or_neutral:
        return 1
    if c1 < al and h1 >= al - atr * 0.6 and htf_bear_or_neutral:
        return -1
    return 0


def _amd_cont_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_Strat_AMD_Continuation: SL = min(asianHigh-0.3xATR, mid)
    # per buy (max per sell), TP = entry +/- 2.4x la distanza di rischio
    # COSI' CALCOLATA - non un multiplo ATR libero come usava prima il
    # motore (quel parametro, ottimizzato in una Fase 6 precedente, non
    # esiste nella forma testata nell'EA reale - vedi AMD_CONT_DEEPDIVE.md).
    sess = ind["sess"]
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    if ah is None or al is None:
        return None
    mid = (ah + al) / 2.0
    if direction == 1:
        sl = min(ah - 0.3 * atr, mid)
        risk = entry - sl
        if risk <= 0:
            return None
        return sl, entry + 2.4 * risk
    sl = max(al + 0.3 * atr, mid)
    risk = sl - entry
    if risk <= 0:
        return None
    return sl, entry - 2.4 * risk


def sig_amd_reversal(c, ind, i):
    # 04/08 - fedelta': usava _choch_at() (proxy rozzo a estremo mobile,
    # gia' superato per altre strategie) invece del vero CHoCH frattale
    # (ind["choch_int"], NXS_ComputeStructureCore fedele) - condizioni
    # d'ingresso gia' corrette, solo il CHoCH era quello vecchio.
    sess = ind["sess"]
    ph = sess["amd_phase"][i] if i < len(sess["amd_phase"]) else None
    if ph is None or ph[0] != "REVERSAL_DISTRIBUTION":
        return 0
    sw = _sweep_ext_at(c, ind, i)
    if not sw:
        return 0
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    if sw["sweptAsiaHigh"] and choch_down:
        return -1
    if sw["sweptAsiaLow"] and choch_up:
        return 1
    return 0


def _amd_reversal_sl_tp(c, ind, i, direction, entry, atr):
    sw = _sweep_ext_at(c, ind, i)
    if not sw:
        return None
    if direction == 1:
        if sw["refLow"] is None:
            return None
        return sw["refLow"] - 0.5 * atr, entry + 2.5 * atr
    if sw["refHigh"] is None:
        return None
    return sw["refHigh"] + 0.5 * atr, entry - 2.5 * atr


def sig_judas_swing(c, ind, i):
    # 04/08 - fedelta': stesso swap CHoCH di sopra (_choch_at -> reale).
    # 04/08 (15) - secondo giro: il vero MQL5 controlla
    # "sw.sweptAsiaLow || sw.sweptPDL || sw.sweptEQL || l1<asianLow"
    # (mirror per sweptAsiaHigh/PDH/EQH) - mancavano PDL/PDH e EQL/EQH,
    # qui c'era solo il check Asia + il fallback sul wick grezzo.
    sess = ind["sess"]
    if sess["session"][i] not in ("LONDON", "NY"):
        return 0
    h = sess["hour"][i]
    # v2.0: London open 7-10 GMT, NY open 12-15 GMT (kill zone di apertura)
    if not ((7 <= h < 10) or (12 <= h < 15)):
        return 0
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    if ah is None or al is None:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    sw = _sweep_ext_at(c, ind, i)
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    c1, l1, h1 = c[i]["close"], c[i]["low"], c[i]["high"]
    wicked_down = (sw and (sw["sweptAsiaLow"] or sw["sweptPDL"] or sw["sweptEQL"])) or l1 < al
    if wicked_down and c1 > al and choch_up:
        return 1
    wicked_up = (sw and (sw["sweptAsiaHigh"] or sw["sweptPDH"] or sw["sweptEQH"])) or h1 > ah
    if wicked_up and c1 < ah and choch_down:
        return -1
    return 0


def _judas_swing_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_Strat_JudasSwing: SL da min/max(low/high barra, asia) +-
    # 0.4xATR, TP = il piu' ambizioso tra il livello asiatico opposto e
    # 2.5xR dalla distanza di rischio REALE (non un multiplo ATR fisso).
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    if ah is None or al is None:
        return None
    l1, h1 = c[i]["low"], c[i]["high"]
    if direction == 1:
        sl = min(l1, al) - 0.4 * atr
        risk = entry - sl
        if risk <= 0:
            return None
        return sl, max(ah, entry + 2.5 * risk)
    sl = max(h1, ah) + 0.4 * atr
    risk = sl - entry
    if risk <= 0:
        return None
    return sl, min(al, entry - 2.5 * risk)


def sig_ldn_reversal(c, ind, i):
    # 04/08 - fedelta': stesso swap CHoCH di sopra.
    # 04/08 (15) - secondo giro: il vero MQL5 controlla anche sw.sweptEQH/
    # sweptEQL ("sw.sweptAsiaHigh || sw.sweptPDH || sw.sweptEQH"), mancava
    # prima di questa sessione (EQH/EQL non esisteva nel rilevatore).
    sess = ind["sess"]
    if sess["session"][i] not in ("LONDON", "OVERLAP"):
        return 0
    sw = _sweep_ext_at(c, ind, i)
    if not sw or not sw["confirmed"]:
        return 0
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    c1 = c[i]["close"]
    if (sw["sweptAsiaHigh"] or sw["sweptPDH"] or sw["sweptEQH"]) and c1 < sw["refHigh"] and choch_down:
        return -1
    if (sw["sweptAsiaLow"] or sw["sweptPDL"] or sw["sweptEQL"]) and c1 > sw["refLow"] and choch_up:
        return 1
    return 0


def _ldn_reversal_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_Strat_LondonReversal: SL dal livello di sweep +-0.5xATR,
    # TP = il piu' ambizioso tra il livello asiatico opposto (o 2.5xR se
    # assente) e 2.0xR dalla distanza di rischio reale.
    sw = _sweep_ext_at(c, ind, i)
    ah, al = ind["sess"]["asian_hi"][i], ind["sess"]["asian_lo"][i]
    if not sw:
        return None
    if direction == 1:
        if sw["refLow"] is None:
            return None
        sl = sw["refLow"] - 0.5 * atr
        risk = entry - sl
        if risk <= 0:
            return None
        tgt = ah if ah is not None else (entry + 2.5 * risk)
        return sl, max(tgt, entry + 2.0 * risk)
    if sw["refHigh"] is None:
        return None
    sl = sw["refHigh"] + 0.5 * atr
    risk = sl - entry
    if risk <= 0:
        return None
    tgt = al if al is not None else (entry - 2.5 * risk)
    return sl, min(tgt, entry - 2.0 * risk)


def sig_ny_reversal(c, ind, i, look=48):
    # 04/08 - fedelta' PARZIALE: stesso swap CHoCH di sopra fatto, MA la
    # vera NXS_Strat_NYReversal calcola l'alto/basso della sessione Londra
    # aggregando dati M5 con conversione BST/UTC esplicita - questo motore
    # lavora su UNA sola serie di candele (qualunque TF stia girando), non
    # ha accesso a M5 quando gira su H4/D1. L'approssimazione qui (finestra
    # di `look` barre del TF corrente con ora 6-12) resta un proxy, non la
    # vera aggregazione M5 - vedi NQROS_IDEA_BACKLOG.md.
    sess = ind["sess"]
    if sess["session"][i] not in ("NY", "OVERLAP"):
        return 0
    if i < look:
        return 0
    london_hi, london_lo = None, None
    for k in range(1, look + 1):
        j = i - k
        if j < 0:
            break
        if sess["hour"][j] is not None and 6 <= sess["hour"][j] < 12:
            hh, ll = c[j]["high"], c[j]["low"]
            london_hi = hh if london_hi is None else max(london_hi, hh)
            london_lo = ll if london_lo is None else min(london_lo, ll)
    if london_hi is None or london_lo is None:
        return 0
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    c1, h1, l1 = c[i]["close"], c[i]["high"], c[i]["low"]
    if h1 > london_hi and c1 < london_hi and choch_down:
        return -1
    if l1 < london_lo and c1 > london_lo and choch_up:
        return 1
    return 0


def _ny_reversal_sl_tp(c, ind, i, direction, entry, atr, look=48):
    sess = ind["sess"]
    london_hi, london_lo = None, None
    for k in range(1, look + 1):
        j = i - k
        if j < 0:
            break
        if sess["hour"][j] is not None and 6 <= sess["hour"][j] < 12:
            hh, ll = c[j]["high"], c[j]["low"]
            london_hi = hh if london_hi is None else max(london_hi, hh)
            london_lo = ll if london_lo is None else min(london_lo, ll)
    if london_hi is None or london_lo is None:
        return None
    l1, h1 = c[i]["low"], c[i]["high"]
    if direction == 1:
        sl = l1 - 0.5 * atr
        risk = entry - sl
        if risk <= 0:
            return None
        return sl, max(london_hi, entry + 2.5 * risk)
    sl = h1 + 0.5 * atr
    risk = sl - entry
    if risk <= 0:
        return None
    return sl, min(london_lo, entry - 2.5 * risk)


def sig_po3(c, ind, i):
    # 04/08 - fedelta' PARZIALE: stesso swap CHoCH di sopra fatto. Il TP e'
    # gia' strutturale via _po3_target (STRATEGY_TARGETS_ALWAYS); il SL
    # resta il multiplo ATR generico - non ho trovato la formula SL reale
    # di NXS_Strat_PO3 durante questo giro, vedi NQROS_IDEA_BACKLOG.md.
    sess = ind["sess"]
    ah, al = sess["asian_hi"][i], sess["asian_lo"][i]
    if ah is None or al is None:
        return 0
    atr = ind["atr"][i]
    if not atr:
        return 0
    c1, o1 = c[i]["close"], c[i]["open"]
    if abs(c1 - o1) < atr * 0.6:
        return 0
    sw = _sweep_ext_at(c, ind, i)
    choch_up, choch_down = ind["choch_int"][1][i], ind["choch_int"][2][i]
    if sw and sw["sweptAsiaLow"] and c1 > al and c1 > o1 and choch_up:
        return 1
    if sw and sw["sweptAsiaHigh"] and c1 < ah and c1 < o1 and choch_down:
        return -1
    return 0


def _us_dst_start_end(year):
    """Prima domenica di novembre e 2a di marzo (regola USA EDT/EST, DIVERSA
    dalla BST inglese) - granularita' a livello di data (non l'ora esatta
    delle 2:00 locali del cambio), coerente con la precisione oraria gia'
    usata dal resto del motore (sessioni dedotte dal timestamp della
    candela)."""
    import datetime as _dt
    d = _dt.date(year, 3, 1)
    first_sun_mar = d + _dt.timedelta(days=(6 - d.weekday()) % 7)
    dst_start = first_sun_mar + _dt.timedelta(days=7)   # 2a domenica di marzo
    d2 = _dt.date(year, 11, 1)
    dst_end = d2 + _dt.timedelta(days=(6 - d2.weekday()) % 7)   # 1a domenica di novembre
    return dst_start, dst_end


def _is_us_edt(date_str):
    import datetime as _dt
    d = _dt.datetime.strptime(date_str, "%Y-%m-%d").date()
    start, end = _us_dst_start_end(d.year)
    return start <= d < end


def _silver_bullet_series(candles, sess, atr, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_SilverBullet/
    # NXS_SB_UpdateSide (MQL5 reale): la vera Silver Bullet e' una state
    # machine a 3 stadi su piu' barre (IDLE -> SWEPT -> WAITING_RETURN),
    # non un segnale a barra singola come faceva il proxy precedente (sparava
    # subito al solo sweep-in-killzone, saltando displacement/BOS/FVG/
    # ritorno - confermato anche contro fonti ICT pubbliche esterne, vedi
    # SILVER_BULLET_DEEPDIVE.md). Precalcolato qui (come choch_int/swing_ext)
    # perche' la logica ha memoria fra barre, cosa che le sig_*() stateless
    # del motore non supportano.
    #
    # Mappatura shift MQL5 -> indice Python (questo motore lavora solo su
    # barre chiuse, shift1 MQL5 = barra i corrente):
    #   shift1 (barra appena chiusa)      -> i
    #   shift2 (candela di displacement)  -> i-1
    #   shift3 (candela1 del FVG)         -> i-2
    #   finestra swing (shift 3..14)      -> candles[i-13 : i-1]
    MAX_BARS = 15          # InpSB_MaxBars
    DISP_BODY_ATR = 0.8    # InpSB_DispBodyATR
    SWING_LOOKBACK = 12    # InpSB_SwingLookback
    IDLE, SWEPT, WAITING = 0, 1, 2
    n = len(candles)
    out_sig = [0] * n
    out_level = [None] * n
    st = {d: {"state": IDLE, "bars_waited": 0, "sweep_level": None,
               "fvg_lo": None, "fvg_hi": None} for d in (1, -1)}

    def in_killzone(i):
        h = sess["hour"][i]
        if h is None:
            return False
        edt = _is_us_edt(sess["date"][i])
        kz_ldn_open = (7 <= h < 8) if edt else (8 <= h < 9)     # 03-04 ET
        kz_am = (14 <= h < 15) if edt else (15 <= h < 16)       # 10-11 ET
        kz_pm = (18 <= h < 19) if edt else (19 <= h < 20)       # 14-15 ET
        return kz_ldn_open or kz_am or kz_pm

    for i in range(14, n):
        a = atr[i]
        if not a:
            continue
        for d in (1, -1):
            s = st[d]
            if s["state"] == IDLE:
                sw = _sweep_ext_at_raw(candles, sess, i, atr, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml)
                if in_killzone(i) and sw and sw["confirmed"] and sw["dir"] == d:
                    s["state"], s["bars_waited"], s["sweep_level"] = SWEPT, 0, sw["level"]
                continue
            if s["state"] == SWEPT:
                s["bars_waited"] += 1
                if s["bars_waited"] > MAX_BARS:
                    s["state"] = IDLE
                    continue
                o2, c2 = candles[i - 1]["open"], candles[i - 1]["close"]
                body2 = abs(c2 - o2)
                right_color = (c2 > o2) if d == 1 else (c2 < o2)
                if body2 < a * DISP_BODY_ATR or not right_color:
                    continue
                window = candles[max(0, i - 1 - SWING_LOOKBACK):i - 1]
                if not window:
                    continue
                swing_ref = max(x["high"] for x in window) if d == 1 else min(x["low"] for x in window)
                bos = (c2 > swing_ref) if d == 1 else (c2 < swing_ref)
                if not bos:
                    continue
                c1_high, c1_low = candles[i - 2]["high"], candles[i - 2]["low"]
                c3_high, c3_low = candles[i]["high"], candles[i]["low"]
                if d == 1 and c3_low > c1_high:
                    s["fvg_lo"], s["fvg_hi"] = c1_high, c3_low
                    s["state"], s["bars_waited"] = WAITING, 0
                elif d == -1 and c3_high < c1_low:
                    s["fvg_lo"], s["fvg_hi"] = c3_high, c1_low
                    s["state"], s["bars_waited"] = WAITING, 0
                continue
            if s["state"] == WAITING:
                s["bars_waited"] += 1
                if s["bars_waited"] > MAX_BARS:
                    s["state"] = IDLE
                    continue
                c1 = candles[i]["close"]
                if (d == 1 and c1 < s["sweep_level"]) or (d == -1 and c1 > s["sweep_level"]):
                    s["state"] = IDLE
                    continue
                if s["fvg_hi"] is None or s["fvg_hi"] <= s["fvg_lo"]:
                    continue
                lo, hi = candles[i]["low"], candles[i]["high"]
                if hi < s["fvg_lo"] or lo > s["fvg_hi"]:
                    continue
                out_sig[i] = d
                out_level[i] = s["sweep_level"]
                s["state"] = IDLE
    return out_sig, out_level


def sig_silver_bullet(c, ind, i):
    return ind["sb_signal"][i]


def _silver_bullet_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_SB_UpdateSide: SL = sweepLevel -/+ 0.6xATR, TP a multiplo
    # ATR FISSO dall'entry (2.8x, via _smc_tp in MQL5 - non un R-multiplo
    # dello stop, la stessa distinzione gia' documentata per altre
    # strategie SMC in questa sessione).
    level = ind["sb_sweep_level"][i]
    if level is None:
        return None
    if direction == 1:
        return level - 0.6 * atr, entry + 2.8 * atr
    return level + 0.6 * atr, entry - 2.8 * atr


def _ob_series(candles, atr, *, swing_lookback=15, max_wait=20,
               displacement_atr=1.2, origin_lookback=6,
               zone_mode="body", retest_mode="color", require_fvg=False,
               return_diagnostics=False):
    # Core causale di NXS_OB_UpdateSide (MQL5 reale, condivisa da ORDER_BLOCK
    # e OB_MIT): un order block e'
    # un impulso (body>=1.2xATR, 3-10 barre fa) che ROMPE uno swing di
    # riferimento a 15 barre pre-impulso (BOS, non un impulso qualsiasi) -
    # la zona di retest e' l'ultima candela di colore OPPOSTO prima
    # dell'impulso (fino a 6 barre indietro; se non esiste, la zona NON
    # nasce), NON il body dell'impulso come faceva il proxy
    # precedente. Poi si aspetta un ritorno nella zona (fino a
    # InpOB_MaxWaitBars=20 barre) con una candela di rejection - one-shot,
    # la zona e' consumata al primo retest valido o alla scadenza/
    # invalidazione. Precalcolato qui (come sb_signal) perche' la zona
    # attiva ha memoria fra barre, cosa che le sig_*() stateless non
    # supportano.
    #
    # Convenzione offline: i e' la barra corrente usata come proxy del
    # prezzo BID intrabar. La validazione/rejection usa i-1, come shift 1
    # del MQL5; il displacement shift 3..10 corrisponde a i-3..i-10. Il
    # backtest apre poi alla open di i+1: e' causale ma piu' conservativo
    # del fill live intrabar del vero EA.
    #
    # Fedelta' PARZIALE dichiarata: il vero wrapper applica anche H1 fisso e
    # NXS_SMCReactionOK (motore "reazione" globale che scansiona TUTTE le
    # zone OB/FVG attive dell'EA, NXS_Reaction.mqh) come ulteriore filtro
    # sopra la candela di rejection gia' richiesta qui - e' un sottosistema
    # separato e ampio (multi-strategia, non specifico di OB), non
    # riprodotto in questo giro. Stesso tipo di limite gia' accettato
    # esplicitamente per NY_REVERSAL (M5 cross-TF).
    if zone_mode not in ("body", "full_range"):
        raise ValueError("zone_mode deve essere 'body' o 'full_range'")
    if retest_mode not in ("color", "midpoint", "pin_clv"):
        raise ValueError("retest_mode deve essere 'color', 'midpoint' o 'pin_clv'")
    n = len(candles)
    out_sig = [0] * n
    diagnostics = Counter()
    st = {d: {"active": False, "lo": None, "hi": None, "bars_waited": 0} for d in (1, -1)}
    warmup = max(swing_lookback + 10, 20)
    for i in range(warmup, n):
        a = atr[i]
        if not a:
            continue
        for d in (1, -1):
            s = st[d]
            if not s["active"]:
                diagnostics["side_scan_bars"] += 1
                for shift in range(3, 11):
                    diagnostics["shift_checks"] += 1
                    idx = i - shift
                    if idx - swing_lookback < 0:
                        continue
                    cd = candles[idx]
                    body = abs(cd["close"] - cd["open"])
                    if body < displacement_atr * a:
                        continue
                    diagnostics["displacement_body_pass"] += 1
                    right_color = (cd["close"] > cd["open"]) if d == 1 else (cd["close"] < cd["open"])
                    if not right_color:
                        continue
                    diagnostics["direction_color_pass"] += 1
                    window = candles[idx - swing_lookback:idx]
                    swing_ref = max(x["high"] for x in window) if d == 1 else min(x["low"] for x in window)
                    bos = (cd["close"] > swing_ref) if d == 1 else (cd["close"] < swing_ref)
                    if not bos:
                        continue
                    diagnostics["bos_pass"] += 1
                    if require_fvg:
                        if idx - 1 < 0 or idx + 1 >= n:
                            continue
                        has_fvg = (
                            candles[idx + 1]["low"] > candles[idx - 1]["high"]
                            if d == 1 else
                            candles[idx + 1]["high"] < candles[idx - 1]["low"]
                        )
                        if not has_fvg:
                            continue
                        diagnostics["fvg_pass"] += 1
                    origin = None
                    for k in range(1, origin_lookback + 1):
                        idx2 = idx - k
                        if idx2 < 0:
                            break
                        ck = candles[idx2]
                        opposite = (ck["close"] < ck["open"]) if d == 1 else (ck["close"] > ck["open"])
                        if opposite:
                            origin = ck
                            break
                    if origin is None:
                        diagnostics["origin_missing_after_bos"] += 1
                        continue
                    diagnostics["origin_found"] += 1
                    if zone_mode == "full_range":
                        s["lo"], s["hi"] = origin["low"], origin["high"]
                    else:
                        s["lo"] = min(origin["open"], origin["close"])
                        s["hi"] = max(origin["open"], origin["close"])
                    s["active"], s["bars_waited"] = True, 0
                    diagnostics["zone_activations"] += 1
                    break
                continue
            s["bars_waited"] += 1
            if s["bars_waited"] > max_wait:
                s["active"] = False
                diagnostics["expired"] += 1
                continue
            prev = candles[i - 1]
            c1 = prev["close"]
            if (d == 1 and c1 < s["lo"]) or (d == -1 and c1 > s["hi"]):
                s["active"] = False
                diagnostics["invalidated"] += 1
                continue
            if s["hi"] is None or s["hi"] <= s["lo"]:
                diagnostics["invalid_zone"] += 1
                continue
            lo_b, hi_b = candles[i]["low"], candles[i]["high"]
            if hi_b < s["lo"] or lo_b > s["hi"]:
                diagnostics["no_touch"] += 1
                continue
            diagnostics["zone_touches"] += 1
            if retest_mode == "midpoint":
                midpoint = (s["lo"] + s["hi"]) / 2.0
                if not (lo_b <= midpoint <= hi_b):
                    diagnostics["midpoint_not_touched"] += 1
                    continue
            o1 = prev["open"]
            rejection = (c1 > o1) if d == 1 else (c1 < o1)
            if rejection and retest_mode == "pin_clv":
                rng = prev["high"] - prev["low"]
                body1 = abs(c1 - o1)
                if rng <= 0:
                    rejection = False
                elif d == 1:
                    lower_wick = min(o1, c1) - prev["low"]
                    close_location = (c1 - prev["low"]) / rng
                    rejection = lower_wick >= body1 and close_location >= 0.65
                else:
                    upper_wick = prev["high"] - max(o1, c1)
                    close_location = (c1 - prev["low"]) / rng
                    rejection = upper_wick >= body1 and close_location <= 0.35
            if not rejection:
                diagnostics["rejection_failed"] += 1
                continue
            if out_sig[i] == 0:  # stesso ordine BUY -> SELL del wrapper MQL5
                out_sig[i] = d
                diagnostics["signals"] += 1
            s["active"] = False
            if out_sig[i] != 0:
                break
    if return_diagnostics:
        return out_sig, dict(diagnostics)
    return out_sig


def _shbms_series(candles, sess, atr, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_SHBMS_UpdateSide
    # (SH_BMS_RTO, MQL5 reale - gia' riscritta come state machine nel
    # codice MQL5 il 17/07, mai portata qui: il proxy Python usava
    # sig_ob_mit, una logica di TUTT'ALTRA strategia). Sequenza reale:
    # sweep di liquidita' (stesso rilevatore esteso PDH/PDL/Asia gia' usato
    # da TURTLE_SOUP) -> entro InpSHBMS_MaxMSSBars=20 barre, un vero
    # MSS/BOS (corpo>=0.8xATR che rompe lo swing pre-sweep a 15 barre) ->
    # zona d'origine (ultima candela di colore opposto prima dell'MSS,
    # fallback l'MSS stesso) -> attesa del primo ritorno nella zona (fino
    # a InpSHBMS_MaxWaitBars=15 barre) = entry. Vincolo causale
    # sweep<MSS<retest garantito per costruzione (si avanza di stato solo
    # su barre chiuse successive, mai sullo stesso "tick").
    SWING_LOOKBACK = 15   # InpSHBMS_SwingLookback
    MAX_MSS_BARS = 20      # InpSHBMS_MaxMSSBars
    MAX_WAIT = 15           # InpSHBMS_MaxWaitBars
    DISP_BODY_ATR = 0.8    # InpSHBMS_DispBodyATR
    IDLE, SWEPT, WAITING = 0, 1, 2
    n = len(candles)
    out_sig = [0] * n
    out_ref = [None] * n
    st = {d: {"state": IDLE, "bars_waited": 0, "sweep_level": None,
              "swing_ref": None, "origin_lo": None, "origin_hi": None} for d in (1, -1)}

    for i in range(16, n):
        a = atr[i]
        if not a:
            continue
        sw = _sweep_ext_at_raw(candles, sess, i, atr, weekly_pwh, weekly_pwl, monthly_pmh, monthly_pml)
        for d in (1, -1):
            s = st[d]
            if s["state"] == IDLE:
                if sw and sw["confirmed"] and sw["dir"] == d:
                    window = candles[max(0, i - SWING_LOOKBACK):i]
                    if not window:
                        continue
                    s["swing_ref"] = max(x["high"] for x in window) if d == 1 else min(x["low"] for x in window)
                    s["sweep_level"] = sw["level"]
                    s["state"], s["bars_waited"] = SWEPT, 0
                continue
            if s["state"] == SWEPT:
                c1 = candles[i]["close"]
                if (d == 1 and c1 < s["sweep_level"]) or (d == -1 and c1 > s["sweep_level"]):
                    s["state"] = IDLE
                    continue
                s["bars_waited"] += 1
                if s["bars_waited"] > MAX_MSS_BARS:
                    s["state"] = IDLE
                    continue
                o1 = candles[i]["open"]
                body1 = abs(c1 - o1)
                if s["swing_ref"] is None:
                    continue
                mss = (c1 > s["swing_ref"] and body1 >= a * DISP_BODY_ATR) if d == 1 \
                    else (c1 < s["swing_ref"] and body1 >= a * DISP_BODY_ATR)
                if not mss:
                    continue
                origin = candles[i]
                for k in range(1, 6):
                    idx2 = i - k
                    if idx2 < 0:
                        break
                    ck = candles[idx2]
                    opposite = (ck["close"] < ck["open"]) if d == 1 else (ck["close"] > ck["open"])
                    if opposite:
                        origin = ck
                        break
                s["origin_lo"] = min(origin["open"], origin["close"])
                s["origin_hi"] = max(origin["open"], origin["close"])
                s["state"], s["bars_waited"] = WAITING, 0
                continue
            # WAITING_RETURN
            s["bars_waited"] += 1
            if s["bars_waited"] > MAX_WAIT:
                s["state"] = IDLE
                continue
            c1 = candles[i]["close"]
            if (d == 1 and c1 < s["sweep_level"]) or (d == -1 and c1 > s["sweep_level"]):
                s["state"] = IDLE
                continue
            if s["origin_hi"] is None or s["origin_hi"] <= s["origin_lo"]:
                continue
            lo_b, hi_b = candles[i]["low"], candles[i]["high"]
            if hi_b < s["origin_lo"] or lo_b > s["origin_hi"]:
                continue
            out_sig[i] = d
            out_ref[i] = min(s["sweep_level"], s["origin_lo"]) if d == 1 else max(s["sweep_level"], s["origin_hi"])
            s["state"] = IDLE
    return out_sig, out_ref


def sig_sh_bms_rto(c, ind, i):
    return ind["shbms_signal"][i]


def _shbms_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_SHBMS_UpdateSide: SL = min/max(sweepLevel, zona
    # d'origine) -/+ 0.5xATR, TP a multiplo ATR FISSO (2.6x, via _smc_tp -
    # non un R-multiplo dello stop).
    ref = ind["shbms_ref"][i]
    if ref is None:
        return None
    if direction == 1:
        return ref - 0.5 * atr, entry + 2.6 * atr
    return ref + 0.5 * atr, entry - 2.6 * atr


def sig_sms_bms_rto(c, ind, i):
    # 04/08 - fedelta' verificata riga-per-riga con NXS_Strat_SMS_BMS_RTO
    # (MQL5 reale): a differenza di SH_BMS_RTO, NON e' una state machine
    # multi-barra - e' un controllo composito sulla STESSA barra: failure
    # swing (HL/LH: gli ultimi 10 bar non fanno un nuovo estremo rispetto
    # ai 20 precedenti) + CHoCH strutturale nella direzione opposta al
    # failure swing + candela di rejection + prezzo tornato nella meta'
    # giusta del range [hi_recent..lo_recent]. Il proxy precedente
    # condivideva sig_ob_mit (sweep+BOS generico) - logica completamente
    # diversa da quella reale.
    atr = ind["atr"][i]
    if not atr or i < 30:
        return 0
    c1, o1 = c[i]["close"], c[i]["open"]
    body_abs = abs(c1 - o1)
    rejection_bull = c1 > o1 and body_abs > atr * 0.3
    rejection_bear = c1 < o1 and body_abs > atr * 0.3
    win_a = c[i - 9:i + 1]      # shift 1..10 (piu' recente)
    win_b = c[i - 29:i - 9]     # shift 11..30 (precedente)
    hi_recent, lo_recent = max(x["high"] for x in win_a), min(x["low"] for x in win_a)
    hi_older, lo_older = max(x["high"] for x in win_b), min(x["low"] for x in win_b)
    failure_low = lo_recent > lo_older    # HL = fallito un nuovo minimo
    failure_high = hi_recent < hi_older   # LH = fallito un nuovo massimo
    mid = (hi_recent + lo_recent) / 2
    choch_up, choch_down = ind["choch_int"][1], ind["choch_int"][2]
    bid = c1
    if failure_low and choch_up[i] and rejection_bull and bid <= mid:
        return 1
    if failure_high and choch_down[i] and rejection_bear and bid >= mid:
        return -1
    return 0


def _sms_bms_sl_tp(c, ind, i, direction, entry, atr):
    # Fedele a NXS_Strat_SMS_BMS_RTO: SL dall'estremo recente (10 barre)
    # -/+ 0.5xATR, TP a multiplo ATR FISSO (2.6x).
    win_a = c[i - 9:i + 1]
    if direction == 1:
        lo_recent = min(x["low"] for x in win_a)
        return lo_recent - 0.5 * atr, entry + 2.6 * atr
    hi_recent = max(x["high"] for x in win_a)
    return hi_recent + 0.5 * atr, entry - 2.6 * atr


# --------------------------------------------------------------------------- #
# SCALP / profit-taker (v2.3.0) - pensate per M15/M30: ingressi veloci, TP
# stretto. Registrate nel motore per l'ottimizzazione multi-TF sui TF bassi.
# --------------------------------------------------------------------------- #
def sig_scalp_ema(c, ind, i):
    # Momentum pop: EMA5 incrocia EMA9 nel senso del micro-trend (EMA20),
    # con RSI7 non estremo. Cavalca lo scatto, esce presto (TP basso).
    e5, e9, e20 = ind["ema5"][i], ind["ema9"][i], ind["ema20"][i]
    e5p, e9p = ind["ema5"][i - 1], ind["ema9"][i - 1]
    r = ind["rsi7"][i]
    if None in (e5, e9, e20, e5p, e9p, r):
        return 0
    if e5p <= e9p and e5 > e9 and ind["close"][i] > e20 and r < 75:
        return 1
    if e5p >= e9p and e5 < e9 and ind["close"][i] < e20 and r > 25:
        return -1
    return 0


def sig_scalp_bb_fade(c, ind, i):
    # Mean-reversion profit-taker: chiusura oltre la banda 2sigma e RIENTRO ->
    # snap-back veloce verso la media. Classico scalp di ritorno.
    closes = ind["close"]
    if i < 21 or closes[i] is None:
        return 0
    m = sma(closes, 20, i)
    sd = _std(closes, 20, i)
    if m is None or sd is None or sd == 0:
        return 0
    up, lo = m + 2.0 * sd, m - 2.0 * sd
    px, ppx = closes[i], closes[i - 1]
    if ppx < lo and px > lo:      # rientro dal basso
        return 1
    if ppx > up and px < up:      # rientro dall'alto
        return -1
    return 0


def sig_scalp_rsi_snap(c, ind, i):
    # RSI7 estremo + candela di reversal: rimbalzo veloce. TP stretto.
    r, rp = ind["rsi7"][i], ind["rsi7"][i - 1]
    if None in (r, rp) or i < 2:
        return 0
    cur = c[i]
    if rp < 20 and r >= rp and _bull(cur):
        return 1
    if rp > 80 and r <= rp and _bear(cur):
        return -1
    return 0


def sig_scalp_range_brk(c, ind, i, n=12):
    # Micro-breakout momentum: rompe il massimo/minimo delle ultime n barre con
    # corpo pieno (momentum). Profit-taker: entra sullo scatto, TP corto.
    if i < n + 1:
        return 0
    atr = ind["atr"][i]
    if atr is None or atr == 0:
        return 0
    cur = c[i]
    hh = max(x["high"] for x in c[i - n:i])
    ll = min(x["low"] for x in c[i - n:i])
    body = abs(cur["close"] - cur["open"])
    if cur["close"] > hh and body > 0.4 * atr and _bull(cur):
        return 1
    if cur["close"] < ll and body > 0.4 * atr and _bear(cur):
        return -1
    return 0


def _range_fade_sl_tp(c, ind, i, direction, entry, atr):
    """SL oltre il bordo e TP al min(2R, midpoint), come il vero MQL."""
    rng_hi = ind["range_fade_hi"][i]
    rng_lo = ind["range_fade_lo"][i]
    rng_mid = ind["range_fade_mid"][i]
    if None in (rng_hi, rng_lo, rng_mid) or not atr or atr <= 0:
        return None
    if direction == 1:
        sl = min(c[i]["low"], rng_lo) - 0.4 * atr
        tp = min(rng_mid, entry + 2.0 * (entry - sl))
    else:
        sl = max(c[i]["high"], rng_hi) + 0.4 * atr
        tp = max(rng_mid, entry - 2.0 * (sl - entry))
    return sl, tp


# 04/08 - SL/TP strutturale FEDELE (non un multiplo ATR libero) per le
# strategie dove la vera NXS_Strat_* MQL5 lo calcola da livelli di prezzo
# (range asiatico, sweep level, ...) invece che da atr_sl/atr_tp - verificato
# riga-per-riga durante l'audit di fedelta' del 04/08. Applicato SEMPRE
# (bypassa completamente sl/tp generico), non opt-in: e' cosi' che la
# strategia funziona davvero, non un'ipotesi da testare.
STRATEGY_SLTP_ALWAYS = {
    "AMD_CONT": _amd_cont_sl_tp,
    "SILVER_BULLET": _silver_bullet_sl_tp,
    "WEEKLY_EXP": _weekly_exp_sl_tp,
    "IFVG": _ifvg_sl_tp,
    "TURTLE_SOUP": _turtle_soup_sl_tp,
    "FVG_MIT": _fvg_mit_sl_tp,
    "AMD_REVERSAL": _amd_reversal_sl_tp,
    "JUDAS_SWING": _judas_swing_sl_tp,
    "LDN_REVERSAL": _ldn_reversal_sl_tp,
    "NY_REVERSAL": _ny_reversal_sl_tp,
    "SH_BMS_RTO": _shbms_sl_tp,
    "SMS_BMS_RTO": _sms_bms_sl_tp,
    "PO3": _po3_sl_tp,
    "RANGE_FADE": _range_fade_sl_tp,
}
# ORDER_BLOCK/OB_MIT: nessun entry qui - il vero MQL5 (NXS_Strat_OrderBlock)
# chiama NXS_DefaultSLTP(s), il multiplo ATR generico del motore, non una
# formula strutturale propria (a differenza delle altre strategie in questo
# dict).

# Gate valutati al prezzo effettivamente disponibile per l'ingresso. Servono
# quando il contratto live separa il segnale della barra chiusa da una
# condizione sul prezzo successivo: inserirla nella signal function
# richiederebbe look-ahead. Con entry_mode="next_open" il gate vede solo
# l'open i+1, mai high/low/close futuri.
STRATEGY_ENTRY_GATES_ALWAYS = {
    "FVG_MIT": _fvg_mit_entry_gate,
}


# Strategie con logica Python reale (le altre usano i risultati reali importati)
STRATEGIES = {
    "SCALP_EMA": sig_scalp_ema,
    "SCALP_BB_FADE": sig_scalp_bb_fade,
    "SCALP_RSI_SNAP": sig_scalp_rsi_snap,
    "SCALP_RANGE_BRK": sig_scalp_range_brk,
    "EMA_PULLBACK": sig_ema_pullback,
    "MACD": sig_macd,
    "RSI_DIV": sig_rsi_div,
    "BREAKOUT_ACC": sig_breakout_acc,
    "ADX_RSI": sig_adx_rsi,
    "BOLLINGER": sig_bollinger,
    "BB_SQUEEZE": sig_bb_squeeze,
    "TSI": sig_tsi,
    "ICHIMOKU": sig_ichimoku,
    "LONDON_BO": sig_london_bo,        # 04/08: fedele a NXS_Strat_LondonBO (prima proxy generico)
    "RANGE_FADE": sig_range_fade,     # range persistente MQL, non alias Bollinger
    # --- strutturali / SMC (nuove, v2.2.8) ---
    "SAR": sig_sar,
    "BJORGUM": sig_bjorgum,
    # Il core single-TF e' riproducibile; i gate production H1 fisso e
    # NXS_SMCReactionOK richiedono serie/stato non presenti nel dataset
    # standard. Non sostituirli con choch_ext: sarebbe un altro contratto.
    "ORDER_BLOCK": sig_order_block,
    "OB_MIT": sig_ob_mit,
    # Core causale riproducibile. I gate production su struttura H1 fissa e
    # stato globale g_reaction non sono sostituiti dal vecchio choch_ext H16.
    "FVG_CONT": sig_fvg_cont_core,
    "FVG_MIT": sig_fvg_mit,
    "IFVG": sig_ifvg,
    "LIQ_SWEEP": sig_liq_sweep_ext,
    "TURTLE_SOUP": sig_turtle_soup,
    "STRUCT_REACT": sig_struct_react,
    "MALAYSIAN_SNR": sig_malaysian_snr,
    "OTE_CONT": sig_ote_cont,
    "DISP_REBAL": sig_disp_rebal,
    # Fase A / MM-08: la chiave e' l'id CANONICO. L'alias storico "CISD" resta
    # accettato ovunque tramite RESEARCH_ALIASES, ma non e' piu' l'unica chiave:
    # chi iterava STRATEGIES e confrontava con il registro concludeva che
    # THREE_BAR_DELIVERY_BREAK non avesse implementazione research. Ce l'ha.
    "THREE_BAR_DELIVERY_BREAK": sig_cisd,
    "WEEKLY_EXP": sig_weekly_exp,      # 04/08: fedele a NXS_Strat_WeeklyRangeExp (prima condivideva sig_breakout con LONDON_BO)
    "LIQ_VOID": sig_fvg_cont,         # liquidity void = FVG proxy
    "SH_BMS_RTO": sig_sh_bms_rto,      # 04/08: fedele a NXS_SHBMS_UpdateSide (prima proxy sig_ob_mit)
    "SMS_BMS_RTO": sig_sms_bms_rto,    # 04/08: fedele a NXS_Strat_SMS_BMS_RTO (prima proxy sig_ob_mit)
    # --- strategie a sessione (16/07) - richiedono candele intraday reali ---
    "AMD_CONT": sig_amd_cont,
    "AMD_REVERSAL": sig_amd_reversal,
    "JUDAS_SWING": sig_judas_swing,
    "LDN_REVERSAL": sig_ldn_reversal,
    "NY_REVERSAL": sig_ny_reversal,
    "PO3": sig_po3,
    "SILVER_BULLET": sig_silver_bullet,
}

# Fase A / MM-08 — retrocompatibilita' esplicita degli id storici.
# Nessun id viene riscritto senza questa mappa: un chiamante che passa "CISD"
# continua a funzionare, e la chiave primaria resta quella canonica.
RESEARCH_ALIASES = {"CISD": "THREE_BAR_DELIVERY_BREAK"}


def resolve_research_key(name: str) -> str:
    """Id storico -> chiave canonica di STRATEGIES. Sconosciuto: invariato."""
    return RESEARCH_ALIASES.get(name, name)


# Canonical live list. Keep the legacy alias temporarily for API compatibility.
STRAT_NAMES = list(LIVE_STRATEGY_IDS)
STRAT_NAMES_36 = STRAT_NAMES


# ----------------------------------------------------------------------------- #
# Backtest engine
# ----------------------------------------------------------------------------- #
def run_backtest(symbol="XAUUSD", timeframe="D1", strategy="ADX_RSI",
                 risk_pct=1.0, atr_sl=1.5, atr_tp=3.0, start_equity=10000.0,
                 max_hold=40, bars=800, strategies=None,
                 htf_filter=False, trend_period=50,
                 breakeven_r=0.0, trailing_atr=0.0, cooldown_bars=0,
                 use_dynamic_tp=False, dynamic_tp_pick="nearest",
                 confirm_bars=0, loss_cooldown_bars=0,
                 spread_price=0.0, commission_r=0.0, slippage_price=0.0,
                 spread_field=None, spread_multiplier=1.0,
                 commission_per_lot=0.0, tick_size=0.01,
                 tick_value_per_lot=1.0,
                 strategy_profiles=None, bar_range=None, session_filter=None,
                 pyramid_max_legs=0, pyramid_r=1.0, pyramid_risk_mult=1.0,
                 allow_flip=False, signal_pyramid_max_legs=0,
                 signal_pyramid_risk_mult=0.5, require_real_data=False,
                 data_provider="auto", data_path=None, data_timeframe=None,
                 trailing_activate_atr=0.0, trend_ma_type="sma",
                 signal_overrides=None, sltp_overrides=None,
                 position_exit_overrides=None, entry_gate_overrides=None,
                 entry_mode="same_close"):
    # Dati reali via Yahoo per il timeframe scelto (fallback su get_ohlc).
    # GATE applicati (coerenza col backtest): htf_filter (solo nel senso del trend
    # su SMA trend_period), breakeven_r (SL a BE dopo N x rischio), trailing_atr
    # (trailing a N x ATR), cooldown_bars (barre minime tra un trade e il successivo).
    # 17/07 - due leve nuove richieste dall'utente (ipotesi "serve conferma
    # prima di entrare" / "dopo uno stop protetto da BE si puo' rientrare
    # subito, dopo una perdita vera no"):
    # confirm_bars: il segnale deve restare valido per N barre consecutive
    # PRIMA di quella corrente (stessa direzione) prima di essere preso -
    # filtra i cross/condizioni che durano un solo tick e si invertono subito.
    # loss_cooldown_bars: cooldown applicato SOLO dopo un'uscita in perdita
    # vera (pnl<0) - un'uscita a breakeven/trailing (pnl>=0) non blocca il
    # rientro immediato, indipendente dal cooldown_bars generico sopra.
    # 31/07 - due leve di realismo mai presenti prima (11_BACKTEST_CAPABILITY_MATRIX.md
    # elencava "spread/commission/slippage: Missing" come difetto): a
    # spread_price=0/commission_r=0 (default, invariato) il comportamento e'
    # identico a prima.
    # spread_price: spread in unita' di prezzo grezzo (es. 0.30 per XAUUSD a
    # $0.30) applicato UNA VOLTA per trade round-trip (convenzione
    # semplificata: costa quanto attraversare bid/ask una volta, non due
    # meta' separate su entry+exit) - convertito in R dividendo per
    # risk_dist del trade specifico, cosi' pesa di piu' sugli SL stretti
    # (dove infatti pesa di piu' anche nella realta').
    # commission_r: costo fisso in multipli di R per round-trip, alternativa
    # semplice a una % sul nozionale - questo motore lavora in R-multipli
    # astratti (risk_money), non in lotti/nozionale reali, quindi una
    # percentuale di commissione avrebbe bisogno di un valore-lotto che qui
    # non esiste; un costo fisso in R e' l'approssimazione onesta compatibile
    # con l'astrazione esistente, non una simulazione di commissione vera.
    # slippage_price: movimento avverso aggiuntivo (unita' di prezzo grezzo)
    # su ogni fill "a mercato" - APPLICATO all'entry (sempre a mercato) e
    # all'uscita SL/TIME (anch'esse a mercato, quindi soggette a slittare),
    # MAI alla TP (ordine limite: si presume riempito al prezzo richiesto o
    # meglio, come nella prassi broker reale). Convertito in R come spread.
    # 04/08 (12) - pyramid_max_legs/pyramid_r/pyramid_risk_mult: piramidazione
    # SUL PROFITTO (Fase 7, richiesta esplicita dall'utente - "voglio anche
    # in esposizione sul profitto"). Default pyramid_max_legs=0 (disattivo,
    # comportamento IDENTICO a prima - una sola gamba, stesso pnl/r di
    # sempre). Se >0: ogni volta che il prezzo avanza di pyramid_r x R
    # (sul rischio ORIGINALE, la stessa "riga" usata per MAE/MFE) oltre
    # l'ultima gamba aggiunta, si apre una nuova gamba (fino a
    # pyramid_max_legs extra), ciascuna con la propria size (equity al
    # momento x risk_pct x pyramid_risk_mult) e il proprio rischio
    # (distanza dal SUO entry allo SL CORRENTE nel momento in cui viene
    # aggiunta - se lo SL e' gia' stato spostato a breakeven/trailing,
    # quella gamba puo' avere un rischio molto piu' piccolo, o quasi nullo,
    # della prima). Tutte le gambe condividono lo stesso SL/TP della
    # posizione originale e si chiudono insieme allo stesso evento di
    # uscita - non e' un motore multi-posizione indipendente, e' size
    # variabile sulla STESSA idea di trade. Nessuna esclusione hard-coded
    # per strategia: e' un meccanismo di gestione posizione generico,
    # indipendente da come nasce il segnale - su strategie con TP stretto
    # (es. SCALP_*, molte SLTP strutturali con target vicino) semplicemente
    # non scatta mai perche' il prezzo esce prima di raggiungere il primo
    # livello di piramide, non serve una lista nera per "non applicarlo
    # dove non ha senso": la meccanica stessa lo esclude quando non c'e'
    # spazio.
    # 04/08 (19) - allow_flip: risposta diretta all'Execution Audit esteso
    # a 40 strategie - una posizione aperta blocca circa 1/3 dei segnali
    # nuovi genuini (per alcune strategie da inversione, come TURTLE_SOUP,
    # 3 su 4) perche' sono in direzione OPPOSTA alla posizione aperta - la
    # piramidazione non aiuta li' (aggiunge size nella STESSA direzione).
    # Default False (comportamento identico a prima, verificato). Se True:
    # quando arriva un segnale fresco in direzione OPPOSTA a una posizione
    # aperta (nessun altro hit SL/TP/TIME su quella barra), la posizione
    # corrente si chiude a mercato (stesso costo di uno SL/TIME, non un
    # ordine limite) e se ne apre subito una nuova nella nuova direzione,
    # sulla STESSA barra - un "flip", non due eventi separati. Il segnale
    # che genera il flip passa dagli STESSI filtri (confirm_bars/
    # htf_filter/session_filter) di un ingresso normale, non e' un
    # ingresso "gratis".
    # 04/08 - strategy_profiles: {strat_id: {"atr_sl":.., "atr_tp":.., "breakeven_r":..,
    # "trailing_atr":.., "trailing_activate_atr":..}} - override PER STRATEGIA di sl/tp/gestione, usato SOLO
    # quando piu' strategie girano insieme (strategies=[...]) e ognuna ha il
    # proprio profilo ottimizzato (find_best_profiles.py). Senza questo, un
    # test multi-strategia applicava lo stesso sl/tp/be/trail a TUTTE
    # indipendentemente da chi genera il segnale - non e' come funziona l'EA
    # reale (NXS_DefaultSLTP e' gia' keyed by stratName in MQL5). Strategia
    # assente dal dict o strategy_profiles=None -> usa i parametri globali
    # (comportamento invariato).
    # 06/08 - trailing_activate_atr replica il gate di attivazione
    # InpAtrTrailActivateATR dell'EA: il trailing parte solo dopo che il close
    # e' avanzato di N x ATR corrente. Il default resta 0.0, quindi tutte le
    # chiamate storiche conservano esattamente il trailing immediato.
    # 06/08 - trend_ma_type rende esplicito il tipo di media del filtro trend.
    # Il default storico resta SMA; i profili live MQL5 usano EMA200 e devono
    # passare trend_ma_type="ema". signal_overrides consente challenger di
    # ricerca per una strategia canonica senza aggiungere falsi id al registro.
    # 06/08 - entry_mode="next_open" elimina l'assunzione ottimistica implicita
    # di conoscere il close della barra e riuscire comunque a riempirsi a quello
    # stesso prezzo. Il segnale resta calcolato sulla barra i gia' chiusa, mentre
    # ingresso, filtro trend e openTime usano l'open di i+1; la posizione viene
    # poi gestita sull'intero range OHLC di i+1. Il default same_close conserva
    # esattamente i risultati storici del research simulator.
    # entry_gate_overrides applica una condizione per-strategia AL PREZZO di
    # quel fill. E' distinto dal segnale chiuso proprio per evitare che una
    # signal function legga i+1 in anticipo. FVG_MIT usa sempre questo contratto
    # per il suo snapshot live-BID; None come override disattiva esplicitamente
    # il gate canonico soltanto nei controlli legacy dichiarati.
    entry_mode = str(entry_mode).lower()
    if entry_mode not in ("same_close", "next_open"):
        raise ValueError("entry_mode deve essere 'same_close' oppure 'next_open'")
    allowed_spread_fields = {
        None, "spread_open", "spread_mean", "spread_median",
        "spread_p95", "spread_max",
    }
    if spread_field not in allowed_spread_fields:
        raise ValueError("spread_field non supportato")
    if spread_multiplier < 0:
        raise ValueError("spread_multiplier deve essere non negativo")
    if commission_per_lot < 0:
        raise ValueError("commission_per_lot deve essere non negativo")
    if commission_per_lot and (tick_size <= 0 or tick_value_per_lot <= 0):
        raise ValueError(
            "tick_size e tick_value_per_lot devono essere positivi")
    if data_provider == "dukascopy":
        candles, src = _fetch_dukascopy_snapshot(symbol, timeframe)
    elif data_provider == "csv":
        candles, src = _fetch_csv_snapshot(data_path)
        if not data_timeframe:
            raise ValueError("data_timeframe obbligatorio per provider CSV")
        candles = _resample_timeframe(
            candles, data_timeframe, timeframe, source_id=src)
    elif data_provider in ("auto", "frozen_yahoo"):
        candles, src = _fetch_real(symbol, timeframe, bars, require_real=require_real_data)
    else:
        raise ValueError(f"data_provider sconosciuto: {data_provider}")
    # 04/08 - bar_range: (start_frac, end_frac) su [0,1], per isolare una
    # finestra temporale CONTIGUA della stessa serie (es. (0.0,0.6)=prime 60%
    # "in-sample", (0.6,1.0)=ultime 40% "out-of-sample", MAI viste durante
    # Fase 1-3 - NQROS Fase 4). None (default) = comportamento invariato,
    # tutta la serie disponibile. Gli indicatori (EMA/ATR/...) si ri-scaldano
    # dall'inizio della finestra tagliata, non hanno memoria del "prima" -
    # tradeoff standard del walk-forward testing, non un bug.
    if bar_range is not None:
        n = len(candles)
        i0 = max(0, int(n * bar_range[0]))
        i1 = min(n, int(n * bar_range[1]))
        candles = candles[i0:i1]
    ind = _prep_for_run(candles, src, timeframe, bar_range)
    strat_list = strategies or ([strategy] if strategy else list(STRATEGIES))
    strat_list = list(require_strategies(strat_list, research=True))
    # Un chiamante puo' passare id storico e id canonico della stessa strategia
    # (es. "CISD" e "THREE_BAR_DELIVERY_BREAK"): risolti alla stessa chiave, la
    # strategia girerebbe due volte e comparirebbe due volte nei risultati.
    strat_list = list(dict.fromkeys(resolve_research_key(s) for s in strat_list))
    unavailable = [s for s in strat_list if s not in STRATEGIES]
    if unavailable:
        raise ValueError(f"research engine implementation missing: {', '.join(unavailable)}")

    signal_overrides = signal_overrides or {}
    unknown_overrides = sorted(set(signal_overrides) - set(strat_list))
    if unknown_overrides:
        raise ValueError(
            "signal override fuori dallo strategy set: " +
            ", ".join(unknown_overrides))
    signal_fns = {s: signal_overrides.get(s, STRATEGIES[s]) for s in strat_list}

    sltp_overrides = sltp_overrides or {}
    unknown_sltp = sorted(set(sltp_overrides) - set(strat_list))
    if unknown_sltp:
        raise ValueError(
            "SL/TP override fuori dallo strategy set: " +
            ", ".join(unknown_sltp))

    position_exit_overrides = position_exit_overrides or {}
    unknown_exits = sorted(set(position_exit_overrides) - set(strat_list))
    if unknown_exits:
        raise ValueError(
            "position exit override fuori dallo strategy set: " +
            ", ".join(unknown_exits))

    entry_gate_overrides = entry_gate_overrides or {}
    unknown_entry_gates = sorted(set(entry_gate_overrides) - set(strat_list))
    if unknown_entry_gates:
        raise ValueError(
            "entry gate override fuori dallo strategy set: " +
            ", ".join(unknown_entry_gates))

    closes = [c["close"] for c in candles]

    trend_ma_type = str(trend_ma_type).lower()
    if trend_ma_type not in ("sma", "ema"):
        raise ValueError("trend_ma_type deve essere 'sma' oppure 'ema'")
    trend_period_i = int(trend_period)
    trend_ema = (
        ema_series(closes, trend_period_i)
        if htf_filter and trend_ma_type == "ema" else None)

    def _sma(idx, p):
        if idx < p - 1:
            return None
        return sum(closes[idx - p + 1: idx + 1]) / p

    def _find_signal(idx, price):
        # Fattorizzato da quello che prima era inline solo nel ramo
        # "nessuna posizione aperta" (04/08 (19), per allow_flip: lo
        # stesso identico scan/filtri serve anche per decidere se un
        # segnale opposto sblocca un flip mentre una posizione e' aperta -
        # un segnale di flip passa dagli STESSI filtri di un ingresso
        # normale, non e' una scorciatoia.
        atr_i = ind["atr"][idx]
        if not atr_i or atr_i <= 0:
            return 0, None, atr_i
        sig, who = 0, None
        for s in strat_list:
            v = signal_fns[s](candles, ind, idx)
            if v == 0:
                continue
            if confirm_bars > 0:
                ok = True
                for k in range(1, confirm_bars + 1):
                    if idx - k < 0 or signal_fns[s](candles, ind, idx - k) != v:
                        ok = False
                        break
                if not ok:
                    continue
            sig, who = v, s
            break
        if sig != 0 and htf_filter:
            trend_value = (
                trend_ema[idx] if trend_ma_type == "ema"
                else _sma(idx, trend_period_i)
            )
            if (trend_value is not None and
                    ((sig == 1 and price < trend_value) or
                     (sig == -1 and price > trend_value))):
                sig = 0
        if sig != 0 and session_filter is not None:
            cur_sess = ind["sess"]["session"][idx]
            if cur_sess not in session_filter:
                sig = 0
        if sig != 0:
            gate_fn = (
                entry_gate_overrides[who]
                if who in entry_gate_overrides
                else STRATEGY_ENTRY_GATES_ALWAYS.get(who)
            )
            if gate_fn is not None and not gate_fn(
                    candles, ind, idx, sig, price):
                sig = 0
        return sig, who, atr_i

    def _open_position(idx, price, sig, who, atr_i, open_idx=None):
        prof = (strategy_profiles or {}).get(who, {})
        eff_sl = prof.get("atr_sl", atr_sl)
        eff_tp = prof.get("atr_tp", atr_tp)
        risk_money = equity * (risk_pct / 100.0)
        sl = price - sig * atr_i * eff_sl
        tp = price + sig * atr_i * eff_tp
        sltp_fn = sltp_overrides.get(who, STRATEGY_SLTP_ALWAYS.get(who))
        if sltp_fn:
            dyn = sltp_fn(candles, ind, idx, sig, price, atr_i)
            if dyn is not None:
                sl, tp = dyn
        target_fn = STRATEGY_TARGETS_ALWAYS.get(who)
        if not target_fn and use_dynamic_tp:
            target_fn = STRATEGY_TARGETS_OPTIN.get(who)
        if target_fn and not sltp_fn:
            dyn_tp = target_fn(candles, ind, idx, sig, price, atr_i,
                                sl_mult=eff_sl, pick=dynamic_tp_pick)
            if dyn_tp is not None:
                tp = dyn_tp
        risk_dist0 = abs(price - sl)
        fill_index = idx if open_idx is None else open_idx
        effective_spread = float(spread_price)
        if spread_field is not None:
            if spread_field not in candles[fill_index]:
                raise ValueError(
                    f"campo spread {spread_field} assente alla barra di fill")
            effective_spread = (
                float(candles[fill_index][spread_field])
                * float(spread_multiplier))
        return {"dir": sig, "entry": price, "sl": sl, "tp": tp,
                "open_i": fill_index, "spread_price": effective_spread,
                "risk_money": risk_money, "strat": who,
                "risk_dist": risk_dist0, "mae_r": 0.0, "mfe_r": 0.0,
                "breakeven_r": prof.get("breakeven_r", breakeven_r),
                "trailing_atr": prof.get("trailing_atr", trailing_atr),
                "trailing_activate_atr": prof.get(
                    "trailing_activate_atr", trailing_activate_atr),
                "legs": [{"entry": price, "risk_money": risk_money,
                          "risk_dist": risk_dist0, "equity": equity}],
                "signal_adds": 0, "last_signal_dir": sig,
                "next_pyramid_level": (
                    price + sig * pyramid_r * risk_dist0
                    if pyramid_max_legs > 0 and risk_dist0 > 0 else None)}

    def _entry_context(signal_idx):
        if entry_mode == "next_open":
            open_idx = signal_idx + 1
            if open_idx >= len(candles):
                return None
            return float(candles[open_idx]["open"]), open_idx
        return float(candles[signal_idx]["close"]), signal_idx

    equity = start_equity
    curve = [{"i": 0, "equity": round(equity, 2),
              "ts": str(candles[0]["time"]), "close": candles[0]["close"]}]
    trades = []
    pos = None  # {dir, entry, sl, tp, open_i, risk_money, strat, risk_dist}
    last_close_i = -10 ** 9   # per il cooldown
    last_loss_i = -10 ** 9    # per il loss_cooldown_bars (solo perdite vere)

    for i in range(2, len(candles)):
        px = candles[i]["close"]
        # gestione posizione aperta
        if pos:
            hi, lo = candles[i]["high"], candles[i]["low"]
            risk_dist = pos["risk_dist"]
            # --- MAE/MFE: massima escursione avversa/favorevole in R, sul
            # rischio ORIGINALE (non su uno SL spostato da BE/trailing).
            # Nota (31/07): il MAE da solo NON distingue "stop troppo
            # stretto" da "segnale sbagliato" per i trade usciti in SL - e'
            # quasi sempre >= 1R per costruzione. E' il MFE dei perdenti
            # (quanto erano andati a favore prima di girare) il segnale
            # diagnostico utile - vedi _metrics().
            if risk_dist > 0:
                adverse = (pos["entry"] - lo) if pos["dir"] == 1 else (hi - pos["entry"])
                favorable = (hi - pos["entry"]) if pos["dir"] == 1 else (pos["entry"] - lo)
                pos["mae_r"] = max(pos["mae_r"], adverse / risk_dist)
                pos["mfe_r"] = max(pos["mfe_r"], favorable / risk_dist)
            # --- PYRAMIDING SUL PROFITTO (opt-in, default off - vedi nota
            # sui parametri sopra): puo' aggiungere piu' di una gamba sulla
            # stessa barra se l'escursione hi/lo la attraversa. ---
            if pos["next_pyramid_level"] is not None:
                extreme = hi if pos["dir"] == 1 else lo
                while len(pos["legs"]) - 1 < pyramid_max_legs and (
                        (pos["dir"] == 1 and extreme >= pos["next_pyramid_level"]) or
                        (pos["dir"] == -1 and extreme <= pos["next_pyramid_level"])):
                    leg_entry = pos["next_pyramid_level"]
                    leg_risk_dist = abs(leg_entry - pos["sl"])
                    if leg_risk_dist <= 0:
                        break
                    pos["legs"].append({
                        "entry": leg_entry,
                        "risk_money": equity * (risk_pct / 100.0) * pyramid_risk_mult,
                        "risk_dist": leg_risk_dist,
                        "equity": equity,
                    })
                    pos["next_pyramid_level"] = leg_entry + pos["dir"] * pyramid_r * pos["risk_dist"]
            # --- BREAKEVEN: SL a entry dopo breakeven_r x rischio ---
            # (04/08: usa l'override per-strategia se presente, altrimenti il
            # parametro globale - vedi nota strategy_profiles sopra)
            pos_be = pos.get("breakeven_r", breakeven_r)
            pos_trail = pos.get("trailing_atr", trailing_atr)
            pos_trail_activate = pos.get(
                "trailing_activate_atr", trailing_activate_atr)
            if pos_be > 0 and risk_dist > 0:
                prog = (hi - pos["entry"]) if pos["dir"] == 1 else (pos["entry"] - lo)
                if prog >= pos_be * risk_dist:
                    if pos["dir"] == 1:
                        pos["sl"] = max(pos["sl"], pos["entry"])
                    else:
                        pos["sl"] = min(pos["sl"], pos["entry"])
            # --- TRAILING ATR: insegue lo SL a trailing_atr x ATR ---
            if pos_trail > 0:
                a = ind["atr"][i] or 0
                trail_progress = (
                    px - pos["entry"] if pos["dir"] == 1
                    else pos["entry"] - px
                )
                trail_active = (
                    pos_trail_activate <= 0 or
                    trail_progress >= pos_trail_activate * a
                )
                if a > 0 and trail_active:
                    if pos["dir"] == 1:
                        pos["sl"] = max(pos["sl"], px - pos_trail * a)
                    else:
                        pos["sl"] = min(pos["sl"], px + pos_trail * a)
            hit = None
            if pos["dir"] == 1:
                if lo <= pos["sl"]:
                    hit = ("SL", pos["sl"])
                elif hi >= pos["tp"]:
                    hit = ("TP", pos["tp"])
            else:
                if hi >= pos["sl"]:
                    hit = ("SL", pos["sl"])
                elif lo <= pos["tp"]:
                    hit = ("TP", pos["tp"])
            if not hit:
                exit_fn = position_exit_overrides.get(pos["strat"])
                if exit_fn:
                    custom_exit = exit_fn(candles, ind, i, pos)
                    if custom_exit is not None:
                        reason, exitpx = custom_exit
                        hit = (str(reason), float(exitpx))
            if not hit and (i - pos["open_i"]) >= max_hold:
                hit = ("TIME", px)
            # Nuovo segnale fresco nella STESSA direzione: aggiunge una
            # gamba a rischio ridotto. Una condizione persistente non aggiunge
            # una gamba a ogni barra: deve prima tornare a zero e rinascere.
            event_sig = event_who = event_atr = None
            if not hit and (allow_flip or signal_pyramid_max_legs > 0):
                event_context = _entry_context(i)
                event_price = event_context[0] if event_context is not None else px
                event_sig, event_who, event_atr = _find_signal(i, event_price)
                is_fresh_event = event_sig != 0 and event_sig != pos["last_signal_dir"]
                if (is_fresh_event and event_sig == pos["dir"] and
                        pos["signal_adds"] < signal_pyramid_max_legs):
                    leg_risk_dist = abs(px - pos["sl"])
                    if leg_risk_dist > 0:
                        pos["legs"].append({
                            "entry": px,
                            "risk_money": equity * (risk_pct / 100.0) * signal_pyramid_risk_mult,
                            "risk_dist": leg_risk_dist,
                            "equity": equity,
                        })
                        pos["signal_adds"] += 1
                pos["last_signal_dir"] = event_sig
            # --- FLIP (opt-in, default off - vedi nota sui parametri
            # sopra): nessun altro hit su questa barra, un segnale fresco
            # in direzione OPPOSTA chiude la posizione a mercato e ne apre
            # subito una nuova, sulla STESSA barra. ---
            flip_sig = flip_who = flip_atr = None
            if not hit and allow_flip:
                fsig, fwho, fatr = event_sig, event_who, event_atr
                if fsig != 0 and fsig != pos["dir"]:
                    hit = ("FLIP", px)
                    flip_sig, flip_who, flip_atr = fsig, fwho, fatr
            if hit:
                reason, exitpx = hit
                # Somma su tutte le gambe (1 sola se pyramid_max_legs=0 -
                # stesso identico risultato di prima, bit per bit: legs
                # contiene un solo elemento uguale a entry/risk_money/
                # risk_dist originali). Ogni gamba ha il proprio rischio
                # (congelato al momento in cui e' stata aperta) e paga i
                # costi di realismo separatamente sul SUO risk_dist -
                # stessa convenzione gia' in uso ("pesa di piu' su SL
                # stretti"), qui applicata gamba per gamba perche' ognuna
                # e' a tutti gli effetti un fill separato.
                total_pnl = 0.0
                total_gross_pnl = 0.0
                total_risk_money = 0.0
                leg_outcomes = []
                for leg in pos["legs"]:
                    rd = leg["risk_dist"] if leg["risk_dist"] > 0 else 1e-9
                    r_mult = ((exitpx - leg["entry"]) / rd) if pos["dir"] == 1 \
                        else ((leg["entry"] - exitpx) / rd)
                    position_spread = float(pos.get("spread_price", spread_price))
                    spread_r = (position_spread / rd) if position_spread > 0 else 0.0
                    risk_per_lot = (
                        rd / float(tick_size) * float(tick_value_per_lot))
                    commission_lot_r = (
                        float(commission_per_lot) / risk_per_lot
                        if commission_per_lot > 0 and risk_per_lot > 0 else 0.0)
                    slip_r = 0.0
                    if slippage_price > 0:
                        slip_r = slippage_price / rd
                        if reason != "TP":
                            slip_r += slippage_price / rd
                    r_mult_net = (
                        r_mult - spread_r - commission_r
                        - commission_lot_r - slip_r)
                    total_pnl += r_mult_net * leg["risk_money"]
                    total_gross_pnl += r_mult * leg["risk_money"]
                    total_risk_money += leg["risk_money"]
                    # Conserva l'esito della singola gamba per poter
                    # riprodurre a posteriori volume minimo, volume step e
                    # margine del broker senza ricostruire i segnali.
                    leg_outcomes.append({
                        "entry": round(leg["entry"], 5),
                        "risk_dist": round(leg["risk_dist"], 5),
                        "risk_money": round(leg["risk_money"], 4),
                        "equity": round(leg["equity"], 4),
                        "r_net": round(r_mult_net, 6),
                        "r_gross": round(r_mult, 6),
                        "spread_price": round(position_spread, 6),
                        "spread_r": round(spread_r, 6),
                        "commission_per_lot": round(
                            float(commission_per_lot), 6),
                        "commission_lot_r": round(commission_lot_r, 6),
                    })
                pnl = round(total_pnl, 2)
                equity += pnl
                r_blended = (total_pnl / total_risk_money) if total_risk_money > 0 else 0.0
                r_gross_blended = (total_gross_pnl / total_risk_money) if total_risk_money > 0 else 0.0
                trades.append({
                    "ticket": len(trades) + 1, "symbol": symbol, "strategy": pos["strat"],
                    "side": "BUY" if pos["dir"] == 1 else "SELL",
                    "openPrice": round(pos["entry"], 5), "closePrice": round(exitpx, 5),
                    "pnl": pnl, "r": round(r_blended, 2), "r_gross": round(r_gross_blended, 2),
                    "mae_r": round(pos["mae_r"], 2), "mfe_r": round(pos["mfe_r"], 2),
                    "reason": reason, "legs": len(pos["legs"]),
                    "leg_risks": leg_outcomes,
                    "openTime": candles[pos["open_i"]]["time"], "closeTime": candles[i]["time"],
                })
                curve.append({"i": i, "equity": round(equity, 2),
                              "ts": str(candles[i]["time"]), "close": candles[i]["close"]})
                pos = None
                last_close_i = i
                if pnl < 0:
                    last_loss_i = i
                if reason == "FLIP" and flip_sig:
                    # Apre subito la nuova posizione sulla direzione
                    # opposta, sulla STESSA barra - stessa logica di
                    # apertura di un ingresso normale (_open_position),
                    # nessuna scorciatoia.
                    flip_context = _entry_context(i)
                    if flip_context is not None:
                        flip_price, flip_open_i = flip_context
                        pos = _open_position(
                            i, flip_price, flip_sig, flip_who, flip_atr,
                            open_idx=flip_open_i)
            continue
        # --- COOLDOWN: barre minime tra un trade e il successivo ---
        if cooldown_bars > 0 and (i - last_close_i) < cooldown_bars:
            continue
        # --- LOSS COOLDOWN: barre minime SOLO dopo una perdita vera (pnl<0) ---
        if loss_cooldown_bars > 0 and (i - last_loss_i) < loss_cooldown_bars:
            continue
        # nuovo segnale (04/08 (19): fattorizzato in _find_signal/
        # _open_position, stessa logica di prima, riusata anche dal flip)
        entry_context = _entry_context(i)
        if entry_context is None:
            continue
        entry_price, entry_i = entry_context
        sig, who, atr = _find_signal(i, entry_price)
        if atr is None or atr <= 0:
            continue
        if sig != 0:
            pos = _open_position(i, entry_price, sig, who, atr, open_idx=entry_i)

    res = _metrics(symbol, timeframe, strat_list, start_equity, equity, trades, curve, src)
    res["bars"] = len(candles)
    return res


def _metrics(symbol, tf, strat_list, start_equity, equity, trades, curve, src):
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]
    gw = sum(t["pnl"] for t in wins)
    gl = abs(sum(t["pnl"] for t in losses))
    # max drawdown sulla equity curve
    peak, maxdd = start_equity, 0.0
    for p in curve:
        peak = max(peak, p["equity"])
        maxdd = max(maxdd, (peak - p["equity"]) / peak * 100 if peak else 0)
    # Sharpe/SQN-like: media/dev.std dei R-multipli dei trade (bounded, robusto)
    rs = [t["r"] for t in trades]
    sharpe = 0.0
    if len(rs) > 1:
        mean = sum(rs) / len(rs)
        var = sum((x - mean) ** 2 for x in rs) / (len(rs) - 1)
        sd = math.sqrt(var)
        sharpe = mean / sd if sd > 1e-9 else 0.0
    n = len(trades)
    # 31/07 - corretto un mio errore di analisi durante il primo run reale di
    # prova: il MAE di un trade uscito in SL e' quasi tautologicamente >= 1R
    # (per finire in perdita lo stop DEVE essere stato toccato, cioe' il
    # prezzo E' andato contro di ~1R per definizione) - "vicino al MAE" non
    # distingue nulla, viene ~100% su qualunque strategia. Il segnale utile
    # e' il MFE dei perdenti: quanto il prezzo era andato A FAVORE prima di
    # girare e stoppare. MFE alto (vicino al target) = trade quasi vincente,
    # rigirato - un trailing/TP piu' vicino potrebbe aiutare. MFE vicino a 0
    # = il trade era sbagliato fin dall'inizio, nessun aggiustamento di
    # uscita lo salva.
    loss_mfes = [t["mfe_r"] for t in losses if "mfe_r" in t]
    avg_loss_mfe_r = round(sum(loss_mfes) / len(loss_mfes), 2) if loss_mfes else None
    near_miss_losses = sum(1 for m in loss_mfes if m >= 0.5)   # arrivato a meta' strada verso un 1:1 prima di girare
    return {
        "demo": False, "data_source": src, "symbol": symbol, "timeframe": tf,
        "strategies": strat_list,
        "net_pnl": round(equity - start_equity, 2),
        "return_pct": round((equity - start_equity) / start_equity * 100, 2),
        "final_equity": round(equity, 2),
        "trades": n, "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / n * 100, 1) if n else 0,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "avg_win": round(gw / len(wins), 2) if wins else 0,
        "avg_loss": round(-gl / len(losses), 2) if losses else 0,
        "expectancy_r": round(sum(t["r"] for t in trades) / n, 3) if n else 0,
        "max_dd_pct": round(maxdd, 2),
        "sharpe": round(sharpe, 2),
        "avg_loss_mfe_r": avg_loss_mfe_r,
        "near_miss_loss_pct": round(near_miss_losses / len(losses) * 100, 1) if losses else None,
        "equity_curve": curve,
        "trade_list": trades[-200:],
    }


def optimize(symbol="XAUUSD", strategy="ADX_RSI", sweep_management=False, **kw):
    # 31/07 - griglia SL/TP invariata di default (stesso comportamento di
    # prima). sweep_management=True aggiunge breakeven_r/trailing_atr, gia'
    # accettati da run_backtest ma mai spazzolati qui - 3x3x3x3=81 run invece
    # di 9, usare con giudizio (ogni run e' cache-friendly sullo stesso feed,
    # ma comunque piu' lento).
    be_grid = (0.0, 1.0, 1.5) if sweep_management else (0.0,)
    trail_grid = (0.0, 1.5, 2.5) if sweep_management else (0.0,)
    results = []
    for sl in (1.0, 1.5, 2.0):
        for tp in (2.0, 3.0, 4.0):
            for be in be_grid:
                for trail in trail_grid:
                    r = run_backtest(symbol=symbol, strategy=strategy, atr_sl=sl, atr_tp=tp,
                                     breakeven_r=be, trailing_atr=trail, **kw)
                    row = {"atr_sl": sl, "atr_tp": tp, "profit_factor": r["profit_factor"],
                           "net_pnl": r["net_pnl"], "win_rate": r["win_rate"],
                           "max_dd_pct": r["max_dd_pct"], "trades": r["trades"]}
                    if sweep_management:
                        row["breakeven_r"] = be
                        row["trailing_atr"] = trail
                    results.append(row)
    ranked = sorted(results, key=lambda x: (x["profit_factor"] or 0), reverse=True)
    return {"demo": False, "symbol": symbol, "strategy": strategy,
            "sweep_management": sweep_management,
            "results": ranked, "best": ranked[0] if ranked else None}


def multi_tf_report(symbol="XAUUSD", strategy="ADX_RSI"):
    rows = []
    for tf, bars in (("D1", 800), ("D1-long", 1500)):
        r = run_backtest(symbol=symbol, strategy=strategy, timeframe=tf, bars=bars)
        rows.append({"tf": tf, "pf": r["profit_factor"], "trades": r["trades"],
                     "win_rate": r["win_rate"], "net_pnl": r["net_pnl"],
                     "max_dd_pct": r["max_dd_pct"]})
    return {"demo": False, "symbol": symbol, "data_source": rows and "see-run", "timeframes": rows}


def management_report(symbol="XAUUSD", strategy="ADX_RSI"):
    r = run_backtest(symbol=symbol, strategy=strategy)
    return {"demo": False, "data_source": r["data_source"], "symbol": symbol, "rows": [
        {"metric": "Net P&L", "value": r["net_pnl"]},
        {"metric": "Return %", "value": r["return_pct"]},
        {"metric": "Profit Factor", "value": r["profit_factor"]},
        {"metric": "Win Rate %", "value": r["win_rate"]},
        {"metric": "Expectancy (R)", "value": r["expectancy_r"]},
        {"metric": "Max Drawdown %", "value": r["max_dd_pct"]},
        {"metric": "Sharpe", "value": r["sharpe"]},
        {"metric": "Trades", "value": r["trades"]},
    ]}
