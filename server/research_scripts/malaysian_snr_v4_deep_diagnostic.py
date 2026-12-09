#!/usr/bin/env python3
"""Deep, final-period-safe diagnostic for Malaysian SNR M30 -> M5.

The script never reads or runs the sealed FINAL interval.  It reconciles the
selected QMX-loose development/validation trades, replays every pre-registered
variant on the already-open validation interval, and decomposes the observed
expectancy collapse by costs, side, session, exit path, volatility and causal
QMX geometry.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import replace
from datetime import datetime, timezone
from itertools import product
import json
import math
import os
import random
import statistics
import sys

sys.path.insert(0, "server")

import backtest as bt
from research_scripts.malaysian_snr_v2 import MalaysianSNRV2Config, MalaysianSNRV2Signal
from research_scripts.malaysian_snr_v3_long_walkforward import (
    ABLATIONS,
    COSTS,
    SCOPES,
    VALIDATION,
    _base_config,
    _assessment,
    _run,
)


SOURCE_PATH = "server/data_cache/malaysian_snr_v3_long_walkforward_v1.json"
OUT_PATH = "server/data_cache/malaysian_snr_v4_deep_diagnostic_v1.json"
SCOPE_NAME = "m30_setup_m5_execution"
RANDOM_SEED = 260813
BOOTSTRAP_DRAWS = 20_000
PERMUTATION_DRAWS = 20_000


def _mean(values):
    values = list(values)
    return statistics.fmean(values) if values else None


def _round(value, digits=6):
    return None if value is None or not math.isfinite(value) else round(value, digits)


def _profit_factor(values):
    positive = sum(value for value in values if value > 0)
    negative = -sum(value for value in values if value < 0)
    if negative == 0:
        return None if positive == 0 else float("inf")
    return positive / negative


def _max_streak(values, losing=True):
    best = current = 0
    for value in values:
        matches = value <= 0 if losing else value > 0
        current = current + 1 if matches else 0
        best = max(best, current)
    return best


def _bootstrap_mean(values, draws=BOOTSTRAP_DRAWS, seed=RANDOM_SEED):
    values = list(values)
    if not values:
        return {"low": None, "high": None, "probability_positive": None}
    rng = random.Random(seed)
    n = len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(draws))
    return {
        "low": _round(means[int(draws * 0.025)]),
        "high": _round(means[int(draws * 0.975)]),
        "probability_positive": _round(sum(value > 0 for value in means) / draws),
    }


def _difference_test(development, validation):
    development = list(development)
    validation = list(validation)
    observed = statistics.fmean(validation) - statistics.fmean(development)
    rng = random.Random(RANDOM_SEED + 1)
    bootstrap = sorted(
        statistics.fmean(rng.choices(validation, k=len(validation)))
        - statistics.fmean(rng.choices(development, k=len(development)))
        for _ in range(BOOTSTRAP_DRAWS)
    )
    combined = development + validation
    n_validation = len(validation)
    extreme = 0
    for _ in range(PERMUTATION_DRAWS):
        shuffled = combined[:]
        rng.shuffle(shuffled)
        difference = (
            statistics.fmean(shuffled[:n_validation])
            - statistics.fmean(shuffled[n_validation:])
        )
        if abs(difference) >= abs(observed):
            extreme += 1
    return {
        "validation_minus_development_r": _round(observed),
        "bootstrap_95_low": _round(bootstrap[int(BOOTSTRAP_DRAWS * 0.025)]),
        "bootstrap_95_high": _round(bootstrap[int(BOOTSTRAP_DRAWS * 0.975)]),
        "permutation_two_sided_p": _round((extreme + 1) / (PERMUTATION_DRAWS + 1)),
    }


def _trade_summary(trades):
    rows = list(trades)
    net = [float(row["r"]) for row in rows]
    gross = [float(row["r_gross"]) for row in rows]
    costs = [gross_value - net_value for gross_value, net_value in zip(gross, net)]
    reasons = Counter(str(row.get("reason", "UNKNOWN")) for row in rows)
    return {
        "trades": len(rows),
        "wins": sum(value > 0 for value in net),
        "losses_or_flat": sum(value <= 0 for value in net),
        "win_rate": _round(100 * sum(value > 0 for value in net) / len(rows), 2) if rows else None,
        "profit_factor": _round(_profit_factor(net)),
        "expectancy_net_r": _round(_mean(net)),
        "expectancy_gross_r": _round(_mean(gross)),
        "median_net_r": _round(statistics.median(net)) if rows else None,
        "mean_cost_drag_r": _round(_mean(costs)),
        "mean_mfe_r": _round(_mean(float(row.get("mfe_r", 0.0)) for row in rows)),
        "mean_mae_r": _round(_mean(float(row.get("mae_r", 0.0)) for row in rows)),
        "max_losing_streak": _max_streak(net),
        "reason_counts": dict(sorted(reasons.items())),
        "bootstrap_net_mean": _bootstrap_mean(net),
    }


def _parse_time(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _session(hour):
    if hour < 8:
        return "00-07 Asia UTC"
    if hour < 13:
        return "08-12 London UTC"
    if hour < 18:
        return "13-17 New York UTC"
    return "18-23 Late UTC"


def _wgc_session(hour):
    """Mutually exclusive buckets used in WGC's 2024 intraday study."""
    if hour >= 22 or hour < 11:
        return "Asia 22-11 UTC"
    if hour < 14:
        return "Europe 11-14 UTC"
    return "US 14-22 UTC"


def _market_features(candles):
    close = [float(row["close"]) for row in candles]
    atr14 = []
    atr72 = []
    window14 = deque()
    window72 = deque()
    sum14 = sum72 = 0.0
    previous_close = None
    for row in candles:
        high, low = float(row["high"]), float(row["low"])
        tr = high - low if previous_close is None else max(
            high - low, abs(high - previous_close), abs(low - previous_close))
        previous_close = float(row["close"])
        window14.append(tr)
        sum14 += tr
        if len(window14) > 14:
            sum14 -= window14.popleft()
        atr14.append(sum14 / len(window14))
        window72.append(tr)
        sum72 += tr
        if len(window72) > 72:
            sum72 -= window72.popleft()
        atr72.append(sum72 / len(window72))
    features = {}
    for i, row in enumerate(candles):
        prior = max(0, i - 1)
        values = {
            "market_atr14": atr14[prior],
            "market_atr_ratio_14_72": atr14[prior] / atr72[prior] if atr72[prior] else None,
        }
        for label, bars in (("ret_1h", 12), ("ret_6h", 72), ("ret_24h", 288)):
            earlier = prior - bars
            values[label] = (
                close[prior] / close[earlier] - 1.0 if earlier >= 0 and close[earlier] else None)
        features[str(row["time"])] = values
    return features


def _geometry_by_entry_time(candles, config, bar_range):
    n = len(candles)
    i0 = max(0, int(n * bar_range[0]))
    i1 = min(n, int(n * bar_range[1]))
    window = candles[i0:i1]
    engine = MalaysianSNRV2Signal(config)
    if window:
        engine.signal(window, {}, len(window) - 1)
    geometry = {}
    for signal_i, direction in enumerate(engine._signals or []):
        if not direction or signal_i + 1 >= len(window):
            continue
        setup = engine._setups[signal_i] or {}
        qmx = setup.get("qmx_confluence") or {}
        geometry[str(window[signal_i + 1]["time"])] = {
            "signal_direction": int(direction),
            "qmx_kind": qmx.get("kind"),
            "qmx_anchor_gap_bars": qmx.get("anchor_gap_bars"),
            "qmx_signal_gap_bars": qmx.get("signal_gap_bars"),
            "qmx_spacing_ratio": qmx.get("spacing_ratio"),
            "qmx_slope_per_bar": qmx.get("slope_per_bar"),
            "qmx_level_error_atr": qmx.get("level_error_atr"),
            "zone_age_bars": signal_i - int(setup.get("created_i", signal_i)),
            "zone_touches": setup.get("touches"),
            "zone_flipped": bool(setup.get("flipped")),
        }
    return geometry, dict(engine._stats or {})


def _enrich(trades, period, market, geometry):
    enriched = []
    for row in trades:
        item = dict(row)
        opened = _parse_time(item["openTime"])
        closed = _parse_time(item["closeTime"])
        leg = (item.get("leg_risks") or [{}])[0]
        item.update({
            "period": period,
            "open_time_utc": opened.strftime("%Y-%m-%d %H:%M"),
            "month": opened.strftime("%Y-%m"),
            "weekday": opened.strftime("%A"),
            "hour_utc": opened.hour,
            "session": _session(opened.hour),
            "wgc_session": _wgc_session(opened.hour),
            "hold_hours": (closed - opened).total_seconds() / 3600.0,
            "cost_drag_r": float(item["r_gross"]) - float(item["r"]),
            "spread_r": float(leg.get("spread_r", 0.0)),
            "commission_r": float(leg.get("commission_lot_r", 0.0)),
            "risk_dist": float(leg.get("risk_dist", 0.0)),
        })
        item["slippage_and_rounding_r"] = (
            item["cost_drag_r"] - item["spread_r"] - item["commission_r"])
        item.update(market.get(item["open_time_utc"], {}))
        item.update(geometry.get(item["open_time_utc"], {}))
        side_sign = 1 if item.get("side") == "BUY" else -1
        ret6h = item.get("ret_6h")
        item["trend_alignment_6h"] = (
            "aligned" if ret6h is not None and side_sign * ret6h > 0 else "counter_or_flat")
        expected_kind = "support" if item.get("side") == "BUY" else "resistance"
        item["qmx_directionality"] = (
            "directional" if item.get("qmx_kind") == expected_kind else "opposite")
        atr = item.get("market_atr14")
        item["risk_atr"] = item["risk_dist"] / atr if atr else None
        enriched.append(item)
    return enriched


def _group_table(trades, field):
    groups = defaultdict(list)
    for row in trades:
        groups[str(row.get(field, "missing"))].append(row)
    return [
        {field: key, **_trade_summary(rows)}
        for key, rows in sorted(groups.items())
    ]


def _numeric_bucket_table(development, validation, field):
    dev_values = sorted(float(row[field]) for row in development if row.get(field) is not None)
    if len(dev_values) < 3:
        return []
    low = dev_values[len(dev_values) // 3]
    high = dev_values[(2 * len(dev_values)) // 3]

    def bucket(value):
        if value is None:
            return "missing"
        if value <= low:
            return "low"
        if value <= high:
            return "mid"
        return "high"

    rows = []
    for period, trades in (("development", development), ("validation", validation)):
        grouped = defaultdict(list)
        for row in trades:
            grouped[bucket(row.get(field))].append(row)
        for label in ("low", "mid", "high", "missing"):
            if grouped.get(label):
                rows.append({
                    "period": period,
                    "bucket": label,
                    "development_cut_low": _round(low),
                    "development_cut_high": _round(high),
                    **_trade_summary(grouped[label]),
                })
    return rows


def _exit_mix_decomposition(development, validation, value_field):
    reasons = sorted(set(row["reason"] for row in development + validation))
    dev_n, val_n = len(development), len(validation)
    dev_groups = defaultdict(list)
    val_groups = defaultdict(list)
    for row in development:
        dev_groups[row["reason"]].append(float(row[value_field]))
    for row in validation:
        val_groups[row["reason"]].append(float(row[value_field]))
    mix = within = 0.0
    detail = []
    overall_dev = _mean(float(row[value_field]) for row in development)
    for reason in reasons:
        dev_weight = len(dev_groups[reason]) / dev_n if dev_n else 0.0
        val_weight = len(val_groups[reason]) / val_n if val_n else 0.0
        dev_mean = _mean(dev_groups[reason])
        val_mean = _mean(val_groups[reason])
        reference_mean = dev_mean if dev_mean is not None else overall_dev
        comparison_mean = val_mean if val_mean is not None else reference_mean
        mix_component = (val_weight - dev_weight) * reference_mean
        within_component = val_weight * (comparison_mean - reference_mean)
        mix += mix_component
        within += within_component
        detail.append({
            "reason": reason,
            "development_share": _round(dev_weight),
            "validation_share": _round(val_weight),
            "development_mean": _round(dev_mean),
            "validation_mean": _round(val_mean),
            "mix_component_r": _round(mix_component),
            "within_component_r": _round(within_component),
        })
    return {
        "value_field": value_field,
        "mix_shift_component_r": _round(mix),
        "within_reason_component_r": _round(within),
        "reconciled_change_r": _round(mix + within),
        "detail": detail,
    }


def _mfe_counterfactual(trades):
    losses = [row for row in trades if float(row["r"]) <= 0]
    return {
        "losses_or_flat": len(losses),
        "losses_reaching_0_5r_mfe": sum(float(row.get("mfe_r", 0.0)) >= 0.5 for row in losses),
        "losses_reaching_1r_mfe": sum(float(row.get("mfe_r", 0.0)) >= 1.0 for row in losses),
        "losses_reaching_1_5r_mfe": sum(float(row.get("mfe_r", 0.0)) >= 1.5 for row in losses),
        "optimistic_be_after_1r_expectancy_net_r": _round(_mean(
            -float(row.get("cost_drag_r", 0.0))
            if float(row["r"]) <= 0 and float(row.get("mfe_r", 0.0)) >= 1.0
            else float(row["r"])
            for row in trades
        )),
        "warning": "Upper bound only: bar-level MFE does not prove a live stop could move before an adverse same-bar path.",
    }


def _post_stop_followthrough(trades, candles, original_horizon_bars=48):
    index_by_time = {str(row["time"]): index for index, row in enumerate(candles)}
    rows = []
    for trade in trades:
        if trade.get("reason") != "SL":
            continue
        open_index = index_by_time.get(trade["open_time_utc"])
        close_index = index_by_time.get(str(trade["closeTime"]))
        if open_index is None or close_index is None:
            continue
        entry = float(trade["openPrice"])
        risk = float(trade["risk_dist"])
        side = 1 if trade["side"] == "BUY" else -1

        def excursion(end_index):
            future = candles[close_index + 1:min(len(candles), end_index + 1)]
            if not future or risk <= 0:
                return 0.0
            if side == 1:
                return max(0.0, (max(float(row["high"]) for row in future) - entry) / risk)
            return max(0.0, (entry - min(float(row["low"]) for row in future)) / risk)

        original = excursion(open_index + original_horizon_bars)
        extended = excursion(open_index + original_horizon_bars * 2)
        rows.append({
            "open_time_utc": trade["open_time_utc"],
            "side": trade["side"],
            "post_stop_mfe_original_horizon_r": _round(original),
            "post_stop_mfe_double_horizon_r": _round(extended),
            "eventual_1r_original_horizon": original >= 1.0,
            "eventual_2r_original_horizon": original >= 2.0,
            "eventual_2r_double_horizon": extended >= 2.0,
        })
    return {
        "stopped_trades": len(rows),
        "eventual_1r_original_horizon": sum(row["eventual_1r_original_horizon"] for row in rows),
        "eventual_2r_original_horizon": sum(row["eventual_2r_original_horizon"] for row in rows),
        "eventual_2r_double_horizon": sum(row["eventual_2r_double_horizon"] for row in rows),
        "rows": rows,
        "warning": "Conservative bar-close diagnostic: the stop bar itself is excluded, and this is not a tradable wider-stop simulation.",
    }


def _month_concentration(development):
    groups = defaultdict(list)
    for row in development:
        groups[row["month"]].append(row)
    month_rows = []
    total_net = sum(float(row["r"]) for row in development)
    positive_total = sum(
        max(0.0, sum(float(row["r"]) for row in rows))
        for rows in groups.values())
    for month, rows in sorted(groups.items()):
        net_sum = sum(float(row["r"]) for row in rows)
        remaining = [row for row in development if row["month"] != month]
        month_rows.append({
            "month": month,
            "trades": len(rows),
            "net_r_sum": _round(net_sum),
            "share_of_positive_month_r": _round(max(net_sum, 0.0) / positive_total)
            if positive_total else None,
            "expectancy_without_month_r": _round(_mean(float(row["r"]) for row in remaining)),
        })
    positive_months = sorted(
        ((sum(float(row["r"]) for row in rows), month)
         for month, rows in groups.items()), reverse=True)
    top_two = {month for value, month in positive_months[:2] if value > 0}
    excluding_top_two = [row for row in development if row["month"] not in top_two]
    return {
        "development_total_net_r": _round(total_net),
        "positive_month_net_r": _round(positive_total),
        "top_two_positive_months": sorted(top_two),
        "top_two_share_of_positive_month_r": _round(
            sum(max(value, 0.0) for value, month in positive_months[:2]) / positive_total)
        if positive_total else None,
        "expectancy_excluding_top_two_months_r": _round(
            _mean(float(row["r"]) for row in excluding_top_two)),
        "months": month_rows,
    }


def main():
    with open(SOURCE_PATH, encoding="utf-8") as handle:
        source = json.load(handle)
    if "final" in source["scopes"][SCOPE_NAME]:
        raise RuntimeError("sealed final unexpectedly present in source artifact")
    scope = SCOPES[SCOPE_NAME]
    scope_source = source["scopes"][SCOPE_NAME]
    selected = scope_source["selected_development"]
    if selected["variant"] != "qmx_loose":
        raise RuntimeError("unexpected selected variant")

    data_path = source["manifest"]["datasets"][scope["data_timeframe"]]["path"]
    candles, data_source = bt._fetch_csv_snapshot(data_path)
    market = _market_features(candles)
    config = MalaysianSNRV2Config(**selected["config"])

    development = []
    geometry_census = {}
    for index, fold in enumerate(source["development_folds"], 1):
        geometry, census = _geometry_by_entry_time(candles, config, tuple(fold))
        geometry_census[f"development_{index}"] = census
        development.extend(_enrich(
            selected["development"][index - 1]["trades"],
            f"development_{index}", market, geometry))
    validation_geometry, validation_census = _geometry_by_entry_time(
        candles, config, tuple(source["validation"]))
    geometry_census["validation"] = validation_census
    validation = _enrich(
        scope_source["validation"]["ecn_dynamic"]["trades"],
        "validation", market, validation_geometry)

    replay = _run(
        scope, data_path, config, COSTS["ecn_dynamic"], VALIDATION)
    recorded_metrics = scope_source["validation"]["ecn_dynamic"]["metrics"]
    replay_matches = all(
        replay["metrics"].get(key) == recorded_metrics.get(key)
        for key in ("trades", "wins", "losses", "profit_factor", "expectancy_r")
    )
    if not replay_matches:
        raise RuntimeError("current code does not reproduce the recorded validation")

    validation_ablation = []
    base = _base_config(scope)
    for name, overrides in ABLATIONS.items():
        candidate = _run(
            scope, data_path, replace(base, **overrides),
            COSTS["ecn_dynamic"], VALIDATION)
        validation_ablation.append({
            "variant": name,
            **candidate["metrics"],
            "signals": int(candidate["funnel"].get("SIGNAL", 0)),
            "execution_blocked_signals": max(
                0, int(candidate["funnel"].get("SIGNAL", 0))
                - int(candidate["metrics"]["trades"])),
        })

    # Post-hoc diagnosis only.  The original strict/loose test confounded line
    # direction, anchor-spacing tolerance and intersection tolerance.  This
    # factorial separates those levers without touching the sealed final.
    qmx_factorial = []
    for line_kind, spacing, price_tolerance in product(
            ("directional", "any"), (0.50, 1.00), (0.15, 0.30)):
        factorial_config = replace(
            base, confluence_mode="qmx", trendline_kind=line_kind,
            trendline_spacing_tolerance=spacing,
            trendline_price_tolerance_atr=price_tolerance)
        folds = [
            _run(scope, data_path, factorial_config, COSTS["ecn_dynamic"], tuple(fold))
            for fold in source["development_folds"]
        ]
        validation_run = _run(
            scope, data_path, factorial_config, COSTS["ecn_dynamic"], VALIDATION)
        qmx_factorial.append({
            "line_kind": line_kind,
            "spacing_tolerance": spacing,
            "price_tolerance_atr": price_tolerance,
            "development": _assessment(folds, scope["minimum_development_trades"]),
            "development_fold_metrics": [fold["metrics"] for fold in folds],
            "validation_metrics": validation_run["metrics"],
            "validation_signals": int(validation_run["funnel"].get("SIGNAL", 0)),
        })

    development_summary = _trade_summary(development)
    validation_summary = _trade_summary(validation)
    gross_change = validation_summary["expectancy_gross_r"] - development_summary["expectancy_gross_r"]
    cost_change = validation_summary["mean_cost_drag_r"] - development_summary["mean_cost_drag_r"]
    net_change = validation_summary["expectancy_net_r"] - development_summary["expectancy_net_r"]

    monthly = _group_table(development + validation, "month")
    period_fold = _group_table(development + validation, "period")
    all_by_side = []
    all_by_session = []
    all_by_wgc_session = []
    all_by_reason = []
    all_by_alignment = []
    all_by_qmx_kind = []
    all_by_qmx_directionality = []
    for period, trades in (("development", development), ("validation", validation)):
        for field, target in (
            ("side", all_by_side), ("session", all_by_session),
            ("wgc_session", all_by_wgc_session),
            ("reason", all_by_reason), ("trend_alignment_6h", all_by_alignment),
            ("qmx_kind", all_by_qmx_kind),
            ("qmx_directionality", all_by_qmx_directionality),
        ):
            for row in _group_table(trades, field):
                target.append({"period": period, **row})

    candidate_ranking = []
    for rank, row in enumerate(scope_source["development_ranking"], 1):
        assessment = row["assessment"]
        candidate_ranking.append({
            "rank": rank,
            "variant": row["variant"],
            **assessment,
            "fold_expectancy_r": [fold["metrics"]["expectancy_r"] for fold in row["development"]],
            "fold_trades": [fold["metrics"]["trades"] for fold in row["development"]],
        })

    output = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": "Why did pre-registered QMX-loose pass M30->M5 development and fail validation?",
        "scope": SCOPE_NAME,
        "source_artifact": SOURCE_PATH,
        "data_source": data_source,
        "observed_windows_only": {
            "development": source["development_folds"],
            "validation": source["validation"],
            "final_read_or_run": False,
        },
        "reproducibility": {
            "recorded_validation_replayed_exactly": replay_matches,
            "development_trades_have_geometry": sum("qmx_kind" in row for row in development),
            "validation_trades_have_geometry": sum("qmx_kind" in row for row in validation),
        },
        "headline": {
            "development": development_summary,
            "validation": validation_summary,
            "net_expectancy_change_r": _round(net_change),
            "gross_expectancy_change_r": _round(gross_change),
            "cost_drag_change_r": _round(cost_change),
            "reconciliation_net_equals_gross_minus_cost": _round(gross_change - cost_change),
            "net_difference_test": _difference_test(
                (float(row["r"]) for row in development),
                (float(row["r"]) for row in validation)),
        },
        "development_selection": {
            "pre_registered_variants": len(ABLATIONS),
            "candidate_ranking": candidate_ranking,
            "warning": "The same three development folds both rank candidates and estimate the selected candidate; validation is the unbiased decision gate.",
        },
        "validation_all_pre_registered_variants": validation_ablation,
        "posthoc_qmx_factorial": {
            "rows": qmx_factorial,
            "warning": "Exploratory after validation was opened; use only to pre-register V4, never as pass evidence.",
        },
        "development_month_concentration": _month_concentration(development),
        "driver_tables": {
            "period_fold": period_fold,
            "month": monthly,
            "period_month": [
                {"period": period, **row}
                for period, trades in (("development", development), ("validation", validation))
                for row in _group_table(trades, "month")
            ],
            "side": all_by_side,
            "session_utc": all_by_session,
            "session_wgc_2024": all_by_wgc_session,
            "exit_reason": all_by_reason,
            "trend_alignment_6h": all_by_alignment,
            "qmx_kind": all_by_qmx_kind,
            "qmx_directionality": all_by_qmx_directionality,
            "atr14_regime": _numeric_bucket_table(development, validation, "market_atr14"),
            "atr_ratio_regime": _numeric_bucket_table(
                development, validation, "market_atr_ratio_14_72"),
            "risk_atr_regime": _numeric_bucket_table(development, validation, "risk_atr"),
            "spacing_ratio_regime": _numeric_bucket_table(
                development, validation, "qmx_spacing_ratio"),
            "level_error_regime": _numeric_bucket_table(
                development, validation, "qmx_level_error_atr"),
        },
        "exit_path": {
            "gross_reason_mix_decomposition": _exit_mix_decomposition(
                development, validation, "r_gross"),
            "net_reason_mix_decomposition": _exit_mix_decomposition(
                development, validation, "r"),
            "development_mfe_counterfactual": _mfe_counterfactual(development),
            "validation_mfe_counterfactual": _mfe_counterfactual(validation),
            "development_post_stop_followthrough": _post_stop_followthrough(
                development, candles),
            "validation_post_stop_followthrough": _post_stop_followthrough(
                validation, candles),
        },
        "geometry_census": geometry_census,
        "trade_rows": development + validation,
        "caveats": [
            "Validation has only 17 trades; segment cuts are diagnostic, not new selection rules.",
            "UTC session buckets are descriptive and do not prove a session causes performance.",
            "Volatility buckets use development terciles and are applied unchanged to validation.",
            "All post-validation cuts are exploratory; any V4 rule must be pre-registered and tested on fresh data.",
            "No final-period candles or trades are read or run by this diagnostic.",
        ],
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2, ensure_ascii=False)
    print(json.dumps({
        "output": OUT_PATH,
        "development_trades": len(development),
        "validation_trades": len(validation),
        "replayed": replay_matches,
        "final_read_or_run": False,
    }, indent=2))


if __name__ == "__main__":
    main()
