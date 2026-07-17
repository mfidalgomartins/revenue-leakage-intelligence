import pandas as pd
import pytest

from src.engagement import derive_product_engagement
from src.model_config import PRODUCT_FEATURE_WEIGHTS
from src.validators import ValidationError, format_validation_report, raise_for_failures, run_all_validations


def _valid_inputs():
    customers = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "onboard_date": ["2024-01-01", "2024-01-01"],
            "churn_date": [None, None],
            "is_churned": [False, False],
            "customer_status": ["active", "active"],
            "annual_contract_value": [12000, 18000],
        }
    )
    revenue = pd.DataFrame(
        {
            "customer_id": ["C1", "C2", "C1", "C2"],
            "month": ["2025-01-01", "2025-01-01", "2025-02-01", "2025-02-01"],
            "mrr_contracted": [1000, 1500, 1000, 1500],
            "discount_pct": [0, 0, 0, 0],
            "mrr_billed": [1000, 1500, 1000, 1500],
            "mrr_collected": [1000, 1400, 900, 1500],
            "payment_status": ["paid", "partial", "partial", "paid"],
            "days_to_pay": [10, 20, 18, 11],
        }
    )
    usage = pd.DataFrame(
        [
            {
                "customer_id": customer_id,
                "month": month,
                "feature": feature,
                "sessions": 50,
                "active_users": 15,
            }
            for customer_id, month in revenue[["customer_id", "month"]].itertuples(index=False, name=None)
            for feature in PRODUCT_FEATURE_WEIGHTS
        ]
    )
    revenue = revenue.merge(
        derive_product_engagement(usage),
        on=["customer_id", "month"],
        validate="one_to_one",
    )
    scorecard = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "annual_contract_value": [12000, 18000],
            "risk_score_churn": [10.0, 20.0],
            "risk_score_deterioration": [20.0, 10.0],
            "risk_score_discount": [30.0, 20.0],
            "risk_score_payment": [40.0, 30.0],
            "composite_risk_score": [24.0, 20.0],
            "risk_tier": ["Medium", "Low"],
            "revenue_at_risk": [2880.0, 3600.0],
        }
    )
    summary = {
        "total_arr": 30000,
        "total_revenue_at_risk": 6480,
        "pct_revenue_at_risk": 21.6,
        "overall_collection_rate": 96,
    }
    return customers, revenue, usage, scorecard, summary


def test_run_all_validations_accepts_configurable_dataset_size():
    customers, revenue, usage, scorecard, summary = _valid_inputs()

    results = run_all_validations(
        customers,
        revenue,
        usage,
        scorecard,
        summary,
        expected_customers=2,
        min_months_covered=2,
    )

    assert all(result["status"] == "PASS" for result in results)


def test_run_all_validations_requires_positive_integer_parameters():
    customers, revenue, usage, scorecard, summary = _valid_inputs()

    with pytest.raises(ValueError, match="expected_customers"):
        run_all_validations(customers, revenue, usage, scorecard, summary, expected_customers=True)


def test_run_all_validations_fails_closed_on_usage_and_billing_violations():
    customers, revenue, usage, scorecard, summary = _valid_inputs()
    revenue.loc[0, "mrr_billed"] = revenue.loc[0, "mrr_contracted"] + 100
    usage = usage.iloc[1:].copy()

    results = run_all_validations(
        customers,
        revenue,
        usage,
        scorecard,
        summary,
        expected_customers=2,
        min_months_covered=2,
    )
    failures = {result["check"] for result in results if result["status"] == "FAIL"}

    assert "Billed revenue does not exceed contracted revenue" in failures
    assert "Usage feature completeness" in failures


def test_run_all_validations_detects_scorecard_duplicates():
    customers, revenue, usage, scorecard, summary = _valid_inputs()
    scorecard = pd.concat([scorecard, scorecard.head(1)], ignore_index=True)

    results = run_all_validations(
        customers,
        revenue,
        usage,
        scorecard,
        summary,
        expected_customers=2,
        min_months_covered=2,
    )

    assert any(result["check"] == "Scorecard grain uniqueness" and result["status"] == "FAIL" for result in results)


def test_run_all_validations_reconciles_calibrated_loss_fields():
    customers, revenue, usage, scorecard, summary = _valid_inputs()
    scorecard["calibrated_loss_rate"] = [0.20, 0.30]
    scorecard["expected_loss_3m"] = (scorecard["annual_contract_value"] / 4 * scorecard["calibrated_loss_rate"]).round(
        2
    )

    results = run_all_validations(
        customers,
        revenue,
        usage,
        scorecard,
        summary,
        expected_customers=2,
        min_months_covered=2,
    )

    calibrated_checks = {
        result["check"]: result["status"]
        for result in results
        if result["check"].startswith("Calibrated") or result["check"].startswith("Expected three")
    }
    assert calibrated_checks == {
        "Calibrated loss-rate bounds": "PASS",
        "Expected three-month loss formula": "PASS",
    }


def test_format_validation_report_counts_pass_and_fail():
    report = format_validation_report(
        [
            {"check": "A", "status": "PASS", "detail": "ok"},
            {"check": "B", "status": "FAIL", "detail": "bad"},
        ]
    )

    assert "1 PASS / 1 FAIL / 2 total" in report
    assert "A" in report
    assert "B" in report


def test_raise_for_failures_blocks_publication():
    with pytest.raises(ValidationError, match="Lifecycle"):
        raise_for_failures([{"check": "Lifecycle", "status": "FAIL", "detail": "bad"}])

    raise_for_failures([{"check": "Lifecycle", "status": "PASS", "detail": "ok"}])
