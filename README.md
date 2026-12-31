# RetailPulse: are we ordering the right amount?

[![ci](https://github.com/miriamkiarie/retailpulse/actions/workflows/ci.yml/badge.svg)](https://github.com/miriamkiarie/retailpulse/actions/workflows/ci.yml)

A shop buyer has to decide every week how much of each item to order. Order too little and the
shelf is empty (lost sales, annoyed customers). Order too much and money sits in the storeroom.
RetailPulse forecasts demand from real sales history, turns the forecast into an order-up-to
level, and replays the past weeks to show whether that would have beaten the usual rule.

**The result in one line:** on real Walmart sales, ordering from the forecast left shelves empty on 8 of every 100 item-days
instead of 21, but it held 78% more stock to do it.

![Dashboard summary: empty shelves each week under both ordering rules](docs/screenshots/summary.png)

## Real result (M5 data, run 31 Dec 2026)

One store (CA_1), one food department (FOODS_3), 200 items, 388,200 daily rows. Replay of 1 Feb to 22 May 2016.

| | Usual rule (last 4 weeks' average) | Forecast rule |
|---|---|---|
| Empty shelves per 100 item-days | 21.5 | **7.9** |
| Demand served | 84.6% | **94.6%** |
| Average units on the shelf per item | **13.2** | 23.5 |
| Times the order level covered demand (target for the forecast: 90%) | 55% | 83% |

**How to read it.** Fewer empty shelves, paid for with more stock. The usual rule has no safety stock, so part of the win
is simply holding more. The forecast also fell short of its own 90% target. Both points, and the next test, are in
[docs/decisions.md](docs/decisions.md) with the reasons behind each design choice.

**About the data.** M5 is on Zenodo (record 12636070, CC BY 4.0). This run used the copy published by Nixtla on GitHub,
with the missing day-number column added to its calendar file. It has not been repeated on the Zenodo file.

```mermaid
flowchart LR
  A[Sales files] --> B[Inbox checks]
  B -- broken --> Q[Quarantine + reason]
  B -- good --> D[(DuckDB<br/>daily sales)]
  D --> E[14-day demand:<br/>middle and high level]
  E --> O[Order list]
  E --> R[Replay of past weeks<br/>against the usual rule]
  O & R --> F[Dashboard]
```

## Where things are

| Folder | What it holds |
|---|---|
| `src/retailpulse/ingest_core.py` | The ingestor: waits for a file to finish copying, fingerprints it, loads it all or nothing, quarantines bad files with a reason, records everything in a ledger |
| `src/retailpulse/formats.py` | The file formats it understands and the checks each file must pass |
| `src/retailpulse/forecast.py` | Demand over lead time plus review period, as a P50 and a P90 |
| `src/retailpulse/simulate.py` | Replays past days for two ordering rules, with no peeking at the future |
| `src/retailpulse/pipeline.py` | Runs forecast, order list and replay, writes the result tables |
| `app/dashboard.py` | The dashboard: Summary for buyers, Order list, One item, Data health |
| `configs/retailpulse.yaml` | Lead time, review period, service level. These are assumptions: say so when you change them |

## Set up (PowerShell, inside this folder)

    uv venv --python 3.12 .venv
    uv pip install --python .venv\Scripts\python.exe --require-hashes -r requirements-dev.lock
    .venv\Scripts\python.exe -m pytest -q          # 19 tests

On Mac or Linux, use `.venv/bin/python` wherever you see `.venv\Scripts\python.exe`.

In VS Code: open this folder, pick the `.venv` interpreter if asked, then use the Run and Debug
panel (Ctrl+Shift+D). The configurations are numbered in the order you run them. Put a
breakpoint anywhere in `src/` and press F5.

## Run it on real data

1. Copy `m5-forecasting-accuracy.zip` (the M5 data, Zenodo record 12636070 or Kaggle) into `data\inbox\`. Copy, do not move: keep your original.
2. `.venv\Scripts\python.exe scripts\ingest.py`  (loads store CA_1, department FOODS_3, 200 items; change this in the config)
3. `.venv\Scripts\python.exe scripts\build.py`
4. `.venv\Scripts\python.exe -m streamlit run app\dashboard.py`

`scripts\ingest.py --watch` keeps watching the inbox. `scripts\ingest.py --status` shows the ledger.

### Files the ingestor accepts

- **M5 zip**: must contain `sales_train_evaluation.csv` (or `_validation`), `calendar.csv`, `sell_prices.csv`.
- **Long CSV** (your own shop's export): columns `date, store_id, item_id, units` and optionally `price`. One row per item, store and day.

A file is refused, and moved to `data\quarantine\` with a `.reason.txt`, when it has missing or
negative units, the same row twice, a row that contradicts one already stored (a correction needs a
person to approve it), or a gap after the last stored day. The same file dropped twice is spotted by
its fingerprint and filed under `accepted\duplicates\`. Nothing is ever deleted.

## How changes get shipped (CI/CD)

```mermaid
flowchart LR
  P[Push] --> C[Style, security scan,<br/>tests, known-vulnerability check]
  C -- all pass --> B[Build the image]
  B --> T[Start it and try it]
  T -- main branch only --> R[(Image store,<br/>tagged with the commit)]
  C -- any fail --> X[Stop]
  T -- fail --> X
```

The steps are in [.github/workflows/ci.yml](.github/workflows/ci.yml). The trial run loads an empty inbox, draws the dashboard page and checks that the server answers. It holds no real data, so it proves the app starts, not that the numbers are right. The tests do that part.
The image that was tried is the one that gets published, as `ghcr.io/miriamkiarie/retailpulse`, tagged `latest` and `sha-` plus the first
12 characters of the commit. To go back to an older version, run the older tag. Nothing is deployed to a public website: the pipeline stops at a ready-to-run image.

To run it with Docker, using your own `data` folder:

    docker build -t retailpulse .
    docker run --rm -p 127.0.0.1:8501:8501 -v "${PWD}/data:/app/data" retailpulse

Then open http://127.0.0.1:8501. To load files first, add `python scripts/ingest.py` to the end of the second command.

## What was and was not run

- Tests, ruff and bandit pass from a clean install of `requirements-dev.lock` (Linux, Python 3.12).
- Run on real M5 data on Linux (see the result above). Not run on Windows yet.
- The automatic checks skip one known issue in Pillow (CVE-2026-137940), which has no fixed release yet. Streamlit brings Pillow in, and this project never opens images.
- Lead time, review period and service level are assumptions, not facts about any shop.
