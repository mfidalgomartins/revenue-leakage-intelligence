"""Shared test fixtures.

``processed_dataset`` builds a small but realistic, fully-seeded dataset once
per test session — raw source tables plus the processed analytical tables that
the dashboard and publication builders consume — in an isolated temp directory.
Tests repoint the relevant module path constants at it, so nothing touches the
tracked artifacts under ``data/``, ``outputs/``, ``dashboard/`` or ``docs/``.
"""
from types import SimpleNamespace

import pytest

from src.data_generator import save_data
from src.leakage_analyzer import (
    analyze_discounts,
    analyze_payments,
    build_leakage_scorecard,
    detect_deterioration,
    detect_silent_churn,
)


@pytest.fixture(scope="session")
def processed_dataset(tmp_path_factory):
    base = tmp_path_factory.mktemp("dataset")
    data = base / "data"
    proc = data / "processed"
    proc.mkdir(parents=True)

    customers, revenue, _usage = save_data(str(data), n_customers=150, seed=42)
    churn = detect_silent_churn(revenue, lookback=3)
    deterioration = detect_deterioration(revenue)
    cust_discounts, rep_discounts, _ = analyze_discounts(revenue)
    cust_payments, _monthly = analyze_payments(revenue)
    scorecard = build_leakage_scorecard(
        churn, deterioration, cust_discounts, cust_payments, customers
    )

    scorecard.to_csv(proc / "risk_scorecard.csv", index=False)
    cust_payments.to_csv(proc / "payment_analysis.csv", index=False)
    cust_discounts.to_csv(proc / "discount_analysis.csv", index=False)
    rep_discounts.to_csv(proc / "rep_discount_impact.csv", index=False)
    deterioration.to_csv(proc / "deterioration_analysis.csv", index=False)

    return SimpleNamespace(base=base, raw=data / "raw", proc=proc)
