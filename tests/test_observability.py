import pandas as pd
import pytest

from src.observability import (
    ObservabilityError,
    default_as_of_date,
    observability_summary,
    raise_for_observability_failures,
    run_observability_checks,
)


def test_observability_checks_pass_for_current_bundle(strategic_dataset):
    bundle = strategic_dataset.bundle
    as_of_date = default_as_of_date(bundle.monthly_revenue)
    results = run_observability_checks(bundle, as_of_date)
    summary = observability_summary(results, as_of_date)

    assert all(result["status"] == "PASS" for result in results)
    assert summary["checks"] == len(results)
    assert summary["failed"] == 0
    assert set(summary["assets"]) == {
        "customers",
        "monthly_revenue",
        "product_usage",
        "crm_activities",
        "support_cases",
    }
    raise_for_observability_failures(results)


def test_observability_gate_rejects_stale_sources(strategic_dataset):
    stale_date = strategic_dataset.as_of_date + pd.Timedelta(days=100)
    results = run_observability_checks(strategic_dataset.bundle, stale_date)

    assert any(result["check"] == "Freshness SLA" and result["status"] == "FAIL" for result in results)
    with pytest.raises(ObservabilityError, match="Freshness SLA"):
        raise_for_observability_failures(results)


def test_observability_detects_invalid_support_lifecycle(strategic_dataset):
    bundle = strategic_dataset.bundle
    support = bundle.support_cases.copy()
    closed_index = support.index[support["status"].eq("closed")][0]
    support.loc[closed_index, "closed_at"] = pd.NaT
    changed = type(bundle)(
        bundle.customers,
        bundle.monthly_revenue,
        bundle.product_usage,
        bundle.crm_activities,
        support,
    )

    results = run_observability_checks(changed, strategic_dataset.as_of_date)

    assert any(
        result["check"] == "Closed support cases have closure timestamps" and result["status"] == "FAIL"
        for result in results
    )
