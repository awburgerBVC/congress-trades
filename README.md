# Congress Trade Watch

Stock trades disclosed by members of the U.S. Congress over the last 180 days. The table is sortable and filterable, prices and share counts are estimated, it shows performance since each trade, and trades over $150K get AI research notes.

## How it works

A GitHub Action (`.github/workflows/update.yml`) runs every 6 hours:

1. **House**: downloads the Clerk's yearly filing index and parses each electronically filed Periodic Transaction Report PDF (`pipeline/house.py`).
2. **Senate**: searches eFD for PTRs and reads each electronic report's table (`pipeline/senate.py`). If the site's firewall blocks plain HTTP, it falls back to a headless browser.
3. **Members**: party, state/district, title, leadership role and committees come from [unitedstates/congress-legislators](https://github.com/unitedstates/congress-legislators) (`pipeline/members.py`).
4. **Prices**: Yahoo Finance via `yfinance` (`pipeline/prices.py`).
   - *Price (est.)* is the close on the trade date.
   - *Shares (est.)* is the midpoint of the disclosed range ÷ that price.
   - *Since trade* is the total return from the trade-date close to the latest close.
5. **Why notes**: covers trades whose range midpoint is over $150K (`$100,001 – $250,000` and up). Claude, with web search, researches the trade and writes a sourced note (`pipeline/why.py` → `docs/data/why/<id>.json`, shown on `docs/why.html`). Each trade group is researched once. The note is skipped if no API key is set.
6. Results go to `docs/data/trades.json`. GitHub Pages serves `docs/`.

Parsed filings are cached in `data/cache/`, so each PDF or report is fetched only once.

## Setup (one time)

1. **Settings → Pages**: under *Build and deployment*, set Source to *Deploy from a branch*, Branch `main`, folder `/docs`.
2. **Settings → Secrets and variables → Actions → New repository secret**: name it `ANTHROPIC_API_KEY` and paste your Claude API key.
   - Optional: add a repository *variable* `WHY_MODEL` to change the research model (default `claude-sonnet-5-6`).
3. **Actions → Update trades → Run workflow** starts the first load. It takes roughly 15–30 minutes because it backfills 180 days.

## Knobs

| Env var | Default | Meaning |
|---|---|---|
| `WHY_MODEL` | `claude-sonnet-5-6` | Model used for research notes |
| `WHY_MAX_PER_RUN` | `25` | Cap on new notes per run (cost control) |

## Limits

- The law requires only dollar ranges. Shares and price are never disclosed, so both are estimates.
- Members have up to 45 days to report a trade.
- Scanned paper filings have no text layer and are skipped. The run status records how many there were.
- Only stocks and ETFs that have tickers are included. Options, bonds and funds without tickers are excluded.
- Senate eFD's usage notice prohibits commercial use of the data. This is a personal research tool.
- Research notes are partly speculative and are not allegations of wrongdoing.

## Local run

```bash
pip install -r requirements.txt
python -m pipeline.build --max-new 20     # small test
python -m http.server -d docs 8000        # view at http://localhost:8000
python tests/test_parsers.py              # offline parser checks
```
