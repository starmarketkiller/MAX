"""Isolated, pinned producer invocation. No operational backend imports or network."""
import sys
sys.dont_write_bytecode = True
import hashlib
import json
from pathlib import Path
from dataclasses import asdict


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)


def verify(lock):
    # Verify the complete Python inventory BEFORE importing any producer helper.
    for name, inventory in lock["files"].items():
        root = Path(lock["roots"][name]).resolve()
        actual = {f.relative_to(root).as_posix() for f in root.rglob("*.py") if "__pycache__" not in f.parts}
        if actual != set(inventory):
            raise ValueError("PRODUCER_INVENTORY_MISMATCH")
        for rel, expected in inventory.items():
            f = (root / rel).resolve()
            if not f.is_relative_to(root) or hashlib.sha256(f.read_bytes()).hexdigest() != expected:
                raise ValueError("PRODUCER_HASH_MISMATCH")


def main(lock, request):
    verify(lock)
    for name in ("te", "mg", "comparison"):
        sys.path.insert(0, lock["roots"][name])
    from mgcore import VERSION
    if VERSION != lock["mgcore_version"]:
        raise ValueError("PRODUCER_VERSION_MISMATCH")
    from mgcore.bars import Bar
    from mgcore.recognizer import run, Config
    from mgcore.visual import build_bundle
    from suite import Suite
    import fixtures
    proof = {"lock_sha256": hashlib.sha256(canonical(lock).encode()).hexdigest(),
             "mgcore_version": VERSION, "te03_source_sha256": hashlib.sha256(canonical(lock["files"]["te"]).encode()).hexdigest()}
    if request["operation"] == "fixture":
        bars = fixtures.build()
        return {"m1": fixtures.to_m1(bars), "manual_reference": fixtures.REFERENCE,
                "provenance": {**proof, "input_kind": "SYNTHETIC_PLANTED_CLAUDE_02_NOT_MARKET"}}
    m1, minutes = request["m1"], request["minutes"]
    if type(minutes) is not int or minutes not in (1, 5, 15, 30, 60, 240, 1440, 10080, 43200):
        raise ValueError("TIMEFRAME_INVALID")
    if not isinstance(m1, list) or len(m1) > 1600:
        raise ValueError("INPUT_LIMIT")
    if not m1:
        return {"batches": [], "provenance": proof}
    # Exclude an incomplete leading bucket for BOTH producers, explicitly.
    period = minutes * 60000
    aligned_start = ((m1[0][0] + period - 1) // period) * period
    aligned = [b for b in m1 if b[0] >= aligned_start]
    if not aligned:
        return {"batches": [], "provenance": proof}
    tf = request["tf"]
    suite = Suite({"M1": 1, tf: minutes}, tf, level_scales=[tf], geom_scales=[tf], engines=("level", "geom")).run(aligned)
    scale = suite.feed.scales[tf]
    bars = [Bar(scale.t_open[i], scale.o[i], scale.h[i], scale.l[i], scale.c[i], period) for i in range(len(scale.c))]
    if len(bars) > 200:
        raise ValueError("RECOGNIZER_RESOURCE_GATE_200_CLOSED_BARS_NO_TRUNCATION")
    common = {**proof, "input_sha256": hashlib.sha256(canonical(aligned).encode()).hexdigest(),
              "closed_bars_sha256": hashlib.sha256(canonical([[b.t_open, b.o, b.h, b.l, b.c, b.tf] for b in bars]).encode()).hexdigest(),
              "input_kind": "COMPUTED_FROM_SYNTHETIC_INPUT", "closed_bars": len(bars), "timeframe": tf,
              "leading_partial_minutes_excluded": len(m1) - len(aligned)}
    batches = []
    for name, cfg in (("MGCORE", Config()), ("MGCORE_SWING", Config(swing_only=True))):
        recs = run(bars, cfg)
        if len(recs) > 5000:
            raise ValueError("RECOGNIZER_RESOURCE_GATE_5000_STRUCTURES_NO_TRUNCATION")
        visual = build_bundle(bars, recs, asdict(cfg))
        batches.append({"source": name, "visual": visual, "raw": recs, "provenance": {**common, "params": asdict(cfg)}})
    swings = {s["key"]: s for s in suite.swing_log}
    def lifecycle(events, key, sid, available):
        native = [e for e in events if e.get(key) == sid and e["type"] in {"STATE_CHANGE", "ARCHIVED"}]
        translated = {}
        for e in native:
            if e["type"] == "ARCHIVED": translated[e["t"]] = "ARCHIVED"
            elif e.get("new") == "BROKEN": translated[e["t"]] = "BROKEN"
            elif e.get("new") == "RETESTED": translated[e["t"]] = "CANDIDATE_UNVALIDATED"
        initial = [status for t, status in sorted(translated.items()) if t <= available]
        return {"initial_status": initial[-1] if initial else "CANDIDATE_UNVALIDATED",
                "status_history": [{"available_at": t, "status": status} for t, status in sorted(translated.items()) if t > available],
                "native_history": [{"t": e["t"], "event": e["type"], "state": e.get("new")} for e in native]}
    te_records = []
    for level in suite.level.levels:
        s = swings[level["key"]]
        te_records.append({"id": level["id"], "type": "TE_LEVEL_" + level["ref_type"].replace("+", "_"),
            "available_at": level["t_avail"], "valid_from": scale.t_close[level["j_created"]],
            "anchors": [{"origin": level["ref_type"], "bar_open": None, "t_extreme": s["t_extreme"], "t_available": s["t_avail"], "price": level["price"]}],
            "geometry": {"band_lo": level["lo"], "band_hi": level["hi"]}, "native_state": level["state"],
            "why": "TE-03 level_engine: livello emesso da un singolo swing; ref_type=" + level["ref_type"] + ". Non e una coppia mgcore.",
            **lifecycle(suite.level.events, "level", level["id"], level["t_avail"])})
    for line in suite.geom.lines:
        g = line["geom"]
        anchors = [{"origin": "TE03_WICK", "bar_open": None, "t_extreme": g["t_" + k], "t_available": swings[g["key_" + k]]["t_avail"], "price": g["p_" + k]} for k in ("a", "b")]
        te_records.append({"id": line["id"], "type": "TE_DIAGONAL_WICK", "available_at": line["t_freeze"],
            "valid_from": scale.t_close[line["j_created"]], "anchors": anchors,
            "geometry": {"t1": g["t_a"], "p1": g["p_a"], "t2": g["t_b"], "p2": g["p_b"], "slope_per_ms": g["m"]},
            "native_state": line["state"], "why": "TE-03 geometry_engine: linea fra swing consecutivi, prezzi wick; famiglia BODY non implementata.",
            **lifecycle(suite.geom.events, "line", line["id"], line["t_freeze"])})
    batches.append({"source": "TE03", "records": te_records, "provenance": {**common, "engine_version": "te03-" + proof["te03_source_sha256"][:12]}})
    return {"batches": batches, "provenance": common}


if __name__ == "__main__":
    try:
        lock = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        request = json.loads(sys.stdin.read(1000000))
        print(canonical(main(lock, request)))
    except Exception as exc:
        # Never echo prices, input text, paths, credentials or producer traceback.
        print(canonical({"error": str(exc) if isinstance(exc, ValueError) else "PRODUCER_EXECUTION_FAILED"}))
        sys.exit(2)
