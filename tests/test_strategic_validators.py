from copy import deepcopy

from src.strategic_validators import run_strategic_validations


def test_strategic_validation_contract_passes_complete_system(strategic_dataset):
    results = run_strategic_validations(
        strategic_dataset.bundle,
        strategic_dataset.snapshots,
        strategic_dataset.calibration.backtest,
        strategic_dataset.calibration.model,
        strategic_dataset.interventions,
    )

    assert len(results) >= 15
    assert all(result["status"] == "PASS" for result in results)


def test_strategic_validation_detects_lineage_and_calibration_failures(strategic_dataset):
    bundle = strategic_dataset.bundle
    crm = bundle.crm_activities.iloc[1:].copy()
    changed_bundle = type(bundle)(
        bundle.customers,
        bundle.monthly_revenue,
        bundle.product_usage,
        crm,
        bundle.support_cases,
    )
    backtest = strategic_dataset.calibration.backtest.copy()
    backtest.loc[backtest.index[0], "predicted_loss_rate"] = 2
    model = deepcopy(strategic_dataset.calibration.model)
    model["current_population_drift"]["status"] = "unmonitored"
    interventions = strategic_dataset.interventions.copy()
    interventions.loc[interventions.index[0], "is_causal_estimate"] = True

    results = run_strategic_validations(
        changed_bundle,
        strategic_dataset.snapshots,
        backtest,
        model,
        interventions,
    )
    failures = {result["check"] for result in results if result["status"] == "FAIL"}

    assert "CRM customer-month coverage" in failures
    assert "Backtest prediction bounds" in failures
    assert "Score drift contract" in failures
    assert "No synthetic causal claims" in failures
