"""
Synthetic Business Data Generator
Generates realistic B2B SaaS revenue data with embedded leakage patterns.
"""

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from src.contracts import require_columns, require_positive_int
from src.engagement import EXPECTED_ACTIVE_USER_RATE, SESSION_BASE, SESSION_SLOPE, derive_product_engagement
from src.model_config import PRODUCT_FEATURE_WEIGHTS

DEFAULT_SEED = 42


def _get_rng(rng=None, seed=DEFAULT_SEED):
    """Return a NumPy Generator without relying on global random state."""
    if seed is not None and type(seed) is not int:
        raise ValueError("seed must be an integer or None.")
    return rng if rng is not None else np.random.default_rng(seed)


def generate_customers(n=500, rng=None):
    """Generate customer master table with realistic B2B attributes."""
    require_positive_int(n, "n")
    rng = _get_rng(rng)

    segments = rng.choice(
        ["Enterprise", "Mid-Market", "SMB"],
        size=n,
        p=[0.15, 0.35, 0.50],
    )
    industries = rng.choice(
        [
            "Technology",
            "Healthcare",
            "Financial Services",
            "Manufacturing",
            "Retail",
            "Education",
            "Media",
            "Professional Services",
        ],
        size=n,
    )
    regions = rng.choice(
        ["North America", "Europe", "APAC", "LATAM"],
        size=n,
        p=[0.40, 0.30, 0.20, 0.10],
    )
    # Every account is onboarded before the January 2024 observation window.
    start = datetime(2021, 1, 1)
    onboard_days = rng.integers(0, 365 * 3, size=n)
    onboard_dates = [start + timedelta(days=int(d)) for d in onboard_days]

    # Contract values depend on segment
    base_acv = {"Enterprise": 120000, "Mid-Market": 35000, "SMB": 8000}
    acv = [int(base_acv[s] * rng.lognormal(0, 0.3)) for s in segments]

    # Churn flag — ~18% overall but segment-dependent
    churn_prob = {"Enterprise": 0.08, "Mid-Market": 0.15, "SMB": 0.25}
    churned = [rng.random() < churn_prob[s] for s in segments]

    # Sales rep assignment
    reps = [f"REP-{rng.integers(1, 21):03d}" for _ in range(n)]

    df = pd.DataFrame(
        {
            "customer_id": [f"CUST-{i + 1:04d}" for i in range(n)],
            "company_name": [f"Company_{i + 1}" for i in range(n)],
            "segment": segments,
            "industry": industries,
            "region": regions,
            "onboard_date": onboard_dates,
            "annual_contract_value": acv,
            "sales_rep": reps,
            "is_churned": churned,
        }
    )
    return df


def generate_monthly_revenue(customers_df, months=24, rng=None):
    """
    Generate monthly revenue records with embedded leakage patterns:
    - Gradual deterioration (declining MRR)
    - Silent churn (activity drops before formal churn)
    - Payment delays and failures
    """
    require_positive_int(months, "months")
    require_columns(
        customers_df,
        ["customer_id", "annual_contract_value", "is_churned", "segment", "region", "industry", "sales_rep"],
        "generate_monthly_revenue",
    )
    rng = _get_rng(rng)

    records = []
    base_date = datetime(2024, 1, 1)

    for _, cust in customers_df.iterrows():
        cid = cust["customer_id"]
        acv = cust["annual_contract_value"]
        mrr_base = acv / 12
        churned = cust["is_churned"]
        segment = cust["segment"]

        # Determine leakage pattern
        pattern = rng.choice(
            ["stable", "gradual_decline", "sudden_drop", "seasonal"],
            p=[0.45, 0.25, 0.15, 0.15],
        )

        churn_start = max(1, months // 2)
        churn_month = rng.integers(churn_start, months) if churned and months > 1 else None

        for m in range(months):
            month_date = base_date + pd.DateOffset(months=m)

            # churn_month is the first inactive month.
            if churn_month is not None and m >= churn_month:
                continue

            # Base MRR with pattern
            if pattern == "gradual_decline":
                decay = max(0.4, 1 - 0.025 * m)
                mrr = mrr_base * decay
            elif pattern == "sudden_drop" and m > 8:
                mrr = mrr_base * 0.55
            elif pattern == "seasonal":
                seasonal_factor = 1 + 0.15 * np.sin(2 * np.pi * m / 12)
                mrr = mrr_base * seasonal_factor
            else:
                mrr = mrr_base

            # Add noise
            mrr *= rng.normal(1, 0.05)

            # Discount leakage — some reps give excessive discounts
            discount_pct = 0
            if rng.random() < 0.30:
                if segment == "Enterprise":
                    discount_pct = rng.choice([5, 10, 15, 20, 25, 30, 40], p=[0.25, 0.25, 0.20, 0.15, 0.08, 0.05, 0.02])
                else:
                    discount_pct = rng.choice(
                        [5, 10, 15, 20, 25, 30, 35, 40, 50], p=[0.20, 0.20, 0.20, 0.15, 0.10, 0.07, 0.04, 0.02, 0.02]
                    )

            billed = mrr * (1 - discount_pct / 100)

            # Payment anomalies
            days_to_pay = int(rng.lognormal(3, 0.5))
            payment_status = rng.choice(
                ["paid", "paid_late", "partial", "failed", "pending"],
                p=[0.70, 0.12, 0.08, 0.05, 0.05],
            )
            collected = billed
            if payment_status == "partial":
                collected = billed * rng.uniform(0.3, 0.8)
            elif payment_status == "failed":
                collected = 0
            elif payment_status == "pending":
                collected = 0

            # Usage / engagement proxy (0-100)
            if pattern == "gradual_decline":
                engagement = min(100, max(5, 80 - 3 * m + rng.normal(0, 8)))
            elif churned and churn_month is not None and m >= churn_month - 3:
                engagement = max(0, 30 - 10 * (m - churn_month + 3) + rng.normal(0, 5))
            else:
                engagement = min(100, max(0, 65 + rng.normal(0, 15)))

            records.append(
                {
                    "customer_id": cid,
                    "month": month_date.strftime("%Y-%m-01"),
                    "segment": segment,
                    "region": cust["region"],
                    "industry": cust["industry"],
                    "sales_rep": cust["sales_rep"],
                    "mrr_contracted": round(mrr, 2),
                    "discount_pct": discount_pct,
                    "mrr_billed": round(billed, 2),
                    "mrr_collected": round(collected, 2),
                    "payment_status": payment_status,
                    "days_to_pay": days_to_pay,
                    "engagement_score": round(engagement, 1),
                    "leakage_pattern": pattern,
                }
            )

    return pd.DataFrame(records)


def generate_product_usage(customers_df, revenue_df, rng=None):
    """Generate product events aligned to the customer-month revenue population."""
    require_columns(customers_df, ["customer_id"], "generate_product_usage.customers_df")
    require_columns(
        revenue_df,
        ["customer_id", "month", "engagement_score"],
        "generate_product_usage.revenue_df",
    )
    orphan_ids = set(revenue_df["customer_id"]) - set(customers_df["customer_id"])
    if orphan_ids:
        raise ValueError(
            f"generate_product_usage.revenue_df: {len(orphan_ids)} customer IDs are missing from customers_df."
        )
    rng = _get_rng(rng)

    records = []
    for row in revenue_df[["customer_id", "month", "engagement_score"]].itertuples(index=False):
        for feature, feature_weight in PRODUCT_FEATURE_WEIGHTS.items():
            expected_sessions = feature_weight * (SESSION_BASE + SESSION_SLOPE * row.engagement_score)
            sessions = int(rng.poisson(max(expected_sessions, 1)))
            active_rate = float(np.clip(rng.normal(EXPECTED_ACTIVE_USER_RATE, 0.04), 0.15, 0.50))
            active_users = min(sessions, max(0, int(round(sessions * active_rate))))
            records.append(
                {
                    "customer_id": row.customer_id,
                    "month": row.month,
                    "feature": feature,
                    "sessions": sessions,
                    "active_users": active_users,
                }
            )

    return pd.DataFrame(records)


def generate_crm_activities(customers_df, revenue_df, rng=None):
    """Generate monthly customer-success activity at the revenue customer-month grain."""
    require_columns(customers_df, ["customer_id"], "generate_crm_activities.customers_df")
    require_columns(
        revenue_df,
        ["customer_id", "month", "engagement_score", "payment_status"],
        "generate_crm_activities.revenue_df",
    )
    rng = _get_rng(rng)
    owner_map = {
        customer_id: f"CSM-{index % 12 + 1:03d}"
        for index, customer_id in enumerate(sorted(customers_df["customer_id"].unique()))
    }

    records = []
    for row in revenue_df[["customer_id", "month", "engagement_score", "payment_status"]].itertuples(index=False):
        contact_pressure = 1.2 + max(0.0, 55 - row.engagement_score) / 25
        touchpoints = int(rng.poisson(contact_pressure))
        meetings = int(rng.binomial(touchpoints, 0.28)) if touchpoints else 0
        days_since_last_contact = int(np.clip(rng.gamma(2.2, 4.0) / max(touchpoints, 1), 0, 60))
        if row.engagement_score < 30 or row.payment_status == "failed":
            health_status = "red"
        elif row.engagement_score < 55 or row.payment_status in {"partial", "pending"}:
            health_status = "amber"
        else:
            health_status = "green"
        records.append(
            {
                "customer_id": row.customer_id,
                "month": row.month,
                "csm_owner": owner_map[row.customer_id],
                "touchpoints": touchpoints,
                "meetings": meetings,
                "days_since_last_contact": days_since_last_contact,
                "health_status": health_status,
            }
        )

    return pd.DataFrame(records)


def generate_support_cases(customers_df, revenue_df, rng=None):
    """Generate case-grain support events aligned to active customer-months."""
    require_columns(customers_df, ["customer_id"], "generate_support_cases.customers_df")
    require_columns(
        revenue_df,
        ["customer_id", "month", "engagement_score"],
        "generate_support_cases.revenue_df",
    )
    rng = _get_rng(rng)
    severity_resolution_hours = {
        "low": 18.0,
        "medium": 30.0,
        "high": 48.0,
        "critical": 72.0,
    }
    records = []
    case_number = 1
    latest_month = pd.to_datetime(revenue_df["month"]).max()

    for row in revenue_df[["customer_id", "month", "engagement_score"]].itertuples(index=False):
        case_rate = 0.08 + max(0.0, 50 - row.engagement_score) / 120
        for _ in range(int(rng.poisson(case_rate))):
            severity = rng.choice(
                ["low", "medium", "high", "critical"],
                p=[0.45, 0.35, 0.16, 0.04],
            )
            opened_at = pd.Timestamp(row.month) + pd.Timedelta(days=int(rng.integers(0, 25)))
            resolution_hours = float(
                np.clip(
                    rng.lognormal(np.log(severity_resolution_hours[severity]), 0.45),
                    1,
                    720,
                )
            )
            remains_open = opened_at.to_period("M").to_timestamp() == latest_month and rng.random() < 0.18
            closed_at = pd.NaT if remains_open else opened_at + pd.Timedelta(hours=resolution_hours)
            csat_score = (
                np.nan
                if remains_open
                else round(float(np.clip(rng.normal(4.2 - resolution_hours / 240, 0.55), 1, 5)), 1)
            )
            records.append(
                {
                    "case_id": f"CASE-{case_number:06d}",
                    "customer_id": row.customer_id,
                    "opened_at": opened_at,
                    "closed_at": closed_at,
                    "severity": severity,
                    "status": "open" if remains_open else "closed",
                    "resolution_hours": round(resolution_hours, 1),
                    "csat_score": csat_score,
                }
            )
            case_number += 1

    columns = [
        "case_id",
        "customer_id",
        "opened_at",
        "closed_at",
        "severity",
        "status",
        "resolution_hours",
        "csat_score",
    ]
    return pd.DataFrame(records, columns=columns)


def _add_customer_lifecycle(customers_df, revenue_df):
    """Derive period-end status, churn date, and current ACV from event history."""
    latest_revenue = (
        revenue_df.assign(month=pd.to_datetime(revenue_df["month"]))
        .sort_values(["customer_id", "month"])
        .groupby("customer_id", as_index=False)
        .tail(1)[["customer_id", "month", "mrr_contracted"]]
        .rename(columns={"month": "last_revenue_month"})
    )
    customers = customers_df.merge(latest_revenue, on="customer_id", how="left", validate="one_to_one")
    observation_end = pd.to_datetime(revenue_df["month"]).max()
    exited = customers["is_churned"] & customers["last_revenue_month"].lt(observation_end)
    customers["is_churned"] = exited
    customers["customer_status"] = np.where(exited, "churned", "active")
    customers["churn_date"] = (customers["last_revenue_month"] + pd.offsets.MonthBegin(1)).where(exited)
    customers["annual_contract_value"] = (customers["mrr_contracted"] * 12).round(2)
    return customers.drop(columns=["last_revenue_month", "mrr_contracted"])


def save_data(output_dir, n_customers=500, months=24, seed=DEFAULT_SEED):
    """Generate and save all datasets."""
    require_positive_int(n_customers, "n_customers")
    require_positive_int(months, "months")
    if seed is not None and type(seed) is not int:
        raise ValueError("seed must be an integer or None.")

    output_path = Path(output_dir)
    raw_path = output_path / "raw"
    raw_path.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    print("Generating customers...")
    customers = generate_customers(n_customers, rng=rng)

    print("Generating monthly revenue...")
    revenue = generate_monthly_revenue(customers, months=months, rng=rng)
    customers = _add_customer_lifecycle(customers, revenue)
    print("Generating product usage...")
    usage = generate_product_usage(customers, revenue, rng=rng)
    engagement = derive_product_engagement(usage)
    revenue = (
        revenue.drop(columns="engagement_score")
        .merge(engagement, on=["customer_id", "month"], how="left", validate="one_to_one")
        .sort_values(["customer_id", "month"], ignore_index=True)
    )

    customers.to_csv(raw_path / "customers.csv", index=False)
    revenue.to_csv(raw_path / "monthly_revenue.csv", index=False)
    usage.to_csv(raw_path / "product_usage.csv", index=False)

    print(f"Data saved to {raw_path}/")
    print(f"  customers: {len(customers)} rows")
    print(f"  monthly_revenue: {len(revenue)} rows")
    print(f"  product_usage: {len(usage)} rows")

    return customers, revenue, usage


def save_source_bundle(output_dir, n_customers=500, months=24, seed=DEFAULT_SEED):
    """Generate the complete canonical source bundle used by the production pipeline."""
    customers, revenue, usage = save_data(output_dir, n_customers, months, seed)
    rng = np.random.default_rng(None if seed is None else seed + 1)
    crm_activities = generate_crm_activities(customers, revenue, rng=rng)
    support_cases = generate_support_cases(customers, revenue, rng=rng)

    raw_path = Path(output_dir) / "raw"
    crm_activities.to_csv(raw_path / "crm_activities.csv", index=False)
    support_cases.to_csv(raw_path / "support_cases.csv", index=False)
    print(f"  crm_activities: {len(crm_activities)} rows")
    print(f"  support_cases: {len(support_cases)} rows")
    return customers, revenue, usage, crm_activities, support_cases


if __name__ == "__main__":
    save_data(Path(__file__).resolve().parent.parent / "data")
