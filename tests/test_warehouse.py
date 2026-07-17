import sqlite3
from contextlib import closing

import pytest

import src.warehouse as warehouse
from src.warehouse import publish_warehouse, validate_warehouse


def test_publish_warehouse_reconciles_tables_and_mart(strategic_dataset, tmp_path):
    path = tmp_path / "revenue_leakage.db"
    evidence = publish_warehouse(
        path,
        strategic_dataset.bundle,
        strategic_dataset.scorecard,
        strategic_dataset.snapshots,
        strategic_dataset.interventions,
    )

    assert evidence["integrity_check"] == "ok"
    assert evidence["foreign_key_violations"] == 0
    assert evidence["mart_current_account_risk_rows"] == len(strategic_dataset.scorecard)
    with closing(sqlite3.connect(path)) as connection:
        intervention_rows = connection.execute("SELECT COUNT(*) FROM mart_intervention_control").fetchone()[0]
        top_expected_loss = connection.execute(
            "SELECT MAX(expected_loss_3m) FROM mart_current_account_risk"
        ).fetchone()[0]
    assert intervention_rows > 0
    assert top_expected_loss > 0


def test_warehouse_build_is_deterministic(strategic_dataset, tmp_path):
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"
    arguments = (
        strategic_dataset.bundle,
        strategic_dataset.scorecard,
        strategic_dataset.snapshots,
        strategic_dataset.interventions,
    )

    publish_warehouse(first, *arguments)
    publish_warehouse(second, *arguments)

    assert first.read_bytes() == second.read_bytes()


def test_validate_warehouse_detects_row_count_mismatch(strategic_dataset, tmp_path):
    path = tmp_path / "warehouse.db"
    publish_warehouse(
        path,
        strategic_dataset.bundle,
        strategic_dataset.scorecard,
        strategic_dataset.snapshots,
        strategic_dataset.interventions,
    )

    with pytest.raises(RuntimeError, match="row-count mismatch"):
        validate_warehouse(path, {"dim_customer": 1, "fct_current_risk": len(strategic_dataset.scorecard)})


def test_validate_warehouse_requires_existing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="Warehouse not found"):
        validate_warehouse(tmp_path / "missing.db", {})


def test_publish_warehouse_requires_three_month_expected_loss(strategic_dataset, tmp_path):
    scorecard = strategic_dataset.scorecard.rename(columns={"expected_loss_3m": "expected_loss_6m"})

    with pytest.raises(ValueError, match="expected_loss_3m"):
        publish_warehouse(
            tmp_path / "invalid.db",
            strategic_dataset.bundle,
            scorecard,
            strategic_dataset.snapshots,
            strategic_dataset.interventions,
        )


def test_publish_warehouse_requires_ddl(strategic_dataset, tmp_path, monkeypatch):
    monkeypatch.setattr(warehouse, "WAREHOUSE_SQL", tmp_path / "missing.sql")

    with pytest.raises(FileNotFoundError, match="Warehouse DDL"):
        publish_warehouse(
            tmp_path / "invalid.db",
            strategic_dataset.bundle,
            strategic_dataset.scorecard,
            strategic_dataset.snapshots,
            strategic_dataset.interventions,
        )


def test_validate_warehouse_detects_foreign_key_violation(strategic_dataset, tmp_path):
    path = tmp_path / "warehouse.db"
    publish_warehouse(
        path,
        strategic_dataset.bundle,
        strategic_dataset.scorecard,
        strategic_dataset.snapshots,
        strategic_dataset.interventions,
    )
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            "INSERT INTO fct_support_case VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("ORPHAN", "UNKNOWN", "2025-01-01", None, "low", "open", 1.0, None),
        )
        connection.commit()

    expected = {
        "dim_customer": len(strategic_dataset.bundle.customers),
        "fct_current_risk": len(strategic_dataset.scorecard),
        "fct_support_case": len(strategic_dataset.bundle.support_cases) + 1,
    }
    with pytest.raises(RuntimeError, match="foreign-key check"):
        validate_warehouse(path, expected)
