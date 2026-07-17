import pandas as pd
import pytest

from src.data_generator import generate_customers, generate_monthly_revenue, generate_product_usage, save_data
from src.engagement import derive_product_engagement


def test_generated_engagement_scores_stay_within_expected_bounds():
    customers = generate_customers(n=25)
    revenue = generate_monthly_revenue(customers, months=6)

    assert revenue["engagement_score"].between(0, 100).all()


def test_generation_is_reproducible_with_default_seed():
    first = generate_customers(n=10)
    second = generate_customers(n=10)

    pd.testing.assert_frame_equal(first, second)


def test_generate_monthly_revenue_requires_customer_columns():
    customers = generate_customers(n=2).drop(columns=["sales_rep"])

    with pytest.raises(ValueError, match="sales_rep"):
        generate_monthly_revenue(customers, months=2)


def test_generate_product_usage_requires_revenue_contract():
    customers = generate_customers(n=2)

    with pytest.raises(ValueError, match="engagement_score"):
        generate_product_usage(customers, pd.DataFrame({"customer_id": ["CUST-0001"], "month": ["2025-01-01"]}))


def test_save_data_writes_expected_csvs(tmp_path):
    customers, revenue, usage = save_data(tmp_path, n_customers=3, months=2)

    assert len(customers) == 3
    assert len(revenue) >= 3
    assert set(customers["customer_status"]) <= {"active", "churned"}
    lifecycle = revenue.merge(customers[["customer_id", "onboard_date"]], on="customer_id")
    assert pd.to_datetime(lifecycle["month"]).ge(pd.to_datetime(lifecycle["onboard_date"])).all()
    assert len(usage) == len(revenue) * 5
    assert (tmp_path / "raw" / "customers.csv").is_file()
    assert (tmp_path / "raw" / "monthly_revenue.csv").is_file()
    assert (tmp_path / "raw" / "product_usage.csv").is_file()

    derived = derive_product_engagement(usage)
    comparison = revenue.merge(
        derived,
        on=["customer_id", "month"],
        suffixes=("_revenue", "_usage"),
        validate="one_to_one",
    )
    pd.testing.assert_series_equal(
        comparison["engagement_score_revenue"],
        comparison["engagement_score_usage"],
        check_names=False,
    )


def test_saved_usage_stops_at_customer_churn(tmp_path):
    customers, _revenue, usage = save_data(tmp_path, n_customers=100, months=24)
    joined = usage.merge(customers[["customer_id", "churn_date"]], on="customer_id")
    joined["month"] = pd.to_datetime(joined["month"])
    joined["churn_date"] = pd.to_datetime(joined["churn_date"])

    assert not (joined["churn_date"].notna() & joined["month"].ge(joined["churn_date"])).any()


def test_active_acv_reconciles_to_period_end_contracted_mrr(tmp_path):
    customers, revenue, _usage = save_data(tmp_path, n_customers=100, months=24)
    latest_month = revenue["month"].max()
    annualized_mrr = revenue.loc[revenue["month"].eq(latest_month), "mrr_contracted"].sum() * 12
    active_acv = customers.loc[customers["customer_status"].eq("active"), "annual_contract_value"].sum()

    assert active_acv == pytest.approx(annualized_mrr, abs=0.01)
