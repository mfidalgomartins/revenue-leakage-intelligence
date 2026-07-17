import pandas as pd
import pytest

from src.data_generator import save_source_bundle
from src.source_adapters import (
    SourceBundle,
    generate_synthetic_source_bundle,
    load_csv_source_bundle,
    write_source_bundle,
)


def test_synthetic_source_bundle_has_operational_lineage(tmp_path):
    bundle = generate_synthetic_source_bundle(tmp_path, n_customers=30, months=12, seed=9)

    assert isinstance(bundle, SourceBundle)
    assert bundle.row_counts["customers"] == 30
    revenue_keys = bundle.monthly_revenue[["customer_id", "month"]].sort_values(["customer_id", "month"])
    crm_keys = bundle.crm_activities[["customer_id", "month"]].sort_values(["customer_id", "month"])
    pd.testing.assert_frame_equal(
        revenue_keys.reset_index(drop=True),
        crm_keys.reset_index(drop=True),
    )
    assert bundle.crm_activities["meetings"].le(bundle.crm_activities["touchpoints"]).all()
    assert set(bundle.support_cases["status"]) <= {"open", "closed"}
    assert set(bundle.support_cases["severity"]) <= {"low", "medium", "high", "critical"}


def test_csv_source_bundle_round_trip(tmp_path):
    source_dir = tmp_path / "generated"
    save_source_bundle(source_dir, n_customers=20, months=12, seed=3)

    loaded = load_csv_source_bundle(source_dir / "raw")
    output_paths = write_source_bundle(loaded, tmp_path / "normalized")

    assert loaded.row_counts["customers"] == 20
    assert len(output_paths) == 5
    assert all(path.is_file() for path in output_paths)
    assert pd.api.types.is_datetime64_any_dtype(loaded.monthly_revenue["month"])
    assert pd.api.types.is_datetime64_any_dtype(loaded.support_cases["opened_at"])


def test_csv_source_bundle_fails_when_required_source_is_missing(tmp_path):
    with pytest.raises(FileNotFoundError, match="customers.csv"):
        load_csv_source_bundle(tmp_path)


def test_csv_source_bundle_rejects_empty_table(tmp_path):
    save_source_bundle(tmp_path, n_customers=10, months=12, seed=5)
    raw = tmp_path / "raw"
    pd.DataFrame(
        columns=[
            "customer_id",
            "month",
            "mrr_contracted",
            "mrr_billed",
            "mrr_collected",
            "payment_status",
        ]
    ).to_csv(raw / "monthly_revenue.csv", index=False)

    with pytest.raises(ValueError, match="source table is empty"):
        load_csv_source_bundle(raw)
