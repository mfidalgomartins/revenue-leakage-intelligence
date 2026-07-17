# Methodology

## Objective

The system measures the gap between contracted and collected revenue, ranks active accounts by observable leakage signals, estimates three-month value loss with an independently governed challenger, and creates an owner-assigned intervention queue. It is a deterministic analytical case study, not a deployed decision engine or accounting model.

## Runtime Modes and Source Contracts

The default run generates synthetic data with seed `42` from January 2024 through December 2025. The production-shaped path accepts canonical CSV exports through separate billing, CRM, product-telemetry, and support adapters.

| Table | Grain | Core contract |
|---|---|---|
| `customers` | One row per customer | Unique customer; onboarding, lifecycle, ACV, segment, region, and sales owner |
| `monthly_revenue` | One row per active customer-month | Contracted, billed, collected, payment, discount, and engagement fields |
| `product_usage` | One row per active customer-month-feature | Five features; non-negative sessions and active users |
| `crm_activities` | One row per active customer-month | Current CSM owner, touchpoints, contact recency, and health status |
| `support_cases` | One row per case | Unique case, customer, severity, status, opening, and closure timestamps |
| `risk_snapshots` | One row per customer-snapshot month | Point-in-time features plus future outcome when fully observable |
| `risk_scorecard` | One row per active customer | Champion score, challenger loss estimate, and both tier assignments |
| `intervention_ledger` | One row per intervention | Owner, action, SLA, expected value, outcome, recovery, and evidence |

Onboarding precedes revenue. `churn_date` is the first inactive month. Revenue, usage, and CRM activity stop at churn. Only accounts with a revenue event in the portfolio month enter current ARR, expected loss, and the intervention queue.

## Revenue Definitions

```text
discount_leakage   = contracted_revenue - billed_revenue
collection_leakage = billed_revenue - collected_revenue
total_leakage      = contracted_revenue - collected_revenue

active_arr = period_end_contracted_mrr × 12
```

Historical leakage uses all valid customer-month events. Exited customers remain in historical tables but are excluded from the current scorecard and active ARR denominator. Pending, partial, or failed invoices may still be recoverable; the billed-to-collected gap is not proof of permanent loss.

## Champion Risk Score

### Silent Churn

- Derives customer-month engagement from product sessions and active users.
- Uses the latest three portfolio months available at the scoring date.
- Increases risk when recent engagement is low and declining.

### Gradual Deterioration

- Requires at least six months of account history.
- Compares average billed MRR across the first and second halves of observed history.
- Uses a three-month rolling mean to estimate the revenue trend.

### Discount Anomalies

- Measures discount magnitude and frequency.
- Attributes contracted-minus-billed impact to the sales owner.

### Payment Anomalies

- Measures billed-to-collected conversion, failed and partial payments, and days to pay.
- Increases risk as collection rate falls and failure frequency rises.

```text
composite_risk_score =
    churn_risk         × 0.30
  + deterioration_risk × 0.25
  + discount_risk      × 0.20
  + payment_risk       × 0.25

revenue_at_risk = annual_contract_value × composite_risk_score / 100
```

| Champion tier | Score | Operating interpretation |
|---|---:|---|
| Low | 0–20 | Routine monitoring |
| Medium | >20–40 | Validate drivers and movement |
| High | >40–60 | Assign an intervention owner |
| Critical | >60–100 | Immediate account review |

This stable score and tier contract remains the dashboard champion. `revenue_at_risk` is a value-weighted priority measure, not expected loss or probability.

## Point-in-Time Outcomes

For each eligible month `t`, features use only events dated on or before `t`. The active population is reconstructed from the revenue event at `t`; future lifecycle fields are removed from the scoring master.

The three-month outcome uses months `t+1` through `t+3`:

```text
baseline_quarter_value = annual_contract_value × 3 / 12
realized_value_loss    = max(0, baseline_quarter_value - future_collections)
realized_loss_rate     = realized_value_loss / baseline_quarter_value
```

The target captures churn, contraction, discount, and collection shortfall relative to the point-in-time run rate. A snapshot is labeled only when the complete outcome window exists. The final dataset contains 8,897 snapshots across 19 months; 16 months have fully observed outcomes.

## Challenger Calibration and Backtest

Labeled snapshot months are split chronologically:

- Train: June 2024 through April 2025, 5,432 rows.
- Out-of-time test: May through September 2025, 2,233 rows.

The calibration groups training scores into quantile bins and applies the pooled-adjacent-violators algorithm so expected loss is non-decreasing with score. The challenger adds:

```text
expected_loss_3m = annual_contract_value × 3 / 12 × calibrated_loss_rate
```

Empirical challenger tiers use the 50th, 75th, and 90th percentiles of the training-score distribution: 15.2, 21.8, and 28.4. They are stored separately as `calibrated_risk_tier`; they do not overwrite champion tiers.

| Out-of-time metric | Result |
|---|---:|
| Churn ROC AUC | 0.8309 |
| Top-decile churn lift | 4.37× |
| Loss-rate MAE | 0.1669 |
| Loss-rate RMSE | 0.2178 |
| Weighted calibration error | 0.0148 |
| Top-decile realized-loss capture | 11.45% |

The model report also records train metrics, calibration bins, date boundaries, row counts, and score-distribution drift.

## Model Governance

Population Stability Index compares the current score distribution with the training population:

| PSI | Status | Decision |
|---:|---|---|
| <0.10 | `stable` | Eligible for normal review |
| 0.10–<0.25 | `monitor` | Track and investigate |
| ≥0.25 | `review_required` | Block automatic promotion |

The current PSI is 0.4241. The challenger therefore remains an analytical planning layer pending recalibration and model review. This prevents a technically valid backtest from being presented as deployment approval.

## Intervention Measurement

The pipeline selects the 50 accounts with the largest `expected_loss_3m`. Each row receives the latest CRM owner, sales owner, dominant risk driver, prescribed action, champion and challenger tiers, open-support context, opening date, SLA, and measurement-window end.

Valid lifecycle states and outcomes are constrained. A closed outcome requires a non-empty evidence reference. Pending interventions must report zero recovery. `is_causal_estimate` defaults to `false`; observed recovery is descriptive unless a valid counterfactual design is added.

The initial queue contains $355,966.97 of expected value. All 50 outcomes are pending and recorded recovery is $0.00.

## Observability and Warehouse

Before analysis, a fail-closed observability gate checks:

- non-empty source assets;
- billing, telemetry, and CRM freshness within 40 days;
- support freshness within 45 days;
- latest monthly volume between 70% and 130% of the prior-six-month median;
- current CSM ownership for every active account;
- closure timestamps for closed support cases.

The pipeline materializes `outputs/warehouse/revenue_leakage.db` through a staging database and atomic replacement. The schema in `sql/warehouse.sql` defines eight constrained tables, foreign keys, indexes, and two marts. Publication requires SQLite integrity, foreign-key, row-count, and current-risk mart reconciliation checks to pass.

## Validation Gate

`python scripts/run_pipeline.py` executes 98 fail-closed checks. A failed check raises an error before publication.

Coverage includes:

- source availability, freshness, volume, ownership, grain, domains, and referential integrity;
- product feature completeness and engagement lineage;
- onboarding, churn, status, and active-population consistency;
- billing arithmetic and contracted-to-billed-to-collected reconciliation;
- active ARR reconciliation across source, scorecard, and summary;
- champion score bounds, weighted-sum accuracy, tiers, and revenue-at-risk arithmetic;
- point-in-time snapshot uniqueness, chronology, outcome availability, and calibration monotonicity;
- OOT split boundaries, prediction bounds, challenger tiers, and expected-loss arithmetic;
- intervention ownership, lifecycle, values, evidence, and no unsupported causal claims;
- warehouse integrity, foreign keys, and mart reconciliation.

The test suite covers deterministic generation, adapters, feature engineering, lifecycle boundaries, scoring edge cases, calibration, drift, interventions, observability, warehouse materialization, dashboard security, report determinism, chart generation, notebook execution, and negative validation paths. Coverage is enforced at 95% with branch measurement.

## Reproduction

```bash
python -m pip install -r requirements.txt
python scripts/run_pipeline.py
python -m pytest
python -m nbconvert --to notebook --execute \
  --output /tmp/analysis_executed.ipynb notebooks/analysis.ipynb
```

For external canonical exports:

```bash
python scripts/run_pipeline.py \
  --source-mode csv \
  --input-dir /path/to/canonical_exports \
  --as-of-date YYYY-MM-DD
```

Dependencies are pinned. The generator, dashboard, PDF, SQLite warehouse, and manifest are deterministic for unchanged inputs and configuration. `outputs/reports/pipeline_manifest.json` records run configuration, validation results, model governance evidence, warehouse evidence, artifact sizes, and SHA-256 checksums.

## Limitations

1. Synthetic data does not establish generalization to live customers.
2. The challenger is evaluated out of time, but on outcomes produced by the same synthetic data-generating process.
3. Current PSI requires challenger review before any production promotion.
4. Expected loss is a planning estimate, not an accounting impairment, committed forecast, or causal effect.
5. Intervention recovery remains unmeasured until outcomes and evidence are recorded.
6. Contract detail, market conditions, and experimental control groups are not represented.
