# Benchmark results

Python 3.13.18, x86_64, 2 CPUs (seeds run in parallel; latency is single-threaded). Synthetic market: 540 bonds, 90 issuers, 300 business days. Seeds 101-110. Calibration days 180-239, test days 240-299.

## Fair-spread error on unseen trade days (MAE vs true spread, bp)

| method | mean | worst seed |
|---|---|---|
| matrix (rating median) | 44.9 | 49.7 |
| last trade, else matrix | 15.2 | 18.2 |
| curve only (ablation) | 36.2 | 41.5 |
| FairBand | 9.4 | 11.8 |

## Coverage of the next trade print, calm market

| target | raw Gaussian | conformal (static) | conformal (adaptive) | mean half-width bp |
|---|---|---|---|---|
| 80% | 90.4% | 78.7% | 78.9% | 20.0 |
| 90% | 95.3% | 89.0% | 89.4% | 26.9 |
| 95% | 97.2% | 94.4% | 94.7% | 34.6 |

## Stress: +60 bp market-wide shock and 2.5x noise from day 240 (target 90%)

| calibrator | coverage, first 10 days | coverage, all 60 days | mean half-width bp |
|---|---|---|---|
| static | 34.7% | 83.6% | 69.0 |
| adaptive | 58.6% | 89.8% | 85.7 |

## Cold start: every 7th bond hidden from training and calibration (target 90%)

Coverage 86.2% (worst seed 69.0%), MAE 20.1 bp, mean half-width 43.1 bp, 2705 prints.

## Latency and scale

| bonds | trades | warm-up s | value p50 ms | value p99 ms | bonds/s |
|---|---|---|---|---|---|
| 540 | 9394 | 4.7 | 0.81 | 1.63 | 1410 |
| 5400 | 93550 | 52.2 | 0.85 | 1.55 | 1291 |
