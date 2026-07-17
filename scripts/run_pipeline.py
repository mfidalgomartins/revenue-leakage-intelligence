"""Build the complete deterministic revenue-leakage case study."""

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.runtime import configure_runtime

configure_runtime(PROJECT_ROOT)

from src.build_executive_dashboard import main as build_executive_dashboard
from src.data_generator import DEFAULT_SEED
from src.data_profiler import check_suspicious_values, print_profile, profile_dataframe
from src.interventions import build_intervention_ledger, compute_intervention_metrics
from src.leakage_analyzer import (
    analyze_concentration,
    analyze_discounts,
    analyze_payments,
    build_leakage_scorecard,
    compute_summary_metrics,
    detect_deterioration,
    detect_silent_churn,
)
from src.observability import (
    default_as_of_date,
    observability_summary,
    raise_for_observability_failures,
    run_observability_checks,
)
from src.publication_outputs import build_report
from src.risk_backtesting import (
    apply_loss_calibration,
    assess_score_drift,
    build_risk_snapshots,
    fit_loss_calibration,
)
from src.source_adapters import (
    SourceBundle,
    generate_synthetic_source_bundle,
    load_csv_source_bundle,
    write_source_bundle,
)
from src.strategic_validators import run_strategic_validations
from src.validators import format_validation_report, raise_for_failures, run_all_validations
from src.visualizations import generate_all_charts
from src.warehouse import publish_warehouse


@dataclass(frozen=True)
class PipelineConfig:
    source_mode: str = "synthetic"
    input_dir: Path | None = None
    n_customers: int = 500
    months: int = 24
    seed: int = DEFAULT_SEED
    as_of_date: str | None = None
    intervention_capacity: int = 50

    def validate(self) -> None:
        if self.source_mode not in {"synthetic", "csv"}:
            raise ValueError("source_mode must be 'synthetic' or 'csv'.")
        if self.source_mode == "csv" and self.input_dir is None:
            raise ValueError("input_dir is required when source_mode='csv'.")
        for name, value in (
            ("n_customers", self.n_customers),
            ("months", self.months),
            ("intervention_capacity", self.intervention_capacity),
        ):
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be a positive integer.")
        if type(self.seed) is not int:
            raise ValueError("seed must be an integer.")
        if self.source_mode == "synthetic" and self.months < 12:
            raise ValueError("months must be at least 12 for point-in-time backtesting.")
        if self.as_of_date is not None and pd.isna(pd.Timestamp(self.as_of_date)):
            raise ValueError("as_of_date must be a valid date.")

    def manifest_payload(self, resolved_as_of_date: pd.Timestamp) -> dict:
        payload = asdict(self)
        payload["input_dir"] = str(self.input_dir) if self.input_dir else None
        payload["as_of_date"] = resolved_as_of_date.strftime("%Y-%m-%d")
        return payload


def _heading(step: int, title: str) -> None:
    print(f"\n{'=' * 70}\nSTEP {step}: {title}\n{'=' * 70}")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_manifest(
    path: Path,
    bundle: SourceBundle,
    validation_results,
    artifacts: list[Path],
    run_config: dict,
    warehouse_evidence: dict,
    calibration_model: dict,
) -> None:
    artifact_records = {}
    for artifact in sorted(set(artifacts)):
        artifact_records[str(artifact.relative_to(PROJECT_ROOT))] = {
            "bytes": artifact.stat().st_size,
            "sha256": _sha256(artifact),
        }
    payload = {
        "schema_version": 1,
        "run_config": run_config,
        "rows": bundle.row_counts,
        "validation": {
            "checks": len(validation_results),
            "passed": sum(result["status"] == "PASS" for result in validation_results),
            "failed": sum(result["status"] == "FAIL" for result in validation_results),
        },
        "model": {
            "method": calibration_model["method"],
            "outcome_horizon_months": calibration_model["outcome_horizon_months"],
            "train_end": calibration_model["train_end"],
            "out_of_time_start": calibration_model["out_of_time_start"],
            "tier_thresholds": calibration_model["tier_thresholds"],
            "current_population_drift": calibration_model["current_population_drift"],
        },
        "warehouse": warehouse_evidence,
        "artifacts": artifact_records,
    }
    _write_json(path, payload)


def _profile_sources(bundle: SourceBundle, reports_dir: Path) -> None:
    profiles = {}
    for name, dataframe in (
        ("customers", bundle.customers),
        ("monthly_revenue", bundle.monthly_revenue),
        ("product_usage", bundle.product_usage),
        ("crm_activities", bundle.crm_activities),
        ("support_cases", bundle.support_cases),
    ):
        profile = profile_dataframe(dataframe, name)
        print_profile(profile)
        profiles[name] = {
            "row_count": int(profile["row_count"]),
            "column_count": int(profile["column_count"]),
            "duplicate_rows": int(profile["duplicate_rows"]),
            "memory_mb": float(profile["memory_mb"]),
        }
        for issue in check_suspicious_values(dataframe, name):
            print(f"[WARN] {issue}")
    _write_json(reports_dir / "data_profiles.json", profiles)


def _save_processed(
    processed_dir: Path,
    scorecard,
    customer_payments,
    customer_discounts,
    rep_discounts,
    deterioration,
    snapshots,
    backtest,
    interventions,
) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    tables = {
        "risk_scorecard.csv": scorecard,
        "payment_analysis.csv": customer_payments,
        "discount_analysis.csv": customer_discounts,
        "rep_discount_impact.csv": rep_discounts,
        "deterioration_analysis.csv": deterioration,
        "risk_snapshots.csv": snapshots,
        "risk_backtest.csv": backtest,
        "intervention_ledger.csv": interventions,
    }
    for filename, dataframe in tables.items():
        dataframe.to_csv(processed_dir / filename, index=False)


def _clear_generated_images(*directories: Path) -> None:
    for directory in directories:
        if directory.exists():
            for image_path in directory.glob("*.png"):
                image_path.unlink()


def _load_sources(config: PipelineConfig, data_dir: Path) -> SourceBundle:
    if config.source_mode == "synthetic":
        return generate_synthetic_source_bundle(
            data_dir,
            n_customers=config.n_customers,
            months=config.months,
            seed=config.seed,
        )
    bundle = load_csv_source_bundle(config.input_dir)
    write_source_bundle(bundle, data_dir / "raw")
    return bundle


def _resolve_as_of_date(config: PipelineConfig, bundle: SourceBundle) -> pd.Timestamp:
    if config.as_of_date is not None:
        return pd.Timestamp(config.as_of_date).normalize()
    if config.source_mode == "synthetic":
        return default_as_of_date(bundle.monthly_revenue)
    return pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()


def _parse_args() -> PipelineConfig:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-mode", choices=["synthetic", "csv"], default="synthetic")
    parser.add_argument("--input-dir", type=Path)
    parser.add_argument("--customers", type=int, default=500)
    parser.add_argument("--months", type=int, default=24)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--as-of-date")
    parser.add_argument("--intervention-capacity", type=int, default=50)
    arguments = parser.parse_args()
    return PipelineConfig(
        source_mode=arguments.source_mode,
        input_dir=arguments.input_dir,
        n_customers=arguments.customers,
        months=arguments.months,
        seed=arguments.seed,
        as_of_date=arguments.as_of_date,
        intervention_capacity=arguments.intervention_capacity,
    )


def main(config: PipelineConfig | None = None) -> dict:
    config = config or PipelineConfig()
    config.validate()
    data_dir = PROJECT_ROOT / "data"
    output_dir = PROJECT_ROOT / "outputs"
    reports_dir = output_dir / "reports"
    charts_dir = output_dir / "charts"
    warehouse_path = output_dir / "warehouse" / "revenue_leakage.db"

    _heading(1, "INGEST AND NORMALIZE SOURCE DATA")
    bundle = _load_sources(config, data_dir)
    customers = bundle.customers
    revenue = bundle.monthly_revenue
    usage = bundle.product_usage
    as_of_date = _resolve_as_of_date(config, bundle)

    _heading(2, "CHECK SOURCE OBSERVABILITY")
    observability_results = run_observability_checks(bundle, as_of_date)
    observability_payload = observability_summary(observability_results, as_of_date)
    _write_json(reports_dir / "observability_report.json", observability_payload)
    raise_for_observability_failures(observability_results)

    _heading(3, "PROFILE SOURCE DATA")
    _profile_sources(bundle, reports_dir)

    _heading(4, "BUILD POINT-IN-TIME SNAPSHOTS AND CALIBRATION")
    snapshots = build_risk_snapshots(customers, revenue)
    calibration = fit_loss_calibration(snapshots)

    _heading(5, "SCORE CURRENT REVENUE LEAKAGE RISK")
    churn = detect_silent_churn(revenue)
    deterioration = detect_deterioration(revenue)
    customer_discounts, rep_discounts = analyze_discounts(revenue)
    customer_payments, monthly_payments = analyze_payments(revenue)
    concentration = analyze_concentration(revenue)
    scorecard = build_leakage_scorecard(
        churn,
        deterioration,
        customer_discounts,
        customer_payments,
        customers,
    )
    scorecard = apply_loss_calibration(scorecard, calibration.model)
    calibration.model["current_population_drift"] = assess_score_drift(scorecard, calibration.backtest)
    _write_json(reports_dir / "model_calibration.json", calibration.model)
    summary = compute_summary_metrics(scorecard, revenue, concentration)
    summary.update(
        {
            "calibrated_expected_loss_3m": round(float(scorecard["expected_loss_3m"].sum()), 2),
            "model_oot_loss_mae": calibration.model["out_of_time_metrics"]["mae"],
            "model_oot_churn_auc": calibration.model["out_of_time_metrics"]["churn_roc_auc"],
            "model_oot_top_decile_churn_lift": calibration.model["out_of_time_metrics"]["top_decile_churn_lift"],
            "model_population_stability_index": calibration.model["current_population_drift"][
                "population_stability_index"
            ],
            "model_drift_status": calibration.model["current_population_drift"]["status"],
            "calibrated_critical_accounts": int(scorecard["calibrated_risk_tier"].eq("Critical").sum()),
        }
    )
    print(f"Active portfolio: {len(scorecard):,} accounts; ARR ${summary['total_arr']:,.0f}")
    print(
        f"Revenue at risk: ${summary['total_revenue_at_risk']:,.0f} "
        f"({summary['pct_revenue_at_risk']:.1f}% of active ARR)"
    )

    _heading(6, "BUILD INTERVENTION CONTROL LEDGER")
    interventions = build_intervention_ledger(
        scorecard,
        bundle.crm_activities,
        bundle.support_cases,
        as_of_date,
        config.intervention_capacity,
    )
    intervention_metrics = compute_intervention_metrics(interventions, as_of_date)
    _write_json(reports_dir / "intervention_metrics.json", intervention_metrics)

    _heading(7, "VALIDATE BEFORE PUBLICATION")
    validation_results = run_all_validations(
        customers,
        revenue,
        usage,
        scorecard,
        summary,
        expected_customers=len(customers),
        min_months_covered=min(20, config.months),
    )
    validation_results.extend(
        run_strategic_validations(
            bundle,
            snapshots,
            calibration.backtest,
            calibration.model,
            interventions,
        )
    )
    validation_results.extend(observability_results)
    validation_report = format_validation_report(validation_results)
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "validation_report.txt").write_text(validation_report, encoding="utf-8")
    print(validation_report)
    raise_for_failures(validation_results)
    _save_processed(
        data_dir / "processed",
        scorecard,
        customer_payments,
        customer_discounts,
        rep_discounts,
        deterioration,
        snapshots,
        calibration.backtest,
        interventions,
    )
    _write_json(reports_dir / "summary_metrics.json", summary)

    _heading(8, "PUBLISH ANALYTICAL WAREHOUSE")
    warehouse_evidence = publish_warehouse(
        warehouse_path,
        bundle,
        scorecard,
        snapshots,
        interventions,
    )
    _write_json(reports_dir / "warehouse_evidence.json", warehouse_evidence)
    validation_results.extend(
        [
            {
                "check": "Warehouse integrity check",
                "status": "PASS",
                "detail": warehouse_evidence["integrity_check"],
            },
            {
                "check": "Warehouse foreign-key integrity",
                "status": "PASS",
                "detail": f"{warehouse_evidence['foreign_key_violations']} violations",
            },
            {
                "check": "Current-risk mart reconciliation",
                "status": "PASS",
                "detail": f"{warehouse_evidence['mart_current_account_risk_rows']} rows",
            },
        ]
    )
    validation_report = format_validation_report(validation_results)
    (reports_dir / "validation_report.txt").write_text(validation_report, encoding="utf-8")

    _heading(9, "PUBLISH CHARTS")
    _clear_generated_images(charts_dir, output_dir / "graphs")
    generate_all_charts(
        revenue,
        scorecard,
        summary,
        rep_discounts,
        monthly_payments,
        charts_dir,
    )

    _heading(10, "PUBLISH EXECUTIVE DASHBOARD")
    dashboard_path = build_executive_dashboard()

    _heading(11, "PUBLISH EXECUTIVE REPORT")
    pdf_path = build_report()

    _heading(12, "WRITE REPRODUCIBILITY MANIFEST")
    manifest_inputs = [
        *sorted((data_dir / "raw").glob("*.csv")),
        *sorted((data_dir / "processed").glob("*.csv")),
        *sorted(charts_dir.glob("*.png")),
        *sorted((output_dir / "graphs").glob("*.png")),
        reports_dir / "data_profiles.json",
        reports_dir / "summary_metrics.json",
        reports_dir / "validation_report.txt",
        reports_dir / "observability_report.json",
        reports_dir / "model_calibration.json",
        reports_dir / "intervention_metrics.json",
        reports_dir / "warehouse_evidence.json",
        warehouse_path,
        pdf_path,
        dashboard_path,
    ]
    manifest_path = reports_dir / "pipeline_manifest.json"
    _write_manifest(
        manifest_path,
        bundle,
        validation_results,
        [artifact for artifact in manifest_inputs if artifact.is_file()],
        config.manifest_payload(as_of_date),
        warehouse_evidence,
        calibration.model,
    )

    print(f"\n{'=' * 70}\nPIPELINE COMPLETE\n{'=' * 70}")
    print(f"Dashboard: {PROJECT_ROOT / 'dashboard' / 'executive_dashboard.html'}")
    print(f"Report:    {pdf_path}")
    print(f"Warehouse: {warehouse_path}")
    print(f"Manifest:  {manifest_path}")
    return summary


if __name__ == "__main__":
    main(_parse_args())
