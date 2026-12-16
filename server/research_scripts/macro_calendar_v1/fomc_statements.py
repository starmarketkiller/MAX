"""Sourced FOMC statement release times from federalreserve.gov.

Reads the Fed's FOMC calendar page for the list of statement press releases
(`/newsevents/pressreleases/monetaryYYYYMMDDa.htm`), then reads each release
page and keeps it only if

* the title says "Federal Reserve issues FOMC statement" (this drops e.g. the
  2025-08-22 Statement on Longer-Run Goals release, which is not a meeting
  statement and came out at 10:00 a.m.);
* the page date matches the date in the URL;
* the page carries an explicit "For release at H:MM a.m./p.m. EST|EDT" line,
  and the EST/EDT label agrees with America/New_York on that date.

Nothing is assumed: the clock is the one printed on each page. A page that
fails any check is reported and left out, never filled in.

Usage (cloud or PC, network required):
    python -m macro_calendar_v1.fomc_statements --start 2023-02-04 --end 2026-02-04 \
        --out macro_calendar_v1/sourced/fomc_statements_sourced.csv
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import sys
import time as _time
import urllib.request
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
BASE = "https://www.federalreserve.gov"
CALENDAR_URL = BASE + "/monetarypolicy/fomccalendars.htm"
RELEASE_PATH = "/newsevents/pressreleases/monetary{ymd}a.htm"
USER_AGENT = "Mozilla/5.0 (research calendar builder)"

STATEMENT_TITLE = "Federal Reserve issues FOMC statement"
_LINK_RE = re.compile(r"monetary(20\d{6})a\.htm")
_TITLE_RE = re.compile(r'<h3 class="title">\s*([^<]+?)\s*</h3>', re.I)
_DATE_RE = re.compile(r'class="article__time">\s*([A-Za-z]+ \d{1,2}, \d{4})', re.I)
_RELEASE_RE = re.compile(r"For release at\s+(\d{1,2}):(\d{2})\s*([ap])\.?m\.?\s*(EST|EDT)", re.I)

CSV_COLUMNS = ("event", "reference_period", "release_date_local", "release_time_local",
               "local_timezone", "source_url", "retrieved_at_utc", "actual", "forecast",
               "previous", "forecast_source", "revision_note")


class ParseError(ValueError):
    pass


def statement_dates_from_calendar(calendar_html):
    """Sorted unique YYYYMMDD strings of statement releases linked on the calendar page."""
    return sorted(set(_LINK_RE.findall(calendar_html)))


def parse_release_page(page_html, ymd):
    """Return {'date': date, 'clock': 'HH:MM', 'tz_label': 'EST'|'EDT', 'title': str}.

    Raises ParseError when the page is not a meeting statement or is inconsistent."""
    m_title = _TITLE_RE.search(page_html)
    if not m_title:
        raise ParseError(f"{ymd}: no title")
    title = html.unescape(m_title.group(1)).strip()
    if STATEMENT_TITLE.lower() not in title.lower():
        raise ParseError(f"{ymd}: not a meeting statement ({title!r})")

    m_date = _DATE_RE.search(page_html)
    if not m_date:
        raise ParseError(f"{ymd}: no page date")
    page_date = datetime.strptime(m_date.group(1), "%B %d, %Y").date()
    url_date = date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:]))
    if page_date != url_date:
        raise ParseError(f"{ymd}: page date {page_date} != URL date {url_date}")

    m_rel = _RELEASE_RE.search(page_html)
    if not m_rel:
        raise ParseError(f"{ymd}: no 'For release at' line")
    hh, mm, ampm, tz_label = int(m_rel.group(1)), int(m_rel.group(2)), m_rel.group(3).lower(), m_rel.group(4).upper()
    if not (1 <= hh <= 12 and 0 <= mm < 60):
        raise ParseError(f"{ymd}: bad clock {hh}:{mm}")
    hh24 = (hh % 12) + (12 if ampm == "p" else 0)

    local = datetime.combine(page_date, time(hh24, mm), tzinfo=NEW_YORK)
    expected = "EDT" if local.dst() and local.dst().total_seconds() else "EST"
    if tz_label != expected:
        raise ParseError(f"{ymd}: page says {tz_label}, America/New_York is {expected} on {page_date}")

    return {"date": page_date, "clock": f"{hh24:02d}:{mm:02d}", "tz_label": tz_label, "title": title}


def to_row(parsed, source_url, retrieved_at_utc):
    d = parsed["date"]
    return {
        "event": "FOMC_STATEMENT",
        "reference_period": d.strftime("%Y-%m"),
        "release_date_local": d.isoformat(),
        "release_time_local": parsed["clock"],
        "local_timezone": "America/New_York",
        "source_url": source_url,
        "retrieved_at_utc": retrieved_at_utc,
        "actual": "", "forecast": "", "previous": "", "forecast_source": "",
        "revision_note": f"page: 'For release at' {parsed['clock']} {parsed['tz_label']}",
    }


def _fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def build(start, end, fetch=_fetch, pause_s=0.5):
    """Return (rows, problems) for statements with start <= date < end."""
    ymds = [y for y in statement_dates_from_calendar(fetch(CALENDAR_URL))
            if start <= date(int(y[:4]), int(y[4:6]), int(y[6:])) < end]
    rows, problems = [], []
    for ymd in ymds:
        url = BASE + RELEASE_PATH.format(ymd=ymd)
        try:
            page = fetch(url)
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            rows.append(to_row(parse_release_page(page, ymd), url, stamp))
        except ParseError as exc:
            problems.append(str(exc))
        except OSError as exc:
            problems.append(f"{ymd}: fetch failed ({exc})")
        if pause_s:
            _time.sleep(pause_s)
    return rows, problems


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--start", required=True, type=date.fromisoformat)
    ap.add_argument("--end", required=True, type=date.fromisoformat, help="exclusive")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    rows, problems = build(args.start, args.end)
    write_csv(rows, args.out)
    print(f"wrote {len(rows)} FOMC_STATEMENT rows to {args.out}")
    for p in problems:
        print("skipped:", p, file=sys.stderr)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
