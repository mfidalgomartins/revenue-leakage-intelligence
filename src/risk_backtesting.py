"""Point-in-time risk snapshots, out-of-time backtesting, and loss calibration."""

from dataclasses import dataclass
from numbers import Real

import numpy as np
import pandas as pd

from src.contracts import require_columns, require_positive_int, require_unique_key
from src.leakage_analyzer import (
    analyze_discounts,
    analyze_payments,
    build_leakage_scorecard,
    detect_deterioration,
    detect_silent_churn,
)
from src.model_config import RISK_TIER_LABELS


@dataclass(frozen=True)
class CalibrationOutput:
    model: dict
    backtest: pd.DataFrame


def _customer_master_as_of(
    customers: pd.DataFrame,
    revenue_as_of: pd.DataFrame,
    snapshot_month: pd.Timestamp,
) -> pd.DataFrame:
    active_revenue = revenue_as_of.loc[
        revenue_as_of["month"].eq(snapshot_month),
        ["customer_id", "mrr_contracted"],
    ]
    active = customers.merge(active_revenue, on="customer_id", how="inner", validate="one_to_one")
    active["annual_contract_value"] = (active["mrr_contracted"] * 12).round(2)
    active["customer_status"] = "active"
    active["is_churned"] = False
    active["churn_date"] = pd.NaT
    return active.drop(columns="mrr_contracted")


def build_risk_snapshots(
    customers: pd.DataFrame,
    revenue: pd.DataFrame,
    min_history_months: int = 6,
    outcome_horizon_months: int = 3,
) -> pd.DataFrame:
    """Build point-in-time scores and future value-loss outcomes without feature look-ahead."""
    require_columns(
        customers,
        ["customer_id", "churn_date", "annual_contract_value"],
        "build_risk_snapshots.customers",
    )
    require_columns(
        revenue,
        [
            "customer_id",
            "month",
            "engagement_score",
            "mrr_contracted",
            "mrr_billed",
            "mrr_collected",
            "discount_pct",
            "payment_status",
            "days_to_pay",
        ],
        "build_risk_snapshots.revenue",
    )
    require_unique_key(customers, ["customer_id"], "build_risk_snapshots.customers")
    require_positive_int(min_history_months, "min_history_months")
    require_positive_int(outcome_horizon_months, "outcome_horizon_months")

    events = revenue.copy()
    events["month"] = pd.to_datetime(events["month"])
    event_months = pd.DatetimeIndex(sorted(events["month"].unique()))
    if len(event_months) < min_history_months:
        raise ValueError("build_risk_snapshots: insufficient history for the requested minimum.")

    snapshots = []
    observation_end = event_months.max()
    for snapshot_month in event_months[min_history_months - 1 :]:
        revenue_as_of = events.loc[events["month"].le(snapshot_month)].copy()
        master_as_of = _customer_master_as_of(customers, revenue_as_of, snapshot_month)
        if master_as_of.empty:
            continue

        churn = detect_silent_churn(revenue_as_of)
        deterioration = detect_deterioration(revenue_as_of)
        discounts, _ = analyze_discounts(revenue_as_of)
        payments, _ = analyze_payments(revenue_as_of)
        scorecard = build_leakage_scorecard(churn, deterioration, discounts, payments, master_as_of)
        scorecard.insert(0, "snapshot_month", snapshot_month)

        outcome_end = snapshot_month + pd.DateOffset(months=outcome_horizon_months)
        outcome_observed = outcome_end <= observation_end
        if outcome_observed:
            future = events.loc[events["month"].gt(snapshot_month) & events["month"].le(outcome_end)]
            future_collected = future.groupby("customer_id")["mrr_collected"].sum()
            scorecard["future_collected"] = scorecard["customer_id"].map(future_collected).fillna(0)
            baseline_value = scorecard["annual_contract_value"] * outcome_horizon_months / 12
            scorecard["realized_value_loss"] = (baseline_value - scorecard["future_collected"]).clip(lower=0).round(2)
            scorecard["realized_loss_rate"] = (
                (scorecard["realized_value_loss"] / baseline_value.clip(lower=0.01)).clip(0, 1).round(6)
            )
            churn_dates = pd.to_datetime(scorecard["customer_id"].map(customers.set_index("customer_id")["churn_date"]))
            scorecard["churn_within_horizon"] = churn_dates.gt(snapshot_month) & churn_dates.le(outcome_end)
        else:
            scorecard["future_collected"] = np.nan
            scorecard["realized_value_loss"] = np.nan
            scorecard["realized_loss_rate"] = np.nan
            scorecard["churn_within_horizon"] = pd.NA
        scorecard["outcome_observed"] = outcome_observed
        scorecard["outcome_horizon_months"] = outcome_horizon_months
        snapshots.append(scorecard)

    if not snapshots:
        raise ValueError("build_risk_snapshots: no eligible snapshots were produced.")
    return pd.concat(snapshots, ignore_index=True)


def _fit_isotonic_bins(
    scores: pd.Series,
    outcomes: pd.Series,
    n_bins: int,
) -> list[dict]:
    bins = pd.qcut(scores, q=min(n_bins, scores.nunique()), duplicates="drop")
    grouped = (
        pd.DataFrame({"score": scores, "outcome": outcomes, "bin": bins})
        .groupby("bin", observed=True)
        .agg(
            score_min=("score", "min"),
            score_max=("score", "max"),
            outcome_rate=("outcome", "mean"),
            rows=("outcome", "size"),
        )
        .reset_index(drop=True)
    )
    blocks = [
        {
            "score_min": float(row.score_min),
            "score_max": float(row.score_max),
            "rows": int(row.rows),
            "weighted_outcome": float(row.outcome_rate * row.rows),
        }
        for row in grouped.itertuples(index=False)
    ]
    index = 0
    while index < len(blocks) - 1:
        current_rate = blocks[index]["weighted_outcome"] / blocks[index]["rows"]
        next_rate = blocks[index + 1]["weighted_outcome"] / blocks[index + 1]["rows"]
        if current_rate <= next_rate:
            index += 1
            continue
        blocks[index] = {
            "score_min": blocks[index]["score_min"],
            "score_max": blocks[index + 1]["score_max"],
            "rows": blocks[index]["rows"] + blocks[index + 1]["rows"],
            "weighted_outcome": blocks[index]["weighted_outcome"] + blocks[index + 1]["weighted_outcome"],
        }
        del blocks[index + 1]
        index = max(0, index - 1)

    return [
        {
            "score_min": round(block["score_min"], 4),
            "score_max": round(block["score_max"], 4),
            "expected_loss_rate": round(block["weighted_outcome"] / block["rows"], 6),
            "rows": block["rows"],
        }
        for block in blocks
    ]


def _predict_loss_rate(scores: pd.Series, calibration_bins: list[dict]) -> np.ndarray:
    upper_bounds = np.array([block["score_max"] for block in calibration_bins], dtype=float)
    rates = np.array([block["expected_loss_rate"] for block in calibration_bins], dtype=float)
    positions = np.searchsorted(upper_bounds, scores.to_numpy(dtype=float), side="left")
    return rates[np.clip(positions, 0, len(rates) - 1)]


def _roc_auc(labels: pd.Series, scores: pd.Series) -> float | None:
    labels = labels.astype(bool)
    positives = int(labels.sum())
    negatives = int((~labels).sum())
    if positives == 0 or negatives == 0:
        return None
    ranks = scores.rank(method="average")
    auc = (ranks[labels].sum() - positives * (positives + 1) / 2) / (positives * negatives)
    return round(float(auc), 4)


def _backtest_metrics(frame: pd.DataFrame) -> dict:
    error = frame["predicted_loss_rate"] - frame["realized_loss_rate"]
    deciles = pd.qcut(frame["predicted_loss_rate"].rank(method="first"), 10, labels=False)
    calibration_error = frame.assign(_decile=deciles).groupby("_decile").apply(
        lambda group: abs(group["predicted_loss_rate"].mean() - group["realized_loss_rate"].mean()) * len(group),
        include_groups=False,
    ).sum() / len(frame)
    top_count = max(1, int(np.ceil(len(frame) * 0.10)))
    top = frame.nlargest(top_count, "composite_risk_score")
    base_churn_rate = frame["churn_within_horizon"].astype(bool).mean()
    top_churn_rate = top["churn_within_horizon"].astype(bool).mean()
    total_loss = frame["realized_value_loss"].sum()
    return {
        "rows": len(frame),
        "snapshot_months": int(frame["snapshot_month"].nunique()),
        "actual_loss_rate": round(float(frame["realized_loss_rate"].mean()), 6),
        "predicted_loss_rate": round(float(frame["predicted_loss_rate"].mean()), 6),
        "mae": round(float(error.abs().mean()), 6),
        "rmse": round(float(np.sqrt(np.mean(error**2))), 6),
        "weighted_calibration_error": round(float(calibration_error), 6),
        "rank_correlation": round(
            float(frame["composite_risk_score"].corr(frame["realized_loss_rate"], method="spearman")),
            4,
        ),
        "churn_roc_auc": _roc_auc(frame["churn_within_horizon"], frame["composite_risk_score"]),
        "top_decile_churn_lift": round(float(top_churn_rate / base_churn_rate), 2) if base_churn_rate else None,
        "top_decile_loss_capture": round(float(top["realized_value_loss"].sum() / total_loss), 4)
        if total_loss
        else 0.0,
    }


def fit_loss_calibration(
    snapshots: pd.DataFrame,
    train_fraction: float = 0.70,
    n_bins: int = 10,
) -> CalibrationOutput:
    """Fit monotonic loss-rate calibration on early snapshots and test on later months."""
    require_columns(
        snapshots,
        [
            "snapshot_month",
            "customer_id",
            "composite_risk_score",
            "annual_contract_value",
            "realized_loss_rate",
            "realized_value_loss",
            "churn_within_horizon",
            "outcome_observed",
            "outcome_horizon_months",
        ],
        "fit_loss_calibration.snapshots",
    )
    if isinstance(train_fraction, bool) or not isinstance(train_fraction, Real) or not 0.5 <= train_fraction < 0.9:
        raise ValueError("train_fraction must be between 0.50 and 0.90.")
    require_positive_int(n_bins, "n_bins")

    labeled = snapshots.loc[snapshots["outcome_observed"].astype(bool)].copy()
    labeled["snapshot_month"] = pd.to_datetime(labeled["snapshot_month"])
    months = pd.DatetimeIndex(sorted(labeled["snapshot_month"].unique()))
    if len(months) < 4:
        raise ValueError("fit_loss_calibration: at least four labeled snapshot months are required.")
    train_month_count = min(len(months) - 1, max(2, int(np.floor(len(months) * train_fraction))))
    train_months = months[:train_month_count]
    test_months = months[train_month_count:]
    train = labeled.loc[labeled["snapshot_month"].isin(train_months)].copy()

    calibration_bins = _fit_isotonic_bins(
        train["composite_risk_score"],
        train["realized_loss_rate"],
        n_bins,
    )
    labeled["split"] = np.where(labeled["snapshot_month"].isin(train_months), "train", "out_of_time")
    labeled["predicted_loss_rate"] = _predict_loss_rate(labeled["composite_risk_score"], calibration_bins)
    labeled["predicted_loss_value"] = (
        labeled["annual_contract_value"] * labeled["outcome_horizon_months"] / 12 * labeled["predicted_loss_rate"]
    ).round(2)

    tier_thresholds = [
        round(float(train["composite_risk_score"].quantile(quantile)), 1) for quantile in (0.50, 0.75, 0.90)
    ]
    if len(set(tier_thresholds)) != len(tier_thresholds):
        tier_thresholds = [
            round(float(value), 1) for value in np.quantile(train["composite_risk_score"], [0.45, 0.70, 0.90])
        ]
    if not tier_thresholds[0] < tier_thresholds[1] < tier_thresholds[2]:
        raise ValueError("fit_loss_calibration: unable to derive distinct empirical tier thresholds.")

    model = {
        "schema_version": 1,
        "method": "out_of_time_isotonic_loss_rate",
        "target": "baseline_quarter_value_minus_future_collections",
        "outcome_horizon_months": int(labeled["outcome_horizon_months"].iloc[0]),
        "train_start": train_months.min().strftime("%Y-%m-%d"),
        "train_end": train_months.max().strftime("%Y-%m-%d"),
        "out_of_time_start": test_months.min().strftime("%Y-%m-%d"),
        "out_of_time_end": test_months.max().strftime("%Y-%m-%d"),
        "calibration_bins": calibration_bins,
        "tier_thresholds": dict(zip(RISK_TIER_LABELS[1:], tier_thresholds, strict=True)),
        "train_metrics": _backtest_metrics(labeled.loc[labeled["split"].eq("train")]),
        "out_of_time_metrics": _backtest_metrics(labeled.loc[labeled["split"].eq("out_of_time")]),
    }
    return CalibrationOutput(model=model, backtest=labeled)


def apply_loss_calibration(scorecard: pd.DataFrame, model: dict) -> pd.DataFrame:
    """Add challenger loss estimates and empirical tiers without replacing the champion tier."""
    require_columns(
        scorecard,
        ["composite_risk_score", "annual_contract_value"],
        "apply_loss_calibration.scorecard",
    )
    calibration_bins = model.get("calibration_bins")
    thresholds = model.get("tier_thresholds")
    if not calibration_bins or set(thresholds or {}) != {"Medium", "High", "Critical"}:
        raise ValueError("apply_loss_calibration.model: invalid calibration contract.")

    calibrated = scorecard.copy()
    calibrated["calibrated_loss_rate"] = _predict_loss_rate(calibrated["composite_risk_score"], calibration_bins).round(
        6
    )
    horizon = int(model["outcome_horizon_months"])
    calibrated[f"expected_loss_{horizon}m"] = (
        calibrated["annual_contract_value"] * horizon / 12 * calibrated["calibrated_loss_rate"]
    ).round(2)
    threshold_values = [thresholds["Medium"], thresholds["High"], thresholds["Critical"]]
    calibrated["calibrated_risk_tier"] = pd.cut(
        calibrated["composite_risk_score"],
        bins=[-np.inf, *threshold_values, np.inf],
        labels=RISK_TIER_LABELS,
    )
    return calibrated.sort_values("composite_risk_score", ascending=False)


def assess_score_drift(scorecard: pd.DataFrame, backtest: pd.DataFrame) -> dict:
    """Compare current score distribution with the calibration training population using PSI."""
    require_columns(scorecard, ["composite_risk_score"], "assess_score_drift.scorecard")
    require_columns(
        backtest,
        ["composite_risk_score", "split"],
        "assess_score_drift.backtest",
    )
    reference = backtest.loc[backtest["split"].eq("train"), "composite_risk_score"]
    current = scorecard["composite_risk_score"]
    if reference.empty or current.empty:
        raise ValueError("assess_score_drift requires non-empty reference and current populations.")

    internal_edges = np.unique(reference.quantile(np.linspace(0.1, 0.9, 9)).to_numpy(dtype=float))
    edges = np.concatenate(([-np.inf], internal_edges, [np.inf]))
    reference_distribution = pd.cut(reference, edges).value_counts(normalize=True, sort=False)
    current_distribution = pd.cut(current, edges).value_counts(normalize=True, sort=False)
    epsilon = 1e-6
    reference_values = reference_distribution.to_numpy().clip(min=epsilon)
    current_values = current_distribution.to_numpy().clip(min=epsilon)
    psi = float(((current_values - reference_values) * np.log(current_values / reference_values)).sum())
    if psi < 0.10:
        status = "stable"
    elif psi < 0.25:
        status = "monitor"
    else:
        status = "review_required"
    return {
        "population_stability_index": round(psi, 4),
        "status": status,
        "reference_rows": len(reference),
        "current_rows": len(current),
        "reference_mean_score": round(float(reference.mean()), 4),
        "current_mean_score": round(float(current.mean()), 4),
    }
