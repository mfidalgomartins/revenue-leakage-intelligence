import numpy as np
import pandas as pd
import pytest

from src.risk_backtesting import (
    apply_loss_calibration,
    assess_score_drift,
    build_risk_snapshots,
    fit_loss_calibration,
)


def test_point_in_time_snapshots_have_observed_and_unobserved_windows(strategic_dataset):
    snapshots = strategic_dataset.snapshots

    assert not snapshots.duplicated(["snapshot_month", "customer_id"]).any()
    observed = snapshots["outcome_observed"].astype(bool)
    assert observed.any() and (~observed).any()
    assert snapshots.loc[observed, "realized_loss_rate"].between(0, 1).all()
    assert snapshots.loc[~observed, "realized_loss_rate"].isna().all()


def test_future_changes_do_not_change_point_in_time_features(strategic_dataset):
    bundle = strategic_dataset.bundle
    cutoff = pd.Timestamp("2024-09-01")
    modified = bundle.monthly_revenue.copy()
    future = pd.to_datetime(modified["month"]).gt(cutoff)
    modified.loc[future, "mrr_collected"] = 0
    modified.loc[future, "engagement_score"] = 0

    original = build_risk_snapshots(bundle.customers, bundle.monthly_revenue)
    changed = build_risk_snapshots(bundle.customers, modified)
    feature_columns = [
        "customer_id",
        "risk_score_churn",
        "risk_score_deterioration",
        "risk_score_discount",
        "risk_score_payment",
        "composite_risk_score",
    ]
    original_cutoff = original.loc[pd.to_datetime(original["snapshot_month"]).eq(cutoff), feature_columns]
    changed_cutoff = changed.loc[pd.to_datetime(changed["snapshot_month"]).eq(cutoff), feature_columns]
    pd.testing.assert_frame_equal(
        original_cutoff.sort_values("customer_id").reset_index(drop=True),
        changed_cutoff.sort_values("customer_id").reset_index(drop=True),
    )


def test_loss_calibration_is_monotonic_and_out_of_time(strategic_dataset):
    output = strategic_dataset.calibration
    rates = [block["expected_loss_rate"] for block in output.model["calibration_bins"]]
    backtest = output.backtest

    assert rates == sorted(rates)
    assert set(backtest["split"]) == {"train", "out_of_time"}
    train_end = pd.to_datetime(backtest.loc[backtest["split"].eq("train"), "snapshot_month"]).max()
    test_start = pd.to_datetime(backtest.loc[backtest["split"].eq("out_of_time"), "snapshot_month"]).min()
    assert train_end < test_start
    assert backtest["predicted_loss_rate"].between(0, 1).all()
    assert output.model["out_of_time_metrics"]["churn_roc_auc"] is not None


def test_apply_calibration_preserves_champion_and_adds_challenger(strategic_dataset):
    original = strategic_dataset.scorecard.drop(
        columns=["calibrated_loss_rate", "expected_loss_3m", "calibrated_risk_tier"]
    )
    calibrated = apply_loss_calibration(original, strategic_dataset.calibration.model)

    pd.testing.assert_series_equal(
        calibrated.set_index("customer_id")["risk_tier"].astype("string").sort_index(),
        original.set_index("customer_id")["risk_tier"].astype("string").sort_index(),
    )
    assert calibrated["calibrated_loss_rate"].between(0, 1).all()
    expected = calibrated["annual_contract_value"] / 4 * calibrated["calibrated_loss_rate"]
    assert np.allclose(expected, calibrated["expected_loss_3m"], atol=0.01)


def test_score_drift_returns_governance_status(strategic_dataset):
    result = assess_score_drift(strategic_dataset.scorecard, strategic_dataset.calibration.backtest)

    assert result["population_stability_index"] >= 0
    assert result["status"] in {"stable", "monitor", "review_required"}
    assert result["reference_rows"] > result["current_rows"]


def test_calibration_rejects_invalid_configuration(strategic_dataset):
    with pytest.raises(ValueError, match="train_fraction"):
        fit_loss_calibration(strategic_dataset.snapshots, train_fraction=0.95)

    with pytest.raises(ValueError, match="invalid calibration contract"):
        apply_loss_calibration(strategic_dataset.scorecard, {})


def test_snapshot_builder_rejects_insufficient_history(strategic_dataset):
    revenue = strategic_dataset.bundle.monthly_revenue
    short = revenue.loc[pd.to_datetime(revenue["month"]).lt(pd.Timestamp("2024-04-01"))]

    with pytest.raises(ValueError, match="insufficient history"):
        build_risk_snapshots(strategic_dataset.bundle.customers, short, min_history_months=6)


def test_calibration_requires_enough_labeled_snapshot_months(strategic_dataset):
    snapshots = strategic_dataset.snapshots
    early_months = sorted(pd.to_datetime(snapshots["snapshot_month"]).unique())[:3]
    short = snapshots.loc[pd.to_datetime(snapshots["snapshot_month"]).isin(early_months)].copy()

    with pytest.raises(ValueError, match="at least four labeled"):
        fit_loss_calibration(short)


def test_snapshot_builder_rejects_population_without_matching_customers(strategic_dataset):
    customers = strategic_dataset.bundle.customers.copy()
    customers["customer_id"] = "UNKNOWN-" + customers["customer_id"]

    with pytest.raises(ValueError, match="no eligible snapshots"):
        build_risk_snapshots(customers, strategic_dataset.bundle.monthly_revenue)


def test_score_drift_covers_stable_and_monitor_states(strategic_dataset):
    backtest = strategic_dataset.calibration.backtest
    reference = backtest.loc[backtest["split"].eq("train"), ["composite_risk_score"]].copy()
    stable_current = reference.sample(n=min(500, len(reference)), random_state=1)
    stable = assess_score_drift(stable_current, backtest)

    assert stable["status"] in {"stable", "monitor"}
    with pytest.raises(ValueError, match="non-empty reference"):
        assess_score_drift(stable_current, backtest.iloc[0:0])
