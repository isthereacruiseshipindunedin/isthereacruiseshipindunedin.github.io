#!/usr/bin/env python3
"""Scrape Port Otago's cruise ship schedule and write schedule.json.

The source page is an HTML table of individual moves (Arrival / Shift /
Departure). We pair them up per vessel into "visits" with an arrive and
depart time, which is what the website needs.

Usage:
    python scripts/scrape.py                 # fetch live page
    python scripts/scrape.py --tsv seed.tsv  # build from a pipe-separated file
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

SOURCE = "https://www.portotago.co.nz/marine-and-shipping/shipping-schedule/cruise-ships"
NZ = ZoneInfo("Pacific/Auckland")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "schedule.json"
CSV_OUT = ROOT / "data" / "cruise-schedule.csv"
UA = {"User-Agent": "isthereacruiseshipindunedin (+https://github.com/isthereacruiseshipindunedin/isthere)"}


class TableParser(HTMLParser):
    """Collect every <table> as a list of rows of cell text."""

    def __init__(self):
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()


def norm(row: dict) -> dict:
    return {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}


def fetch_rows() -> list[dict]:
    """Download the CSV linked from the schedule page; fall back to the HTML table."""
    html = get(SOURCE).decode("utf-8", "replace")

    # The CSV filename has a changing number in it, so find the link on the page.
    m = re.search(r'href="([^"]+\.csv)"', html, re.I)
    if m:
        url = urllib.parse.urljoin(SOURCE, m.group(1))
        try:
            raw = get(url)
            text = raw.decode("utf-8-sig", "replace")
            rows = [norm(r) for r in csv.DictReader(io.StringIO(text))]
            if rows and "vessel" in rows[0] and "move" in rows[0]:
                CSV_OUT.parent.mkdir(exist_ok=True)
                CSV_OUT.write_bytes(raw)
                print(f"Downloaded CSV: {url} ({len(rows)} rows)")
                return rows
            print(f"CSV at {url} had unexpected columns; falling back to HTML table.")
        except Exception as e:  # noqa: BLE001
            print(f"CSV download failed ({e}); falling back to HTML table.")

    p = TableParser()
    p.feed(html)
    for table in p.tables:
        if not table:
            continue
        header = [h.lower() for h in table[0]]
        if "vessel" in header and "move" in header and "date" in header:
            return [dict(zip(header, r)) for r in table[1:] if len(r) == len(header)]
    raise SystemExit("Could not find the schedule CSV or table — layout may have changed.")


def tsv_rows(path: str) -> list[dict]:
    rows = []
    lines = [l for l in Path(path).read_text().splitlines() if l.strip()]
    header = [h.strip().lower() for h in lines[0].split("|")]
    for l in lines[1:]:
        rows.append(dict(zip(header, [c.strip() for c in l.split("|")])))
    return rows


DATE_FORMATS = ["%d %b %y", "%d %b %Y", "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d-%b-%y", "%d-%b-%Y"]


def parse_dt(date: str, time: str) -> datetime:
    # Page shows "11 Dec 26" + "20:00"; the CSV may use another date style,
    # and may carry a time on the date field too.
    date = date.split(" 00:00")[0].split("T")[0].strip()
    time = time.strip()[:5]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(f"{date} {time}", f"{fmt} %H:%M").replace(tzinfo=NZ)
        except ValueError:
            continue
    raise ValueError(f"unrecognised date/time: {date!r} {time!r}")


def build_visits(rows: list[dict]) -> list[dict]:
    moves = []
    for r in rows:
        try:
            when = parse_dt(r["date"], r["time"])
        except (KeyError, ValueError):
            continue
        moves.append({
            "when": when,
            "vessel": r.get("vessel", "").strip(),
            "imo": r.get("imo_no", "").strip(),
            "move": r.get("move", "").strip().lower(),
            "berth": r.get("berth", "").strip(),
            "from": r.get("fromport", "").strip(),
            "to": r.get("toport", "").strip(),
        })
    moves.sort(key=lambda m: m["when"])

    open_visits: dict[str, dict] = {}
    visits: list[dict] = []

    def new_visit(m, arrive):
        return {"vessel": m["vessel"], "imo": m["imo"], "arrive": arrive, "depart": None,
                "berths": [m["berth"]] if m["berth"] else [], "from": m["from"], "to": m["to"],
                "arriveKnown": arrive is not None}

    for m in moves:
        key = m["imo"] or m["vessel"]
        v = open_visits.get(key)
        if m["move"].startswith("arr"):
            if v:  # arrival without a departure: close the old one as unknown
                visits.append(v)
            open_visits[key] = new_visit(m, m["when"])
        elif m["move"].startswith("shift"):
            if not v:
                v = open_visits[key] = new_visit(m, None)
                v["arrive"] = m["when"].replace(hour=0, minute=0)
            if m["berth"] and m["berth"] not in v["berths"]:
                v["berths"].append(m["berth"])
        elif m["move"].startswith("dep"):
            if not v:  # already alongside when the schedule starts
                v = new_visit(m, None)
                v["arrive"] = m["when"].replace(hour=0, minute=0)
            v["depart"] = m["when"]
            visits.append(v)
            open_visits.pop(key, None)
    visits.extend(open_visits.values())

    visits.sort(key=lambda v: v["arrive"])
    for v in visits:
        v["arrive"] = v["arrive"].isoformat()
        v["depart"] = v["depart"].isoformat() if v["depart"] else None
    return visits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", help="build from a pipe-separated file instead of fetching")
    args = ap.parse_args()

    rows = tsv_rows(args.tsv) if args.tsv else fetch_rows()
    visits = build_visits(rows)
    if not visits:
        sys.exit("No visits parsed — refusing to overwrite schedule.json with nothing.")

    data = {
        "source": SOURCE,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "visits": visits,
    }
    # Only rewrite if the visits changed, so the Action doesn't commit every run.
    if OUT.exists():
        old = json.loads(OUT.read_text())
        if old.get("visits") == visits:
            print(f"No change ({len(visits)} visits).")
            return
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    print(f"Wrote {len(visits)} visits to {OUT}")


if __name__ == "__main__":
    main()
