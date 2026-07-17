"""Data and analytical-integrity checks executed before publication."""

import pandas as pd

from src.contracts import require_columns, require_positive_int
from src.engagement import derive_product_engagement
from src.model_config import (
    PRODUCT_FEATURE_WEIGHTS,
    RISK_TIER_BINS,
    RISK_TIER_LABELS,
    RISK_WEIGHTS,
    VALID_PAYMENT_STATUSES,
)


class ValidationError(RuntimeError):
    """Raised when the pipeline would otherwise publish invalid outputs."""


def _check(name: str, passed: bool, detail: str) -> dict[str, str]:
    return {
        "check": name,
        "status": "PASS" if bool(passed) else "FAIL",
        "detail": detail,
    }


def run_all_validations(
    customers,
    revenue,
    usage,
    scorecard,
    summary_metrics,
    expected_customers=500,
    min_months_covered=20,
):
    """Validate source contracts, feature lineage, scoring, and reconciliation."""
    require_positive_int(expected_customers, "expected_customers")
    require_positive_int(min_months_covered, "min_months_covered")
    require_columns(
        customers,
        [
            "customer_id",
            "onboard_date",
            "churn_date",
            "is_churned",
            "customer_status",
            "annual_contract_value",
        ],
        "customers",
    )
    require_columns(
        revenue,
        [
            "customer_id",
            "month",
            "mrr_contracted",
            "discount_pct",
            "mrr_billed",
            "mrr_collected",
            "payment_status",
            "days_to_pay",
            "engagement_score",
        ],
        "revenue",
    )
    require_columns(
        usage,
        ["customer_id", "month", "feature", "sessions", "active_users"],
        "usage",
    )
    require_columns(
        scorecard,
        [
            "customer_id",
            "annual_contract_value",
            "risk_score_churn",
            "risk_score_deterioration",
            "risk_score_discount",
            "risk_score_payment",
            "composite_risk_score",
            "risk_tier",
            "revenue_at_risk",
        ],
        "scorecard",
    )

    results = [
        _check(
            "Customer row count",
            len(customers) == expected_customers,
            f"Expected {expected_customers}, got {len(customers)}",
        )
    ]

    customer_duplicates = int(customers["customer_id"].duplicated().sum())
    revenue_duplicates = int(revenue.duplicated(["customer_id", "month"]).sum())
    usage_duplicates = int(usage.duplicated(["customer_id", "month", "feature"]).sum())
    scorecard_duplicates = int(scorecard["customer_id"].duplicated().sum())
    results.extend(
        [
            _check(
                "Customer grain uniqueness", customer_duplicates == 0, f"{customer_duplicates} duplicate customer IDs"
            ),
            _check(
                "Revenue grain uniqueness",
                revenue_duplicates == 0,
                f"{revenue_duplicates} duplicate customer-month rows",
            ),
            _check(
                "Usage grain uniqueness",
                usage_duplicates == 0,
                f"{usage_duplicates} duplicate customer-month-feature rows",
            ),
            _check(
                "Scorecard grain uniqueness",
                scorecard_duplicates == 0,
                f"{scorecard_duplicates} duplicate customer IDs",
            ),
        ]
    )

    customer_ids = set(customers["customer_id"])
    revenue_ids = set(revenue["customer_id"])
    revenue_orphans = revenue_ids - customer_ids
    customers_without_revenue = customer_ids - revenue_ids
    usage_orphans = set(usage["customer_id"]) - customer_ids
    results.extend(
        [
            _check(
                "Revenue referential integrity",
                not revenue_orphans,
                f"{len(revenue_orphans)} customer IDs missing from customer master",
            ),
            _check(
                "Customer revenue coverage",
                not customers_without_revenue,
                f"{len(customers_without_revenue)} customers have no revenue events",
            ),
            _check(
                "Usage referential integrity",
                not usage_orphans,
                f"{len(usage_orphans)} customer IDs missing from customer master",
            ),
        ]
    )

    revenue_pairs = set(revenue[["customer_id", "month"]].itertuples(index=False, name=None))
    usage_pairs = set(usage[["customer_id", "month"]].itertuples(index=False, name=None))
    missing_usage_pairs = revenue_pairs - usage_pairs
    orphan_usage_pairs = usage_pairs - revenue_pairs
    allowed_features = set(PRODUCT_FEATURE_WEIGHTS)
    invalid_features = set(usage["feature"].dropna()) - allowed_features
    feature_counts = usage.groupby(["customer_id", "month"])["feature"].nunique()
    invalid_feature_counts = int(feature_counts.ne(len(allowed_features)).sum())
    results.extend(
        [
            _check(
                "Usage covers revenue customer-months",
                not missing_usage_pairs and not orphan_usage_pairs,
                f"{len(missing_usage_pairs)} missing; {len(orphan_usage_pairs)} orphan customer-months",
            ),
            _check(
                "Usage feature domain",
                not invalid_features,
                f"Invalid features: {', '.join(sorted(invalid_features)) if invalid_features else 'none'}",
            ),
            _check(
                "Usage feature completeness",
                invalid_feature_counts == 0,
                f"{invalid_feature_counts} customer-months do not contain all expected features",
            ),
        ]
    )

    negative_usage = int((usage[["sessions", "active_users"]] < 0).sum().sum())
    users_above_sessions = int(usage["active_users"].gt(usage["sessions"]).sum())
    results.extend(
        [
            _check("Usage values are non-negative", negative_usage == 0, f"{negative_usage} negative values"),
            _check(
                "Active users do not exceed sessions",
                users_above_sessions == 0,
                f"{users_above_sessions} violations",
            ),
        ]
    )

    derived_engagement = derive_product_engagement(usage)
    engagement_comparison = revenue[["customer_id", "month", "engagement_score"]].merge(
        derived_engagement,
        on=["customer_id", "month"],
        how="left",
        suffixes=("_revenue", "_usage"),
        validate="one_to_one",
    )
    max_engagement_difference = float(
        (engagement_comparison["engagement_score_revenue"] - engagement_comparison["engagement_score_usage"])
        .abs()
        .max()
    )
    results.append(
        _check(
            "Engagement feature lineage",
            max_engagement_difference < 0.11,
            f"Maximum revenue-vs-usage score difference: {max_engagement_difference:.2f}",
        )
    )

    lifecycle = revenue[["customer_id", "month"]].merge(
        customers[["customer_id", "onboard_date", "churn_date"]],
        on="customer_id",
        how="left",
        validate="many_to_one",
    )
    lifecycle["month"] = pd.to_datetime(lifecycle["month"], errors="coerce")
    lifecycle["onboard_date"] = pd.to_datetime(lifecycle["onboard_date"], errors="coerce")
    lifecycle["churn_date"] = pd.to_datetime(lifecycle["churn_date"], errors="coerce")
    invalid_revenue_dates = int(pd.to_datetime(revenue["month"], errors="coerce").isna().sum())
    invalid_onboard_dates = int(pd.to_datetime(customers["onboard_date"], errors="coerce").isna().sum())
    month_start_violations = int(lifecycle["month"].dt.day.ne(1).sum())
    before_onboarding = int(lifecycle["month"].lt(lifecycle["onboard_date"]).sum())
    after_churn = int((lifecycle["churn_date"].notna() & lifecycle["month"].ge(lifecycle["churn_date"])).sum())
    results.extend(
        [
            _check(
                "Revenue dates are parseable",
                invalid_revenue_dates == 0,
                f"{invalid_revenue_dates} invalid values",
            ),
            _check(
                "Onboarding dates are parseable",
                invalid_onboard_dates == 0,
                f"{invalid_onboard_dates} invalid values",
            ),
            _check(
                "Revenue dates are month starts", month_start_violations == 0, f"{month_start_violations} invalid rows"
            ),
            _check(
                "Lifecycle - no revenue before onboarding", before_onboarding == 0, f"{before_onboarding} invalid rows"
            ),
            _check("Lifecycle - no revenue after churn", after_churn == 0, f"{after_churn} invalid rows"),
        ]
    )

    valid_status = customers["customer_status"].isin(["active", "churned"])
    status_matches_flag = customers["customer_status"].eq("churned").eq(customers["is_churned"].astype(bool))
    churn_date_present = pd.to_datetime(customers["churn_date"], errors="coerce").notna()
    churn_date_matches_status = churn_date_present.eq(customers["customer_status"].eq("churned"))
    results.extend(
        [
            _check(
                "Lifecycle - valid customer status",
                bool(valid_status.all()),
                f"{int((~valid_status).sum())} invalid values",
            ),
            _check(
                "Lifecycle - status matches churn flag",
                bool(status_matches_flag.all()),
                f"{int((~status_matches_flag).sum())} mismatches",
            ),
            _check(
                "Lifecycle - churn date matches status",
                bool(churn_date_matches_status.all()),
                f"{int((~churn_date_matches_status).sum())} mismatches",
            ),
        ]
    )

    active_customers = customers.loc[customers["customer_status"].eq("active")]
    missing_active = set(active_customers["customer_id"]) - set(scorecard["customer_id"])
    inactive_scored = set(scorecard["customer_id"]) - set(active_customers["customer_id"])
    results.append(
        _check(
            "Scorecard population is active portfolio",
            not missing_active and not inactive_scored,
            f"{len(missing_active)} active missing; {len(inactive_scored)} inactive included",
        )
    )

    for column in [
        "customer_id",
        "month",
        "mrr_contracted",
        "discount_pct",
        "mrr_billed",
        "mrr_collected",
        "payment_status",
        "days_to_pay",
        "engagement_score",
    ]:
        nulls = int(revenue[column].isna().sum())
        results.append(_check(f"Revenue nulls - {column}", nulls == 0, f"{nulls} nulls"))

    negative_amounts = int((revenue[["mrr_contracted", "mrr_billed", "mrr_collected"]] < 0).sum().sum())
    billed_above_contract = int(revenue["mrr_billed"].gt(revenue["mrr_contracted"] + 0.01).sum())
    collected_above_billed = int(revenue["mrr_collected"].gt(revenue["mrr_billed"] + 0.01).sum())
    expected_billed = (revenue["mrr_contracted"] * (1 - revenue["discount_pct"] / 100)).round(2)
    billing_formula_violations = int(expected_billed.sub(revenue["mrr_billed"]).abs().gt(0.02).sum())
    invalid_discounts = int((~revenue["discount_pct"].between(0, 100)).sum())
    invalid_engagement = int((~revenue["engagement_score"].between(0, 100)).sum())
    invalid_payment_statuses = set(revenue["payment_status"].dropna()) - VALID_PAYMENT_STATUSES
    invalid_days_to_pay = int(revenue["days_to_pay"].lt(0).sum())
    results.extend(
        [
            _check("Revenue amounts are non-negative", negative_amounts == 0, f"{negative_amounts} negative values"),
            _check(
                "Billed revenue does not exceed contracted revenue",
                billed_above_contract == 0,
                f"{billed_above_contract} violations",
            ),
            _check(
                "Collected revenue does not exceed billed revenue",
                collected_above_billed == 0,
                f"{collected_above_billed} violations",
            ),
            _check(
                "Billing formula reconciliation (2-cent rounding tolerance)",
                billing_formula_violations == 0,
                f"{billing_formula_violations} violations",
            ),
            _check("Discount bounds", invalid_discounts == 0, f"{invalid_discounts} outside [0, 100]"),
            _check("Engagement bounds", invalid_engagement == 0, f"{invalid_engagement} outside [0, 100]"),
            _check(
                "Payment status domain",
                not invalid_payment_statuses,
                f"Invalid: {', '.join(sorted(invalid_payment_statuses)) if invalid_payment_statuses else 'none'}",
            ),
            _check("Days to pay are non-negative", invalid_days_to_pay == 0, f"{invalid_days_to_pay} violations"),
        ]
    )

    active_arr = float(active_customers["annual_contract_value"].sum())
    scorecard_arr = float(scorecard["annual_contract_value"].sum())
    latest_month = lifecycle["month"].max()
    revenue_run_rate_arr = float(
        revenue.loc[pd.to_datetime(revenue["month"]).eq(latest_month), "mrr_contracted"].sum() * 12
    )
    invalid_acv = int(customers["annual_contract_value"].le(0).sum())
    results.extend(
        [
            _check("Customer ACV is positive", invalid_acv == 0, f"{invalid_acv} non-positive values"),
            _check(
                "Active ARR reconciliation",
                abs(active_arr - scorecard_arr) < 1,
                f"Customer master: {active_arr:,.0f}; scorecard: {scorecard_arr:,.0f}",
            ),
            _check(
                "Active ARR reconciles to period-end contracted MRR",
                abs(active_arr - revenue_run_rate_arr) < 1,
                f"Customer master: {active_arr:,.0f}; annualized MRR: {revenue_run_rate_arr:,.0f}",
            ),
        ]
    )

    scorecard_nulls = int(scorecard.isna().sum().sum())
    results.append(_check("Scorecard has no null values", scorecard_nulls == 0, f"{scorecard_nulls} null values"))

    risk_columns = [column for column in scorecard.columns if "risk_score" in column]
    for column in risk_columns:
        out_of_bounds = int(((scorecard[column] < 0) | (scorecard[column] > 100)).sum())
        results.append(_check(f"Score bounds - {column}", out_of_bounds == 0, f"{out_of_bounds} outside [0, 100]"))

    recomputed = sum(scorecard[f"risk_score_{dimension}"] * weight for dimension, weight in RISK_WEIGHTS.items()).round(
        1
    )
    max_score_diff = float((scorecard["composite_risk_score"] - recomputed).abs().max())
    results.append(
        _check(
            "Composite score weighted sum",
            max_score_diff < 0.2,
            f"Maximum difference: {max_score_diff:.2f}",
        )
    )

    excess_risk = int((scorecard["revenue_at_risk"] > scorecard["annual_contract_value"]).sum())
    expected_at_risk = (scorecard["annual_contract_value"] * scorecard["composite_risk_score"] / 100).round(2)
    max_at_risk_diff = float(expected_at_risk.sub(scorecard["revenue_at_risk"]).abs().max())
    expected_tiers = pd.cut(
        scorecard["composite_risk_score"],
        bins=RISK_TIER_BINS,
        labels=RISK_TIER_LABELS,
    ).astype("string")
    tier_mismatches = int(expected_tiers.ne(scorecard["risk_tier"].astype("string")).sum())
    results.extend(
        [
            _check("Revenue at risk does not exceed ACV", excess_risk == 0, f"{excess_risk} violations"),
            _check("Revenue at risk formula", max_at_risk_diff < 0.02, f"Maximum difference: {max_at_risk_diff:.2f}"),
            _check("Risk tier assignment", tier_mismatches == 0, f"{tier_mismatches} mismatches"),
        ]
    )

    calibration_columns = {"calibrated_loss_rate", "expected_loss_3m"}
    if calibration_columns.issubset(scorecard.columns):
        invalid_loss_rates = int((~scorecard["calibrated_loss_rate"].between(0, 1)).sum())
        expected_loss = (scorecard["annual_contract_value"] / 4 * scorecard["calibrated_loss_rate"]).round(2)
        max_loss_diff = float(expected_loss.sub(scorecard["expected_loss_3m"]).abs().max())
        results.extend(
            [
                _check(
                    "Calibrated loss-rate bounds",
                    invalid_loss_rates == 0,
                    f"{invalid_loss_rates} outside [0, 1]",
                ),
                _check(
                    "Expected three-month loss formula",
                    max_loss_diff < 0.02,
                    f"Maximum difference: {max_loss_diff:.2f}",
                ),
            ]
        )

    revenue_dates = pd.to_datetime(revenue["month"], errors="coerce")
    months_covered = int(revenue_dates.dt.to_period("M").nunique())
    results.append(
        _check(
            "Date coverage",
            months_covered >= min_months_covered,
            f"{months_covered} months; minimum expected is {min_months_covered}",
        )
    )

    latest_count = int(revenue_dates.eq(latest_month).sum())
    previous_month = revenue_dates[revenue_dates.lt(latest_month)].max()
    previous_count = int(revenue_dates.eq(previous_month).sum())
    completeness_ratio = latest_count / previous_count if previous_count else 0
    results.append(
        _check(
            "Latest period completeness",
            completeness_ratio > 0.8,
            f"Latest: {latest_count}; previous: {previous_count}; ratio: {completeness_ratio:.2f}",
        )
    )

    required_summary_keys = {
        "total_arr",
        "total_revenue_at_risk",
        "pct_revenue_at_risk",
        "overall_collection_rate",
    }
    missing_summary = sorted(required_summary_keys - set(summary_metrics))
    results.append(
        _check(
            "Summary metric contract",
            not missing_summary,
            f"Missing: {', '.join(missing_summary) if missing_summary else 'none'}",
        )
    )
    if not missing_summary:
        scorecard_at_risk = float(scorecard["revenue_at_risk"].sum())
        expected_at_risk_pct = scorecard_at_risk / active_arr * 100 if active_arr else 0
        total_billed = float(revenue["mrr_billed"].sum())
        expected_collection_rate = float(revenue["mrr_collected"].sum()) / total_billed * 100 if total_billed else 0
        results.extend(
            [
                _check(
                    "Summary ARR reconciliation",
                    abs(float(summary_metrics["total_arr"]) - active_arr) < 1,
                    f"Summary: {float(summary_metrics['total_arr']):,.0f}; active master: {active_arr:,.0f}",
                ),
                _check(
                    "Summary exposure reconciliation",
                    abs(float(summary_metrics["total_revenue_at_risk"]) - scorecard_at_risk) < 1,
                    f"Summary: {float(summary_metrics['total_revenue_at_risk']):,.0f}; scorecard: {scorecard_at_risk:,.0f}",
                ),
                _check(
                    "Summary exposure rate reconciliation",
                    abs(float(summary_metrics["pct_revenue_at_risk"]) - expected_at_risk_pct) < 0.11,
                    f"Summary: {float(summary_metrics['pct_revenue_at_risk']):.1f}%; expected: {expected_at_risk_pct:.1f}%",
                ),
                _check(
                    "Summary collection rate reconciliation",
                    abs(float(summary_metrics["overall_collection_rate"]) - expected_collection_rate) < 0.11,
                    f"Summary: {float(summary_metrics['overall_collection_rate']):.1f}%; expected: {expected_collection_rate:.1f}%",
                ),
            ]
        )

    return results


def raise_for_failures(results) -> None:
    """Stop publication when one or more validation checks fail."""
    failures = [result for result in results if result["status"] == "FAIL"]
    if failures:
        names = ", ".join(result["check"] for result in failures)
        raise ValidationError(f"Pipeline validation failed ({len(failures)}): {names}")


def format_validation_report(results) -> str:
    """Format validation results as a deterministic plain-text report."""
    pass_count = sum(result["status"] == "PASS" for result in results)
    fail_count = sum(result["status"] == "FAIL" for result in results)
    lines = [
        "=" * 70,
        "VALIDATION REPORT",
        "=" * 70,
        f"Results: {pass_count} PASS / {fail_count} FAIL / {len(results)} total",
        "",
    ]
    for result in results:
        lines.append(f"[{result['status']}] {result['check']}")
        lines.append(f"       {result['detail']}")
    lines.append("=" * 70)
    return "\n".join(lines)
