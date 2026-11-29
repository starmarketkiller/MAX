"""Audit SOLA LETTURA della completezza H4 dello store storico (CHART-CUMULATIVE-RELEASE-01 / Fase 03).

  python tools/h4_completeness_audit.py --store <store> --dataset DUKASCOPY_XAUUSD_PHASE7 --report out.json

NON modifica lo store ne' le regole di completezza. Per ogni barra H4 non COMPLETE elenca i minuti senza tick (run contigui nell'M1) e classifica ogni run con etichette
INDIPENDENTI dal calendario candidato dello store: pausa giornaliera, chiusura di fine settimana, festivita' (elenco statico di festivita' USA/Natale/Capodanno/Venerdi' Santo),
minuti isolati senza tick (<10), buco infragiornaliero non spiegato. Le etichette sono EURISTICHE (calendario del feed non verificato): non cambiano nessun codice di completezza.
Include una sensibilita' ipotetica ("se le chiusure note fossero attese") riportata come sola informazione.
"""
import argparse, collections, datetime as dt, json, os, struct, sys, hashlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import chart_store  # solo per _rule_hit: stessa funzione del costruttore

REC = struct.Struct("<qiiiiHHBB")
COMP = {0: "COMPLETE", 1: "PARTIAL", 2: "GAP", 3: "OPEN"}
H4 = 14400
HOLIDAYS = {  # date UTC (giorno di calendario del festivo) - elenco statico, NON un calendario di mercato verificato
    "2023-02-20": "Presidents Day", "2023-04-07": "Good Friday", "2023-05-29": "Memorial Day", "2023-06-19": "Juneteenth", "2023-07-04": "Independence Day",
    "2023-09-04": "Labor Day", "2023-11-23": "Thanksgiving", "2023-11-24": "Thanksgiving (giorno dopo)", "2023-12-25": "Christmas", "2023-12-26": "Boxing Day",
    "2024-01-01": "New Year", "2024-01-15": "MLK Day", "2024-02-19": "Presidents Day", "2024-03-29": "Good Friday", "2024-05-27": "Memorial Day", "2024-06-19": "Juneteenth",
    "2024-07-04": "Independence Day",
}


def load(store, ds, tf):
    man = json.load(open(os.path.join(store, ds, "manifest.json"), encoding="utf-8"))
    out = []
    for seg in man["segments"][tf]:
        blob = open(os.path.join(store, ds, tf, seg["month"] + ".bin"), "rb").read()
        assert hashlib.sha256(blob).hexdigest() == seg["sha256"], seg["month"]
        out += [REC.unpack_from(blob, i * REC.size) for i in range(len(blob) // REC.size)]
    return man, out


def label_run(start, minutes):
    """Etichetta euristica di un run di minuti senza tick [start, start+minutes*60)."""
    d = dt.datetime.fromtimestamp(start, dt.timezone.utc)
    end = dt.datetime.fromtimestamp(start + minutes * 60, dt.timezone.utc)
    mod = d.hour * 60 + d.minute
    hol = [HOLIDAYS[x.strftime("%Y-%m-%d")] for x in (d, end - dt.timedelta(minutes=1)) if x.strftime("%Y-%m-%d") in HOLIDAYS]
    if d.weekday() == 4 and mod >= 19 * 60 and minutes >= 2400 and not hol:
        return "WEEKEND_CLOSE"
    if 55 <= minutes <= 65 and (20 * 60 + 55 <= mod <= 22 * 60 + 5):
        return "DAILY_BREAK"
    if hol and minutes >= 100:
        return "HOLIDAY_CLOSURE"
    if d.weekday() == 4 and mod >= 19 * 60 and minutes >= 2400:
        return "WEEKEND_CLOSE"                                  # weekend adiacente a una festivita'
    if minutes < 10:
        return "ISOLATED_NO_TICK_MINUTES"
    if minutes >= 100:
        return "LONG_UNCLASSIFIED_GAP"
    return "INTRADAY_GAP_10_99"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True); ap.add_argument("--dataset", required=True); ap.add_argument("--report", required=True)
    a = ap.parse_args()
    man, m1 = load(a.store, a.dataset, "M1")
    _, h4 = load(a.store, a.dataset, "H4")
    times = [r[0] for r in m1]
    rules = man.get("calendar", {}).get("rules", [])
    expl = lambda m: any(chart_store._rule_hit(r, m) for r in rules)
    first, last_end = times[0], times[-1] + 60
    # run di minuti mancanti fra M1 consecutivi
    runs = []
    for x, y in zip(times, times[1:]):
        if y - x > 60:
            s, n = x + 60, (y - x) // 60 - 1
            ne = sum(1 for k in range(n) if expl(s + 60 * k))
            runs.append((s, n, label_run(s, n), ne))
    by_bar = collections.defaultdict(list)           # t barra -> [(run_start, minutes_in_bar, label, run_minutes)]
    for s, n, lab, ne in runs:
        e = s + n * 60
        b = s - s % H4
        while b < e:
            lo, hi = max(s, b), min(e, b + H4)
            ue = sum(1 for m in range(lo, hi, 60) if not expl(m))
            by_bar[b].append((lo, (hi - lo) // 60, lab, n, ue))
            b += H4
    # riconciliazione
    bars = collections.Counter(COMP[r[7]] for r in h4)
    present = sum(r[5] for r in h4)
    miss_store = sum(r[6] for r in h4)
    edge_min = 0
    for r in h4:
        tot = H4 // 60
        edge_min += tot - r[5] - r[6]
    non = [r for r in h4 if r[7] != 0]
    cat_bars = collections.Counter()                 # etichetta -> barre che la contengono
    cat_min = collections.Counter()
    combos = collections.Counter()
    primary = collections.Counter()
    per_bar = []
    order = ["LONG_UNCLASSIFIED_GAP", "INTRADAY_GAP_10_99", "ISOLATED_NO_TICK_MINUTES", "HOLIDAY_CLOSURE", "WEEKEND_CLOSE", "DAILY_BREAK"]
    for r in non:
        t = r[0]
        info = by_bar.get(t, [])
        labs = sorted({i[2] for i in info}, key=order.index)
        edge = (H4 // 60) - r[5] - r[6]
        if edge:
            labs = ["COVERAGE_EDGE"] + labs
        for l in labs:
            cat_bars[l] += 1
        for i in info:
            cat_min[i[2]] += i[1]
        combos["+".join(labs) or "NONE"] += 1
        primary[(labs[0] if labs else "NONE") if COMP[r[7]] == "GAP" else "+".join(labs) or "NONE"] += 1
        per_bar.append({"t": dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "comp": COMP[r[7]], "present": r[5], "missing": r[6], "edge": edge, "reason": r[8],
                        "runs": [{"start": dt.datetime.fromtimestamp(i[0], dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "min_in_bar": i[1], "unexplained_min_in_bar": i[4], "run_min": i[3], "label": i[2]} for i in info]})
    # sensibilita' ipotetica: se pausa giornaliera, weekend e festivita' fossero attesi (NON applicata)
    known = {"DAILY_BREAK", "WEEKEND_CLOSE", "HOLIDAY_CLOSURE"}
    hyp_complete = 0; hyp_other = 0
    for r in non:
        labs = {i[2] for i in by_bar.get(r[0], [])}
        edge = (H4 // 60) - r[5] - r[6]
        if not edge and labs and labs <= known:
            hyp_complete += 1
        else:
            hyp_other += 1
    gap_bars = [p for p in per_bar if p["comp"] == "GAP"]
    gap_lab = collections.Counter()
    for p in gap_bars:
        ls = sorted({x["label"] for x in p["runs"] if x["unexplained_min_in_bar"]}, key=order.index)
        gap_lab["+".join(ls) or "NONE"] += 1
    part_unexpl = sum(1 for p in per_bar if p["comp"] == "PARTIAL" and any(x["unexplained_min_in_bar"] for x in p["runs"]))
    expl_by_label = collections.Counter(); unexpl_by_label = collections.Counter()
    for p in per_bar:
        for x in p["runs"]:
            unexpl_by_label[x["label"]] += x["unexplained_min_in_bar"]; expl_by_label[x["label"]] += x["min_in_bar"] - x["unexplained_min_in_bar"]
    gap_short = gap_lab.get("ISOLATED_NO_TICK_MINUTES", 0)
    rep = {
        "schema": "NEXUS_H4_COMPLETENESS_AUDIT_V1", "dataset_id": a.dataset, "read_only": True, "rules_modified": False,
        "reconciliation": {"h4_bars": len(h4), "by_code": dict(bars), "sum_present_minutes": present, "m1_records": len(m1), "present_equals_m1": present == len(m1),
                           "sum_missing_minutes_store": miss_store, "sum_edge_minutes": edge_min,
                           "bar_minutes_total": len(h4) * 240, "identity_present_missing_edge": present + miss_store + edge_min == len(h4) * 240,
                           "non_complete": len(non), "non_complete_share": round(len(non) / len(h4), 4), "first_m1_utc": dt.datetime.fromtimestamp(first, dt.timezone.utc).isoformat(), "last_m1_end_utc": dt.datetime.fromtimestamp(last_end, dt.timezone.utc).isoformat()},
        "no_tick_runs_total": len(runs), "no_tick_minutes_total": sum(x[1] for x in runs), "runs_by_label": dict(collections.Counter(x[2] for x in runs)),
        "non_complete_bars_containing_label": dict(cat_bars), "minutes_in_non_complete_bars_by_label": dict(cat_min),
        "non_complete_bars_by_combination": dict(combos.most_common()),
        "gap_bars": {"n": len(gap_bars), "by_label_of_unexplained_runs": dict(gap_lab), "with_only_isolated_no_tick_minutes": gap_short, "partial_bars_with_any_unexplained_minute": part_unexpl},
        "minutes_in_non_complete_bars_explained_by_store_calendar": dict(expl_by_label), "minutes_in_non_complete_bars_unexplained_by_store_calendar": dict(unexpl_by_label), "store_calendar_rules": len(rules), "store_calendar_status": man.get("calendar", {}).get("status"),
        "hypothetical_sensitivity_NOT_APPLIED": {"note": "se pausa giornaliera, chiusura settimanale e festivita' note fossero considerate attese (calendario verificato), queste barre non-COMPLETE diventerebbero COMPLETE; non e' un cambio di regola",
                                                  "would_become_complete": hyp_complete, "would_remain_not_complete": hyp_other,
                                                  "hypothetical_complete_share": round((bars["COMPLETE"] + hyp_complete) / len(h4), 4)},
        "holiday_list_basis": "elenco statico USA/Natale/Capodanno/Venerdi' Santo (euristica; il calendario del feed NON e' verificato)",
        "per_bar": per_bar,
    }
    json.dump(rep, open(a.report, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    s = {k: v for k, v in rep.items() if k != "per_bar"}
    print(json.dumps(s, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
