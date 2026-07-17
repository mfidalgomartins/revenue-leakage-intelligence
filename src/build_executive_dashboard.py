"""Prepare analytical data for the existing executive-dashboard template."""

from pathlib import Path

import pandas as pd

from src.dashboard_template import render
from src.model_config import RISK_TIER_LABELS

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
OUT = ROOT / "dashboard"


def _safe_ratio(numerator: float, denominator: float, scale: float = 1.0) -> float:
    return numerator / denominator * scale if denominator else 0.0


def load_and_prepare() -> dict:
    """Load validated tables and build the dashboard's serializable data contract."""
    monthly = pd.read_csv(RAW / "monthly_revenue.csv", parse_dates=["month"])
    risk = pd.read_csv(PROC / "risk_scorecard.csv")

    total_contracted = float(monthly["mrr_contracted"].sum())
    total_billed = float(monthly["mrr_billed"].sum())
    total_collected = float(monthly["mrr_collected"].sum())
    total_leakage = total_contracted - total_collected
    total_arr = float(risk["annual_contract_value"].sum())
    total_at_risk = float(risk["revenue_at_risk"].sum())

    monthly_agg = (
        monthly.groupby("month")
        .agg(
            contracted=("mrr_contracted", "sum"),
            billed=("mrr_billed", "sum"),
            collected=("mrr_collected", "sum"),
            avg_engagement=("engagement_score", "mean"),
            failed=("payment_status", lambda values: values.eq("failed").sum()),
        )
        .sort_index()
    )
    first_six = monthly_agg.head(6)
    last_six = monthly_agg.tail(6)
    first_leakage_rate = ((first_six["contracted"] - first_six["collected"]) / first_six["contracted"] * 100).mean()
    last_leakage_rate = ((last_six["contracted"] - last_six["collected"]) / last_six["contracted"] * 100).mean()
    first_collection_rate = (first_six["collected"] / first_six["billed"] * 100).mean()
    last_collection_rate = (last_six["collected"] / last_six["billed"] * 100).mean()

    data = {
        "kpis": {
            "total_leakage": round(total_leakage),
            "leakage_rate": round(_safe_ratio(total_leakage, total_contracted, 100), 1),
            "leakage_trend": round(last_leakage_rate - first_leakage_rate, 1),
            "total_at_risk": round(total_at_risk),
            "at_risk_pct": round(_safe_ratio(total_at_risk, total_arr, 100), 1),
            "high_risk_count": int(risk["risk_tier"].isin(["High", "Critical"]).sum()),
            "avg_collection": round(_safe_ratio(total_collected, total_billed, 100), 1),
            "coll_trend": round(last_collection_rate - first_collection_rate, 1),
            "total_customers": int(len(risk)),
            "total_arr": round(total_arr),
        }
    }

    data["monthly_trend"] = [
        {
            "month": month.strftime("%Y-%m"),
            "contracted": round(row["contracted"]),
            "billed": round(row["billed"]),
            "collected": round(row["collected"]),
            "leakage": round(row["contracted"] - row["collected"]),
        }
        for month, row in monthly_agg.iterrows()
    ]

    segment_month = (
        monthly.groupby(["month", "segment"])
        .agg(
            contracted=("mrr_contracted", "sum"),
            collected=("mrr_collected", "sum"),
        )
        .reset_index()
    )
    segment_month["gap"] = segment_month["contracted"] - segment_month["collected"]
    data["segment_leakage_trend"] = {
        segment: {
            "months": subset["month"].dt.strftime("%Y-%m").tolist(),
            "gaps": subset["gap"].round().tolist(),
        }
        for segment in sorted(segment_month["segment"].unique())
        for subset in [segment_month.loc[segment_month["segment"].eq(segment)].sort_values("month")]
    }

    data["risk_drivers"] = []
    for segment in sorted(risk["segment"].unique()):
        segment_risk = risk.loc[risk["segment"].eq(segment)]
        data["risk_drivers"].append(
            {
                "segment": segment,
                "churn": round(segment_risk["risk_score_churn"].mean(), 1),
                "deterioration": round(segment_risk["risk_score_deterioration"].mean(), 1),
                "discount": round(segment_risk["risk_score_discount"].mean(), 1),
                "payment": round(segment_risk["risk_score_payment"].mean(), 1),
            }
        )

    data["tier_breakdown"] = []
    for tier in reversed(RISK_TIER_LABELS):
        tier_risk = risk.loc[risk["risk_tier"].eq(tier)]
        if tier_risk.empty:
            continue
        data["tier_breakdown"].append(
            {
                "tier": tier,
                "count": int(len(tier_risk)),
                "total_arr": round(tier_risk["annual_contract_value"].sum()),
                "total_risk": round(tier_risk["revenue_at_risk"].sum()),
                "avg_score": round(tier_risk["composite_risk_score"].mean(), 1),
            }
        )

    data["segment_summary"] = []
    for segment in sorted(risk["segment"].unique()):
        segment_risk = risk.loc[risk["segment"].eq(segment)]
        segment_arr = float(segment_risk["annual_contract_value"].sum())
        segment_at_risk = float(segment_risk["revenue_at_risk"].sum())
        risk_share = _safe_ratio(segment_at_risk, total_at_risk, 100)
        arr_share = _safe_ratio(segment_arr, total_arr, 100)
        data["segment_summary"].append(
            {
                "segment": segment,
                "count": int(len(segment_risk)),
                "total_arr": round(segment_arr),
                "total_risk": round(segment_at_risk),
                "avg_score": round(segment_risk["composite_risk_score"].mean(), 1),
                "risk_intensity": round(_safe_ratio(risk_share, arr_share), 2),
            }
        )

    accounts = []
    for _, row in risk.nlargest(100, "composite_risk_score").iterrows():
        accounts.append(
            {
                "id": row["customer_id"],
                "company": row["company_name"],
                "segment": row["segment"],
                "region": row["region"],
                "industry": row["industry"],
                "acv": int(row["annual_contract_value"]),
                "score": round(row["composite_risk_score"], 1),
                "tier": row["risk_tier"],
                "at_risk": round(row["revenue_at_risk"]),
                "churn": round(row["risk_score_churn"], 1),
                "deterioration": round(row["risk_score_deterioration"], 1),
                "discount": round(row["risk_score_discount"], 1),
                "payment": round(row["risk_score_payment"], 1),
                "engagement": round(row["avg_engagement"], 1) if pd.notna(row["avg_engagement"]) else 0,
                "collection": round(row["collection_rate"], 1) if pd.notna(row["collection_rate"]) else 0,
            }
        )
    data["accounts"] = accounts
    data["filters"] = {
        "segments": sorted(risk["segment"].unique().tolist()),
        "regions": sorted(risk["region"].unique().tolist()),
        "tiers": list(reversed(RISK_TIER_LABELS)),
    }
    data["meta"] = {
        "as_of": monthly["month"].max().strftime("%Y-%m"),
        "period_start": monthly["month"].min().strftime("%Y-%m"),
        "period_end": monthly["month"].max().strftime("%Y-%m"),
        "total_months": int(monthly["month"].nunique()),
    }
    return data


def main() -> Path:
    data = load_and_prepare()
    output_path = OUT / "executive_dashboard.html"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render(data), encoding="utf-8")
    print(f"Dashboard written to {output_path} ({len(data['accounts'])} prioritized accounts)")
    return output_path


if __name__ == "__main__":
    main()
