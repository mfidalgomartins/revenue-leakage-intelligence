"""Shared test fixtures.

``processed_dataset`` builds a small but realistic, fully-seeded dataset once
per test session — raw source tables plus the processed analytical tables that
the dashboard and publication builders consume — in an isolated temp directory.
Tests repoint the relevant module path constants at it, so nothing touches the
tracked artifacts under ``data/``, ``outputs/``, ``dashboard/`` or ``docs/``.
"""

import json
from types import SimpleNamespace

import pytest

from src.data_generator import save_source_bundle
from src.interventions import build_intervention_ledger, compute_intervention_metrics
from src.leakage_analyzer import (
    analyze_discounts,
    analyze_payments,
    build_leakage_scorecard,
    detect_deterioration,
    detect_silent_churn,
)
from src.observability import default_as_of_date
from src.risk_backtesting import apply_loss_calibration, assess_score_drift, build_risk_snapshots, fit_loss_calibration
from src.source_adapters import generate_synthetic_source_bundle


@pytest.fixture(scope="session")
def processed_dataset(tmp_path_factory):
    base = tmp_path_factory.mktemp("dataset")
    data = base / "data"
    proc = data / "processed"
    proc.mkdir(parents=True)

    customers, revenue, _usage, crm, support = save_source_bundle(str(data), n_customers=150, seed=42)
    churn = detect_silent_churn(revenue, lookback=3)
    deterioration = detect_deterioration(revenue)
    cust_discounts, rep_discounts = analyze_discounts(revenue)
    cust_payments, _monthly = analyze_payments(revenue)
    scorecard = build_leakage_scorecard(churn, deterioration, cust_discounts, cust_payments, customers)
    snapshots = build_risk_snapshots(customers, revenue)
    calibration = fit_loss_calibration(snapshots)
    scorecard = apply_loss_calibration(scorecard, calibration.model)
    calibration.model["current_population_drift"] = assess_score_drift(scorecard, calibration.backtest)
    as_of_date = default_as_of_date(revenue)
    interventions = build_intervention_ledger(scorecard, crm, support, as_of_date, capacity=20)

    scorecard.to_csv(proc / "risk_scorecard.csv", index=False)
    cust_payments.to_csv(proc / "payment_analysis.csv", index=False)
    cust_discounts.to_csv(proc / "discount_analysis.csv", index=False)
    rep_discounts.to_csv(proc / "rep_discount_impact.csv", index=False)
    deterioration.to_csv(proc / "deterioration_analysis.csv", index=False)
    snapshots.to_csv(proc / "risk_snapshots.csv", index=False)
    calibration.backtest.to_csv(proc / "risk_backtest.csv", index=False)
    interventions.to_csv(proc / "intervention_ledger.csv", index=False)

    reports = base / "reports"
    reports.mkdir()
    (reports / "model_calibration.json").write_text(
        json.dumps(calibration.model, indent=2),
        encoding="utf-8",
    )
    (reports / "intervention_metrics.json").write_text(
        json.dumps(compute_intervention_metrics(interventions, as_of_date), indent=2),
        encoding="utf-8",
    )
    (reports / "observability_report.json").write_text(
        json.dumps({"checks": 16, "passed": 16, "failed": 0, "as_of_date": str(as_of_date.date())}, indent=2),
        encoding="utf-8",
    )
    (reports / "warehouse_evidence.json").write_text(
        json.dumps(
            {
                "integrity_check": "ok",
                "foreign_key_violations": 0,
                "mart_current_account_risk_rows": len(scorecard),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return SimpleNamespace(base=base, raw=data / "raw", proc=proc, reports=reports)


@pytest.fixture(scope="session")
def strategic_dataset(tmp_path_factory):
    base = tmp_path_factory.mktemp("strategic_dataset")
    bundle = generate_synthetic_source_bundle(base / "data", n_customers=80, months=15, seed=17)
    snapshots = build_risk_snapshots(bundle.customers, bundle.monthly_revenue)
    calibration = fit_loss_calibration(snapshots)

    revenue = bundle.monthly_revenue
    churn = detect_silent_churn(revenue)
    deterioration = detect_deterioration(revenue)
    discounts, _ = analyze_discounts(revenue)
    payments, _ = analyze_payments(revenue)
    scorecard = build_leakage_scorecard(
        churn,
        deterioration,
        discounts,
        payments,
        bundle.customers,
    )
    scorecard = apply_loss_calibration(scorecard, calibration.model)
    calibration.model["current_population_drift"] = assess_score_drift(scorecard, calibration.backtest)
    as_of_date = default_as_of_date(revenue)
    interventions = build_intervention_ledger(
        scorecard,
        bundle.crm_activities,
        bundle.support_cases,
        as_of_date,
        capacity=12,
    )
    return SimpleNamespace(
        base=base,
        bundle=bundle,
        snapshots=snapshots,
        calibration=calibration,
        scorecard=scorecard,
        as_of_date=as_of_date,
        interventions=interventions,
    )
