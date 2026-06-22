import pandas as pd
import pytest

from src.validators import format_validation_report, run_all_validations


def _valid_inputs():
    customers = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "annual_contract_value": [12000, 18000],
        }
    )
    revenue = pd.DataFrame(
        {
            "customer_id": ["C1", "C2", "C1", "C2"],
            "month": ["2025-01-01", "2025-01-01", "2025-02-01", "2025-02-01"],
            "mrr_billed": [1000, 1500, 1000, 1500],
            "mrr_collected": [1000, 1400, 900, 1500],
        }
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
        "total_revenue_at_risk": 6570,
        "pct_revenue_at_risk": 21.9,
        "overall_collection_rate": 96,
    }
    return customers, revenue, scorecard, summary


def test_run_all_validations_accepts_configurable_dataset_size():
    customers, revenue, scorecard, summary = _valid_inputs()

    results = run_all_validations(
        customers,
        revenue,
        scorecard,
        summary,
        expected_customers=2,
        min_months_covered=2,
    )

    assert all(result["status"] == "PASS" for result in results)


def test_run_all_validations_requires_positive_integer_parameters():
    customers, revenue, scorecard, summary = _valid_inputs()

    with pytest.raises(ValueError, match="expected_customers"):
        run_all_validations(customers, revenue, scorecard, summary, expected_customers=True)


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
