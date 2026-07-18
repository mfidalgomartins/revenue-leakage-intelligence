<div align="center">

# Revenue Leakage Intelligence

**Deterministic Python pipeline for quantifying B2B SaaS revenue leakage and prioritizing active accounts for intervention.**

[![CI](https://github.com/mfidalgomartins/revenue-leakage-intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/mfidalgomartins/revenue-leakage-intelligence/actions/workflows/ci.yml)
[![Python 3.11–3.14](https://img.shields.io/badge/python-3.11%E2%80%933.14-blue)](requirements.txt)
[![Coverage 96%](https://img.shields.io/badge/coverage-96%25-brightgreen)](pytest.ini)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

[![Open the Live Dashboard](https://img.shields.io/badge/-Open%20the%20Live%20Dashboard-0b3d91?style=for-the-badge&logo=googlechrome&logoColor=white)](https://mfidalgomartins.github.io/revenue-leakage-intelligence/)
[![Read the Analytical Report](https://img.shields.io/badge/-Read%20the%20Analytical%20Report-7a1712?style=for-the-badge&logo=adobeacrobatreader&logoColor=white)](outputs/reports/revenue_leakage_intelligence_report.pdf)

[Methodology](docs/methodology.md) · the report button opens the 50-page PDF directly in GitHub's built-in viewer, no download required

<table>
<tr>
<td width="55%" align="center"><b>Executive dashboard</b><br><sub>interactive, filterable, live</sub><br><br><img src="docs/dashboard-preview.png" width="100%" alt="Executive dashboard preview"></td>
<td width="45%" align="center"><b>Executive report</b><br><sub>50-page print-craft PDF</sub><br><br><img src="docs/report-preview.png" width="100%" alt="Executive report cover preview"></td>
</tr>
</table>

</div>

## Executive Summary

Revenue leakage rarely announces itself as a single line item — it accumulates quietly across discounting, late or failed payments, and disengaged accounts until a portfolio review forces the question. This project answers that question for a 500-account B2B SaaS book: it quantifies **$5.5M of realized leakage** (17.2% of contracted revenue) over a 24-month window, isolates **$2.4M of exposure** still sitting in 56 active high- and critical-risk accounts, and turns that into a **prioritized, evidence-backed intervention queue** — 50 accounts, $356.0K of expected value — instead of a spreadsheet of anomalies for someone else to triage.

The two outputs above are the deliverables a Finance or Revenue Operations stakeholder actually consumes: an interactive dashboard for ongoing portfolio monitoring, and a print-ready PDF for a board or leadership review. Everything else in this repository — the source adapters, the risk model, the 98 fail-closed checks, the OOT calibration — exists to make those two artifacts trustworthy and reproducible.

## Flagship Deliverables

**[Executive dashboard](https://mfidalgomartins.github.io/revenue-leakage-intelligence/)** — the primary interactive surface. Filter 404 active accounts by segment, region, and risk tier; drill from portfolio KPIs into a searchable, sortable account table; switch light/dark themes. Rebuilt byte-for-byte on every pipeline run, so the published page always matches the underlying data.

**[Executive report](outputs/reports/revenue_leakage_intelligence_report.pdf)** — the primary decision-support deliverable. A 50-page, print-craft PDF covering the leakage waterfall, risk-model governance, out-of-time calibration evidence, and the prioritized intervention queue, built for a CFO or VP Sales audience rather than an engineering one.

Both are generated artifacts, not hand-edited files: `scripts/run_pipeline.py` regenerates them deterministically from the same source data, so what you see is exactly what the pipeline produces.

## Business Result

The case study follows 500 customers from January 2024 through December 2025. Historical leakage and current portfolio exposure are reported separately so exited accounts do not inflate ARR or the intervention queue.

| Metric | Result |
|---|---:|
| Customers observed | 500 |
| Active accounts at period end | 404 |
| Active annual recurring revenue | $12.5M |
| Contracted revenue, 24 months | $32.0M |
| Total revenue leakage | $5.5M (17.2% of contracted revenue) |
| Collection leakage | $4.1M |
| Discount leakage | $1.4M |
| Active ARR at risk | $2.4M (19.1% of active ARR) |
| Critical and high-risk active accounts | 56 |

Payment anomalies contribute 42.3% of the weighted risk score. The top 20 active accounts hold 28.9% of scored exposure, supporting a focused intervention queue rather than a portfolio-wide campaign.

## Operational Evidence

The static scorecard remains the production champion. A separate challenger converts the score into a three-month expected-loss estimate and is evaluated on later, unseen snapshot months.

| Control | Result |
|---|---:|
| Point-in-time risk snapshots | 8,897 rows across 19 months |
| Calibration train window | Jun 2024–Apr 2025 |
| Out-of-time test window | May 2025–Sep 2025 |
| Out-of-time churn ROC AUC | 0.831 |
| Top-decile churn lift | 4.37× |
| Out-of-time loss-rate MAE | 16.7 pp |
| Current three-month expected loss | $691.6K |
| Intervention queue | 50 accounts / $356.0K expected value |
| Current score PSI | 0.424 — review required |

The drift gate prevents automatic challenger promotion. Intervention outcomes are initially pending, recovery is zero until evidenced, and no causal effect is claimed.

## Analytical Flow

```text
synthetic generator or canonical billing / CRM / telemetry / support CSVs
                                │
                                ▼
                 freshness and volume gate
                                │
                                ▼
engagement → leakage signals → point-in-time snapshots → OOT calibration
                                │
                                ▼
 champion scorecard + challenger expected loss + intervention ledger
                                │
                                ▼
       98 fail-closed checks → SQLite marts → publication artifacts
```

The publication stage runs only after source, lifecycle, feature-lineage, snapshot, calibration, intervention, observability, warehouse, reconciliation, scoring, and summary checks pass. Monthly engagement is derived from customer-month-feature usage events. Customer lifecycle is explicit: onboarding precedes revenue, churn is the first inactive month, usage stops at churn, and only active customers enter current ARR and revenue-at-risk calculations. Period-end ARR reconciles to annualized contracted MRR.

## Run Locally

Requires Python 3.11 or newer; CI tests Python 3.11–3.14.

```bash
git clone https://github.com/mfidalgomartins/revenue-leakage-intelligence.git
cd revenue-leakage-intelligence

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

python scripts/run_pipeline.py
python -m pytest
```

Open `dashboard/executive_dashboard.html` after the pipeline completes. The pinned dependency set makes clean-checkout builds repeatable; the seeded generator makes the analytical results deterministic.

To run the same pipeline against canonical CSV exports, provide these five files in one directory: `customers.csv`, `monthly_revenue.csv`, `product_usage.csv`, `crm_activities.csv`, and `support_cases.csv`.

```bash
python scripts/run_pipeline.py \
  --source-mode csv \
  --input-dir /path/to/canonical_exports \
  --as-of-date 2026-01-05
```

To execute the companion notebook without changing the tracked file:

```bash
python -m nbconvert --to notebook --execute \
  --output /tmp/analysis_executed.ipynb notebooks/analysis.ipynb
```

## Outputs

| Path | Purpose |
|---|---|
| `data/raw/*.csv` | Normalized billing, CRM, product-usage, and support sources |
| `data/processed/risk_scorecard.csv` | Current champion score plus challenger loss estimate |
| `data/processed/risk_snapshots.csv` | Point-in-time scores and observed future outcomes |
| `data/processed/intervention_ledger.csv` | Owner, action, SLA, value, outcome, and evidence contract |
| `data/processed/*.csv` | Payment, discount, deterioration, and rep analyses |
| `outputs/charts/*.png` | Core analytical charts |
| `outputs/graphs/*.png` | Executive report exhibits |
| `outputs/reports/model_calibration.json` | OOT model metrics, monotonic calibration, tiers, and drift |
| `outputs/reports/observability_report.json` | Freshness, volume, ownership, and lifecycle evidence |
| `outputs/reports/warehouse_evidence.json` | SQLite integrity, foreign-key, and mart reconciliation evidence |
| `outputs/warehouse/revenue_leakage.db` | Constrained analytical warehouse and operating marts |
| `outputs/reports/revenue_leakage_intelligence_report.pdf` | Single production executive report |
| `outputs/reports/*` | Metrics and validation evidence |
| `outputs/reports/pipeline_manifest.json` | Run configuration, row counts, validation result, artifact sizes, and SHA-256 checksums |
| `dashboard/executive_dashboard.html` | Tracked interactive dashboard |

Generated CSVs and working outputs are excluded from Git. The dashboard, report, methodology, notebook, and dashboard preview are the reviewable publication layer.

## Risk Model and Governance

| Dimension | Weight | Signal |
|---|---:|---|
| Silent churn | 30% | Recent engagement level and slope |
| Gradual deterioration | 25% | First-half versus second-half MRR and smoothed trend |
| Discount anomalies | 20% | Discount frequency and magnitude |
| Payment anomalies | 25% | Collection rate and failed-payment frequency |

The composite score and static tiers rank active accounts for investigation and remain the champion used by the dashboard. Weights and tier boundaries are centralized in `src/model_config.py`.

The challenger uses monthly point-in-time snapshots, a chronological train/test split, and monotonic loss-rate calibration. It adds `calibrated_loss_rate`, `expected_loss_3m`, and empirical challenger tiers without overwriting the champion. A current PSI of 0.424 is classified as `review_required`, so the challenger must be recalibrated and reviewed before promotion. Neither model is a causal estimate or an accounting impairment calculation. Full definitions are in [docs/methodology.md](docs/methodology.md).

## Quality Controls

- Seeded, byte-stable dashboard and PDF builds.
- 98 pipeline checks that fail before publication, including point-in-time chronology, calibration, intervention, source observability, warehouse integrity, product-usage lineage, and period-end ARR reconciliation.
- Four production adapter interfaces with deterministic CSV implementations for billing, CRM, product telemetry, and support.
- Atomic SQLite publication with eight constrained tables, two operating marts, foreign keys, and post-load reconciliation.
- Unit and integration tests with a 95% branch-aware coverage gate.
- Ruff linting, byte-compilation, dependency audit, full pipeline build, deterministic artifact checks, warehouse assertions, and notebook execution in CI.
- Dashboard payload escaping, Content Security Policy, Subresource Integrity for CDN assets, keyboard support, reduced-motion support, and WCAG AA contrast checks.

## Repository Structure

```text
dashboard/                       tracked interactive dashboard
data/                            generated raw and processed tables
docs/                            methodology and dashboard preview image
notebooks/analysis.ipynb         reproducible analytical walkthrough
outputs/                         generated charts, graphs, reports, warehouse (gitignored except the PDF)
scripts/run_pipeline.py          end-to-end orchestrator
src/
  build_executive_dashboard.py   dashboard data contract
  contracts.py                   shared dataframe input validation
  dashboard_template.py          single dashboard design source
  data_generator.py              seeded lifecycle-aware source data
  data_profiler.py               data-quality profiling
  engagement.py                  usage-to-engagement feature engineering
  interventions.py               governed action queue and outcome capture
  leakage_analyzer.py            leakage signals and scorecard
  model_config.py                model weights and tier thresholds
  observability.py               freshness and volume gates
  publication_outputs.py         report exhibits and executive PDF
  risk_backtesting.py            snapshots, OOT evaluation, calibration, drift
  runtime.py                     runtime configuration
  source_adapters.py             canonical ingestion interfaces
  strategic_validators.py        model and operating-contract checks
  validators.py                  fail-closed integrity checks
  visualizations.py              core chart generation
  warehouse.py                   atomic SQLite materialization and evidence
sql/warehouse.sql                constrained warehouse schema and marts
tests/                            unit and integration coverage
```

## Scope and Limitations

- Data is synthetic and contains deliberately embedded patterns; OOT performance is therefore portfolio evidence, not proof of live-market generalization.
- The current score distribution has PSI 0.424 versus the calibration population. Challenger promotion is blocked pending review and recalibration.
- Expected loss is a planning estimate. It is not an accounting impairment, committed forecast, churn probability, or causal effect.
- Intervention outcomes remain pending until the measurement window closes and evidence is recorded; recovery is not fabricated.
- Contract terms, market conditions, and experimental controls are not represented.
- Historical collection leakage is the billed-to-collected gap at the measurement cutoff; unresolved invoices are exposure, not automatically permanent loss.
- The dashboard uses pinned Chart.js and Geist assets from jsDelivr. CSP and integrity hashes constrain those dependencies, but interactive rendering still requires network access.

## Roadmap

- Recalibrate and re-review the challenger model; current PSI (0.424) blocks promotion over the champion.
- Replace the CDN-loaded Chart.js and Geist assets with vendored copies for fully offline or air-gapped deployment.
- Close the loop on intervention outcomes as evidence accumulates, and report realized versus expected recovery.
- Extend `src/source_adapters.py` with a live adapter (e.g., a billing-system API client) alongside the existing deterministic CSV implementation.

## License

Released under the [MIT License](LICENSE).
