"""Transactional SQLite publication layer for analytical and operational marts."""

import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

from src.contracts import require_columns
from src.source_adapters import SourceBundle

WAREHOUSE_SQL = Path(__file__).resolve().parents[1] / "sql" / "warehouse.sql"


def _sqlite_value(value):
    if value is None or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, bool):
        return int(value)
    return value


def _insert_frame(
    connection: sqlite3.Connection,
    table: str,
    dataframe: pd.DataFrame,
    columns: list[str],
) -> None:
    require_columns(dataframe, columns, f"publish_warehouse.{table}")
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(columns)
    rows = (
        tuple(_sqlite_value(value) for value in row) for row in dataframe[columns].itertuples(index=False, name=None)
    )
    connection.executemany(
        f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",  # noqa: S608
        rows,
    )


def _current_risk_frame(scorecard: pd.DataFrame) -> pd.DataFrame:
    driver_columns = {
        "risk_score_churn": "churn",
        "risk_score_deterioration": "deterioration",
        "risk_score_discount": "discount",
        "risk_score_payment": "payment",
    }
    frame = scorecard.copy()
    frame["dominant_driver"] = frame[list(driver_columns)].idxmax(axis=1).map(driver_columns)
    expected_loss_columns = [column for column in frame if column.startswith("expected_loss_")]
    if expected_loss_columns != ["expected_loss_3m"]:
        raise ValueError("publish_warehouse requires expected_loss_3m in the current scorecard.")
    return frame


def publish_warehouse(
    path: Path,
    bundle: SourceBundle,
    scorecard: pd.DataFrame,
    snapshots: pd.DataFrame,
    interventions: pd.DataFrame,
) -> dict:
    """Rebuild the warehouse atomically and return table-level publication evidence."""
    if not WAREHOUSE_SQL.is_file():
        raise FileNotFoundError(f"Warehouse DDL not found: {WAREHOUSE_SQL}")
    path.parent.mkdir(parents=True, exist_ok=True)
    staging_path = path.with_suffix(".staging.db")
    staging_path.unlink(missing_ok=True)

    current_risk = _current_risk_frame(scorecard)
    connection = sqlite3.connect(staging_path)
    try:
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.execute("PRAGMA synchronous = FULL")
        connection.executescript(WAREHOUSE_SQL.read_text(encoding="utf-8"))
        with connection:
            _insert_frame(
                connection,
                "dim_customer",
                bundle.customers.sort_values("customer_id"),
                [
                    "customer_id",
                    "company_name",
                    "segment",
                    "industry",
                    "region",
                    "onboard_date",
                    "annual_contract_value",
                    "sales_rep",
                    "is_churned",
                    "customer_status",
                    "churn_date",
                ],
            )
            _insert_frame(
                connection,
                "fct_monthly_revenue",
                bundle.monthly_revenue.sort_values(["customer_id", "month"]),
                [
                    "customer_id",
                    "month",
                    "segment",
                    "region",
                    "industry",
                    "sales_rep",
                    "mrr_contracted",
                    "discount_pct",
                    "mrr_billed",
                    "mrr_collected",
                    "payment_status",
                    "days_to_pay",
                    "leakage_pattern",
                    "engagement_score",
                ],
            )
            _insert_frame(
                connection,
                "fct_product_usage",
                bundle.product_usage.sort_values(["customer_id", "month", "feature"]),
                ["customer_id", "month", "feature", "sessions", "active_users"],
            )
            _insert_frame(
                connection,
                "fct_crm_activity",
                bundle.crm_activities.sort_values(["customer_id", "month"]),
                [
                    "customer_id",
                    "month",
                    "csm_owner",
                    "touchpoints",
                    "meetings",
                    "days_since_last_contact",
                    "health_status",
                ],
            )
            _insert_frame(
                connection,
                "fct_support_case",
                bundle.support_cases.sort_values("case_id"),
                [
                    "case_id",
                    "customer_id",
                    "opened_at",
                    "closed_at",
                    "severity",
                    "status",
                    "resolution_hours",
                    "csat_score",
                ],
            )
            _insert_frame(
                connection,
                "fct_risk_snapshot",
                snapshots.sort_values(["snapshot_month", "customer_id"]),
                [
                    "snapshot_month",
                    "customer_id",
                    "annual_contract_value",
                    "risk_score_churn",
                    "risk_score_deterioration",
                    "risk_score_discount",
                    "risk_score_payment",
                    "composite_risk_score",
                    "risk_tier",
                    "revenue_at_risk",
                    "outcome_observed",
                    "outcome_horizon_months",
                    "future_collected",
                    "realized_value_loss",
                    "realized_loss_rate",
                    "churn_within_horizon",
                ],
            )
            _insert_frame(
                connection,
                "fct_current_risk",
                current_risk.sort_values("customer_id"),
                [
                    "customer_id",
                    "annual_contract_value",
                    "composite_risk_score",
                    "risk_tier",
                    "calibrated_risk_tier",
                    "revenue_at_risk",
                    "calibrated_loss_rate",
                    "expected_loss_3m",
                    "dominant_driver",
                ],
            )
            _insert_frame(
                connection,
                "fct_intervention",
                interventions.sort_values("intervention_id"),
                [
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
                ],
            )
        connection.execute("VACUUM")
    finally:
        connection.close()

    path.unlink(missing_ok=True)
    staging_path.replace(path)
    evidence = validate_warehouse(
        path,
        {
            "dim_customer": len(bundle.customers),
            "fct_monthly_revenue": len(bundle.monthly_revenue),
            "fct_product_usage": len(bundle.product_usage),
            "fct_crm_activity": len(bundle.crm_activities),
            "fct_support_case": len(bundle.support_cases),
            "fct_risk_snapshot": len(snapshots),
            "fct_current_risk": len(scorecard),
            "fct_intervention": len(interventions),
        },
    )
    evidence["bytes"] = path.stat().st_size
    return evidence


def validate_warehouse(path: Path, expected_rows: dict[str, int]) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Warehouse not found: {path}")
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
        actual_rows = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608
            for table in expected_rows
        }
        mart_rows = connection.execute("SELECT COUNT(*) FROM mart_current_account_risk").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"Warehouse integrity check failed: {integrity}")
    if foreign_keys:
        raise RuntimeError(f"Warehouse foreign-key check returned {len(foreign_keys)} violations.")
    mismatches = {
        table: (expected_rows[table], actual_rows[table])
        for table in expected_rows
        if expected_rows[table] != actual_rows[table]
    }
    if mismatches:
        raise RuntimeError(f"Warehouse row-count mismatch: {mismatches}")
    if mart_rows != expected_rows["fct_current_risk"]:
        raise RuntimeError("mart_current_account_risk does not reconcile to fct_current_risk.")
    return {
        "integrity_check": integrity,
        "foreign_key_violations": len(foreign_keys),
        "table_rows": actual_rows,
        "mart_current_account_risk_rows": mart_rows,
    }
