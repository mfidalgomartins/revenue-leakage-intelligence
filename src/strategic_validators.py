"""Validation contracts for operational sources, model monitoring, and interventions."""

from numbers import Real

import pandas as pd

from src.interventions import validate_intervention_ledger
from src.source_adapters import SourceBundle


def _check(name: str, passed: bool, detail: str) -> dict[str, str]:
    return {"check": name, "status": "PASS" if bool(passed) else "FAIL", "detail": detail}


def run_strategic_validations(
    bundle: SourceBundle,
    snapshots: pd.DataFrame,
    backtest: pd.DataFrame,
    calibration_model: dict,
    interventions: pd.DataFrame,
) -> list[dict]:
    results = []
    revenue_keys = bundle.monthly_revenue[["customer_id", "month"]].assign(
        month=lambda frame: pd.to_datetime(frame["month"])
    )
    crm_keys = bundle.crm_activities[["customer_id", "month"]].assign(
        month=lambda frame: pd.to_datetime(frame["month"])
    )
    crm_duplicates = int(crm_keys.duplicated(["customer_id", "month"]).sum())
    missing_crm = len(
        revenue_keys.merge(crm_keys, on=["customer_id", "month"], how="left", indicator=True).query(
            "_merge == 'left_only'"
        )
    )
    orphan_crm = len(
        crm_keys.merge(revenue_keys, on=["customer_id", "month"], how="left", indicator=True).query(
            "_merge == 'left_only'"
        )
    )
    invalid_crm_values = int(
        (
            bundle.crm_activities["touchpoints"].lt(0)
            | bundle.crm_activities["meetings"].lt(0)
            | bundle.crm_activities["meetings"].gt(bundle.crm_activities["touchpoints"])
            | bundle.crm_activities["days_since_last_contact"].lt(0)
        ).sum()
    )
    results.extend(
        [
            _check("CRM grain uniqueness", crm_duplicates == 0, f"{crm_duplicates} duplicates"),
            _check(
                "CRM customer-month coverage",
                missing_crm == 0 and orphan_crm == 0,
                f"{missing_crm} missing; {orphan_crm} orphan rows",
            ),
            _check("CRM activity domains", invalid_crm_values == 0, f"{invalid_crm_values} invalid rows"),
        ]
    )

    support = bundle.support_cases
    support_duplicates = int(support["case_id"].duplicated().sum())
    orphan_support = int((~support["customer_id"].isin(bundle.customers["customer_id"])).sum())
    closed_at = pd.to_datetime(support["closed_at"], errors="coerce")
    opened_at = pd.to_datetime(support["opened_at"], errors="coerce")
    invalid_support_dates = int(
        (
            opened_at.isna()
            | (support["status"].eq("closed") & closed_at.isna())
            | (closed_at.notna() & closed_at.lt(opened_at))
        ).sum()
    )
    invalid_support_domains = int(
        (
            ~support["status"].isin(["open", "closed"])
            | ~support["severity"].isin(["low", "medium", "high", "critical"])
            | support["resolution_hours"].le(0)
        ).sum()
    )
    results.extend(
        [
            _check("Support case uniqueness", support_duplicates == 0, f"{support_duplicates} duplicates"),
            _check("Support referential integrity", orphan_support == 0, f"{orphan_support} orphan rows"),
            _check("Support lifecycle dates", invalid_support_dates == 0, f"{invalid_support_dates} invalid rows"),
            _check("Support value domains", invalid_support_domains == 0, f"{invalid_support_domains} invalid rows"),
        ]
    )

    snapshot_duplicates = int(snapshots.duplicated(["snapshot_month", "customer_id"]).sum())
    observed = snapshots["outcome_observed"].astype(bool)
    invalid_unobserved = int(
        snapshots.loc[~observed, ["future_collected", "realized_value_loss", "realized_loss_rate"]]
        .notna()
        .any(axis=1)
        .sum()
    )
    invalid_outcomes = int(
        (
            ~snapshots.loc[observed, "realized_loss_rate"].between(0, 1)
            | snapshots.loc[observed, "realized_value_loss"].lt(0)
        ).sum()
    )
    results.extend(
        [
            _check("Risk snapshot grain uniqueness", snapshot_duplicates == 0, f"{snapshot_duplicates} duplicates"),
            _check(
                "Unobserved snapshots contain no future outcomes",
                invalid_unobserved == 0,
                f"{invalid_unobserved} invalid rows",
            ),
            _check("Observed outcome bounds", invalid_outcomes == 0, f"{invalid_outcomes} invalid rows"),
        ]
    )

    train_months = pd.to_datetime(backtest.loc[backtest["split"].eq("train"), "snapshot_month"])
    test_months = pd.to_datetime(backtest.loc[backtest["split"].eq("out_of_time"), "snapshot_month"])
    chronological_split = not train_months.empty and not test_months.empty and train_months.max() < test_months.min()
    invalid_predictions = int((~backtest["predicted_loss_rate"].between(0, 1)).sum())
    calibration_bins = calibration_model.get("calibration_bins", [])
    calibrated_rates = [block["expected_loss_rate"] for block in calibration_bins]
    monotonic = bool(calibrated_rates) and calibrated_rates == sorted(calibrated_rates)
    out_of_time_metrics = calibration_model.get("out_of_time_metrics", {})
    bounded_oot_metrics = {
        "actual_loss_rate": (0, 1),
        "predicted_loss_rate": (0, 1),
        "mae": (0, 1),
        "rmse": (0, 1),
        "weighted_calibration_error": (0, 1),
        "rank_correlation": (-1, 1),
        "churn_roc_auc": (0, 1),
        "top_decile_loss_capture": (0, 1),
    }
    oot_metrics_valid = bool(out_of_time_metrics.get("rows", 0)) and all(
        isinstance(out_of_time_metrics.get(metric), Real)
        and not isinstance(out_of_time_metrics.get(metric), bool)
        and lower <= out_of_time_metrics[metric] <= upper
        for metric, (lower, upper) in bounded_oot_metrics.items()
    )
    oot_metrics_valid = (
        oot_metrics_valid
        and isinstance(out_of_time_metrics.get("top_decile_churn_lift"), Real)
        and out_of_time_metrics["top_decile_churn_lift"] > 0
    )
    drift = calibration_model.get("current_population_drift", {})
    psi = drift.get("population_stability_index")
    drift_valid = (
        isinstance(psi, Real)
        and not isinstance(psi, bool)
        and psi >= 0
        and drift.get("status") in {"stable", "monitor", "review_required"}
        and drift.get("reference_rows", 0) > 0
        and drift.get("current_rows", 0) > 0
    )
    thresholds = calibration_model.get("tier_thresholds", {})
    threshold_values = [thresholds.get("Medium"), thresholds.get("High"), thresholds.get("Critical")]
    calibrated_tier_mismatches = len(snapshots)
    current_snapshot = snapshots.loc[
        pd.to_datetime(snapshots["snapshot_month"]).eq(pd.to_datetime(snapshots["snapshot_month"]).max())
    ]
    if all(value is not None for value in threshold_values) and "calibrated_risk_tier" in interventions.columns:
        expected_intervention_tiers = pd.cut(
            interventions["composite_risk_score"],
            [-float("inf"), *threshold_values, float("inf")],
            labels=["Low", "Medium", "High", "Critical"],
        ).astype("string")
        calibrated_tier_mismatches = int(
            expected_intervention_tiers.ne(interventions["calibrated_risk_tier"].astype("string")).sum()
        )
    results.extend(
        [
            _check(
                "Out-of-time split is chronological",
                chronological_split,
                f"train through {train_months.max():%Y-%m}; test from {test_months.min():%Y-%m}",
            ),
            _check("Backtest prediction bounds", invalid_predictions == 0, f"{invalid_predictions} invalid rows"),
            _check("Calibration mapping is monotonic", monotonic, f"{len(calibration_bins)} monotonic blocks"),
            _check(
                "Out-of-time metric contract",
                oot_metrics_valid,
                f"rows={out_of_time_metrics.get('rows', 0)}; AUC={out_of_time_metrics.get('churn_roc_auc')}",
            ),
            _check(
                "Score drift contract",
                drift_valid,
                f"PSI={psi}; status={drift.get('status')}",
            ),
            _check(
                "Calibrated tier assignment",
                calibrated_tier_mismatches == 0,
                f"{calibrated_tier_mismatches} mismatches; current snapshot rows={len(current_snapshot)}",
            ),
        ]
    )

    ledger_error = None
    try:
        validate_intervention_ledger(interventions)
    except ValueError as exc:
        ledger_error = str(exc)
    intervention_orphans = int((~interventions["customer_id"].isin(bundle.customers["customer_id"])).sum())
    results.extend(
        [
            _check("Intervention ledger contract", ledger_error is None, ledger_error or "valid"),
            _check(
                "Intervention referential integrity",
                intervention_orphans == 0,
                f"{intervention_orphans} orphan rows",
            ),
            _check(
                "No synthetic causal claims",
                not interventions["is_causal_estimate"].astype(bool).any(),
                f"{int(interventions['is_causal_estimate'].astype(bool).sum())} causal claims",
            ),
        ]
    )
    return results
