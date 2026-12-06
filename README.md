# FairBand

**Fair prices for bonds that rarely trade, with an honest measure of how sure we are.**

Problem 2: Illiquid Asset Valuation & Uncertainty Calibration

![FairBand valuation desk](docs/dashboard.png)

## The problem

Many bonds go days or months without a trade, so there is no current market price. A single number
would hide how much of it is guesswork.

## What FairBand does

| For every bond you get | Meaning |
|---|---|
| **Price and range** | An estimate, plus a band meant to contain the next trade 90% of the time |
| **Grade** | How much to trust it |
| **Receipts** | The trades that moved the price most, and by how much |
| **Or a refusal** | With the reason, instead of a made-up number |

| Grade | Rule (range is plus or minus, in spread) |
|---|---|
| **A** strong | within 120 bp, and this bond has its own trades |
| **B** fair | within 250 bp |
| **C** weak | within 450 bp |
| **Refused** | wider than that, matured, unknown rating or sector, or invalid terms |

*1 bp = 0.01%. Spread = the bond's yield minus the government yield.*

## Quick start

One command: builds, runs the tests and prices a sample market of 540+ bonds.

```bash
docker build -t fairband . && docker run --rm fairband
```

Without Docker (Python 3.10+, no packages to install): `make run`

### Open the web page

| Setup | Command |
|---|---|
| Mac / Linux | `make view` |
| Windows PowerShell | `$env:PYTHONPATH="src"; python -m fairband demo --out out --serve 8000` |
| Docker | `docker run --rm -p 127.0.0.1:8000:8000 fairband python -m fairband demo --out /app/out --serve 8000 --host 0.0.0.0` |

Then visit <http://localhost:8000>. Press Ctrl+C to stop.
For Docker, build the image first. In older PowerShell, which has no `&&`, run the two Docker commands separately.

## Try these in the web page

1. **Filter by grade** using the coloured cards.
2. **Click a bond** to see its range and why it got that price.
3. **Check a quote:** type a price you were offered. It is marked inside, above or below the range.
4. **Upload your own data:** three CSV files, priced in the browser.

## How it works

```mermaid
flowchart LR
    A[Bonds, trades,<br>government curve] --> B[Validate<br>and quarantine]
    B --> C[Trade price to<br>spread]
    C --> D[Market curve:<br>similar bonds]
    D --> E[Adjust using same-bond<br>and same-issuer trades]
    E --> F[Size the range from<br>past errors]
    F --> G[Price, grade, receipts<br>or refusal]
```

1. **Market curve:** a robust regression on rating, maturity, sector and security. Odd trades count for less.
2. **Issuer evidence:** a Gaussian update that trusts same-bond, recent and large trades more.
3. **Calibration:** conformal prediction sets the range from real past errors, and widens it after misses.

Every prediction in the backtest uses only earlier days. Details and maths: [SUBMISSION.md](SUBMISSION.md).

## Results

Simulated market, 10 seeds not used in development, final 60 days held out.

| Method | Average error in fair spread (lower is better) |
|---|---|
| Median of same rating | 44.9 bp |
| Last trade, else rating median | 15.2 bp |
| Curve only | 36.2 bp |
| **FairBand** | **9.4 bp** |

| Situation | How often the 90% range caught the next trade |
|---|---|
| Normal market | 89.4% |
| Bonds never seen before | 86.2% (below target) |
| Market shock, first 10 days | 58.6% (weak) |
| Market shock, all 60 days | 89.8% |

A single valuation takes about 1 ms after a warm-up of about 5 s. Full tables: [BENCHMARKS.md](BENCHMARKS.md).
Reproduce them with `make bench`.

## Use your own data

| File | Columns |
|---|---|
| `bonds.csv` | bond_id, issuer, sector, rating (AAA to BB-), coupon (0.085), freq (1/2/4/12), day_count (30/360, ACT/365, ACT/ACT), maturity, secured (0/1), subordinated (0/1) |
| `trades.csv` | trade_date, bond_id, clean_price (per 100), volume (face value, crore) |
| `curve.csv` | date, tenor_years, yield (government, as a decimal) |

Dates are `YYYY-MM-DD`, and the dates in `curve.csv` define the trading calendar. Calibration needs at
least 200 scored trades in the last 90 days. Unusable rows are listed with reasons.

Upload in the web page, or use the command line:

```bash
export PYTHONPATH=src                       # PowerShell: $env:PYTHONPATH="src"
python3 -m fairband generate --out mydata   # sample files to copy the format from
python3 -m fairband value --data mydata     # writes out/report.html and out/valuations.csv
python3 -m fairband demo --bond BND0003     # one bond in detail
```

On Windows use `python` instead of `python3`.

## What is tested

34 automated tests (`make test`), including:

- the price always lies inside its range
- changing future trades cannot change past predictions
- same input gives the same output, whatever the trade order
- one wildly wrong trade barely moves a price
- bad files, hostile text and cross-site uploads are handled safely

## Project layout

```
src/fairband/
  bonds.py       day counts, cash flows, price and yield
  data.py        loading and validation
  model.py       market curve and issuer update
  calibrate.py   range calibration
  engine.py      walk-forward run, grades, refusals
  report.py      web page
  server.py      local server and upload
  simulate.py    sample market
  bench.py       benchmarks
tests/           automated tests
```

## Limits

- All results are on **simulated data**; accuracy on real markets is untested.
- Only fixed-coupon bonds repaid at maturity (no call, put, amortising or floating rate).
- Ranges react late to a sudden market shock.
- The web server is for local use and has no login.
