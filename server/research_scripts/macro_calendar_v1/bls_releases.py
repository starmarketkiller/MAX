"""Sourced NFP and CPI release times from the BLS news releases archived on FRASER.

bls.gov answers 403 to cloud clients, so this builder reads the original BLS
news-release PDFs as archived by FRASER (Federal Reserve Bank of St. Louis):

* NFP: title "The Employment Situation" (fraser.stlouisfed.org/title/employment-situation-144)
* CPI: title "Consumer Price Index"     (fraser.stlouisfed.org/title/consumer-price-index-6838)

For each FRASER item it reads the item page (title, ``dateIssued``, PDF link)
and then page 1 of the BLS PDF, and keeps the release only if

* the item title is "<series> <Month> <YYYY>" (drops notices such as the 2025
  shutdown notices, which are not releases);
* the PDF carries the BLS embargo line
  "embargoed until H:MM a.m. (ET) <Weekday>, <Month D, YYYY>";
* the embargo date equals FRASER ``dateIssued`` and the weekday matches it;
* the PDF headline ("THE EMPLOYMENT SITUATION — JANUARY 2024",
  "CONSUMER PRICE INDEX – SEPTEMBER 2025") names the same reference month as
  the item title.

Nothing is assumed: the clock is the one printed in each release. A release
that fails a check is reported and left out, never filled in. "(ET)" is the
BLS label for America/New_York local time (EST or EDT on that date).

Usage (cloud or PC, network required; needs ``pypdf`` or the ``pdftotext`` CLI):
    python -m macro_calendar_v1.bls_releases --start 2023-02-04 --end 2026-02-04 \
        --out macro_calendar_v1/sourced/nfp_cpi_sourced.csv
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import re
import shutil
import subprocess
import sys
import tempfile
import time as _time
import urllib.request
from datetime import date, datetime, timezone

FRASER = "https://fraser.stlouisfed.org"
# FRASER drops custom/browser-like agents; the default Python-urllib agent is served.

SERIES = {
    "NFP": {"title_path": "/title/employment-situation-144", "item_title": "The Employment Situation",
            "headline": r"EMPLOYMENT\s+SITUATION"},
    "CPI": {"title_path": "/title/consumer-price-index-6838", "item_title": "Consumer Price Index",
            "headline": r"CONSUMER\s+PRICE\s+INDEX"},
}

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")
_MONTH_ALT = "|".join(MONTHS)
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_META_RE = r'<meta name="{name}" content="([^"]*)"'
_PDF_META_RE = re.compile(r'<meta name="citation_pdf_url" content="([^"]+\.pdf)"', re.I)
_EMBARGO_RE = re.compile(
    r"embargoed\s+until\b.{0,80}?(\d{1,2}):(\d{2})\s*([ap])\.?\s*m\.?\s*\(\s*ET\s*\)\s*"
    r"(" + "|".join(_WEEKDAYS) + r"),?\s+([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})",
    re.I | re.S)

# Reference months with no BLS release of their own. Anything else missing inside
# the built range is reported as a gap, never filled.
NOT_PUBLISHED = {
    ("NFP", "2025-10"): "no separate release: 2025 lapse in appropriations (folded into the Nov 2025 release)",
    ("CPI", "2025-10"): "not published: 2025 lapse in appropriations",
}

CSV_COLUMNS = ("event", "reference_period", "release_date_local", "release_time_local",
               "local_timezone", "source_url", "retrieved_at_utc", "actual", "forecast",
               "previous", "forecast_source", "revision_note")


class ParseError(ValueError):
    pass


def item_slugs(title_html, event):
    """Sorted unique item slugs (e.g. 'january-2024-659531') linked on a FRASER title page."""
    base = SERIES[event]["title_path"].rsplit("/", 1)[1]
    found = re.findall(re.escape(base) + r"\\?/([a-z0-9\-]+-\d+)", title_html)
    return sorted(set(found))


def _meta(item_html, name):
    m = re.search(_META_RE.format(name=name), item_html)
    return html.unescape(m.group(1)).strip() if m else ""


def item_date_issued(item_html):
    """FRASER ``dateIssued`` as a date, or None if absent/unreadable.

    Tolerates a missing space after the month ('March14, 2023' on one item);
    the embargo line in the PDF is cross-checked against it anyway."""
    raw = re.sub(r"([A-Za-z])(\d)", r"\1 \2", _meta(item_html, "dateIssued"))
    try:
        return datetime.strptime(raw, "%B %d, %Y").date()
    except ValueError:
        return None


def parse_item_page(item_html, event):
    """Return {'reference_period': 'YYYY-MM', 'date_issued': date, 'pdf_url': str, 'title': str}."""
    title = re.sub(r"\s+", " ", _meta(item_html, "sortTitle"))
    series = re.escape(SERIES[event]["item_title"].replace("The ", ""))
    # FRASER sortTitle seen as "January 2024" (NFP), "Consumer Price Index January 2024",
    # "April 2022 Consumer Price Index" or "July 2026 USDL261291". Notices and
    # announcements do not match and are refused.
    m_t = re.fullmatch(r"(?:(?:The\s+)?" + series + r"\s*)?(" + _MONTH_ALT + r")\s+(\d{4})"
                       r"(?:\s+(?:(?:The\s+)?" + series + r"|USDL-?\d+))?", title, re.I)
    if not m_t:
        raise ParseError(f"{event}: not a monthly release ({title!r})")
    ref = f"{int(m_t.group(2)):04d}-{MONTHS.index(m_t.group(1).lower()) + 1:02d}"

    issued = item_date_issued(item_html)
    if issued is None:
        raise ParseError(f"{event} {ref}: bad dateIssued {_meta(item_html, 'dateIssued')!r}")

    m_pdf = _PDF_META_RE.search(item_html)
    if not m_pdf:
        raise ParseError(f"{event} {ref}: no PDF link")
    pdf_url = re.sub(r"(?<!:)//+", "/", m_pdf.group(1))
    return {"reference_period": ref, "date_issued": issued, "pdf_url": pdf_url, "title": title}


def parse_release_text(text, event, item):
    """Check page-1 text of the BLS PDF against the item; return {'date', 'clock'}."""
    ref = item["reference_period"]
    flat = re.sub(r"\s+", " ", text)
    m = _EMBARGO_RE.search(flat)
    if not m:
        raise ParseError(f"{event} {ref}: no embargo line in PDF")
    hh, mm, ampm = int(m.group(1)), int(m.group(2)), m.group(3).lower()
    if not (1 <= hh <= 12 and 0 <= mm < 60):
        raise ParseError(f"{event} {ref}: bad clock {hh}:{mm}")
    hh24 = (hh % 12) + (12 if ampm == "p" else 0)
    try:
        rel_date = datetime.strptime(f"{m.group(5)} {m.group(6)} {m.group(7)}", "%B %d %Y").date()
    except ValueError as exc:
        raise ParseError(f"{event} {ref}: bad embargo date") from exc
    if rel_date != item["date_issued"]:
        raise ParseError(f"{event} {ref}: embargo date {rel_date} != FRASER dateIssued {item['date_issued']}")
    if _WEEKDAYS[rel_date.weekday()].lower() != m.group(4).lower():
        raise ParseError(f"{event} {ref}: weekday {m.group(4)} does not match {rel_date}")

    m_h = re.search(SERIES[event]["headline"] + r"\s*[\u2014\u2013\-]+\s*(" + _MONTH_ALT + r")\s+(\d{4})",
                    flat, re.I)
    if not m_h:
        raise ParseError(f"{event} {ref}: no headline with reference month in PDF")
    head_ref = f"{int(m_h.group(2)):04d}-{MONTHS.index(m_h.group(1).lower()) + 1:02d}"
    if head_ref != ref:
        raise ParseError(f"{event} {ref}: PDF headline names {head_ref}")
    return {"date": rel_date, "clock": f"{hh24:02d}:{mm:02d}"}


def to_row(event, item, parsed, item_url, retrieved_at_utc):
    return {
        "event": event,
        "reference_period": item["reference_period"],
        "release_date_local": parsed["date"].isoformat(),
        "release_time_local": parsed["clock"],
        "local_timezone": "America/New_York",
        "source_url": item["pdf_url"],
        "retrieved_at_utc": retrieved_at_utc,
        "actual": "", "forecast": "", "previous": "", "forecast_source": "",
        "revision_note": f"BLS PDF: 'embargoed until' {parsed['clock']} (ET); FRASER item {item_url}",
    }


def _fetch_bytes(url, timeout=60):
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch(url, timeout=60):
    return _fetch_bytes(url, timeout).decode("utf-8", errors="replace")


def pdf_first_page_text(data):
    """Page-1 text via pypdf, else the pdftotext CLI. Raises ParseError if neither works."""
    try:
        import pypdf  # noqa: PLC0415
        return pypdf.PdfReader(io.BytesIO(data)).pages[0].extract_text() or ""
    except ImportError:
        pass
    exe = shutil.which("pdftotext")
    if not exe:
        raise ParseError("no PDF text extractor (install pypdf or poppler pdftotext)")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        return subprocess.run([exe, "-l", "1", tmp.name, "-"], capture_output=True, text=True,
                              check=True).stdout


def build(events, start, end, fetch=_fetch, fetch_pdf_text=None, pause_s=0.5):
    """Return (rows, problems) for releases with start <= release date < end."""
    if fetch_pdf_text is None:
        def fetch_pdf_text(url):
            return pdf_first_page_text(_fetch_bytes(url))
    rows, problems = [], []
    for event in events:
        title_html = fetch(FRASER + SERIES[event]["title_path"])
        for slug in item_slugs(title_html, event):
            m_year = re.search(r"(20\d\d)", slug)
            # Release dates lag the reference month by at most ~2 months (shutdowns);
            # skip items whose reference year cannot fall in [start, end).
            if not m_year or not (start.year - 1 <= int(m_year.group(1)) <= end.year):
                continue
            item_url = FRASER + SERIES[event]["title_path"] + "/" + slug
            try:
                item_html = fetch(item_url)
                issued = item_date_issued(item_html)
                if issued is not None and not (start <= issued < end):
                    continue
                item = parse_item_page(item_html, event)
                if not (start <= item["date_issued"] < end):
                    continue
                parsed = parse_release_text(fetch_pdf_text(item["pdf_url"]), event, item)
                stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                rows.append(to_row(event, item, parsed, item_url, stamp))
            except ParseError as exc:
                problems.append(str(exc))
            except (OSError, subprocess.CalledProcessError) as exc:
                problems.append(f"{event} {slug}: fetch failed ({exc})")
            if pause_s:
                _time.sleep(pause_s)
    rows.sort(key=lambda r: (r["release_date_local"], r["event"]))
    return rows, problems


def missing_reference_months(rows):
    """[(event, 'YYYY-MM')] absent between each event's first and last reference month,
    excluding NOT_PUBLISHED. A gap here means the archive lacks that release."""
    gaps = []
    for event in sorted({r["event"] for r in rows}):
        refs = {r["reference_period"] for r in rows if r["event"] == event}
        y, m = (int(x) for x in min(refs).split("-"))
        last = max(refs)
        while f"{y:04d}-{m:02d}" <= last:
            ref = f"{y:04d}-{m:02d}"
            if ref not in refs and (event, ref) not in NOT_PUBLISHED:
                gaps.append((event, ref))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return gaps


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--start", required=True, type=date.fromisoformat)
    ap.add_argument("--end", required=True, type=date.fromisoformat, help="exclusive")
    ap.add_argument("--events", default="NFP,CPI")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    events = [e.strip() for e in args.events.split(",") if e.strip()]
    rows, problems = build(events, args.start, args.end)
    write_csv(rows, args.out)
    print(f"wrote {len(rows)} rows ({', '.join(events)}) to {args.out}")
    for p in problems:
        print("skipped:", p, file=sys.stderr)
    for event, ref in missing_reference_months(rows) if rows else []:
        print(f"GAP: {event} {ref} has no archived release; left absent (do not fill)", file=sys.stderr)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
