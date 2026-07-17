import pandas as pd

from src.visualizations import generate_all_charts


def test_generate_all_charts_creates_expected_png_files(tmp_path):
    revenue = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"] * 3,
            "month": ["2025-01-01", "2025-01-01", "2025-02-01", "2025-02-01", "2025-03-01", "2025-03-01"],
            "mrr_billed": [1000, 1500, 950, 1500, 900, 1400],
            "mrr_collected": [950, 1500, 900, 1400, 850, 1300],
            "segment": ["SMB", "Enterprise"] * 3,
        }
    )
    scorecard = pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "segment": ["SMB", "Enterprise"],
            "risk_tier": ["High", "Low"],
            "avg_engagement": [25, 80],
            "annual_contract_value": [12000, 18000],
        }
    )
    summary = {
        "total_contracted_revenue": 7500,
        "total_collected_revenue": 6900,
        "discount_leakage": 200,
        "collection_gap": 400,
    }
    rep_discounts = pd.DataFrame({"sales_rep": ["REP-001", "REP-002"], "discount_revenue_impact": [1200, 300]})
    monthly_payments = pd.DataFrame(
        {
            "month": ["2025-01-01", "2025-02-01", "2025-03-01"],
            "failed_pct": [2, 4, 3],
            "collection_rate": [96, 94, 93],
        }
    )

    generate_all_charts(revenue, scorecard, summary, rep_discounts, monthly_payments, tmp_path)

    assert len(list(tmp_path.glob("*.png"))) == 7
