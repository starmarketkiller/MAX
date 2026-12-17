"""Which events would use a given day as a control? (read-only audit, no bars needed)

A calendar gap (a real release day with no row) turns that day into an ordinary
non-event weekday, so ``windows.candidate_control_days`` may pick it as a control.
This module answers, from the calendar and the prereg alone, which events would
pick it and what their control set would be if the day were not available
(either because the row is added as an event, or because the day is excluded).

It does not change the prereg, the runner or any experiment output.

    python -m macro_event_gate_v1.control_audit \\
        --calendar-csv macro_calendar_v1/sourced/meg_nfp_cpi_fomc_sourced.csv \\
        --day 2024-07-05
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

from . import prereg as prereg_mod
from .calendar_loader import event_days_utc_dates, load_events_csv
from .windows import candidate_control_days

HERE = os.path.dirname(os.path.abspath(__file__))
PREREG_PATH = os.path.join(HERE, "prereg_MEG-NFP-CPI-FOMC-001.json")
DEFAULT_SPLITS = ("discovery_a", "discovery_b", "internal_validation")


def events_using_control_day(events, prereg, day, splits=DEFAULT_SPLITS):
    """Events whose control set contains ``day`` (YYYY-MM-DD, UTC date).

    Returns one dict per affected event with the control set as the runner would
    build it now and the control set with ``day`` unavailable.
    """
    datetime.strptime(day, "%Y-%m-%d")  # fail loudly on malformed input
    params = prereg["params"]
    days_now = event_days_utc_dates(events)
    days_without = days_now | {day}
    out = []
    for split in splits:
        start, end = prereg_mod.split_window(prereg, split)
        for row in events:
            ts = int(row["release_ts"])
            if not (start <= ts < end):
                continue
            now = candidate_control_days(ts, days_now, start, end, params, prereg)
            if day not in now:
                continue
            without = candidate_control_days(ts, days_without, start, end, params, prereg)
            out.append({
                "split": split,
                "event": row["event"],
                "release_utc": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
                "controls_now": now,
                "controls_without_day": without,
                "n_events_in_split": sum(1 for r in events if start <= int(r["release_ts"]) < end),
            })
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--calendar-csv", required=True)
    parser.add_argument("--day", required=True, help="YYYY-MM-DD (UTC date)")
    parser.add_argument("--prereg", default=PREREG_PATH)
    parser.add_argument("--allow-synthetic-calendar", action="store_true")
    args = parser.parse_args(argv)
    prereg = prereg_mod.load(args.prereg)
    events = load_events_csv(
        args.calendar_csv,
        allow_synthetic=args.allow_synthetic_calendar,
        event_types=prereg["params"]["event_types"],
    )
    print(json.dumps(events_using_control_day(events, prereg, args.day), indent=2))


if __name__ == "__main__":
    main()
