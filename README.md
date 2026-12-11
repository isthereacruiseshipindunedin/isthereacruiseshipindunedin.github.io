# Is there a cruise ship in Dunedin?

A one-question website. Load it, get **YES**, **SOON** or **NO**, plus a heads-up for the next 7 days.

- `index.html`: the whole site (no build step).
- `data/cruise-schedule.csv`: the latest CSV downloaded from Port Otago.
- `schedule.json`: ship visits, built from [Port Otago's cruise schedule](https://www.portotago.co.nz/marine-and-shipping/shipping-schedule/cruise-ships).
- `scripts/scrape.py`: finds the CSV link on the Port Otago page, downloads it (falling back to the HTML table if needed), and pairs Arrival / Shift / Departure moves into visits (standard library only).
- `.github/workflows/update.yml`: runs the scraper weekly (Monday ~3am NZ) and commits `schedule.json` when it changes.

## Setup

Live at https://isthereacruiseshipindunedin.github.io/isthere/

1. Settings → Pages → deploy from branch `main`, folder `/`.
2. Settings → Actions → General → Workflow permissions → "Read and write".
3. Actions → "Update cruise schedule" → Run workflow, to refresh the data straight away.

## Preview a moment

Add `?now=2026-12-14T10:00` to the URL to see what the page says at that NZ time.

## Run locally

```sh
python scripts/scrape.py      # refresh schedule.json
python -m http.server         # then open http://localhost:8000
```

Schedule data © Port Otago. Times change, so check with the port if it matters.
