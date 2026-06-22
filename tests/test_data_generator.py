import pandas as pd
import pytest

from src.data_generator import generate_customers, generate_monthly_revenue, generate_product_usage, save_data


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


def test_generate_product_usage_rejects_invalid_months():
    customers = generate_customers(n=2)

    with pytest.raises(ValueError, match="months"):
        generate_product_usage(customers, months=True)


def test_save_data_writes_expected_csvs(tmp_path):
    customers, revenue, usage = save_data(tmp_path, n_customers=3, months=2)

    assert len(customers) == 3
    assert len(revenue) >= 3
    assert len(usage) == 3 * 2 * 5
    assert (tmp_path / "raw" / "customers.csv").is_file()
    assert (tmp_path / "raw" / "monthly_revenue.csv").is_file()
    assert (tmp_path / "raw" / "product_usage.csv").is_file()
