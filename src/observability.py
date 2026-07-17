"""Deterministic data-freshness, volume, and operational observability checks."""

from dataclasses import dataclass

import pandas as pd

from src.source_adapters import SourceBundle


@dataclass(frozen=True)
class FreshnessSla:
    asset: str
    timestamp_column: str
    max_lag_days: int


DEFAULT_FRESHNESS_SLAS = (
    FreshnessSla("monthly_revenue", "month", 40),
    FreshnessSla("product_usage", "month", 40),
    FreshnessSla("crm_activities", "month", 40),
    FreshnessSla("support_cases", "opened_at", 45),
)


class ObservabilityError(RuntimeError):
    pass


def default_as_of_date(monthly_revenue: pd.DataFrame) -> pd.Timestamp:
    latest_month = pd.to_datetime(monthly_revenue["month"]).max()
    return (latest_month + pd.offsets.MonthEnd(0) + pd.Timedelta(days=5)).normalize()


def _result(check: str, passed: bool, detail: str, asset: str) -> dict:
    return {
        "check": check,
        "asset": asset,
        "status": "PASS" if passed else "FAIL",
        "detail": detail,
    }


def _asset_frames(bundle: SourceBundle) -> dict[str, pd.DataFrame]:
    return {
        "customers": bundle.customers,
        "monthly_revenue": bundle.monthly_revenue,
        "product_usage": bundle.product_usage,
        "crm_activities": bundle.crm_activities,
        "support_cases": bundle.support_cases,
    }


def run_observability_checks(
    bundle: SourceBundle,
    as_of_date: str | pd.Timestamp | None = None,
    freshness_slas: tuple[FreshnessSla, ...] = DEFAULT_FRESHNESS_SLAS,
) -> list[dict]:
    """Evaluate freshness SLAs, row availability, monthly volume drift, and owner coverage."""
    as_of = (
        pd.Timestamp(as_of_date).normalize() if as_of_date is not None else default_as_of_date(bundle.monthly_revenue)
    )
    frames = _asset_frames(bundle)
    results = []

    for asset, dataframe in frames.items():
        results.append(
            _result(
                "Asset is non-empty",
                not dataframe.empty,
                f"{len(dataframe):,} rows",
                asset,
            )
        )

    for sla in freshness_slas:
        frame = frames[sla.asset]
        timestamps = pd.to_datetime(frame[sla.timestamp_column], errors="coerce")
        latest = timestamps.max()
        lag_days = (as_of - latest.normalize()).days if pd.notna(latest) else None
        passed = lag_days is not None and 0 <= lag_days <= sla.max_lag_days
        results.append(
            _result(
                "Freshness SLA",
                passed,
                f"latest={latest:%Y-%m-%d}; lag={lag_days} days; SLA≤{sla.max_lag_days} days"
                if pd.notna(latest)
                else "no valid timestamps",
                sla.asset,
            )
        )

    for asset in ("monthly_revenue", "product_usage", "crm_activities"):
        frame = frames[asset].copy()
        frame["month"] = pd.to_datetime(frame["month"], errors="coerce")
        monthly_rows = frame.groupby("month").size().sort_index()
        latest_rows = int(monthly_rows.iloc[-1])
        baseline = float(monthly_rows.iloc[-7:-1].median()) if len(monthly_rows) > 1 else latest_rows
        ratio = latest_rows / baseline if baseline else 0.0
        results.append(
            _result(
                "Latest volume within baseline band",
                0.70 <= ratio <= 1.30,
                f"latest={latest_rows:,}; prior-six median={baseline:,.0f}; ratio={ratio:.2f}",
                asset,
            )
        )

    latest_month = pd.to_datetime(bundle.monthly_revenue["month"]).max()
    active_ids = set(
        bundle.monthly_revenue.loc[
            pd.to_datetime(bundle.monthly_revenue["month"]).eq(latest_month),
            "customer_id",
        ]
    )
    latest_crm = bundle.crm_activities.loc[pd.to_datetime(bundle.crm_activities["month"]).eq(latest_month)]
    owned_ids = set(latest_crm.loc[latest_crm["csm_owner"].notna(), "customer_id"])
    missing_owners = active_ids - owned_ids
    results.append(
        _result(
            "Active account owner coverage",
            not missing_owners,
            f"{len(missing_owners)} active accounts without a current CSM owner",
            "crm_activities",
        )
    )

    invalid_support_lifecycle = (
        bundle.support_cases["status"].eq("closed")
        & pd.to_datetime(bundle.support_cases["closed_at"], errors="coerce").isna()
    ).sum()
    results.append(
        _result(
            "Closed support cases have closure timestamps",
            invalid_support_lifecycle == 0,
            f"{int(invalid_support_lifecycle)} invalid rows",
            "support_cases",
        )
    )
    return results


def observability_summary(results: list[dict], as_of_date: str | pd.Timestamp) -> dict:
    return {
        "schema_version": 1,
        "as_of_date": pd.Timestamp(as_of_date).strftime("%Y-%m-%d"),
        "checks": len(results),
        "passed": sum(result["status"] == "PASS" for result in results),
        "failed": sum(result["status"] == "FAIL" for result in results),
        "assets": sorted({result["asset"] for result in results}),
        "results": results,
    }


def raise_for_observability_failures(results: list[dict]) -> None:
    failures = [result for result in results if result["status"] == "FAIL"]
    if failures:
        details = "; ".join(f"{failure['asset']}: {failure['check']}" for failure in failures)
        raise ObservabilityError(f"Observability gate failed: {details}")
