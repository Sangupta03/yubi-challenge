# Problem 2: Illiquid Asset Valuation & Uncertainty Calibration

Candidate Name: Sanjoli Gupta
Institution & Roll Identifier: 23BAI11387
GitHub Repository Link: https://github.com/Sangupta03/yubi-challenge.git
Target Commit Hash: ffa164c48cf1184c71c88961ee3da2ffc171f395

## 1. Problem Definition
Many bonds trade rarely, and one price hides uncertainty. The engine must estimate value, state uncertainty that can be checked against later trades, and decline when it cannot support an answer.

## 2. Solution Approach and Use Case
User: a valuation or risk analyst.
1. Supply bond terms, trades and government curves.
2. Bad rows are quarantined with reasons.
3. Each bond gets a price, band, grade and receipts, or a refusal.
4. The analyst reviews wide or refused names first.
5. Dealer quotes outside the band are flagged.
6. Own CSV files can be uploaded.

Trade-offs: explainable statistics over black-box learning, so adjustments trace to trades. Conformal calibration over trusting Gaussian assumptions: raw Gaussian "90%" bands covered 95.3% (needlessly wide). Standard library only: reproducible, but slower than vectorised code.

## 3. User Interface
A self-contained HTML desk: summary tiles, colour-coded grade cards that filter, a searchable sortable table, and a side panel with the price range and the five most influential trades. It checks quotes and lists rejected upload rows. A CLI and CSV serve automation.

## 4. Architecture and Technical Approach
Spread s = bond yield minus interpolated government yield.

**Layer 1:** robust ridge regression (Huber reweighting) on rating, rating², log tenor, tenor, security, subordination and sector, weighted by recency and size.

**Layer 2:** residual r = issuer effect + bond effect + random-walk drift + trade noise. For past trades a, b of one issuer:
K_ab = τi² + τb²·[same bond] + q²·min(age_a, age_b) + δ_ab·σ²/√volume.
With k the covariance to the target, mean = curve + kᵀK⁻¹r and variance = τi² + τb² − kᵀK⁻¹k. Variance parameters maximise marginal likelihood by coordinate search.

**Layer 3:** group-conditional conformal. Score = |actual − predicted| / sd, grouped by evidence (own trades, issuer peers, none). An adaptive miscoverage level (Gibbs and Candès) widens bands after misses.

Structures: day-sorted trade list with binary-search windows; per-issuer blocks capped at 40 trades, bounding each Cholesky solve; bounded deques of scores. Yields use bracketed Newton, so it cannot diverge.

## 5. Invariants, Concurrency and Edge Conditions
Invariants (tested):
- Price/yield round-trip; price falls as yield rises.
- Band contains the point estimate; higher confidence never narrows it.
- No look-ahead: corrupting future trades leaves past predictions identical.
- Deterministic and independent of trade order.
- Receipts sum to the full adjustment.
- Every bond gets a price or a reason.

Adversarial cases: fat-finger print (moves spread under 15 bp), unknown rating or sector, matured bond, NaN or infinite values, duplicates, impossible prices, too little data, HTML and spreadsheet-formula injection, malformed uploads, cross-site posts.

Concurrency: each upload gets its own engine; benchmark seeds use isolated processes.

## 6. Empirical Benchmarks
Environment: Python 3.13, x86_64, 2 CPUs; synthetic market: 540 bonds, 90 issuers, 300 business days, about 9,400 trades. Seeds 101–110 (development used seed 7). Test: final 60 days, walk-forward. Simulated: heavy tails, credit jumps, fat fingers.

| Mean absolute error vs true spread | bp |
|---|---|
| Rating matrix | 44.9 |
| Last trade, else matrix | 15.2 |
| Curve only (ablation) | 36.2 |
| FairBand | 9.4 |

Next-trade coverage (adaptive): 80→78.9%, 90→89.4%, 95→94.7%.

Shock (+60 bp, 2.5× noise): static covered 34.7% in the first 10 days, adaptive 58.6%; over 60 days 83.6% vs 89.8%. Adaptation helps but does not prevent early failure.

Cold start (bonds hidden entirely): 86.2% coverage against 90% target, worst seed 69.0%; error 20.1 bp.

Latency: about 1 ms median valuation.

## 7. Trade-offs and Scalability
- Exact per-issuer solves are cubic in block size, hence the 40-trade cap.
- Ten times the bonds and trades kept per-bond latency flat, but warm-up grew from about 5 s to 52 s: the walk-forward replay is the bottleneck.
- Remedy: persist calibration scores, partition replay by issuer, reuse factorisations.

Limits: synthetic data; bullet bonds only; trades are not a random sample of bonds; time-series data breaks conformal's exchangeability assumption, so coverage is measured, not guaranteed. Bands refer to the next trade print, not unobservable fair value.

## 8. AI Assistance Audit Log
Tool used: Claude (Anthropic).

Flaw: generated code learned known sectors from the whole bond list, not from traded bonds, so a bond in a never-traded sector was priced instead of refused. The existing test missed it.
Diagnosis: the demo output showed that bond with grade B.
Fix: learn sectors from trades only, and add a regression test.
