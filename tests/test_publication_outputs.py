"""Tests for the publication PDF / graph-pack module.

The heavy end-to-end checks build a real (small) dataset in a temporary
directory, repoint the module's path constants at it, and exercise
``load_metrics`` and ``build_report`` without touching the tracked artifacts.
"""

import pandas as pd
import pytest

import src.publication_outputs as po

_PATCHED = ("RAW", "PROC", "OUT_REPORTS", "GRAPHS", "DOCS")


@pytest.fixture
def report_env(processed_dataset, tmp_path):
    """Repoint the module's path constants at the shared dataset and temp dirs."""
    reports = processed_dataset.reports
    graphs = tmp_path / "graphs"
    docs = tmp_path / "docs"
    for path in (graphs, docs):
        path.mkdir()

    saved = {name: getattr(po, name) for name in _PATCHED}
    po.RAW = processed_dataset.raw
    po.PROC = processed_dataset.proc
    po.OUT_REPORTS = reports
    po.GRAPHS = graphs
    po.DOCS = docs
    try:
        yield tmp_path
    finally:
        for name, value in saved.items():
            setattr(po, name, value)


def test_money_scales_thresholds():
    assert po.money(2_500_000) == "$2.5 million"
    assert po.money(7_400) == "$7k"
    assert po.money(640) == "$640"
    assert po.money(1234567, exact=True) == "$1,234,567"


def test_pct_and_pp_formatting():
    assert po.pct(21.74) == "21.7%"
    assert po.pct(50, decimals=0) == "50%"
    assert po.pp(3.2) == "+3.2 pp"
    assert po.pp(-1.5) == "-1.5 pp"


def test_editorial_theme_matches_reference_blue_system():
    assert po.COVER_BLUE.hexval().lower() == "0x112d7e"
    assert po.SIGNAL_BLUE.hexval().lower() == "0x1d48e8"
    assert po.PALE_BLUE.hexval().lower() == "0xe6f8fe"
    assert po.INK.hexval().lower() == "0x111111"
    assert po.ROW.hexval().lower() == "0xf2f2f2"


def test_load_metrics_invariants(report_env):
    m = po.load_metrics()

    # Leakage decomposes exactly into discount + collection leakage.
    assert m.total_leakage == pytest.approx(m.discount_leakage + m.collection_leakage)
    assert m.total_contracted >= m.total_billed >= m.total_collected
    assert m.total_arr == pytest.approx(m.scorecard["annual_contract_value"].sum())
    assert m.total_arr < m.customers["annual_contract_value"].sum()
    assert 0 < m.collection_rate <= 100
    assert m.high_critical >= 0

    segment_region = m.scorecard.groupby(["segment", "region"]).agg(
        arr=("annual_contract_value", "sum"),
        at_risk=("revenue_at_risk", "sum"),
    )
    segment_region["rate"] = segment_region["at_risk"] / segment_region["arr"] * 100
    assert m.hotspot_at_risk == pytest.approx(segment_region["at_risk"].max())
    assert m.high_rate == pytest.approx(segment_region["rate"].max())

    # Risk-driver shares are a partition of 100%.
    shares = m.payment_driver_share + m.deterioration_driver_share + m.churn_driver_share + m.discount_driver_share
    assert shares == pytest.approx(100.0)


def test_monthly_metrics_columns(report_env):
    revenue = pd.read_csv(po.RAW / "monthly_revenue.csv", parse_dates=["month"])
    monthly = po.monthly_metrics(revenue)

    for col in ("collection_rate", "discount_leakage", "collection_gap", "total_leakage_rate"):
        assert col in monthly.columns
    assert len(monthly) == revenue["month"].nunique()
    assert (monthly["collection_rate"] <= 100).all()


def test_build_report_is_deterministic(report_env):
    first = po.build_report(output_path=report_env / "a.pdf", copy_to_docs=False)
    second = po.build_report(output_path=report_env / "b.pdf", copy_to_docs=False)

    assert first.exists() and second.exists()
    assert first.stat().st_size > 10_000  # a real multi-page PDF
    assert first.read_bytes()[:5] == b"%PDF-"
    # Seeded data + invariant canvas => byte-identical output.
    assert first.read_bytes() == second.read_bytes()
    # copy_to_docs=False must not write into the docs directory.
    assert not any(po.DOCS.iterdir())


def test_build_report_keeps_one_final_report_by_default(report_env):
    output = po.build_report(output_path=report_env / "only.pdf")

    assert output.exists()
    assert not any(po.DOCS.iterdir())


def test_build_report_copies_to_docs(report_env):
    po.build_report(output_path=report_env / "c.pdf", copy_to_docs=True)
    assert (po.DOCS / po.PDF_NAME).exists()
