"""Offline tests for the federalreserve.gov FOMC statement calendar builder."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from macro_calendar_v1.fomc_statements import (CALENDAR_URL, ParseError, build,  # noqa: E402
                                               parse_release_page, statement_dates_from_calendar)
from macro_calendar_v1.release_time import validate_rows  # noqa: E402


def _page(title, page_date, release_line):
    return (f'<html><h3 class="title">{title}</h3>'
            f'<p class="article__time">{page_date}</p>'
            f'<p>{release_line}                     </p></html>')


STATEMENT = "Federal Reserve issues FOMC statement"


def test_statement_page_parsed_winter():
    p = parse_release_page(_page(STATEMENT, "January 29, 2025", "For release at 2:00 p.m. EST"), "20250129")
    assert p["date"] == date(2025, 1, 29) and p["clock"] == "14:00" and p["tz_label"] == "EST"


def test_statement_page_parsed_summer():
    p = parse_release_page(_page(STATEMENT, "September 17, 2025", "For release at 2:00 p.m. EDT"), "20250917")
    assert p["clock"] == "14:00" and p["tz_label"] == "EDT"


def test_non_statement_release_refused():
    title = "Federal Open Market Committee announces approval of updates to its Statement on Longer-Run Goals"
    with pytest.raises(ParseError, match="not a meeting statement"):
        parse_release_page(_page(title, "August 22, 2025", "For release at 10:00 a.m. EDT"), "20250822")


def test_wrong_dst_label_refused():
    with pytest.raises(ParseError, match="America/New_York is EST"):
        parse_release_page(_page(STATEMENT, "January 29, 2025", "For release at 2:00 p.m. EDT"), "20250129")


def test_url_date_mismatch_refused():
    with pytest.raises(ParseError, match="page date"):
        parse_release_page(_page(STATEMENT, "January 30, 2025", "For release at 2:00 p.m. EST"), "20250129")


def test_missing_release_line_refused():
    with pytest.raises(ParseError, match="For release at"):
        parse_release_page(_page(STATEMENT, "January 29, 2025", "no clock here"), "20250129")


def test_build_filters_range_and_rows_pass_schema():
    calendar = ("<a href='/newsevents/pressreleases/monetary20221214a.htm'></a>"
                "<a href='/newsevents/pressreleases/monetary20250129a.htm'></a>"
                "<a href='/newsevents/pressreleases/monetary20250822a.htm'></a>")
    pages = {
        CALENDAR_URL: calendar,
        "monetary20250129a": _page(STATEMENT, "January 29, 2025", "For release at 2:00 p.m. EST"),
        "monetary20250822a": _page("Other release", "August 22, 2025", "For release at 10:00 a.m. EDT"),
    }

    def fake_fetch(url):
        if url == CALENDAR_URL:
            return pages[url]
        return pages[url.rsplit("/", 1)[1][:-4]]

    assert statement_dates_from_calendar(calendar) == ["20221214", "20250129", "20250822"]
    rows, problems = build(date(2023, 2, 4), date(2026, 2, 4), fetch=fake_fetch, pause_s=0)
    assert [r["release_date_local"] for r in rows] == ["2025-01-29"]
    assert len(problems) == 1 and "20250822" in problems[0]
    assert validate_rows(rows) == []


def test_committed_sourced_calendar_is_valid_and_real():
    path = RESEARCH / "macro_calendar_v1" / "sourced" / "fomc_statements_sourced.csv"
    from macro_event_gate_v1.calendar_loader import load_events_csv
    events = load_events_csv(str(path), allow_synthetic=False, event_types=["FOMC_STATEMENT"])
    assert len(events) == 24  # 8 scheduled meetings x 3 years (2023-02-04 .. 2026-02-04)
    assert all(e["source_url"].startswith("https://www.federalreserve.gov/newsevents/pressreleases/")
               for e in events)
    assert all(e["release_time_local"] == "14:00" for e in events)
