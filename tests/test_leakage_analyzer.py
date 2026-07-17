import pandas as pd
import pytest

from src.leakage_analyzer import (
    analyze_concentration,
    analyze_discounts,
    analyze_payments,
    build_leakage_scorecard,
    compute_summary_metrics,
    detect_deterioration,
    detect_silent_churn,
)


def _sample_revenue():
    return pd.DataFrame(
        {
            "customer_id": ["C1", "C1", "C1", "C2", "C2", "C2"],
            "month": ["2025-01-01", "2025-02-01", "2025-03-01", "2025-01-01", "2025-02-01", "2025-03-01"],
            "engagement_score": [60, 50, 40, 70, 71, 72],
            "mrr_contracted": [1000, 1000, 1000, 1200, 1200, 1200],
            "mrr_billed": [900, 900, 900, 1200, 1140, 1080],
            "mrr_collected": [900, 700, 0, 1200, 1100, 1000],
            "discount_pct": [10, 10, 10, 0, 5, 10],
            "sales_rep": ["REP-001", "REP-001", "REP-001", "REP-002", "REP-002", "REP-002"],
            "payment_status": ["paid", "partial", "failed", "paid", "paid_late", "partial"],
            "days_to_pay": [10, 25, 40, 7, 18, 22],
            "segment": ["SMB", "SMB", "SMB", "Enterprise", "Enterprise", "Enterprise"],
            "industry": ["Tech", "Tech", "Tech", "Finance", "Finance", "Finance"],
        }
    )


def test_detect_silent_churn_missing_columns_raises():
    revenue = _sample_revenue().drop(columns=["engagement_score"])
    try:
        detect_silent_churn(revenue)
    except ValueError as exc:
        assert "engagement_score" in str(exc)
    else:
        raise AssertionError("Expected ValueError for a missing required column.")


def test_detect_silent_churn_flags_declining_low_engagement_only():
    revenue = pd.DataFrame(
        {
            "customer_id": ["C1", "C1", "C1", "C2", "C2", "C2", "C3", "C3", "C3"],
            "month": [
                "2025-01-01",
                "2025-02-01",
                "2025-03-01",
                "2025-01-01",
                "2025-02-01",
                "2025-03-01",
                "2025-01-01",
                "2025-02-01",
                "2025-03-01",
            ],
            "engagement_score": [35, 25, 15, 70, 72, 74, 25, 25, 25],
            "mrr_billed": [1000, 1000, 1000, 800, 800, 800, 500, 500, 500],
        }
    )

    result = detect_silent_churn(revenue, lookback=3, engagement_threshold=30)
    risk = result.set_index("customer_id")["silent_churn_risk"]

    assert bool(risk["C1"]) is True
    assert bool(risk["C2"]) is False
    assert bool(risk["C3"]) is False


def test_detect_deterioration_flags_sustained_decline_and_skips_short_history():
    rows = []
    for month, value in enumerate([1000, 950, 900, 820, 760, 700], start=1):
        rows.append({"customer_id": "C1", "month": f"2025-{month:02d}-01", "mrr_billed": value})
        rows.append({"customer_id": "C2", "month": f"2025-{month:02d}-01", "mrr_billed": 1000})
    rows.extend(
        [
            {"customer_id": "C3", "month": "2025-01-01", "mrr_billed": 1000},
            {"customer_id": "C3", "month": "2025-02-01", "mrr_billed": 900},
        ]
    )

    result = detect_deterioration(pd.DataFrame(rows), min_months=6)
    flags = result.set_index("customer_id")["is_deteriorating"]

    assert bool(flags["C1"]) is True
    assert bool(flags["C2"]) is False
    assert "C3" not in flags


def test_analyze_discounts_rep_impact_matches_direct_calculation():
    revenue = _sample_revenue()
    _, rep_discounts = analyze_discounts(revenue)

    expected = (
        revenue.assign(discount_impact=revenue["mrr_contracted"] - revenue["mrr_billed"])
        .groupby("sales_rep")["discount_impact"]
        .sum()
    )
    got = rep_discounts.set_index("sales_rep")["discount_revenue_impact"]
    pd.testing.assert_series_equal(got.sort_index(), expected.sort_index(), check_names=False)


def test_analyze_payments_collection_rate_is_valid():
    revenue = _sample_revenue()
    customer_payments, monthly = analyze_payments(revenue)

    assert (customer_payments["collection_rate"] >= 0).all()
    assert (customer_payments["collection_rate"] <= 100).all()
    assert (monthly["collection_rate"] >= 0).all()
    assert (monthly["collection_rate"] <= 100).all()


def test_build_leakage_scorecard_composite_formula():
    customers = pd.DataFrame(
        {
            "customer_id": ["C1"],
            "company_name": ["Company 1"],
            "segment": ["SMB"],
            "region": ["Europe"],
            "industry": ["Tech"],
            "annual_contract_value": [12000],
            "sales_rep": ["REP-001"],
        }
    )
    churn = pd.DataFrame(
        {"customer_id": ["C1"], "risk_score_churn": [20], "avg_engagement": [35], "engagement_slope": [-3]}
    )
    deterioration = pd.DataFrame({"customer_id": ["C1"], "risk_score_deterioration": [40], "mrr_change_pct": [-18]})
    discounts = pd.DataFrame({"customer_id": ["C1"], "risk_score_discount": [30], "avg_discount": [10]})
    payments = pd.DataFrame(
        {"customer_id": ["C1"], "risk_score_payment": [50], "collection_rate": [82], "total_gap": [500]}
    )

    scorecard = build_leakage_scorecard(churn, deterioration, discounts, payments, customers)
    expected = round(20 * 0.30 + 40 * 0.25 + 30 * 0.20 + 50 * 0.25, 1)
    assert scorecard.iloc[0]["composite_risk_score"] == expected


def test_analyze_concentration_handles_zero_revenue_without_nan_shares():
    revenue = _sample_revenue()
    revenue["mrr_billed"] = 0

    concentration = analyze_concentration(revenue)

    assert concentration["top_10pct_revenue_share"] == 0
    assert all(value == 0 for value in concentration["segment_shares"].values())
    assert all(value == 0 for value in concentration["industry_shares"].values())


def test_analyze_concentration_uses_period_end_portfolio():
    revenue = _sample_revenue()
    revenue.loc[revenue["month"].eq("2025-01-01"), "mrr_billed"] = 1_000_000

    concentration = analyze_concentration(revenue)

    latest = revenue.loc[revenue["month"].eq("2025-03-01")].groupby("customer_id")["mrr_billed"].sum()
    expected_top_share = latest.nlargest(1).sum() / latest.sum() * 100
    assert concentration["top_10pct_revenue_share"] == round(expected_top_share, 1)


def test_compute_summary_metrics_handles_no_discounts():
    revenue = _sample_revenue()
    revenue["discount_pct"] = 0
    scorecard = pd.DataFrame(
        {
            "annual_contract_value": [1000],
            "revenue_at_risk": [100],
            "risk_tier": ["Low"],
        }
    )
    concentration = {"top_10pct_revenue_share": 50, "hhi": 1000}

    summary = compute_summary_metrics(scorecard, revenue, concentration)

    assert summary["avg_discount_when_applied"] == 0


def test_detect_silent_churn_rejects_invalid_threshold():
    with pytest.raises(ValueError, match="engagement_threshold"):
        detect_silent_churn(_sample_revenue(), engagement_threshold=float("nan"))


def test_detect_silent_churn_rejects_zero_threshold():
    with pytest.raises(ValueError, match="engagement_threshold"):
        detect_silent_churn(_sample_revenue(), engagement_threshold=0)


def test_build_leakage_scorecard_requires_risk_inputs_by_default():
    customers = pd.DataFrame(
        {
            "customer_id": ["C1"],
            "company_name": ["Company 1"],
            "segment": ["SMB"],
            "region": ["Europe"],
            "industry": ["Tech"],
            "annual_contract_value": [12000],
            "sales_rep": ["REP-001"],
        }
    )

    with pytest.raises(ValueError, match="churn_df"):
        build_leakage_scorecard(
            pd.DataFrame({"customer_id": ["C1"]}),
            pd.DataFrame({"customer_id": ["C1"]}),
            pd.DataFrame({"customer_id": ["C1"]}),
            pd.DataFrame({"customer_id": ["C1"]}),
            customers,
        )


def test_build_leakage_scorecard_excludes_churned_customers():
    customers = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "company_name": ["Active", "Exited"],
            "segment": ["SMB", "SMB"],
            "region": ["Europe", "Europe"],
            "industry": ["Tech", "Tech"],
            "annual_contract_value": [12000, 24000],
            "sales_rep": ["REP-001", "REP-001"],
            "customer_status": ["active", "churned"],
        }
    )
    churn = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "risk_score_churn": [10, 90],
            "avg_engagement": [50, 5],
            "engagement_slope": [0, -10],
        }
    )
    deterioration = pd.DataFrame(
        {"customer_id": ["C1", "C2"], "risk_score_deterioration": [10, 90], "mrr_change_pct": [0, -50]}
    )
    discounts = pd.DataFrame({"customer_id": ["C1", "C2"], "risk_score_discount": [10, 90], "avg_discount": [2, 30]})
    payments = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "risk_score_payment": [10, 90],
            "collection_rate": [98, 10],
            "total_gap": [10, 5000],
        }
    )

    result = build_leakage_scorecard(churn, deterioration, discounts, payments, customers)

    assert result["customer_id"].tolist() == ["C1"]
