"""Offline tests for the NFP/CPI release-time builder (BLS PDFs archived on FRASER)."""
from __future__ import annotations

import csv
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research_scripts"
sys.path.insert(0, str(RESEARCH))

from macro_calendar_v1.bls_releases import (FRASER, SERIES, ParseError, build,  # noqa: E402
                                            item_slugs, missing_reference_months,
                                            parse_item_page, parse_release_text)
from macro_calendar_v1.release_time import validate_rows  # noqa: E402

SOURCED = RESEARCH / "macro_calendar_v1" / "sourced"


def _item(sort_title, issued, pdf="https://fraser.stlouisfed.org//docs/releases/bls/x.pdf"):
    return (f'<meta name="sortTitle" content="{sort_title}">\n'
            f'<meta name="dateIssued" content="{issued}">\n'
            f'<meta name="citation_pdf_url" content="{pdf}"/>')


# Page-1 text as pypdf extracts it (line breaks and the USDL number inside the embargo line).
NFP_TEXT = ("Transmission of material in this news release is embargoed until USDL-24-0148 \n"
            "8:30 a.m. (ET) Friday, February 2, 2024 \n \nTechnical information: ...\n"
            "THE EMPLOYMENT SITUATION \u2014 JANUARY 2024\nTotal nonfarm payroll employment rose")
CPI_TEXT = ("Transmission of material in this release is embargoed until USDL-25-1502 \n"
            "8:30 a.m. (ET) Friday, October 24, 2025      \nC\nontact information: ...\n"
            "CONSUMER PRICE INDEX \u2013 SEPTEMBER 2025 \nThe Consumer Price Index")


def test_item_titles_seen_on_fraser_are_parsed():
    nfp = parse_item_page(_item("January 2024", "February 2, 2024"), "NFP")
    assert nfp["reference_period"] == "2024-01" and nfp["date_issued"] == date(2024, 2, 2)
    assert nfp["pdf_url"] == "https://fraser.stlouisfed.org/docs/releases/bls/x.pdf"
    assert parse_item_page(_item("Consumer Price Index  January 2024", "February 13, 2024"),
                           "CPI")["reference_period"] == "2024-01"
    assert parse_item_page(_item("April 2022 Consumer Price Index", "May 11, 2022"),
                           "CPI")["reference_period"] == "2022-04"
    assert parse_item_page(_item("July 2026 USDL261291", "August 7, 2026"),
                           "NFP")["reference_period"] == "2026-07"


def test_missing_space_in_date_issued_is_tolerated():
    assert parse_item_page(_item("Consumer Price Index February 2023", "March14, 2023"),
                           "CPI")["date_issued"] == date(2023, 3, 14)


@pytest.mark.parametrize("title", [
    "Notice 2025 federal government shutdown impact on the Consumer Price Index",
    "Announcement Revised news release dates following the 2025 lapse in appropriations",
])
def test_notices_are_not_releases(title):
    with pytest.raises(ParseError, match="not a monthly release"):
        parse_item_page(_item(title, "October 1, 2025"), "CPI")


def test_embargo_and_headline_parsed():
    item = {"reference_period": "2024-01", "date_issued": date(2024, 2, 2)}
    assert parse_release_text(NFP_TEXT, "NFP", item) == {"date": date(2024, 2, 2), "clock": "08:30"}
    item = {"reference_period": "2025-09", "date_issued": date(2025, 10, 24)}
    assert parse_release_text(CPI_TEXT, "CPI", item)["clock"] == "08:30"


def test_embargo_date_must_match_fraser_date():
    item = {"reference_period": "2024-01", "date_issued": date(2024, 2, 9)}
    with pytest.raises(ParseError, match="dateIssued"):
        parse_release_text(NFP_TEXT, "NFP", item)


def test_weekday_must_match_date():
    item = {"reference_period": "2024-01", "date_issued": date(2024, 2, 2)}
    with pytest.raises(ParseError, match="weekday"):
        parse_release_text(NFP_TEXT.replace("Friday", "Thursday"), "NFP", item)


def test_headline_month_must_match_item():
    item = {"reference_period": "2023-12", "date_issued": date(2024, 2, 2)}
    with pytest.raises(ParseError, match="headline names 2024-01"):
        parse_release_text(NFP_TEXT, "NFP", item)


def test_no_embargo_line_refused():
    item = {"reference_period": "2024-01", "date_issued": date(2024, 2, 2)}
    with pytest.raises(ParseError, match="no embargo line"):
        parse_release_text("THE EMPLOYMENT SITUATION \u2014 JANUARY 2024", "NFP", item)


def test_build_filters_range_skips_notices_and_rows_pass_schema():
    title_path = SERIES["NFP"]["title_path"]
    title_html = ('"url":"\\/title\\/employment-situation-144\\/january-2024-659531"'
                  '"url":"\\/title\\/employment-situation-144\\/december-2022-628268"'
                  '"url":"\\/title\\/employment-situation-144\\/announcement-revised-2025-1"')
    pages = {
        FRASER + title_path: title_html,
        FRASER + title_path + "/january-2024-659531": _item("January 2024", "February 2, 2024"),
        FRASER + title_path + "/december-2022-628268": _item("December 2022", "January 6, 2023"),
        FRASER + title_path + "/announcement-revised-2025-1": _item(
            "Announcement Revised news release dates following the 2025 lapse in appropriations",
            "November 20, 2025"),
    }
    assert item_slugs(title_html, "NFP") == ["announcement-revised-2025-1", "december-2022-628268",
                                             "january-2024-659531"]
    rows, problems = build(["NFP"], date(2023, 2, 4), date(2026, 2, 4), fetch=pages.__getitem__,
                           fetch_pdf_text=lambda url: NFP_TEXT, pause_s=0)
    assert [(r["event"], r["reference_period"], r["release_time_local"]) for r in rows] == [
        ("NFP", "2024-01", "08:30")]
    assert len(problems) == 1 and "not a monthly release" in problems[0]
    assert validate_rows(rows) == []


def test_missing_reference_months_reports_gaps_but_not_known_absences():
    rows = [{"event": "NFP", "reference_period": p} for p in ("2025-08", "2025-09", "2025-11")]
    rows += [{"event": "CPI", "reference_period": p} for p in ("2024-05", "2024-07")]
    assert missing_reference_months(rows) == [("CPI", "2024-06")]


def _load(name, types):
    from macro_event_gate_v1.calendar_loader import load_events_csv
    return load_events_csv(str(SOURCED / name), allow_synthetic=False, event_types=types)


def test_committed_nfp_cpi_calendar_is_valid_and_real():
    events = _load("nfp_cpi_sourced.csv", ["NFP", "CPI"])
    counts = Counter(e["event"] for e in events)
    assert counts == {"NFP": 33, "CPI": 35}
    assert all(e["source_url"].startswith(("https://fraser.stlouisfed.org/docs/",
                                           "https://fraser.stlouisfed.org/files/docs/"))
               and e["source_url"].endswith(".pdf") for e in events)
    assert all(e["release_time_local"] == "08:30" for e in events)
    # Shutdown-shifted releases are read, not assumed from the usual schedule.
    by_key = {(e["event"], e["reference_period"]): e["release_date_local"] for e in events}
    assert by_key[("NFP", "2025-09")] == "2025-11-20"
    assert by_key[("CPI", "2025-09")] == "2025-10-24"
    # Known archive gap: FRASER has no June 2024 Employment Situation item. Left absent.
    rows = list(csv.DictReader(open(SOURCED / "nfp_cpi_sourced.csv", encoding="utf-8")))
    assert missing_reference_months(rows) == [("NFP", "2024-06")]


def test_merged_meg_calendar_is_exact_union_and_covers_every_split():
    def keyset(name):
        with open(SOURCED / name, encoding="utf-8") as h:
            return sorted(tuple(r.values()) for r in csv.DictReader(h))
    assert keyset("meg_nfp_cpi_fomc_sourced.csv") == sorted(
        keyset("fomc_statements_sourced.csv") + keyset("nfp_cpi_sourced.csv"))

    from macro_event_gate_v1 import prereg as prereg_mod
    from macro_event_gate_v1.calendar_loader import assert_event_coverage
    prereg = prereg_mod.load(str(RESEARCH / "macro_event_gate_v1" / "prereg_MEG-NFP-CPI-FOMC-001.json"))
    types = prereg["params"]["event_types"]
    events = _load("meg_nfp_cpi_fomc_sourced.csv", types)
    assert len(events) == 92
    windows = {s: prereg_mod.split_window(prereg, s)
               for s in ("discovery_a", "discovery_b", "internal_validation")}
    assert_event_coverage(events, types, windows)  # does not raise
