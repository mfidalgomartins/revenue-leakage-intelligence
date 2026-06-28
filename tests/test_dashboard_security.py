import json

import numpy as np
import pandas as pd

import src.build_executive_dashboard as dashboard
from scripts.redesign_dashboard import serialize_js_payload
from src.build_executive_dashboard import NpEncoder, _safe_json_for_script


def test_np_encoder_serializes_numpy_scalars_and_arrays():
    payload = {"i": np.int64(3), "f": np.float64(1.5), "a": np.array([1, 2])}

    decoded = json.loads(json.dumps(payload, cls=NpEncoder))

    assert decoded == {"i": 3, "f": 1.5, "a": [1, 2]}


def test_main_writes_dashboard_via_publication_template(processed_dataset, tmp_path, monkeypatch):
    out = tmp_path / "dashboard"
    monkeypatch.setattr(dashboard, "RAW", processed_dataset.raw)
    monkeypatch.setattr(dashboard, "PROC", processed_dataset.proc)
    monkeypatch.setattr(dashboard, "OUT", out)

    dashboard.main()

    html = (out / "executive_dashboard.html").read_text(encoding="utf-8")
    assert "Revenue Leakage Intelligence" in html
    assert len(html) > 10_000


def test_dashboard_payload_escapes_script_closing_tags():
    payload = {"accounts": [{"company": "</script><script>alert(1)</script>"}]}

    encoded = serialize_js_payload(payload)

    assert "</script>" not in encoded.lower()
    assert json.loads(encoded)["accounts"][0]["company"].startswith("</script>")


def test_legacy_dashboard_payload_escapes_script_closing_tags():
    payload = {"company": "</script>"}

    encoded = _safe_json_for_script(payload)

    assert "</script>" not in encoded.lower()
    assert json.loads(encoded)["company"] == "</script>"


def test_load_and_prepare_and_build_html_from_fixture_csvs(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    proc = tmp_path / "processed"
    raw.mkdir()
    proc.mkdir()

    pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "company_name": ["Alpha", "Beta"],
            "segment": ["SMB", "Enterprise"],
            "industry": ["Tech", "Finance"],
            "region": ["Europe", "North America"],
            "onboard_date": ["2024-01-01", "2024-01-02"],
            "annual_contract_value": [12000, 24000],
            "sales_rep": ["REP-001", "REP-002"],
            "is_churned": [False, False],
        }
    ).to_csv(raw / "customers.csv", index=False)
    pd.DataFrame(
        {
            "customer_id": ["C1", "C2", "C1", "C2"],
            "month": ["2025-01-01", "2025-01-01", "2025-02-01", "2025-02-01"],
            "segment": ["SMB", "Enterprise", "SMB", "Enterprise"],
            "region": ["Europe", "North America", "Europe", "North America"],
            "industry": ["Tech", "Finance", "Tech", "Finance"],
            "sales_rep": ["REP-001", "REP-002", "REP-001", "REP-002"],
            "mrr_contracted": [1000, 2000, 1000, 2000],
            "discount_pct": [0, 10, 5, 0],
            "mrr_billed": [1000, 1800, 950, 2000],
            "mrr_collected": [950, 1700, 900, 2000],
            "payment_status": ["paid", "partial", "paid_late", "paid"],
            "days_to_pay": [10, 25, 15, 8],
            "engagement_score": [60, 75, 55, 76],
            "leakage_pattern": ["stable", "stable", "gradual_decline", "stable"],
        }
    ).to_csv(raw / "monthly_revenue.csv", index=False)
    pd.DataFrame(
        {
            "customer_id": ["C1", "C2"],
            "company_name": ["Alpha", "Beta"],
            "segment": ["SMB", "Enterprise"],
            "region": ["Europe", "North America"],
            "industry": ["Tech", "Finance"],
            "annual_contract_value": [12000, 24000],
            "sales_rep": ["REP-001", "REP-002"],
            "risk_score_churn": [20, 5],
            "risk_score_deterioration": [10, 0],
            "risk_score_discount": [15, 20],
            "risk_score_payment": [25, 10],
            "composite_risk_score": [17.8, 8.0],
            "risk_tier": ["Low", "Low"],
            "revenue_at_risk": [2136, 1920],
            "avg_engagement": [57.5, 75.5],
            "engagement_slope": [-5, 1],
            "mrr_change_pct": [-5, 0],
            "avg_discount": [2.5, 5],
            "collection_rate": [94.9, 97.4],
            "total_gap": [100, 100],
        }
    ).to_csv(proc / "risk_scorecard.csv", index=False)

    monkeypatch.setattr(dashboard, "RAW", raw)
    monkeypatch.setattr(dashboard, "PROC", proc)

    data = dashboard.load_and_prepare()
    html = dashboard.build_html(data)

    assert data["kpis"]["total_customers"] == 2
    assert "const D =" in html
    assert "Revenue Leakage Intelligence" in html
