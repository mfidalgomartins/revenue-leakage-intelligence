"""Operational intervention queue, outcome capture, and recovery metrics."""

from numbers import Real

import pandas as pd

from src.contracts import require_columns, require_positive_int, require_unique_key

INTERVENTION_ACTIONS = {
    "churn": "adoption_recovery_plan",
    "deterioration": "account_health_review",
    "discount": "commercial_terms_review",
    "payment": "collections_escalation",
}
INTERVENTION_STATUSES = frozenset({"planned", "in_progress", "completed", "cancelled"})
INTERVENTION_OUTCOMES = frozenset({"pending", "recovered", "partially_recovered", "no_recovery", "cancelled"})
SLA_DAYS = {"Critical": 7, "High": 14, "Medium": 30, "Low": 45}


def _expected_loss_column(scorecard: pd.DataFrame) -> str:
    candidates = [column for column in scorecard if column.startswith("expected_loss_") and column.endswith("m")]
    if len(candidates) != 1:
        raise ValueError("scorecard must contain exactly one expected_loss_<horizon>m column.")
    return candidates[0]


def build_intervention_ledger(
    scorecard: pd.DataFrame,
    crm_activities: pd.DataFrame,
    support_cases: pd.DataFrame,
    as_of_date: str | pd.Timestamp,
    capacity: int = 50,
) -> pd.DataFrame:
    """Create a capacity-constrained, owner-assigned intervention queue."""
    require_positive_int(capacity, "capacity")
    expected_loss_column = _expected_loss_column(scorecard)
    require_columns(
        scorecard,
        [
            "customer_id",
            "sales_rep",
            "risk_tier",
            "calibrated_risk_tier",
            "composite_risk_score",
            "annual_contract_value",
            expected_loss_column,
            "risk_score_churn",
            "risk_score_deterioration",
            "risk_score_discount",
            "risk_score_payment",
        ],
        "build_intervention_ledger.scorecard",
    )
    require_columns(
        crm_activities,
        ["customer_id", "month", "csm_owner", "health_status", "days_since_last_contact"],
        "build_intervention_ledger.crm_activities",
    )
    require_columns(
        support_cases,
        ["case_id", "customer_id", "status", "severity"],
        "build_intervention_ledger.support_cases",
    )
    require_unique_key(scorecard, ["customer_id"], "build_intervention_ledger.scorecard")

    as_of = pd.Timestamp(as_of_date).normalize()
    if pd.isna(as_of):
        raise ValueError("as_of_date must be a valid date.")
    latest_crm = (
        crm_activities.assign(month=pd.to_datetime(crm_activities["month"]))
        .loc[lambda frame: frame["month"].le(as_of)]
        .sort_values(["customer_id", "month"])
        .groupby("customer_id", as_index=False)
        .tail(1)
    )
    open_support = (
        support_cases.loc[support_cases["status"].eq("open")]
        .groupby("customer_id")
        .agg(
            open_support_cases=("case_id", "size"),
            open_high_priority_cases=("severity", lambda values: values.isin(["high", "critical"]).sum()),
        )
        .reset_index()
    )

    queue = scorecard.nlargest(min(capacity, len(scorecard)), expected_loss_column).copy()
    driver_columns = {
        "risk_score_churn": "churn",
        "risk_score_deterioration": "deterioration",
        "risk_score_discount": "discount",
        "risk_score_payment": "payment",
    }
    queue["dominant_driver"] = queue[list(driver_columns)].idxmax(axis=1).map(driver_columns)
    queue["action_type"] = queue["dominant_driver"].map(INTERVENTION_ACTIONS)
    queue = queue.merge(
        latest_crm[["customer_id", "csm_owner", "health_status", "days_since_last_contact"]],
        on="customer_id",
        how="left",
        validate="one_to_one",
    ).merge(open_support, on="customer_id", how="left", validate="one_to_one")
    if queue["csm_owner"].isna().any():
        raise ValueError("build_intervention_ledger: selected accounts have no CRM owner.")
    queue[["open_support_cases", "open_high_priority_cases"]] = (
        queue[["open_support_cases", "open_high_priority_cases"]].fillna(0).astype(int)
    )

    queue = queue.sort_values(
        [expected_loss_column, "composite_risk_score", "customer_id"],
        ascending=[False, False, True],
        ignore_index=True,
    )
    queue.insert(
        0,
        "intervention_id",
        [f"INT-{as_of:%Y%m}-{index:04d}" for index in range(1, len(queue) + 1)],
    )
    queue["opened_at"] = as_of
    queue["due_at"] = queue.apply(
        lambda row: as_of + pd.Timedelta(days=SLA_DAYS[str(row["risk_tier"])]),
        axis=1,
    )
    queue["measurement_window_end"] = as_of + pd.DateOffset(months=3)
    queue["status"] = "planned"
    queue["outcome"] = "pending"
    queue["closed_at"] = pd.NaT
    queue["expected_value"] = queue[expected_loss_column].round(2)
    queue["recovered_amount"] = 0.0
    queue["recovery_rate"] = 0.0
    queue["outcome_evidence"] = "pending_measurement"
    queue["is_causal_estimate"] = False

    columns = [
        "intervention_id",
        "customer_id",
        "csm_owner",
        "sales_rep",
        "risk_tier",
        "calibrated_risk_tier",
        "composite_risk_score",
        "annual_contract_value",
        "dominant_driver",
        "action_type",
        "health_status",
        "days_since_last_contact",
        "open_support_cases",
        "open_high_priority_cases",
        "opened_at",
        "due_at",
        "measurement_window_end",
        "status",
        "outcome",
        "closed_at",
        "expected_value",
        "recovered_amount",
        "recovery_rate",
        "outcome_evidence",
        "is_causal_estimate",
    ]
    ledger = queue[columns]
    validate_intervention_ledger(ledger)
    return ledger


def validate_intervention_ledger(ledger: pd.DataFrame) -> None:
    require_columns(
        ledger,
        [
            "intervention_id",
            "customer_id",
            "csm_owner",
            "action_type",
            "risk_tier",
            "calibrated_risk_tier",
            "opened_at",
            "due_at",
            "measurement_window_end",
            "status",
            "outcome",
            "expected_value",
            "recovered_amount",
            "recovery_rate",
            "outcome_evidence",
            "is_causal_estimate",
        ],
        "validate_intervention_ledger",
    )
    require_unique_key(ledger, ["intervention_id"], "validate_intervention_ledger")
    invalid_status = set(ledger["status"]) - INTERVENTION_STATUSES
    invalid_outcome = set(ledger["outcome"]) - INTERVENTION_OUTCOMES
    valid_tiers = set(SLA_DAYS)
    invalid_tiers = (set(ledger["risk_tier"]) | set(ledger["calibrated_risk_tier"])) - valid_tiers
    if invalid_status:
        raise ValueError(f"validate_intervention_ledger: invalid statuses: {sorted(invalid_status)}")
    if invalid_outcome:
        raise ValueError(f"validate_intervention_ledger: invalid outcomes: {sorted(invalid_outcome)}")
    if invalid_tiers:
        raise ValueError(f"validate_intervention_ledger: invalid risk tiers: {sorted(invalid_tiers)}")
    opened = pd.to_datetime(ledger["opened_at"], errors="coerce", format="mixed")
    due = pd.to_datetime(ledger["due_at"], errors="coerce", format="mixed")
    measurement_end = pd.to_datetime(ledger["measurement_window_end"], errors="coerce", format="mixed")
    if opened.isna().any() or due.isna().any() or measurement_end.isna().any():
        raise ValueError("validate_intervention_ledger: invalid lifecycle dates.")
    if due.lt(opened).any() or measurement_end.lt(opened).any():
        raise ValueError("validate_intervention_ledger: due or measurement dates precede opening.")
    if (ledger[["expected_value", "recovered_amount", "recovery_rate"]].lt(0)).any().any():
        raise ValueError("validate_intervention_ledger: value fields must be non-negative.")
    pending = ledger["outcome"].eq("pending")
    if (pending & ledger["recovered_amount"].ne(0)).any():
        raise ValueError("validate_intervention_ledger: pending outcomes cannot report recovery.")


def record_intervention_outcome(
    ledger: pd.DataFrame,
    intervention_id: str,
    outcome: str,
    recovered_amount: float,
    closed_at: str | pd.Timestamp,
    evidence_reference: str,
) -> pd.DataFrame:
    """Return an updated ledger after recording a measured intervention outcome."""
    validate_intervention_ledger(ledger)
    if outcome not in INTERVENTION_OUTCOMES - {"pending"}:
        raise ValueError(f"outcome must be one of {sorted(INTERVENTION_OUTCOMES - {'pending'})}.")
    if isinstance(recovered_amount, bool) or not isinstance(recovered_amount, Real) or recovered_amount < 0:
        raise ValueError("recovered_amount must be a non-negative number.")
    if not evidence_reference.strip():
        raise ValueError("evidence_reference is required for a closed outcome.")
    matches = ledger["intervention_id"].eq(intervention_id)
    if matches.sum() != 1:
        raise ValueError(f"intervention_id must identify exactly one row: {intervention_id}")

    updated = ledger.copy()
    closed = pd.Timestamp(closed_at).normalize()
    if closed < pd.Timestamp(updated.loc[matches, "opened_at"].iloc[0]):
        raise ValueError("closed_at cannot precede opened_at.")
    updated.loc[matches, "status"] = "cancelled" if outcome == "cancelled" else "completed"
    updated.loc[matches, "outcome"] = outcome
    updated.loc[matches, "closed_at"] = closed
    updated.loc[matches, "recovered_amount"] = float(recovered_amount)
    expected_value = float(updated.loc[matches, "expected_value"].iloc[0])
    updated.loc[matches, "recovery_rate"] = recovered_amount / expected_value if expected_value else 0.0
    updated.loc[matches, "outcome_evidence"] = evidence_reference.strip()
    validate_intervention_ledger(updated)
    return updated


def compute_intervention_metrics(
    ledger: pd.DataFrame,
    as_of_date: str | pd.Timestamp,
) -> dict:
    validate_intervention_ledger(ledger)
    as_of = pd.Timestamp(as_of_date).normalize()
    status = ledger["status"]
    measured = ledger["outcome"].ne("pending") & ledger["outcome"].ne("cancelled")
    overdue = status.isin(["planned", "in_progress"]) & pd.to_datetime(ledger["due_at"]).lt(as_of)
    measured_expected = ledger.loc[measured, "expected_value"].sum()
    return {
        "interventions": len(ledger),
        "planned": int(status.eq("planned").sum()),
        "in_progress": int(status.eq("in_progress").sum()),
        "completed": int(status.eq("completed").sum()),
        "overdue": int(overdue.sum()),
        "expected_value": round(float(ledger["expected_value"].sum()), 2),
        "measured_expected_value": round(float(measured_expected), 2),
        "recovered_amount": round(float(ledger.loc[measured, "recovered_amount"].sum()), 2),
        "measured_recovery_rate": round(
            float(ledger.loc[measured, "recovered_amount"].sum() / measured_expected),
            4,
        )
        if measured_expected
        else None,
        "outcomes_pending": int(ledger["outcome"].eq("pending").sum()),
        "causal_estimates": int(ledger["is_causal_estimate"].astype(bool).sum()),
    }
