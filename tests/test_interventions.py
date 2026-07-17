import pandas as pd
import pytest

from src.interventions import (
    build_intervention_ledger,
    compute_intervention_metrics,
    record_intervention_outcome,
    validate_intervention_ledger,
)


def test_intervention_queue_is_capacity_constrained_and_owned(strategic_dataset):
    ledger = strategic_dataset.interventions

    assert len(ledger) == 12
    assert ledger["intervention_id"].is_unique
    assert ledger["csm_owner"].notna().all()
    assert ledger["expected_value"].is_monotonic_decreasing
    assert ledger["outcome"].eq("pending").all()
    assert not ledger["is_causal_estimate"].any()
    validate_intervention_ledger(ledger)


def test_record_outcome_updates_recovery_metrics(strategic_dataset):
    ledger = strategic_dataset.interventions
    intervention_id = ledger.iloc[0]["intervention_id"]
    expected_value = ledger.iloc[0]["expected_value"]
    recovered = expected_value * 0.4

    updated = record_intervention_outcome(
        ledger,
        intervention_id,
        "partially_recovered",
        recovered,
        strategic_dataset.as_of_date + pd.Timedelta(days=20),
        "billing_credit_note:CN-001",
    )
    metrics = compute_intervention_metrics(
        updated,
        strategic_dataset.as_of_date + pd.Timedelta(days=20),
    )

    row = updated.loc[updated["intervention_id"].eq(intervention_id)].iloc[0]
    assert row["status"] == "completed"
    assert row["recovery_rate"] == pytest.approx(0.4)
    assert metrics["completed"] == 1
    assert metrics["measured_recovery_rate"] == pytest.approx(0.4)
    assert metrics["causal_estimates"] == 0


def test_intervention_contract_rejects_pending_recovery(strategic_dataset):
    invalid = strategic_dataset.interventions.copy()
    invalid.loc[invalid.index[0], "recovered_amount"] = 10

    with pytest.raises(ValueError, match="pending outcomes"):
        validate_intervention_ledger(invalid)


def test_record_outcome_requires_evidence_and_valid_identifier(strategic_dataset):
    ledger = strategic_dataset.interventions

    with pytest.raises(ValueError, match="evidence_reference"):
        record_intervention_outcome(
            ledger,
            ledger.iloc[0]["intervention_id"],
            "recovered",
            1,
            strategic_dataset.as_of_date,
            "",
        )
    with pytest.raises(ValueError, match="exactly one row"):
        record_intervention_outcome(
            ledger,
            "UNKNOWN",
            "no_recovery",
            0,
            strategic_dataset.as_of_date,
            "case:1",
        )


def test_build_intervention_ledger_requires_calibrated_loss(strategic_dataset):
    scorecard = strategic_dataset.scorecard.drop(columns="expected_loss_3m")

    with pytest.raises(ValueError, match="exactly one expected_loss"):
        build_intervention_ledger(
            scorecard,
            strategic_dataset.bundle.crm_activities,
            strategic_dataset.bundle.support_cases,
            strategic_dataset.as_of_date,
        )


def test_build_intervention_ledger_requires_current_owner(strategic_dataset):
    crm = strategic_dataset.bundle.crm_activities.loc[
        ~strategic_dataset.bundle.crm_activities["customer_id"].eq(
            strategic_dataset.scorecard.nlargest(1, "expected_loss_3m").iloc[0]["customer_id"]
        )
    ]

    with pytest.raises(ValueError, match="no CRM owner"):
        build_intervention_ledger(
            strategic_dataset.scorecard,
            crm,
            strategic_dataset.bundle.support_cases,
            strategic_dataset.as_of_date,
            capacity=1,
        )


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("status", "invalid", "invalid statuses"),
        ("outcome", "invalid", "invalid outcomes"),
        ("risk_tier", "invalid", "invalid risk tiers"),
        ("opened_at", "not-a-date", "invalid lifecycle dates"),
        ("due_at", "2020-01-01", "precede opening"),
        ("expected_value", -1, "non-negative"),
    ],
)
def test_intervention_contract_rejects_invalid_domains(strategic_dataset, column, value, message):
    invalid = strategic_dataset.interventions.copy()
    if column in {"risk_tier", "calibrated_risk_tier", "opened_at"}:
        invalid[column] = invalid[column].astype(object)
    invalid.loc[invalid.index[0], column] = value

    with pytest.raises(ValueError, match=message):
        validate_intervention_ledger(invalid)


def test_record_outcome_rejects_invalid_values_and_dates(strategic_dataset):
    ledger = strategic_dataset.interventions
    intervention_id = ledger.iloc[0]["intervention_id"]

    with pytest.raises(ValueError, match="outcome must be"):
        record_intervention_outcome(ledger, intervention_id, "pending", 0, strategic_dataset.as_of_date, "case:1")
    with pytest.raises(ValueError, match="non-negative number"):
        record_intervention_outcome(ledger, intervention_id, "no_recovery", -1, strategic_dataset.as_of_date, "case:1")
    with pytest.raises(ValueError, match="cannot precede"):
        record_intervention_outcome(
            ledger,
            intervention_id,
            "no_recovery",
            0,
            strategic_dataset.as_of_date - pd.Timedelta(days=1),
            "case:1",
        )


def test_cancelled_outcome_is_not_counted_as_measured_recovery(strategic_dataset):
    ledger = strategic_dataset.interventions
    updated = record_intervention_outcome(
        ledger,
        ledger.iloc[0]["intervention_id"],
        "cancelled",
        0,
        strategic_dataset.as_of_date,
        "customer_request:1",
    )
    metrics = compute_intervention_metrics(updated, strategic_dataset.as_of_date)

    assert updated.iloc[0]["status"] == "cancelled"
    assert metrics["measured_recovery_rate"] is None
