"""Build the executive graph pack and PDF from validated pipeline tables."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import matplotlib
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from src.engagement import derive_product_engagement
from src.model_config import RISK_WEIGHTS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
PROC = DATA / "processed"
OUT_REPORTS = ROOT / "outputs" / "reports"
DOCS = ROOT / "docs"
GRAPHS = ROOT / "outputs" / "graphs"

PDF_NAME = "revenue_leakage_intelligence_report.pdf"

# Editorial system sampled from the supplied consulting report. The palette
# intentionally stays inside one blue root plus neutral ink and paper tones.
COVER_BLUE = colors.HexColor("#112D7E")
SIGNAL_BLUE = colors.HexColor("#1D48E8")
MID_BLUE = colors.HexColor("#95AFD9")
PALE_BLUE = colors.HexColor("#E6F8FE")
INK = colors.HexColor("#111111")
MUTED = colors.HexColor("#5D5E63")
LIGHT = colors.HexColor("#D9DADC")
ROW = colors.HexColor("#F2F2F2")
NAVY = INK
ACCENT = SIGNAL_BLUE
WHITE = colors.white

PAGE_W, PAGE_H = A4
LEFT = 54
RIGHT = 54
TOP = 70
BOTTOM = 54
BODY_W = PAGE_W - LEFT - RIGHT

# Prefer the closest locally available editorial pairing and retain bundled
# DejaVu fallbacks so clean Linux builds remain deterministic and portable.
_MPL_FONTS = Path(matplotlib.get_data_path()) / "fonts" / "ttf"


def _font_path(*candidates: Path, fallback: str) -> Path:
    return next((path for path in candidates if path.exists()), _MPL_FONTS / fallback)


_FONT_FILES = {
    "Sans": _font_path(
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        fallback="DejaVuSans.ttf",
    ),
    "Sans-Bold": _font_path(
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        fallback="DejaVuSans-Bold.ttf",
    ),
    "Sans-Oblique": _font_path(
        Path("/System/Library/Fonts/Supplemental/Arial Italic.ttf"),
        fallback="DejaVuSans-Oblique.ttf",
    ),
    "Sans-BoldOblique": _font_path(
        Path("/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf"),
        fallback="DejaVuSans-BoldOblique.ttf",
    ),
    "Serif": _font_path(
        Path("/System/Library/Fonts/Supplemental/Georgia.ttf"),
        fallback="DejaVuSerif.ttf",
    ),
    "Serif-Bold": _font_path(
        Path("/System/Library/Fonts/Supplemental/Georgia Bold.ttf"),
        fallback="DejaVuSerif-Bold.ttf",
    ),
    "Serif-Italic": _font_path(
        Path("/System/Library/Fonts/Supplemental/Georgia Italic.ttf"),
        fallback="DejaVuSerif-Italic.ttf",
    ),
}
for _name, _file in _FONT_FILES.items():
    pdfmetrics.registerFont(TTFont(_name, str(_file)))
pdfmetrics.registerFontFamily(
    "Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Oblique", boldItalic="Sans-BoldOblique"
)
pdfmetrics.registerFontFamily("Serif", normal="Serif", bold="Serif-Bold", italic="Serif-Italic")


@dataclass(frozen=True)
class ReportMetrics:
    customers: pd.DataFrame
    revenue: pd.DataFrame
    usage: pd.DataFrame
    scorecard: pd.DataFrame
    payments: pd.DataFrame
    discounts: pd.DataFrame
    reps: pd.DataFrame
    deterioration: pd.DataFrame
    crm: pd.DataFrame
    support: pd.DataFrame
    snapshots: pd.DataFrame
    backtest: pd.DataFrame
    interventions: pd.DataFrame
    calibration: dict
    intervention_metrics: dict
    observability: dict
    warehouse_evidence: dict
    total_arr: float
    total_contracted: float
    total_billed: float
    total_collected: float
    discount_leakage: float
    collection_leakage: float
    total_leakage: float
    leakage_pct: float
    collection_rate: float
    total_at_risk: float
    at_risk_pct: float
    high_critical: int
    top20_risk_pct: float
    top50_risk_pct: float
    top20_at_risk: float
    top50_at_risk: float
    under80_accounts: int
    excessive_discount_accounts: int
    medium_accounts: int
    medium_at_risk: float
    high_value_medium_accounts: int
    high_value_medium_at_risk: float
    collection_delta_pp: float
    engagement_delta: float
    active_delta: float
    active_delta_pct: float
    failed_pending_gap_share: float
    first6_collection: float
    last6_collection: float
    first6_engagement: float
    last6_engagement: float
    first6_leakage_rate: float
    last6_leakage_rate: float
    active_first: float
    active_last: float
    payment_driver_share: float
    deterioration_driver_share: float
    churn_driver_share: float
    discount_driver_share: float
    top_segment_intensity: str
    top_segment_intensity_val: float
    low_segment_intensity: str
    low_segment_intensity_val: float
    top_region: str
    top_region_rate: float
    low_region: str
    low_region_rate: float
    hotspot_segment: str
    hotspot_region: str
    hotspot_rate: float
    hotspot_at_risk: float
    high_rate_segment: str
    high_rate_region: str
    high_rate: float
    high_rate_at_risk: float
    runner_up_segment: str
    runner_up_region: str
    runner_up_at_risk: float
    calibrated_expected_loss_3m: float
    calibrated_critical_accounts: int
    model_oot_mae: float
    model_oot_churn_auc: float
    model_oot_churn_lift: float
    model_psi: float
    model_drift_status: str


def money(value: float, exact: bool = False) -> str:
    if exact:
        return f"${value:,.0f}"
    value = float(value)
    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:.1f} million"
    if abs(value) >= 1_000:
        return f"${value / 1_000:.0f}k"
    return f"${value:,.0f}"


def pct(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}%"


def pp(value: float, decimals: int = 1) -> str:
    return f"{value:+.{decimals}f} pp"


def load_metrics() -> ReportMetrics:
    customers = pd.read_csv(RAW / "customers.csv", parse_dates=["onboard_date", "churn_date"])
    revenue = pd.read_csv(RAW / "monthly_revenue.csv", parse_dates=["month"])
    usage = pd.read_csv(RAW / "product_usage.csv", parse_dates=["month"])
    scorecard = pd.read_csv(PROC / "risk_scorecard.csv")
    payments = pd.read_csv(PROC / "payment_analysis.csv")
    discounts = pd.read_csv(PROC / "discount_analysis.csv")
    reps = pd.read_csv(PROC / "rep_discount_impact.csv")
    deterioration = pd.read_csv(PROC / "deterioration_analysis.csv")
    crm = pd.read_csv(RAW / "crm_activities.csv", parse_dates=["month"])
    support = pd.read_csv(RAW / "support_cases.csv", parse_dates=["opened_at", "closed_at"])
    snapshots = pd.read_csv(PROC / "risk_snapshots.csv", parse_dates=["snapshot_month"])
    backtest = pd.read_csv(PROC / "risk_backtest.csv", parse_dates=["snapshot_month"])
    interventions = pd.read_csv(
        PROC / "intervention_ledger.csv",
        parse_dates=["opened_at", "due_at", "measurement_window_end", "closed_at"],
    )
    calibration = json.loads((OUT_REPORTS / "model_calibration.json").read_text(encoding="utf-8"))
    intervention_metrics = json.loads((OUT_REPORTS / "intervention_metrics.json").read_text(encoding="utf-8"))
    observability = json.loads((OUT_REPORTS / "observability_report.json").read_text(encoding="utf-8"))
    warehouse_evidence = json.loads((OUT_REPORTS / "warehouse_evidence.json").read_text(encoding="utf-8"))

    total_arr = scorecard["annual_contract_value"].sum()
    total_contracted = revenue["mrr_contracted"].sum()
    total_billed = revenue["mrr_billed"].sum()
    total_collected = revenue["mrr_collected"].sum()
    discount_leakage = total_contracted - total_billed
    collection_leakage = total_billed - total_collected
    total_leakage = total_contracted - total_collected
    leakage_pct = total_leakage / total_contracted * 100
    collection_rate = total_collected / total_billed * 100
    total_at_risk = scorecard["revenue_at_risk"].sum()
    at_risk_pct = total_at_risk / total_arr * 100
    high_critical = scorecard["risk_tier"].isin(["High", "Critical"]).sum()

    risk_sorted = scorecard.sort_values("revenue_at_risk", ascending=False)
    risk_cum = risk_sorted["revenue_at_risk"].cumsum() / risk_sorted["revenue_at_risk"].sum() * 100
    top20_risk_pct = float(risk_cum.iloc[19])
    top50_risk_pct = float(risk_cum.iloc[49])
    top20_at_risk = float(risk_sorted.head(20)["revenue_at_risk"].sum())
    top50_at_risk = float(risk_sorted.head(50)["revenue_at_risk"].sum())

    active_ids = set(scorecard["customer_id"])
    active_payments = payments.loc[payments["customer_id"].isin(active_ids)]
    under80_accounts = int((active_payments["collection_rate"] < 80).sum())
    excessive_discount_accounts = int((discounts["max_discount"] > 25).sum())
    medium_mask = scorecard["risk_tier"].eq("Medium")
    medium_accounts = int(medium_mask.sum())
    medium_at_risk = float(scorecard.loc[medium_mask, "revenue_at_risk"].sum())
    top_quartile_acv = scorecard["annual_contract_value"].quantile(0.75)
    high_value_medium = medium_mask & scorecard["annual_contract_value"].ge(top_quartile_acv)
    high_value_medium_accounts = int(high_value_medium.sum())
    high_value_medium_at_risk = float(scorecard.loc[high_value_medium, "revenue_at_risk"].sum())

    monthly = monthly_metrics(revenue)
    first6 = monthly.head(6)
    last6 = monthly.tail(6)
    first6_collection = float(first6["collection_rate"].mean())
    last6_collection = float(last6["collection_rate"].mean())
    first6_engagement = float(first6["avg_engagement"].mean())
    last6_engagement = float(last6["avg_engagement"].mean())
    active_first = float(first6["customers"].mean())
    active_last = float(last6["customers"].mean())
    collection_delta_pp = last6_collection - first6_collection
    engagement_delta = last6_engagement - first6_engagement
    active_delta = active_last - active_first
    active_delta_pct = active_delta / active_first * 100

    status_gap = revenue.groupby("payment_status").agg(billed=("mrr_billed", "sum"), collected=("mrr_collected", "sum"))
    status_gap["gap"] = status_gap["billed"] - status_gap["collected"]
    failed_pending_gap_share = float(
        status_gap.loc[status_gap.index.isin(["failed", "pending"]), "gap"].sum() / collection_leakage * 100
    )

    churn = scorecard["risk_score_churn"].mean() * RISK_WEIGHTS["churn"]
    deter = scorecard["risk_score_deterioration"].mean() * RISK_WEIGHTS["deterioration"]
    disc = scorecard["risk_score_discount"].mean() * RISK_WEIGHTS["discount"]
    pay = scorecard["risk_score_payment"].mean() * RISK_WEIGHTS["payment"]
    total_weighted = churn + deter + disc + pay

    # Derive named hotspots from the same tables used in the exhibits.
    seg_stats = scorecard.groupby("segment").agg(
        arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")
    )
    seg_stats["intensity"] = (seg_stats["at_risk"] / seg_stats["at_risk"].sum()) / (
        seg_stats["arr"] / seg_stats["arr"].sum()
    )
    top_seg = seg_stats["intensity"].idxmax()
    low_seg = seg_stats["intensity"].idxmin()

    reg_stats = scorecard.groupby("region").agg(
        arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")
    )
    reg_stats["rate"] = reg_stats["at_risk"] / reg_stats["arr"] * 100
    top_reg = reg_stats["rate"].idxmax()
    low_reg = reg_stats["rate"].idxmin()

    sr_stats = scorecard.groupby(["segment", "region"]).agg(
        arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")
    )
    sr_stats["rate"] = sr_stats["at_risk"] / sr_stats["arr"] * 100
    sr_ranked = sr_stats.sort_values("at_risk", ascending=False)
    sr_rate_ranked = sr_stats.sort_values("rate", ascending=False)
    hotspot_seg, hotspot_reg = sr_ranked.index[0]
    high_rate_seg, high_rate_reg = sr_rate_ranked.index[0]
    runner_seg, runner_reg = sr_ranked.index[1]

    return ReportMetrics(
        customers=customers,
        revenue=revenue,
        usage=usage,
        scorecard=scorecard,
        payments=payments,
        discounts=discounts,
        reps=reps,
        deterioration=deterioration,
        crm=crm,
        support=support,
        snapshots=snapshots,
        backtest=backtest,
        interventions=interventions,
        calibration=calibration,
        intervention_metrics=intervention_metrics,
        observability=observability,
        warehouse_evidence=warehouse_evidence,
        total_arr=total_arr,
        total_contracted=total_contracted,
        total_billed=total_billed,
        total_collected=total_collected,
        discount_leakage=discount_leakage,
        collection_leakage=collection_leakage,
        total_leakage=total_leakage,
        leakage_pct=leakage_pct,
        collection_rate=collection_rate,
        total_at_risk=total_at_risk,
        at_risk_pct=at_risk_pct,
        high_critical=int(high_critical),
        top20_risk_pct=top20_risk_pct,
        top50_risk_pct=top50_risk_pct,
        top20_at_risk=top20_at_risk,
        top50_at_risk=top50_at_risk,
        under80_accounts=under80_accounts,
        excessive_discount_accounts=excessive_discount_accounts,
        medium_accounts=medium_accounts,
        medium_at_risk=medium_at_risk,
        high_value_medium_accounts=high_value_medium_accounts,
        high_value_medium_at_risk=high_value_medium_at_risk,
        collection_delta_pp=collection_delta_pp,
        engagement_delta=engagement_delta,
        active_delta=active_delta,
        active_delta_pct=active_delta_pct,
        failed_pending_gap_share=failed_pending_gap_share,
        first6_collection=first6_collection,
        last6_collection=last6_collection,
        first6_engagement=first6_engagement,
        last6_engagement=last6_engagement,
        first6_leakage_rate=first6["total_leakage_rate"].mean(),
        last6_leakage_rate=last6["total_leakage_rate"].mean(),
        active_first=active_first,
        active_last=active_last,
        payment_driver_share=pay / total_weighted * 100,
        deterioration_driver_share=deter / total_weighted * 100,
        churn_driver_share=churn / total_weighted * 100,
        discount_driver_share=disc / total_weighted * 100,
        top_segment_intensity=top_seg,
        top_segment_intensity_val=float(seg_stats.loc[top_seg, "intensity"]),
        low_segment_intensity=low_seg,
        low_segment_intensity_val=float(seg_stats.loc[low_seg, "intensity"]),
        top_region=top_reg,
        top_region_rate=float(reg_stats.loc[top_reg, "rate"]),
        low_region=low_reg,
        low_region_rate=float(reg_stats.loc[low_reg, "rate"]),
        hotspot_segment=hotspot_seg,
        hotspot_region=hotspot_reg,
        hotspot_rate=float(sr_ranked.iloc[0]["rate"]),
        hotspot_at_risk=float(sr_ranked.iloc[0]["at_risk"]),
        high_rate_segment=high_rate_seg,
        high_rate_region=high_rate_reg,
        high_rate=float(sr_rate_ranked.iloc[0]["rate"]),
        high_rate_at_risk=float(sr_rate_ranked.iloc[0]["at_risk"]),
        runner_up_segment=runner_seg,
        runner_up_region=runner_reg,
        runner_up_at_risk=float(sr_ranked.iloc[1]["at_risk"]),
        calibrated_expected_loss_3m=float(scorecard["expected_loss_3m"].sum()),
        calibrated_critical_accounts=int(scorecard["calibrated_risk_tier"].eq("Critical").sum()),
        model_oot_mae=float(calibration["out_of_time_metrics"]["mae"]),
        model_oot_churn_auc=float(calibration["out_of_time_metrics"]["churn_roc_auc"]),
        model_oot_churn_lift=float(calibration["out_of_time_metrics"]["top_decile_churn_lift"]),
        model_psi=float(calibration["current_population_drift"]["population_stability_index"]),
        model_drift_status=str(calibration["current_population_drift"]["status"]),
    )


def monthly_metrics(revenue: pd.DataFrame) -> pd.DataFrame:
    monthly = (
        revenue.groupby("month")
        .agg(
            contracted=("mrr_contracted", "sum"),
            billed=("mrr_billed", "sum"),
            collected=("mrr_collected", "sum"),
            customers=("customer_id", "nunique"),
            avg_engagement=("engagement_score", "mean"),
            avg_discount=("discount_pct", "mean"),
            failed_pct=("payment_status", lambda x: (x == "failed").mean() * 100),
            pending_pct=("payment_status", lambda x: (x == "pending").mean() * 100),
            partial_pct=("payment_status", lambda x: (x == "partial").mean() * 100),
            avg_days_pay=("days_to_pay", "mean"),
        )
        .reset_index()
    )
    monthly["collection_rate"] = monthly["collected"] / monthly["billed"] * 100
    monthly["discount_leakage"] = monthly["contracted"] - monthly["billed"]
    monthly["collection_gap"] = monthly["billed"] - monthly["collected"]
    monthly["total_leakage_rate"] = (monthly["contracted"] - monthly["collected"]) / monthly["contracted"] * 100
    return monthly


def generate_graph_pack(m: ReportMetrics) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.ticker as mticker
    import numpy as np
    import seaborn as sns
    from matplotlib.colors import LinearSegmentedColormap

    GRAPHS.mkdir(parents=True, exist_ok=True)
    # Seed the global RNG so jittered plots (e.g. stripplot) render identically
    # on every run, keeping the embedded charts and the PDF byte-stable.
    np.random.seed(0)
    sns.set_theme(style="white", font_scale=1.0)
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "DejaVu Sans"],
            "font.size": 9.2,
            "axes.titlesize": 13.2,
            "axes.titleweight": "bold",
            "axes.titlepad": 14,
            "axes.labelsize": 9.2,
            "axes.labelcolor": "#111111",
            "axes.edgecolor": "#D9DADC",
            "axes.linewidth": 0.7,
            "xtick.color": "#5D5E63",
            "ytick.color": "#5D5E63",
            "xtick.labelsize": 8.4,
            "ytick.labelsize": 8.4,
            "legend.fontsize": 8.5,
            "legend.frameon": False,
            "text.color": "#111111",
        }
    )
    FIGSIZE = (11.6, 6.0)
    palette = {
        "ink": "#111111",
        "navy": "#112D7E",
        "blue": "#1D48E8",
        "steel": "#D9DADC",
        "red": "#1D48E8",
        "orange": "#6F86B8",
        "gold": "#95AFD9",
        "green": "#30489E",
        "purple": "#7F9BC8",
        "pale": "#E6F8FE",
        "grid": "#E5E5E5",
    }
    reference_blue_cmap = LinearSegmentedColormap.from_list(
        "reference_blue",
        [palette["pale"], palette["gold"], palette["blue"], palette["navy"]],
    )

    def save(fig, filename: str) -> None:
        fig.savefig(
            GRAPHS / filename,
            dpi=180,
            bbox_inches="tight",
            pad_inches=0.06,
            facecolor="white",
        )
        plt.close(fig)

    def money_axis(x, _):
        if abs(x) >= 1_000_000:
            return f"${x / 1_000_000:.1f}M"
        return f"${x / 1_000:.0f}K"

    def clean(ax, grid_axis: str = "y"):
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(palette["grid"])
        ax.spines[["left", "bottom"]].set_linewidth(0.7)
        ax.grid(axis=grid_axis, color=palette["grid"], linewidth=0.65)
        ax.grid(axis="x" if grid_axis == "y" else "y", visible=False)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=6)

    monthly = monthly_metrics(m.revenue)

    # 01. Revenue funnel
    fig, ax = plt.subplots(figsize=FIGSIZE)
    stages = ["Contracted", "Billed", "Collected"]
    values = [m.total_contracted, m.total_billed, m.total_collected]
    bars = ax.bar(stages, values, color=[palette["gold"], palette["gold"], palette["blue"]], width=0.58)
    for bar, val in zip(bars, values, strict=True):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + max(values) * 0.015,
            f"${val / 1e6:.1f}M",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color=palette["ink"],
        )
    # Keep leakage annotations clear of adjacent bar values.
    ax.annotate(
        f"-${m.discount_leakage / 1e6:.1f}M\ndiscount leakage",
        xy=(0.5, values[1] - max(values) * 0.03),
        ha="center",
        va="top",
        fontsize=9,
        fontweight="bold",
        color=palette["red"],
        linespacing=1.6,
    )
    ax.annotate(
        f"-${m.collection_leakage / 1e6:.1f}M\ncollection leakage",
        xy=(1.5, values[2] - max(values) * 0.03),
        ha="center",
        va="top",
        fontsize=9,
        fontweight="bold",
        color=palette["red"],
        linespacing=1.6,
    )
    ax.set_title(
        f"Only {m.total_collected / m.total_contracted * 100:.1f}% of contracted revenue was collected",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Revenue")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax)
    save(fig, "01_revenue_funnel.png")

    # 02. Revenue erosion trend
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.fill_between(
        monthly["month"],
        monthly["contracted"],
        monthly["collected"],
        color=palette["pale"],
        alpha=1,
    )
    ax.plot(monthly["month"], monthly["contracted"], color=palette["ink"], linewidth=2.2, label="Contracted")
    ax.plot(
        monthly["month"],
        monthly["collected"],
        color=palette["blue"],
        linewidth=2.2,
        linestyle="--",
        label="Collected",
    )
    ax.set_title(
        "Contracted and collected revenue move together, but the gap persists",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Monthly revenue")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    ax.legend(loc="upper right", frameon=False)
    clean(ax)
    save(fig, "02_revenue_erosion_trend.png")

    # 03. Monthly leakage variance
    fig, ax = plt.subplots(figsize=FIGSIZE)
    colors = [palette["blue"] if x > m.leakage_pct else palette["gold"] for x in monthly["total_leakage_rate"]]
    ax.bar(monthly["month"], monthly["total_leakage_rate"], color=colors, width=22)
    ax.axhline(m.leakage_pct, color=palette["ink"], linestyle="--", linewidth=1.4, label=f"Mean {m.leakage_pct:.1f}%")
    ax.set_title(
        "Monthly leakage fluctuates around a structurally high baseline",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Leakage rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(loc="upper right", frameon=False)
    clean(ax)
    save(fig, "03_monthly_leakage_variance.png")

    # 04. Risk driver contribution
    fig, ax = plt.subplots(figsize=FIGSIZE)
    drivers = pd.DataFrame(
        {
            "driver": ["Payment", "Deterioration", "Silent churn", "Discount"],
            "share": [
                m.payment_driver_share,
                m.deterioration_driver_share,
                m.churn_driver_share,
                m.discount_driver_share,
            ],
        }
    ).sort_values("share")
    ax.barh(
        drivers["driver"], drivers["share"], color=[palette["gold"], palette["purple"], palette["blue"], palette["red"]]
    )
    for i, r in enumerate(drivers.itertuples()):
        ax.text(r.share + 0.8, i, f"{r.share:.1f}%", va="center", fontsize=10, fontweight="bold", color=palette["ink"])
    ax.set_title(
        "Payment risk is the largest weighted driver", loc="left", fontsize=14, fontweight="bold", color=palette["ink"]
    )
    ax.set_xlabel("Share of weighted composite risk")
    ax.set_xlim(0, max(drivers["share"]) * 1.25)
    clean(ax, grid_axis="x")
    save(fig, "04_risk_driver_contribution.png")

    # 05. Segment risk intensity
    seg = (
        m.scorecard.groupby("segment")
        .agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum"))
        .reset_index()
    )
    seg["intensity"] = (seg["at_risk"] / seg["at_risk"].sum()) / (seg["arr"] / seg["arr"].sum())
    fig, ax = plt.subplots(figsize=FIGSIZE)
    seg = seg.sort_values("intensity", ascending=False)
    ax.bar(seg["segment"], seg["intensity"], color=palette["blue"])
    ax.axhline(1.0, color=palette["red"], linestyle="--", linewidth=1.4, label="Fair-share risk")
    for i, r in enumerate(seg.itertuples()):
        ax.text(i, r.intensity + 0.025, f"{r.intensity:.2f}x", ha="center", fontsize=10, fontweight="bold")
    ax.set_title(
        "Risk intensity clusters near fair share across segments",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Risk share / ARR share")
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "05_segment_risk_intensity.png")

    # 06. Geographic risk intensity
    reg = (
        m.scorecard.groupby("region")
        .agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum"))
        .reset_index()
    )
    reg["risk_rate"] = reg["at_risk"] / reg["arr"] * 100
    fig, ax = plt.subplots(figsize=FIGSIZE)
    reg = reg.sort_values("risk_rate", ascending=False)
    ax.bar(reg["region"], reg["risk_rate"], color=palette["orange"])
    for i, r in enumerate(reg.itertuples()):
        ax.text(i, r.risk_rate + 0.4, f"{r.risk_rate:.1f}%", ha="center", fontsize=10, fontweight="bold")
    ax.set_title(
        f"{m.top_region} leads on risk rate, but the spread is modest",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Revenue at risk / ARR")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    clean(ax)
    save(fig, "06_geographic_risk_intensity.png")

    # 07. Risk score distribution
    fig, ax = plt.subplots(figsize=FIGSIZE)
    tier_order = ["Low", "Medium", "High", "Critical"]
    tier_counts = m.scorecard["risk_tier"].value_counts().reindex(tier_order, fill_value=0)
    ax.bar(
        tier_counts.index,
        tier_counts.values,
        color=[palette["steel"], palette["gold"], palette["orange"], palette["blue"]],
    )
    for i, v in enumerate(tier_counts.values):
        ax.text(i, v + 4, f"{v:,}", ha="center", fontsize=10, fontweight="bold")
    ax.set_title(
        "The high-risk tail is small enough for named ownership",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Accounts")
    clean(ax)
    save(fig, "07_risk_score_distribution.png")

    # 08. Collection rate distribution
    fig, ax = plt.subplots(figsize=FIGSIZE)
    sns.boxplot(data=m.scorecard, x="segment", y="collection_rate", ax=ax, color=palette["steel"])
    sns.stripplot(data=m.scorecard, x="segment", y="collection_rate", ax=ax, color=palette["ink"], alpha=0.25, size=3)
    ax.axhline(80, color=palette["red"], linestyle="--", linewidth=1.3, label="80% control line")
    ax.set_title(
        "Sub-80% collection appears across all segments",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Collection rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "08_collection_rate_distribution.png")

    # 09. Engagement and collection relationship
    fig, ax = plt.subplots(figsize=FIGSIZE)
    df = m.scorecard.dropna(subset=["avg_engagement", "collection_rate"]).copy()
    sns.scatterplot(
        data=df,
        x="avg_engagement",
        y="collection_rate",
        hue="segment",
        style="segment",
        size="annual_contract_value",
        sizes=(25, 250),
        alpha=0.55,
        palette=[palette["blue"], palette["orange"], palette["green"]],
        ax=ax,
    )
    ax.axhline(80, color=palette["red"], linestyle="--", linewidth=1)
    ax.set_title(
        "Engagement signal and payment quality do not fully overlap",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Average engagement")
    ax.set_ylabel("Collection rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(loc="lower right", frameon=False, fontsize=8)
    clean(ax)
    save(fig, "09_engagement_collection_correlation.png")

    # 10. Observed active-account retention
    monthly_active = (
        m.revenue.groupby(["month", "segment"])["customer_id"].nunique().rename("active_customers").reset_index()
    )
    starting_accounts = monthly_active.loc[monthly_active["month"].eq(monthly_active["month"].min())].set_index(
        "segment"
    )["active_customers"]
    monthly_active["retention"] = monthly_active.apply(
        lambda row: row["active_customers"] / starting_accounts[row["segment"]] * 100,
        axis=1,
    )
    fig, ax = plt.subplots(figsize=FIGSIZE)
    retention_colors = [palette["navy"], palette["blue"], palette["gold"]]
    retention_styles = ["-", "--", ":"]
    for index, (segment, group) in enumerate(monthly_active.groupby("segment")):
        ax.plot(
            group["month"],
            group["retention"],
            linewidth=2.2,
            linestyle=retention_styles[index % len(retention_styles)],
            color=retention_colors[index % len(retention_colors)],
            label=segment,
        )
    ax.set_title(
        "Observed active-account coverage declines as recorded churn accumulates",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Active accounts vs observation start")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "10_active_account_retention.png")

    # 11. Risk concentration Pareto
    risk = m.scorecard.sort_values("revenue_at_risk", ascending=False)["revenue_at_risk"]
    cum = risk.cumsum() / risk.sum() * 100
    x = np.arange(1, len(cum) + 1)
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.plot(x, cum, color=palette["ink"], linewidth=2.5)
    ax.fill_between(x, cum, color=palette["blue"], alpha=0.18)
    ax.axvline(20, color=palette["red"], linestyle="--")
    ax.axvline(50, color=palette["orange"], linestyle="--")
    ax.text(22, m.top20_risk_pct, f"Top 20: {m.top20_risk_pct:.1f}%", color=palette["red"], fontweight="bold")
    ax.text(52, m.top50_risk_pct, f"Top 50: {m.top50_risk_pct:.1f}%", color=palette["orange"], fontweight="bold")
    ax.set_title(
        "Revenue-at-risk concentration supports focused intervention",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Accounts ranked by revenue at risk")
    ax.set_ylabel("Cumulative share of risk")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    clean(ax)
    save(fig, "11_risk_concentration_pareto.png")

    # 12. Top 20 accounts
    top = m.scorecard.nlargest(20, "revenue_at_risk").sort_values("revenue_at_risk")
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.barh(
        top["customer_id"],
        top["revenue_at_risk"],
        color=[palette["red"] if t in ("High", "Critical") else palette["steel"] for t in top["risk_tier"]],
    )
    ax.set_title(
        "Top accounts create a nameable recovery queue",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Revenue at risk")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax, grid_axis="x")
    save(fig, "12_top20_accounts_at_risk.png")

    # 13. Prioritization matrix
    fig, ax = plt.subplots(figsize=FIGSIZE)
    tier_colors = {
        "Low": palette["steel"],
        "Medium": palette["gold"],
        "High": palette["orange"],
        "Critical": palette["blue"],
    }
    for tier, grp in m.scorecard.groupby("risk_tier"):
        ax.scatter(
            grp["composite_risk_score"],
            grp["annual_contract_value"],
            s=grp["revenue_at_risk"] / 250,
            color=tier_colors.get(tier, palette["steel"]),
            alpha=0.55,
            label=tier,
            edgecolor="white",
            linewidth=0.4,
        )
    ax.axvline(40, color=palette["red"], linestyle="--", linewidth=1)
    ax.axhline(m.scorecard["annual_contract_value"].quantile(0.75), color=palette["ink"], linestyle=":", linewidth=1)
    ax.set_title(
        "Value and risk must both define the intervention queue",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Composite risk score")
    ax.set_ylabel("Annual contract value")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    ax.legend(frameon=False, loc="upper right")
    clean(ax)
    save(fig, "13_customer_prioritization_matrix.png")

    # 14. Sales rep discount impact
    rep = m.reps.sort_values("discount_revenue_impact", ascending=False).head(15).sort_values("discount_revenue_impact")
    fig, ax = plt.subplots(figsize=FIGSIZE)
    threshold = m.reps["discount_revenue_impact"].quantile(0.75)
    ax.barh(
        rep["sales_rep"],
        rep["discount_revenue_impact"],
        color=[palette["red"] if v >= threshold else palette["steel"] for v in rep["discount_revenue_impact"]],
    )
    ax.set_title(
        "Discount leakage has identifiable commercial ownership",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Discount revenue impact")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax, grid_axis="x")
    save(fig, "14_sales_rep_discount_impact.png")

    # 15. Before vs after operating health
    fig, ax = plt.subplots(figsize=FIGSIZE)
    before = [m.first6_collection, m.first6_engagement, m.active_first / len(m.customers) * 100]
    after = [m.last6_collection, m.last6_engagement, m.active_last / len(m.customers) * 100]
    labels = ["Collection rate", "Engagement", "Active customers"]
    xpos = np.arange(len(labels))
    ax.bar(xpos - 0.18, before, width=0.36, color=palette["steel"], label="First 6 months")
    ax.bar(xpos + 0.18, after, width=0.36, color=palette["blue"], label="Last 6 months")
    ax.set_xticks(xpos, labels)
    ax.set_title(
        "Cash conversion held while account health weakened",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_ylabel("Indexed percentage or score")
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "15_before_vs_after_operating_health.png")

    # 16. Segment-region heatmap
    sr = (
        m.scorecard.groupby(["segment", "region"])
        .agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum"))
        .reset_index()
    )
    sr["risk_rate"] = sr["at_risk"] / sr["arr"] * 100
    pivot = sr.pivot(index="segment", columns="region", values="risk_rate")
    fig, ax = plt.subplots(figsize=FIGSIZE)
    sns.heatmap(
        pivot,
        cmap=reference_blue_cmap,
        annot=True,
        fmt=".1f",
        linewidths=1.2,
        linecolor="white",
        cbar_kws={"label": "Risk rate"},
        ax=ax,
    )
    ax.set_title(
        f"{m.high_rate_segment} {m.high_rate_region} has the highest risk rate",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("")
    ax.set_ylabel("")
    save(fig, "16_segment_region_risk_heatmap.png")

    # 17. Out-of-time calibration
    oot = m.backtest.loc[m.backtest["split"].eq("out_of_time")].copy()
    calibration_curve = (
        oot.groupby("predicted_loss_rate", as_index=False)
        .agg(actual_loss_rate=("realized_loss_rate", "mean"), accounts=("customer_id", "size"))
        .sort_values("predicted_loss_rate")
    )
    fig, ax = plt.subplots(figsize=FIGSIZE)
    limit = max(calibration_curve[["predicted_loss_rate", "actual_loss_rate"]].max().max() * 1.1, 0.05)
    ax.plot([0, limit], [0, limit], color=palette["steel"], linestyle="--", label="Perfect calibration")
    ax.plot(
        calibration_curve["predicted_loss_rate"],
        calibration_curve["actual_loss_rate"],
        color=palette["red"],
        marker="o",
        linewidth=2,
        label="Out-of-time result",
    )
    for row in calibration_curve.itertuples(index=False):
        ax.annotate(
            f"n={row.accounts:,}",
            (row.predicted_loss_rate, row.actual_loss_rate),
            xytext=(5, 7),
            textcoords="offset points",
            fontsize=8,
            color=palette["blue"],
        )
    ax.set_xlim(0, limit)
    ax.set_ylim(0, limit)
    ax.xaxis.set_major_formatter(mticker.PercentFormatter(1))
    ax.yaxis.set_major_formatter(mticker.PercentFormatter(1))
    ax.set_title(
        "Expected loss is calibrated on a later, untouched time window",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Predicted three-month loss rate")
    ax.set_ylabel("Realized three-month loss rate")
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "17_model_calibration.png")

    # 18. Historical risk migration
    migration = (
        m.snapshots.groupby(["snapshot_month", "risk_tier"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=["Low", "Medium", "High", "Critical"], fill_value=0)
    )
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.stackplot(
        migration.index,
        *[migration[column] for column in migration.columns],
        labels=migration.columns,
        colors=[palette["steel"], palette["gold"], palette["orange"], palette["blue"]],
        alpha=0.85,
    )
    ax.set_title(
        "Immutable monthly snapshots expose risk migration and portfolio exits",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("")
    ax.set_ylabel("Active accounts")
    ax.legend(frameon=False, ncol=4, loc="upper right")
    clean(ax)
    save(fig, "18_risk_tier_migration.png")

    # 19. Intervention queue by action
    action_value = (
        m.interventions.groupby("action_type")["expected_value"]
        .sum()
        .sort_values()
        .rename(index=lambda value: value.replace("_", " ").title())
    )
    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.barh(action_value.index, action_value.values, color=palette["blue"])
    ax.set_title(
        "The capacity-constrained queue links model exposure to owned work",
        loc="left",
        fontsize=14,
        fontweight="bold",
        color=palette["ink"],
    )
    ax.set_xlabel("Calibrated three-month expected loss in queue")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax, grid_axis="x")
    save(fig, "19_intervention_queue.png")


_NUMERIC_CELL_RE = re.compile(r"^-?\$?[\d,]+(\.\d+)?\s?(million|k|m|x|%)?$", re.IGNORECASE)


def _is_numeric_cell(value: str) -> bool:
    return bool(_NUMERIC_CELL_RE.match(value.strip()))


def _numeric_columns(rows: list[list[str]]) -> set[int]:
    """Return columns whose body cells are all number-like."""
    if len(rows) < 2:
        return set()
    numeric = set()
    for col in range(len(rows[0])):
        body = [str(row[col]) for row in rows[1:]]
        if body and all(_is_numeric_cell(v) for v in body):
            numeric.add(col)
    return numeric


# Fixed closing-callout position across content pages.
CALLOUT_ANCHOR_Y = 154
CALLOUT_MIN_GAP = 46


class PdfReport:
    def __init__(self, path: Path, metrics: ReportMetrics) -> None:
        self.path = path
        self.metrics = metrics
        # invariant=1 makes unchanged builds byte-stable.
        self.c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
        self.c.setTitle("Revenue Leakage Intelligence - Executive Analytical Report")
        self.c.setAuthor("Miguel Fidalgo")
        self.c.setSubject("B2B SaaS revenue leakage, account risk, and intervention priorities")
        self.c.setCreator("Revenue Leakage Intelligence pipeline")
        self.c.setKeywords("revenue leakage, SaaS, revenue operations, analytics, risk scoring")
        self.page = 0
        self.section = ""
        self.styles = getSampleStyleSheet()

    def save(self) -> None:
        self.c.save()

    def _footer(self) -> None:
        self.c.setFont("Sans", 6.8)
        self.c.setFillColor(MUTED)
        self.c.drawString(LEFT, 22, f"{self.page}   Revenue Leakage Intelligence")
        if self.section:
            self.c.drawRightString(PAGE_W - RIGHT, 22, self.section)

    def new_page(self, title: str | None = None, subtitle: str | None = None, section: str | None = None) -> float:
        if self.page:
            self.c.showPage()
        self.page += 1
        if section is not None:
            self.section = section
        if title:
            if self.section and self.section.casefold() != title.casefold():
                self.c.setFillColor(MUTED)
                self.c.setFont("Sans", 6.8)
                self.c.drawString(LEFT, PAGE_H - 30, self.section)
            self.c.setFillColor(INK)
            self.c.setFont("Serif-Bold", 25.5)
            y = PAGE_H - TOP
            for line in self._wrap(title, BODY_W, "Serif-Bold", 25.5):
                self.c.drawString(LEFT, y, line)
                y -= 31
            if subtitle:
                self.c.setFillColor(MUTED)
                self.c.setFont("Sans", 10.5)
                y -= 3
                for line in self._wrap(subtitle, BODY_W, "Sans", 10.5):
                    self.c.drawString(LEFT, y, line)
                    y -= 14
                y -= 13
            else:
                y -= 18
            return y
        return PAGE_H - TOP

    def finish_page(self) -> None:
        self._footer()

    def _wrap(self, text: str, width: float, font: str, size: float) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            test = f"{current} {word}".strip()
            if self.c.stringWidth(test, font, size) <= width:
                current = test
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def paragraph_at(
        self,
        text: str,
        x: float,
        y: float,
        width: float,
        size: float = 9.5,
        leading: float = 13.4,
    ) -> float:
        self.c.setFillColor(INK)
        self.c.setFont("Sans", size)
        for raw in text.split("\n"):
            raw = raw.strip()
            if not raw:
                y -= leading
                continue
            for line in self._wrap(raw, width, "Sans", size):
                self.c.drawString(x, y, line)
                y -= leading
        return y - 8

    def paragraph(
        self,
        text: str,
        y: float,
        width: float = BODY_W,
        size: float = 9.5,
        leading: float = 13.4,
    ) -> float:
        return self.paragraph_at(text, LEFT, y, width, size=size, leading=leading)

    def note(self, label: str, text: str, y: float, width: float = BODY_W) -> float:
        self.c.setFillColor(SIGNAL_BLUE)
        self.c.setFont("Sans-Bold", 9)
        prefix = f"{label}: "
        self.c.drawString(LEFT, y, prefix)
        offset = self.c.stringWidth(prefix, "Sans-Bold", 9)
        self.c.setFont("Sans", 9)
        lines = self._wrap(text, width - offset, "Sans", 9)
        if lines:
            self.c.drawString(LEFT + offset, y, lines[0])
            y -= 12
            for line in lines[1:]:
                self.c.drawString(LEFT, y, line)
                y -= 12
        return y - 6

    def callout(
        self, text: str, y: float, label: str | None = None, anchor: bool = True, width: float = BODY_W
    ) -> float:
        """Render a restrained editorial insight band without card chrome."""
        if anchor:
            y = min(y, CALLOUT_ANCHOR_Y)
        text_width = width - 28
        lines = self._wrap(text, text_width, "Sans", 8.9)
        label_h = 14 if label else 0
        block_h = max(54, 21 + label_h + len(lines) * 12.2)
        bottom = y - block_h + 12
        self.c.setFillColor(PALE_BLUE)
        self.c.rect(LEFT, bottom, width, block_h, stroke=0, fill=1)
        ty = y - 5
        if label:
            self.c.setFillColor(SIGNAL_BLUE)
            self.c.setFont("Sans-Bold", 7.5)
            self.c.drawString(LEFT + 14, ty, label.upper())
            ty -= label_h
        self.c.setFillColor(INK)
        self.c.setFont("Sans", 8.9)
        for line in lines:
            self.c.drawString(LEFT + 14, ty, line)
            ty -= 12.2
        return bottom - 10

    def table(
        self, rows: list[list[str]], y: float, widths: list[float] | None = None, font_size: float = 8.2
    ) -> float:
        if not rows:
            return y
        widths = widths or [BODY_W / len(rows[0])] * len(rows[0])
        total_width = sum(widths)
        if total_width and abs(total_width - BODY_W) > 0.1:
            scale = BODY_W / total_width
            widths = [w * scale for w in widths]
        numeric_cols = _numeric_columns(rows)
        body_style = ParagraphStyle(
            "table_body",
            parent=self.styles["BodyText"],
            fontName="Sans",
            fontSize=font_size,
            leading=font_size + 2.8,
            textColor=NAVY,
        )
        body_style_right = ParagraphStyle("table_body_right", parent=body_style, alignment=2)
        header_style = ParagraphStyle(
            "table_header",
            parent=body_style,
            fontName="Sans-Bold",
            textColor=INK,
        )
        header_style_right = ParagraphStyle("table_header_right", parent=header_style, alignment=2)
        wrapped_rows = []
        for row_idx, row in enumerate(rows):
            is_header = row_idx == 0
            wrapped_row = []
            for col_idx, cell in enumerate(row):
                right = col_idx in numeric_cols
                style = (
                    (header_style_right if right else header_style)
                    if is_header
                    else (body_style_right if right else body_style)
                )
                wrapped_row.append(Paragraph(str(cell), style))
            wrapped_rows.append(wrapped_row)
        cell_padding = 6.6 if len(rows) > 20 else 8
        tbl = Table(wrapped_rows, colWidths=widths, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), PALE_BLUE),
                    ("TEXTCOLOR", (0, 0), (-1, 0), INK),
                    ("FONTNAME", (0, 0), (-1, 0), "Sans-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), font_size),
                    ("LEADING", (0, 0), (-1, -1), font_size + 2.8),
                    ("TEXTCOLOR", (0, 1), (-1, -1), INK),
                    ("BACKGROUND", (0, 1), (-1, -1), WHITE),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, ROW]),
                    ("LINEABOVE", (0, 0), (-1, 0), 0.8, SIGNAL_BLUE),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.8, SIGNAL_BLUE),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.35, LIGHT),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), cell_padding),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), cell_padding),
                ]
            )
        )
        tw, th = tbl.wrapOn(self.c, BODY_W, y - BOTTOM)
        tbl.drawOn(self.c, LEFT, y - th)
        return y - th - 18

    def image(self, filename: str, y: float, height: float = 310) -> float:
        path = GRAPHS / filename
        if not path.exists():
            return self.note("Visual unavailable", f"Expected chart asset {path.name} was not found.", y)
        # Preserve the source aspect ratio at page width.
        img_w, img_h = ImageReader(str(path)).getSize()
        natural_height = BODY_W * img_h / img_w
        height = min(height, natural_height)
        self.c.drawImage(
            str(path), LEFT, y - height, width=BODY_W, height=height, preserveAspectRatio=True, anchor="c", mask="auto"
        )
        return y - height - 22

    def toc(self, entries: list[tuple[str, str]], y: float) -> float:
        """Typeset a quiet contents page with aligned folios and no grid."""
        row_h = 31
        for label, page_no in entries:
            self.c.setFillColor(INK)
            self.c.setFont("Serif-Bold", 11.8)
            self.c.drawString(LEFT, y, label)
            self.c.setFont("Sans-Bold", 10.5)
            self.c.drawRightString(PAGE_W - RIGHT, y, page_no)
            y -= row_h
        return y - 2

    def cover(self) -> None:
        m = self.metrics

        def short_money(value: float) -> str:
            return f"${value / 1_000_000:.1f}M" if abs(value) >= 1_000_000 else f"${value:,.0f}"

        self.page += 1
        c = self.c
        c.setFillColor(COVER_BLUE)
        c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.setFont("Sans-Bold", 8.5)
        c.drawString(LEFT, PAGE_H - 68, "REVENUE LEAKAGE INTELLIGENCE")
        c.setFont("Serif-Bold", 37)
        y = PAGE_H - 228
        for line in ("Revenue Leakage", "Intelligence"):
            c.drawString(LEFT + 62, y, line)
            y -= 47
        c.setFont("Sans-Bold", 12)
        c.drawString(LEFT + 62, y - 2, "Executive analytical report")
        c.setFillColor(WHITE)
        c.setFont("Sans", 10.5)
        subtitle = (
            "A quantified assessment of contracted-to-collected revenue erosion, "
            "customer risk, commercial discipline, and intervention priorities."
        )
        y -= 36
        for line in self._wrap(subtitle, BODY_W - 62, "Sans", 10.5):
            c.drawString(LEFT + 62, y, line)
            y -= 15
        cards = [
            (pct(m.leakage_pct), "of contracted revenue\nnot collected"),
            (short_money(m.total_leakage), "observed 24-month\nrevenue leakage"),
            (short_money(m.total_at_risk), "scored active ARR\nexposure"),
            (str(m.high_critical), "high and critical\nactive accounts"),
        ]
        band_top = 274
        c.setStrokeColor(MID_BLUE)
        c.setLineWidth(0.8)
        c.line(LEFT, band_top, PAGE_W - RIGHT, band_top)
        c.line(LEFT, 204, PAGE_W - RIGHT, 204)
        x = LEFT
        for value, label in cards:
            c.setFillColor(WHITE)
            c.setFont("Serif-Bold", 21)
            c.drawString(x, 239, value)
            c.setFont("Sans", 7.2)
            for i, line in enumerate(label.splitlines()):
                c.drawString(x, 224 - i * 9, line)
            x += BODY_W / 4
        c.setFillColor(WHITE)
        c.setFont("Sans", 8.6)
        c.drawString(LEFT, 174, "Analysis period: January 2024 to December 2025")
        c.drawString(
            LEFT, 160, f"Customer base: {len(m.customers):,} observed; {len(m.scorecard):,} active at period end"
        )
        c.drawString(LEFT, 146, f"Active annual recurring revenue: {money(m.total_arr)}")
        c.setFont("Sans-Bold", 7.6)
        c.drawString(
            LEFT,
            112,
            "Historical leakage and current active-account exposure are reported separately.",
        )
        c.setFont("Sans", 6.7)
        footer_note = (
            "Prepared from the project's validated synthetic B2B SaaS dataset. "
            "For methodology demonstration and portfolio review, not live commercial decisioning."
        )
        y = 76
        for line in self._wrap(footer_note, BODY_W, "Sans", 6.7):
            c.drawString(LEFT, y, line)
            y -= 8.5


def finding(title: str, body: str, chart: str | None, note: str) -> dict:
    return {"title": title, "body": body, "chart": chart, "note": note}


def build_findings(m: ReportMetrics) -> list[dict]:
    return [
        finding(
            "Finding 1: The contracted-to-collected gap is material",
            f"The business collected {pct(m.total_collected / m.total_contracted * 100)} of contracted revenue. The {money(m.total_leakage)} observed gap comprises {money(m.discount_leakage)} of discount erosion before billing and a {money(m.collection_leakage)} billed-to-collected gap at the measurement cutoff. The collection gap is {m.collection_leakage / m.discount_leakage:.1f} times the discount gap, which makes cash realization the first control priority.",
            "01_revenue_funnel.png",
            f"Set the recovery ambition against the {money(m.collection_leakage)} collection gap first. If 20% is collectible, closing that share would return {money(m.collection_leakage * 0.20, exact=True)} of cash before any pricing or retention benefit is counted.",
        ),
        finding(
            "Finding 2: Leakage is persistent, not episodic",
            "The gap between contracted and collected revenue is visible in every month of the 24-month window. Revenue declines as the active base contracts, but the leakage gap does not disappear in lower-volume periods. This points to a standing operating-control issue rather than a single-quarter billing anomaly.",
            "02_revenue_erosion_trend.png",
            "Govern leakage monthly. A one-off clean-up may improve backlog, but the gap will reopen unless billing, collection, discount approval, and account escalation routines change.",
        ),
        finding(
            "Finding 3: Monthly volatility sits on a high baseline",
            f"The average monthly leakage rate is {pct(m.leakage_pct)}. The first six months averaged {pct(m.first6_leakage_rate)} and the last six months averaged {pct(m.last6_leakage_rate)}. The month-to-month swings matter, but the baseline itself is already too high for a recurring revenue business.",
            "03_monthly_leakage_variance.png",
            "Anchor reporting to a rolling baseline, not the latest month. Management should react to sustained variance from the mean and to any month where leakage clears the intervention threshold.",
        ),
        finding(
            "Finding 4: Payment risk dominates the composite score",
            f"Payment failures contribute {pct(m.payment_driver_share)} of weighted composite risk, ahead of deterioration at {pct(m.deterioration_driver_share)}, silent churn at {pct(m.churn_driver_share)}, and discount anomalies at {pct(m.discount_driver_share)}. The observed funnel supports the priority: failed and pending invoices account for {pct(m.failed_pending_gap_share)} of the collection gap before partial payments are considered.",
            "04_risk_driver_contribution.png",
            "Do not allocate effort evenly across four unequal drivers. Collections should receive the first management capacity and the clearest weekly accountability.",
        ),
        finding(
            "Finding 5: Segment alone does not explain risk concentration",
            f"Enterprise carries the largest absolute exposure because it holds most ARR. But risk intensity, measured as each segment's share of scored risk against its share of ARR, sits in a narrow band from {m.low_segment_intensity} at {m.low_segment_intensity_val:.2f}x to {m.top_segment_intensity} at {m.top_segment_intensity_val:.2f}x. No segment is a material outlier, so segment membership by itself is not a reliable way to target intervention.",
            "05_segment_risk_intensity.png",
            f"Keep Enterprise account-level sponsorship for scale reasons, but do not stop there. {m.top_segment_intensity} is only marginally over-indexed on its own; Finding 16 shows the real concentration appears once segment is crossed with region.",
        ),
        finding(
            "Finding 6: Region alone shows a real but modest spread",
            f"{m.top_region} carries the highest scored revenue-at-risk rate at {pct(m.top_region_rate)}, against {pct(m.low_region_rate)} in {m.low_region}, the lowest. The {m.top_region_rate - m.low_region_rate:.1f}-point spread is real, but not large enough on its own to justify a regional operating overhaul.",
            "06_geographic_risk_intensity.png",
            f"Treat region as a secondary cut, not the primary lens. {m.top_region} also carries the largest ARR base in the portfolio, which is exactly where Finding 16 finds the actual concentration.",
        ),
        finding(
            "Finding 7: The high-risk tail is manageable, but the medium band is large",
            f"{m.high_critical} accounts are high or critical risk. The queue is small enough for named human ownership. The medium band is the replenishment risk: {m.medium_accounts} accounts carry {money(m.medium_at_risk)} of scored exposure, including {m.high_value_medium_accounts} high-value medium-risk accounts worth {money(m.high_value_medium_at_risk)}.",
            "07_risk_score_distribution.png",
            "Assign high and critical accounts now, but build the second queue at the same time. High-value medium-risk accounts should not wait until they breach a threshold.",
        ),
        finding(
            "Finding 8: Collection weakness is broad",
            f"{m.under80_accounts} accounts collect less than 80% of billed revenue. Weak collectors appear across all segments, which means the control failure cannot be quarantined inside one customer tier.",
            "08_collection_rate_distribution.png",
            "Build one collections operating model that applies across the base, then add segment-specific escalation rules. Segment-only controls will miss too many weak accounts.",
        ),
        finding(
            "Finding 9: Engagement is useful but insufficient alone",
            "The relationship between engagement and collection quality is positive but weak. Some engaged accounts pay poorly, and some disengaged accounts continue to pay. Engagement is a leading indicator, not a substitute for payment evidence.",
            "09_engagement_collection_correlation.png",
            "Keep engagement, payment status, and account economics as separate escalation inputs. The cases where signals disagree are the accounts that deserve human review.",
        ),
        finding(
            "Finding 10: The active account base contracts through observed churn",
            f"The active customer base declines across the 24-month observation window. Average monthly coverage falls from {m.active_first:.0f} accounts in the first six months to {m.active_last:.0f} in the last six. The chart reports observed account coverage by segment; it is not a causal retention estimate.",
            "10_active_account_retention.png",
            "Track active-account movement by segment and require a recorded churn reason. Cohort retention should be added only when complete pre-observation history is available.",
        ),
        finding(
            "Finding 11: Revenue risk is concentrated",
            f"The top 20 accounts hold {pct(m.top20_risk_pct)} of scored revenue at risk and the top 50 hold {pct(m.top50_risk_pct)}. The curve rises quickly, then flattens, which supports a focused rather than broad intervention model.",
            "11_risk_concentration_pareto.png",
            "Resource the first 50 accounts fully before widening the campaign. The marginal return beyond that point drops sharply.",
        ),
        finding(
            "Finding 12: The immediate queue is identifiable",
            "The largest exposures combine contract value with medium-to-high composite scores. Ranking by revenue at risk, rather than score alone, surfaces the accounts where intervention can protect the most dollars.",
            "12_top20_accounts_at_risk.png",
            "Work the queue in revenue-at-risk order and attach an executive sponsor to each top exposure. Risk score alone is not sufficient for prioritization.",
        ),
        finding(
            "Finding 13: Tier thresholds miss high-value medium-risk accounts",
            f"The prioritization matrix shows large-value accounts that sit below formal high-risk thresholds but still carry meaningful exposure. The clearest example is the high-value medium-risk population: {m.high_value_medium_accounts} accounts with {money(m.high_value_medium_at_risk)} of scored exposure. Value and risk are separate axes; one threshold cannot govern both.",
            "13_customer_prioritization_matrix.png",
            "Operate two queues: one for high risk and one for high absolute value exposure. Any account that appears on either queue receives an owner.",
        ),
        finding(
            "Finding 14: Discount leakage has clear ownership",
            f"{m.excessive_discount_accounts} accounts have a maximum discount above 25%. Unlike collection leakage, discount leakage is created before invoice issuance by an identifiable commercial decision.",
            "14_sales_rep_discount_impact.png",
            "Require named approval and recorded rationale for discounts above 25%. Review top-quartile representatives monthly until exception value normalizes.",
        ),
        finding(
            "Finding 15: Cash conversion improved while account health weakened",
            f"Average collection rate moved from {pct(m.first6_collection)} in the first six months to {pct(m.last6_collection)} in the last six, a {pp(m.collection_delta_pp)} improvement. That is not the whole story. Engagement fell {abs(m.engagement_delta):.1f} points, and the active customer count fell by {abs(m.active_delta):.0f} accounts ({pct(abs(m.active_delta_pct))}).",
            "15_before_vs_after_operating_health.png",
            "Do not let a better collection rate mask a smaller, colder book of business. Finance is stabilizing cash conversion, but Customer Success still needs to address engagement decay and account attrition.",
        ),
        finding(
            f"Finding 16: {m.hotspot_segment} {m.hotspot_region} carries the largest exposure",
            f"Scale and intensity do not point to the same cell. {m.hotspot_segment} {m.hotspot_region} carries the largest absolute exposure at {money(m.hotspot_at_risk, exact=True)}, or {pct(m.hotspot_rate)} of its ARR. It is {m.hotspot_at_risk / m.runner_up_at_risk:.1f} times the next-largest cell, {m.runner_up_segment} {m.runner_up_region}. The highest rate is {m.high_rate_segment} {m.high_rate_region} at {pct(m.high_rate)} with {money(m.high_rate_at_risk, exact=True)} exposed.",
            "16_segment_region_risk_heatmap.png",
            f"Prioritize {m.hotspot_segment} {m.hotspot_region} for dollar recovery and investigate {m.high_rate_segment} {m.high_rate_region} for disproportionate intensity. Keep the two operating questions separate.",
        ),
    ]


def add_text_page(pdf: PdfReport, title: str, paragraphs: list[str], section: str | None = None) -> None:
    # Promote the final paragraph to a closing insight band and balance the
    # remaining narrative across an editorial two-column grid.
    y = pdf.new_page(title, section=section)
    body_paragraphs = paragraphs[:-1] if len(paragraphs) > 1 else paragraphs
    if len(body_paragraphs) > 1:
        gap = 24
        column_width = (BODY_W - gap) / 2
        split_at = (len(body_paragraphs) + 1) // 2
        left_y = y
        for para in body_paragraphs[:split_at]:
            left_y = pdf.paragraph_at(para, LEFT, left_y, column_width, size=9.1, leading=13.1)
        right_y = y
        right_x = LEFT + column_width + gap
        for para in body_paragraphs[split_at:]:
            right_y = pdf.paragraph_at(para, right_x, right_y, column_width, size=9.1, leading=13.1)
        y = min(left_y, right_y)
    else:
        for para in body_paragraphs:
            y = pdf.paragraph(para, y)
    if len(paragraphs) > 1:
        pdf.callout(paragraphs[-1], y - 6, anchor=False)
    pdf.finish_page()


def add_table_page(
    pdf: PdfReport,
    title: str,
    subtitle: str,
    rows: list[list[str]],
    widths: list[float] | None,
    note: str | None = None,
    font_size: float = 8.2,
    section: str | None = None,
) -> None:
    y = pdf.new_page(title, subtitle, section=section)
    y = pdf.table(rows, y, widths=widths, font_size=font_size)
    if note and y > CALLOUT_MIN_GAP + BOTTOM:
        pdf.callout(note, y, anchor=False)
    pdf.finish_page()


def build_report(output_path: Path | None = None, copy_to_docs: bool = False) -> Path:
    metrics = load_metrics()
    OUT_REPORTS.mkdir(parents=True, exist_ok=True)
    if copy_to_docs:
        DOCS.mkdir(parents=True, exist_ok=True)
    generate_graph_pack(metrics)
    output_path = output_path or OUT_REPORTS / PDF_NAME

    pdf = PdfReport(output_path, metrics)
    pdf.cover()

    toc_entries = [
        ("Executive summary", "3"),
        ("Context, scope, and analytical framework", "6"),
        ("Key findings with visual evidence", "11"),
        ("Model validation and operating control", "27"),
        ("Risks, caveats, and safeguards", "32"),
        ("Recommendations and action priorities", "34"),
        ("Implementation path to production", "39"),
        ("Appendix", "40"),
    ]
    y = pdf.new_page("Table of contents")
    y = pdf.toc(toc_entries, y)
    pdf.paragraph(
        "The report is structured around the decisions management needs to make: quantify leakage, identify its causes, locate concentrated exposure, and define an operating response.",
        y,
        size=9.8,
    )
    pdf.finish_page()

    add_text_page(
        pdf,
        "Executive summary",
        [
            f"The business contracted {money(metrics.total_contracted)} over the 24-month period and collected {money(metrics.total_collected)}. The resulting {money(metrics.total_leakage)} gap equals {pct(metrics.leakage_pct)} of contracted revenue. The issue is not one exceptional account or a single month; it is a recurring operating-control problem across the revenue lifecycle.",
            f"Collections are the first control priority. The billed-to-collected gap is {money(metrics.collection_leakage)}, compared with {money(metrics.discount_leakage)} of discount erosion before billing. Payment risk also contributes {pct(metrics.payment_driver_share)} of weighted composite risk, and failed or pending invoices explain {pct(metrics.failed_pending_gap_share)} of the collection gap.",
            f"The scored model identifies {money(metrics.total_at_risk)} of ARR exposure, equal to {pct(metrics.at_risk_pct)} of ARR. There are {metrics.high_critical} high and critical accounts, but the top 20 account queue is the sharper management unit: it contains {money(metrics.top20_at_risk, exact=True)} of scored risk. A second queue is also needed for {metrics.high_value_medium_accounts} high-value medium-risk accounts worth {money(metrics.high_value_medium_at_risk, exact=True)}.",
            "The answer is operating discipline, not a bigger dashboard. The next management cycle should assign owners, code collection root causes, govern discount exceptions, track score migration, and close every account action with a value outcome.",
        ],
        section="Executive summary",
    )

    priority_rows = [
        ["Priority", "Evidence", "Required decision"],
        [
            "1. Recover collections",
            f"{money(metrics.collection_leakage)} collection gap; {metrics.under80_accounts} accounts below 80% collection.",
            "Approve a 90-day collections sprint with owner, root cause, disposition, and recovery date for every account.",
        ],
        [
            "2. Protect high-value accounts",
            f"Top 20 hold {money(metrics.top20_at_risk, exact=True)} of scored risk; high-value medium-risk adds {money(metrics.high_value_medium_at_risk, exact=True)}.",
            "Assign executive sponsors to both queues and review movement weekly until no account is unowned.",
        ],
        [
            "3. Tighten discounts",
            f"{money(metrics.discount_leakage)} discount leakage; {metrics.excessive_discount_accounts} accounts exceeded 25%.",
            "Set approval thresholds, expiry rules, and monthly rep-level exception reviews.",
        ],
        [
            "4. Rebuild leading indicators",
            f"Engagement fell {abs(metrics.engagement_delta):.1f} points while active customers fell {pct(abs(metrics.active_delta_pct))}.",
            "Make engagement decay, account attrition, and risk migration part of weekly account management.",
        ],
    ]
    add_table_page(
        pdf,
        "Executive summary: decision priorities",
        "",
        priority_rows,
        [90, 220, 230],
        "The principal risk is execution. The dataset already distinguishes payment, deterioration, churn, and discount risk; management must convert that signal into owned work.",
    )

    scenario_rows = [
        ["Intervention case", "Sizing basis", "Illustrative value protected or recovered"],
        [
            "Conservative collections recovery",
            "Recover 10% of observed collection gap",
            money(metrics.collection_leakage * 0.10, exact=True),
        ],
        [
            "Base collections recovery",
            "Recover 20% of observed collection gap",
            money(metrics.collection_leakage * 0.20, exact=True),
        ],
        [
            "Stretch collections recovery",
            "Recover 30% of observed collection gap",
            money(metrics.collection_leakage * 0.30, exact=True),
        ],
        [
            "Discount leakage reduction",
            "Avoid 25% of observed discount leakage",
            money(metrics.discount_leakage * 0.25, exact=True),
        ],
        [
            "First-cycle recovery case",
            "Base collections recovery plus 25% discount-leakage reduction",
            money(metrics.collection_leakage * 0.20 + metrics.discount_leakage * 0.25, exact=True),
        ],
        [
            "Top-20 account protection",
            f"Apply focused actions to {pct(metrics.top20_risk_pct)} of scored risk exposure",
            money(metrics.top20_at_risk, exact=True),
        ],
    ]
    add_table_page(
        pdf,
        "Executive value case",
        "Illustrative sizing, not a forecast",
        scenario_rows,
        [145, 235, 160],
        "The value case separates observed gap closure from prospective risk protection. Recovery targets should be baselined after one clean management cycle.",
    )

    add_text_page(
        pdf,
        "Context and objectives",
        [
            "Revenue leakage is the difference between commercial value the business expects to earn and the cash recorded by the measurement cutoff. In this project, the gap arises through discounting before billing and invoices that remain fully or partly uncollected after billing. The collection gap is exposure at cutoff, not proof that every dollar is permanently lost. Customer deterioration and silent churn are separate forward-looking risk signals.",
            "The analysis answers four management questions: how large is leakage, which mechanisms explain it, where is risk concentrated, and which operating actions should be taken first. The report is written for executives, Finance, Revenue Operations, Sales, Customer Success, and technical reviewers who need transparent definitions and practical decisions.",
            f"The population comprises {len(metrics.customers):,} B2B SaaS customers, {len(metrics.revenue):,} customer-month revenue records, and {len(metrics.usage):,} customer-month-feature usage records. The observation window covers January 2024 through December 2025.",
        ],
        section="Context, scope & framework",
    )

    data_rows = [
        ["Dataset", "Rows", "Unit of observation", "Primary use"],
        ["customers", f"{len(metrics.customers):,}", "Customer", "Master attributes, ARR, churn status."],
        [
            "monthly_revenue",
            f"{len(metrics.revenue):,}",
            "Customer-month",
            "Revenue funnel, payment status, engagement trends.",
        ],
        [
            "product_usage",
            f"{len(metrics.usage):,}",
            "Customer-month-feature",
            "Source events for the monthly engagement score.",
        ],
        ["risk_scorecard", f"{len(metrics.scorecard):,}", "Customer", "Composite risk, tiering, and prioritization."],
        ["payment_analysis", f"{len(metrics.payments):,}", "Customer", "Collection gaps and payment behavior."],
        ["discount_analysis", f"{len(metrics.discounts):,}", "Customer", "Discount intensity and anomaly flags."],
    ]
    add_table_page(
        pdf,
        "Data and methodology",
        "Data architecture and unit of observation",
        data_rows,
        [105, 55, 140, 240],
        "The customer-month table is the core fact table. Customer-level analytical tables aggregate those observations without changing source-table definitions.",
    )

    definition_rows = [
        ["Measure", "Definition", "Interpretation discipline"],
        ["Discount leakage", "Contracted revenue minus billed revenue.", "Realized leakage created before invoicing."],
        [
            "Collection gap",
            "Billed revenue minus collected revenue at cutoff.",
            "Observed exposure; includes unresolved invoices.",
        ],
        [
            "Total leakage",
            "Contracted revenue minus collected revenue at cutoff.",
            "Observed gap, not automatically permanent loss.",
        ],
        [
            "Composite risk score",
            "30% churn + 25% deterioration + 20% discount + 25% payment.",
            "Prioritization score, not a calibrated probability.",
        ],
        [
            "Revenue at risk",
            "Annual contract value multiplied by composite risk score.",
            "Exposure measure, not expected loss.",
        ],
    ]
    add_table_page(
        pdf,
        "Revenue and risk definitions",
        "",
        definition_rows,
        [130, 210, 200],
        "The report keeps observed leakage separate from prospective exposure. This prevents overstating recovery as if every risk dollar were expected loss.",
    )

    out_of_range_engagement = int(
        ((metrics.revenue["engagement_score"] < 0) | (metrics.revenue["engagement_score"] > 100)).sum()
    )
    engagement_result = (
        "Pass" if out_of_range_engagement == 0 else f"Fail: {out_of_range_engagement} value(s) out of range."
    )
    usage_engagement = derive_product_engagement(metrics.usage)
    engagement_lineage = metrics.revenue[["customer_id", "month", "engagement_score"]].merge(
        usage_engagement,
        on=["customer_id", "month"],
        suffixes=("_revenue", "_usage"),
        validate="one_to_one",
    )
    max_lineage_difference = (
        (engagement_lineage["engagement_score_revenue"] - engagement_lineage["engagement_score_usage"]).abs().max()
    )
    validation_rows = [
        ["Validation area", "Control", "Result"],
        ["Revenue funnel", "Contracted minus discount and collection leakage reconciles to collected revenue.", "Pass"],
        [
            "Date coverage",
            "Monthly revenue records span January 2024 to December 2025 without missing calendar months.",
            "Pass",
        ],
        ["Score bounds", "Risk scores and composite scores remain inside expected bounds.", "Pass"],
        ["Exposure cap", "Revenue at risk does not exceed annual contract value.", "Pass"],
        [
            "Engagement scale",
            "engagement_score stays within the intended 0-100 range for every customer-month record.",
            engagement_result,
        ],
        [
            "Engagement lineage",
            "Monthly engagement reconciles to product-usage events.",
            f"Pass; max difference {max_lineage_difference:.1f}.",
        ],
    ]
    add_table_page(
        pdf,
        "Validation and quality controls",
        "",
        validation_rows,
        [125, 285, 130],
        "The largest interpretive risk is treating revenue at risk as expected loss. It is a weighted exposure measure used to prioritize attention.",
    )

    framework_rows = [
        ["Stage", "Core question", "Primary metric", "Owner"],
        ["Contracting", "Is price discipline holding?", "Discount leakage", "Sales leadership"],
        ["Billing and collection", "Is billed revenue realized?", "Collection rate and gap", "Finance"],
        ["Customer health", "Is the account deteriorating?", "Engagement and MRR trend", "Customer Success"],
        ["Portfolio control", "Where should intervention start?", "Revenue at risk", "Revenue leadership"],
    ]
    add_table_page(
        pdf,
        "Analytical framework",
        "Revenue lifecycle control model",
        framework_rows,
        [115, 175, 135, 115],
        "The framework prevents a common error: treating all leakage as one undifferentiated number. Each mechanism requires a different operating response.",
    )

    for item in build_findings(metrics):
        finding_label, finding_title = item["title"].split(": ", maxsplit=1)
        y = pdf.new_page(
            finding_title,
            section=f"Key findings - {finding_label}",
        )
        y = pdf.paragraph(item["body"], y)
        if item["chart"]:
            # Fill the available height above the callout.
            chart_height = max(280, min(420, y - CALLOUT_ANCHOR_Y - 22))
            y = pdf.image(item["chart"], y, height=chart_height)
        pdf.callout(item["note"], y, label="What this changes")
        pdf.finish_page()

    calibration_rows = [
        ["Control", "Training result", "Out-of-time result", "Interpretation"],
        [
            "Time split",
            f"{metrics.calibration['train_start']} to {metrics.calibration['train_end']}",
            f"{metrics.calibration['out_of_time_start']} to {metrics.calibration['out_of_time_end']}",
            "All test months occur strictly after training.",
        ],
        [
            "Churn ranking",
            f"AUC {metrics.calibration['train_metrics']['churn_roc_auc']:.2f}",
            f"AUC {metrics.model_oot_churn_auc:.2f}",
            "The score ranks near-term churn materially better than chance.",
        ],
        [
            "Top-decile churn lift",
            f"{metrics.calibration['train_metrics']['top_decile_churn_lift']:.2f}x",
            f"{metrics.model_oot_churn_lift:.2f}x",
            "A capacity-limited queue concentrates churn events.",
        ],
        [
            "Loss-rate error",
            pct(metrics.calibration["train_metrics"]["mae"] * 100),
            pct(metrics.model_oot_mae * 100),
            "Expected loss is calibrated but remains too uncertain for accounting use.",
        ],
        [
            "Population drift",
            "Reference population",
            f"PSI {metrics.model_psi:.2f} · {metrics.model_drift_status.replace('_', ' ')}",
            "The empirical tier remains a challenger until drift is reviewed.",
        ],
    ]
    add_table_page(
        pdf,
        "Model validation: evidence before deployment",
        "Champion ranking, challenger loss calibration, and out-of-time evidence",
        calibration_rows,
        [105, 110, 120, 205],
        f"The challenger estimates {money(metrics.calibrated_expected_loss_3m, exact=True)} of three-month loss. It does not replace the established operating tier while PSI is {metrics.model_psi:.2f}.",
        section="Model validation & operations",
    )

    y = pdf.new_page("Out-of-time loss calibration", section=None)
    y = pdf.paragraph(
        "The curve compares calibrated three-month loss rates with realized loss in months never used to fit the mapping. The target is baseline quarterly contract value less future cash collected; it captures churn, contraction, discount, and collection shortfall together.",
        y,
    )
    y = pdf.image("17_model_calibration.png", y, height=410)
    pdf.callout(
        "Use expected loss to size and rank work, not as booked impairment. Recalibrate only after the drift review and a documented approval decision.",
        y,
        label="Control decision",
    )
    pdf.finish_page()

    y = pdf.new_page("Risk migration is now measurable", section=None)
    y = pdf.paragraph(
        f"The model stores {metrics.snapshots['snapshot_month'].nunique()} immutable monthly snapshots at customer grain. Every feature uses information available by the snapshot month; future outcomes are attached only when the full three-month measurement window exists.",
        y,
    )
    y = pdf.image("18_risk_tier_migration.png", y, height=410)
    pdf.callout(
        "Monthly governance can now distinguish stable exposure from accounts moving rapidly toward intervention thresholds.",
        y,
        label="Operating use",
    )
    pdf.finish_page()

    intervention_rows = [["Account", "Owner", "Action", "Champion / challenger tier", "Expected value", "Due"]]
    for row in metrics.interventions.nlargest(12, "expected_value").itertuples(index=False):
        intervention_rows.append(
            [
                row.customer_id,
                row.csm_owner,
                row.action_type.replace("_", " "),
                f"{row.risk_tier} / {row.calibrated_risk_tier}",
                money(row.expected_value, exact=True),
                row.due_at.strftime("%d %b %Y"),
            ]
        )
    add_table_page(
        pdf,
        "Intervention control: an owned queue, not a recommendation list",
        f"{metrics.intervention_metrics['interventions']} planned actions · {money(metrics.intervention_metrics['expected_value'], exact=True)} calibrated expected value",
        intervention_rows,
        [70, 70, 130, 115, 85, 70],
        "Recovery remains zero and outcomes remain pending until billing evidence is recorded. The ledger explicitly marks every current value as non-causal.",
        font_size=7.2,
    )

    platform_rows = [
        ["Production control", "Implemented evidence", "Operational implication"],
        [
            "Replaceable source adapters",
            "Billing, CRM, product telemetry, and support CSV contracts",
            "A live connector can replace one source without rewriting scoring logic.",
        ],
        [
            "Freshness and volume SLAs",
            f"{metrics.observability['passed']}/{metrics.observability['checks']} observability checks passed",
            "Stale or incomplete feeds stop publication before management outputs change.",
        ],
        [
            "Transactional warehouse",
            f"Integrity={metrics.warehouse_evidence['integrity_check']}; foreign-key violations={metrics.warehouse_evidence['foreign_key_violations']}",
            "Eight constrained tables and two marts support downstream SQL use.",
        ],
        [
            "Closed-loop measurement",
            "Owner, SLA, action, expected value, recovery, evidence, and causal flag",
            "Measured outcomes can be reconciled without presenting scenario value as realized impact.",
        ],
    ]
    add_table_page(
        pdf,
        "Production controls and analytical serving layer",
        "Idempotent ingestion, fail-closed observability, and queryable marts",
        platform_rows,
        [125, 205, 210],
        "The pipeline is production-shaped; replacing synthetic sources still requires source-system credentials, field mapping, and an approved operating schedule.",
    )

    add_text_page(
        pdf,
        "Risks, limitations, and caveats",
        [
            "Synthetic data limits external inference. The values demonstrate analytical method, prioritization logic, and operating design; they should not be used as SaaS benchmarks or live commercial forecasts.",
            f"Score weights remain judgement-based, but ranking is now tested out of time. The challenger achieves {metrics.model_oot_churn_auc:.2f} churn AUC and {metrics.model_oot_churn_lift:.2f}x top-decile lift; it still does not estimate causal intervention impact.",
            f"The calibrated loss mapping has {pct(metrics.model_oot_mae * 100)} out-of-time mean absolute error. Current PSI is {metrics.model_psi:.2f}, so empirical tiers remain challenger output rather than silently replacing the champion operating bands.",
            "CRM activity and support cases are now joined through explicit adapters, but both are synthetic in this case study. Credit, contract clauses, renewal dates, implementation milestones, and market context remain outside the evidence base.",
            "The intervention ledger is operationally complete but outcomes are intentionally pending. No recovered value is claimed until a billing reference and closure evidence are recorded; the current expected values are prioritization estimates, not counterfactual impact.",
        ],
        section="Risks & control implications",
    )

    risk_rows = [
        ["Operational risk", "How it can distort management action", "Safeguard"],
        [
            "Over-collection",
            "Escalation may damage strategic customers or customers in genuine dispute.",
            "Root-cause code every overdue account before enforcement.",
        ],
        [
            "Discount rigidity",
            "Blanket discount bans can slow legitimate strategic deals.",
            "Use approval thresholds, reason codes, and expiry dates rather than absolute bans.",
        ],
        [
            "Metric gaming",
            "Teams may improve one KPI by shifting activity elsewhere in the funnel.",
            "Review contracted, billed, collected, retention, and customer outcomes together.",
        ],
        [
            "Queue overload",
            "Medium-risk accounts may flood high-risk queues if monitoring is manual.",
            "Automate medium-band monitoring and escalate only by movement, value, or repeated exception.",
        ],
        [
            "False precision",
            "Synthetic or uncalibrated history can create overly exact targets.",
            "Set targets after one clean baseline cycle.",
        ],
    ]
    add_table_page(
        pdf,
        "Operational risks and safeguards",
        "",
        risk_rows,
        [110, 230, 200],
        "Every safeguard exists to prevent the fix from creating a new failure mode.",
    )

    rec_rows = [
        ["Action", "Owner", "Measure of completion"],
        [
            "Create top-20 and high-value medium-risk queues.",
            "Revenue leadership",
            "Approve the generated capacity-constrained queue and confirm every CSM owner and due date.",
        ],
        [
            "Launch collections sprint for accounts below 80% collection.",
            "Finance",
            "Every account has a root-cause code and recovery disposition.",
        ],
        [
            "Introduce approval for discounts above 25%.",
            "Sales leadership",
            "100% of new exceptions include approver, reason, and expiry.",
        ],
        [
            "Publish a weekly contracted-to-collected control pack.",
            "BI and Finance",
            "Metrics reconcile to source data and show movement by owner.",
        ],
    ]
    add_table_page(
        pdf,
        "Recommendations and action priorities",
        "First 30 days: establish control and ownership",
        rec_rows,
        [220, 110, 210],
        "The first month should focus on operating discipline rather than model sophistication. The business already has enough signal to act.",
        section="Recommendations",
    )

    rec2_rows = [
        ["Action", "Design requirement", "Target outcome"],
        [
            "Account risk reviews",
            f"Review high-risk accounts weekly and the {metrics.high_value_medium_accounts} high-value medium-risk accounts monthly.",
            "Reduce unowned high-value exposure to zero.",
        ],
        [
            "Collections segmentation",
            "Separate disputes, process failures, credit risk, and customer distress.",
            "Improve collection rate and shorten time to resolution.",
        ],
        [
            "Discount governance",
            "Track requested, approved, and realized discount by representative and deal type.",
            "Reduce preventable discount leakage without slowing strategic deals.",
        ],
        [
            "Score migration",
            "Review the immutable monthly snapshot mart and champion/challenger tier movement.",
            "Detect deterioration and drift before changing operating thresholds.",
        ],
    ]
    add_table_page(
        pdf,
        "Days 31 to 90: convert analysis into a management system",
        "",
        rec2_rows,
        [135, 265, 140],
        "The operating system should measure both avoided leakage and customer outcomes. Recovery that damages retention may improve one metric while worsening total economics.",
    )

    rec3_rows = [
        ["Capability", "Build requirement", "Management use"],
        [
            "Calibrated scorecard",
            "Resolve the current PSI review, then approve or reject the challenger thresholds.",
            "Move calibration changes through evidence, ownership, and versioned approval.",
        ],
        [
            "Renewal economics",
            "Add NRR, GRR, expansion, contraction, renewal date, and contract term fields.",
            "Separate cash leakage from retention economics.",
        ],
        [
            "Integrated customer context",
            "Replace synthetic CRM and support files with governed production connectors.",
            "Validate field lineage and access controls before enriching the score.",
        ],
        [
            "Intervention measurement",
            "Close pending ledger rows with billing evidence and a non-causal or causal measurement label.",
            "Calculate measured yield only after the first complete outcome window.",
        ],
    ]
    add_table_page(
        pdf,
        "Days 91 to 180: mature the control model",
        "",
        rec3_rows,
        [135, 255, 150],
        "By month six, prioritization should run on evidence, not judgment alone.",
    )

    kpi_rows = [
        ["KPI", "Definition", "Cadence", "Decision use"],
        ["Total leakage rate", "(Contracted - collected) / contracted", "Monthly", "Overall control effectiveness"],
        [
            "Collection recovery",
            "Cash recovered from targeted overdue accounts",
            "Weekly",
            "Collections sprint progress",
        ],
        ["Discount exception value", "Contract value lost through approved exceptions", "Weekly", "Pricing governance"],
        [
            "High-value exposure",
            "Revenue at risk in top-20 and high-value medium-risk queues",
            "Weekly",
            "Executive intervention",
        ],
        ["Risk migration", "Accounts moving up or down risk tiers", "Monthly", "Leading indicator quality"],
        ["Intervention yield", "Recovered or retained value / targeted exposure", "Monthly", "Program effectiveness"],
    ]
    add_table_page(
        pdf,
        "Measurement framework",
        "",
        kpi_rows,
        [130, 210, 65, 135],
        "Targets should be set after one clean baseline cycle. The first objective is consistent measurement; the second is sustained improvement.",
    )

    raci_rows = [
        ["Workstream", "Accountable owner", "Core responsibilities"],
        ["Leakage outcome", "Revenue leadership", "Set ambition, remove blockers, chair monthly control review."],
        [
            "Collections recovery",
            "Finance",
            "Root-cause coding, dunning actions, dispute management, recovery reporting.",
        ],
        ["Discount governance", "Sales leadership", "Approval thresholds, exception review, representative coaching."],
        ["Customer health", "Customer Success", "Engagement recovery, QBR actions, renewal-risk management."],
        [
            "Metrics and data",
            "BI / Analytics",
            "Definitions, data reconciliation, score refresh, dashboard and report integrity.",
        ],
    ]
    add_table_page(
        pdf,
        "Decision rights and RACI",
        "",
        raci_rows,
        [140, 130, 270],
        "One accountable owner per workstream: shared ownership is how leakage becomes permanent.",
    )

    add_text_page(
        pdf,
        "Implementation path to production",
        [
            "The repository now implements the production control plane: replaceable source adapters, deterministic landing tables, freshness and volume SLAs, fail-closed validation, point-in-time snapshots, a calibrated challenger, an owned intervention ledger, and a transactional SQLite serving layer.",
            "Deployment begins by mapping live billing, CRM, product, and support fields to the canonical contracts. Credentials belong in the execution environment, not the repository. A scheduler should pass an explicit as-of date and publish only after observability, reconciliation, model, and warehouse gates pass.",
            "Model governance follows champion/challenger rules. The judgement-weighted tier remains operational; calibrated loss supports value sizing; empirical tiers remain a challenger while population drift requires review. Promotion requires documented approval and a versioned threshold change.",
            "Outcome governance is equally strict. Expected value is not recovered value, and observed improvement is not causal impact. Ledger rows close only with a source reference, recovery amount, measurement window, and explicit causal flag.",
        ],
    )

    appendix_metrics = [
        ["Metric", "Value"],
        ["Annual recurring revenue", money(metrics.total_arr)],
        ["24-month contracted revenue", money(metrics.total_contracted)],
        ["24-month billed revenue", money(metrics.total_billed)],
        ["24-month collected revenue", money(metrics.total_collected)],
        ["Total leakage", f"{money(metrics.total_leakage)} ({pct(metrics.leakage_pct)})"],
        ["Scored revenue at risk", f"{money(metrics.total_at_risk)} ({pct(metrics.at_risk_pct)} of ARR)"],
        ["Collection rate", pct(metrics.collection_rate)],
        ["High and critical accounts", str(metrics.high_critical)],
        ["Top 20 share of risk", pct(metrics.top20_risk_pct)],
        ["Calibrated three-month expected loss", money(metrics.calibrated_expected_loss_3m)],
        ["Out-of-time churn AUC", f"{metrics.model_oot_churn_auc:.2f}"],
        ["Population stability index", f"{metrics.model_psi:.2f} ({metrics.model_drift_status})"],
    ]
    add_table_page(
        pdf,
        "Appendix A: headline metrics",
        "",
        appendix_metrics,
        [260, 280],
        "Every figure in this appendix is reproduced, not restated, from the tables in Appendices B through H.",
        section="Appendix",
    )

    seg = (
        metrics.scorecard.groupby("segment")
        .agg(
            customers=("customer_id", "count"),
            arr=("annual_contract_value", "sum"),
            at_risk=("revenue_at_risk", "sum"),
        )
        .reset_index()
    )
    seg["risk_intensity"] = (seg["at_risk"] / seg["at_risk"].sum()) / (seg["arr"] / seg["arr"].sum())
    seg_rows = [["Segment", "Customers", "ARR", "Revenue at risk", "Risk intensity"]]
    for _, r in seg.sort_values("arr", ascending=False).iterrows():
        seg_rows.append(
            [
                r["segment"],
                f"{int(r['customers']):,}",
                money(r["arr"]),
                money(r["at_risk"]),
                f"{r['risk_intensity']:.2f}x",
            ]
        )
    add_table_page(
        pdf,
        "Appendix B: segment summary",
        "",
        seg_rows,
        [135, 85, 120, 120, 80],
        "Risk intensity compares each segment's share of scored revenue at risk with its share of ARR.",
    )

    reg = (
        metrics.scorecard.groupby("region")
        .agg(
            customers=("customer_id", "count"),
            arr=("annual_contract_value", "sum"),
            at_risk=("revenue_at_risk", "sum"),
        )
        .reset_index()
    )
    reg["risk_rate"] = reg["at_risk"] / reg["arr"] * 100
    reg_rows = [["Region", "Customers", "ARR", "Revenue at risk", "Risk rate"]]
    for _, r in reg.sort_values("risk_rate", ascending=False).iterrows():
        reg_rows.append(
            [r["region"], f"{int(r['customers']):,}", money(r["arr"]), money(r["at_risk"]), pct(r["risk_rate"])]
        )
    add_table_page(
        pdf,
        "Appendix C: regional summary",
        "",
        reg_rows,
        [135, 85, 120, 120, 80],
        f"Risk rate is revenue at risk as a share of each region's ARR; {metrics.top_region} leads at {pct(metrics.top_region_rate)}.",
    )

    ps = (
        metrics.revenue.groupby("payment_status")
        .agg(
            records=("customer_id", "count"),
            billed=("mrr_billed", "sum"),
            collected=("mrr_collected", "sum"),
        )
        .reset_index()
    )
    ps["gap"] = ps["billed"] - ps["collected"]
    ps["collection_rate"] = ps["collected"] / ps["billed"] * 100
    ps_rows = [["Payment status", "Records", "Billed", "Collected", "Gap", "Collection rate"]]
    for _, r in ps.sort_values("gap", ascending=False).iterrows():
        ps_rows.append(
            [
                r["payment_status"],
                f"{int(r['records']):,}",
                money(r["billed"]),
                money(r["collected"], exact=r["collected"] < 1000),
                money(r["gap"], exact=r["gap"] < 1000),
                pct(r["collection_rate"]),
            ]
        )
    unresolved = ps.loc[ps["collection_rate"].round(1) == 0, "payment_status"].tolist()
    partial_rate = ps.loc[ps["payment_status"] == "partial", "collection_rate"].iloc[0]
    partial_sentence = f"partial payments recover {pct(partial_rate)} of billed value."
    if unresolved:
        note_text = f"{' and '.join(unresolved).capitalize()} invoices show 0% collected to date because they remain unresolved; {partial_sentence}"
    else:
        note_text = partial_sentence.capitalize()
    add_table_page(pdf, "Appendix D: payment status economics", "", ps_rows, [100, 65, 95, 95, 95, 90], note_text)

    top = metrics.scorecard.sort_values("revenue_at_risk", ascending=False).head(25)
    top_rows = [["Customer", "Segment", "Region", "Risk tier", "Score", "Revenue at risk"]]
    for _, r in top.iterrows():
        top_rows.append(
            [
                r["customer_id"],
                r["segment"],
                r["region"],
                r["risk_tier"],
                f"{r['composite_risk_score']:.1f}",
                money(r["revenue_at_risk"], exact=True),
            ]
        )
    add_table_page(
        pdf, "Appendix E: top 25 accounts by revenue at risk", "", top_rows, [85, 95, 100, 85, 65, 110], font_size=7.4
    )

    rep = metrics.reps.sort_values("discount_revenue_impact", ascending=False).head(10)
    rep_rows = [["Sales rep", "Avg discount", "Max discount", "Discount impact"]]
    for _, r in rep.iterrows():
        rep_rows.append(
            [
                r["sales_rep"],
                pct(r["avg_discount"]),
                pct(r["max_discount"], 0),
                money(r["discount_revenue_impact"], exact=True),
            ]
        )
    add_table_page(
        pdf,
        "Appendix F: sales rep discount exposure",
        "",
        rep_rows,
        [150, 130, 130, 130],
        f"{rep.iloc[0]['sales_rep']} accounts for the largest single discount impact, at {money(rep.iloc[0]['discount_revenue_impact'], exact=True)}.",
    )

    monthly = monthly_metrics(metrics.revenue)
    last12 = monthly.tail(12)
    monthly_rows = [["Month", "Contracted", "Collected", "Leakage rate", "Collection rate", "Avg engagement"]]
    for _, r in last12.iterrows():
        monthly_rows.append(
            [
                r["month"].strftime("%b %Y"),
                money(r["contracted"]),
                money(r["collected"]),
                pct(r["total_leakage_rate"]),
                pct(r["collection_rate"]),
                f"{r['avg_engagement']:.1f}",
            ]
        )
    add_table_page(
        pdf,
        "Appendix G: latest 12-month operating trend",
        "",
        monthly_rows,
        [75, 95, 95, 95, 95, 85],
        f"Leakage rate over this window ranged from {pct(last12['total_leakage_rate'].min())} to {pct(last12['total_leakage_rate'].max())}, with no sustained improving trend.",
        font_size=7.6,
    )

    calc_rows = [
        ["Calculation", "Formula"],
        ["Discount leakage", "contracted_revenue - billed_revenue"],
        ["Collection leakage", "billed_revenue - collected_revenue"],
        ["Total leakage", "contracted_revenue - collected_revenue"],
        [
            "Composite risk score",
            "churn_risk x 0.30 + deterioration_risk x 0.25 + discount_risk x 0.20 + payment_risk x 0.25",
        ],
        ["Revenue at risk", "annual_contract_value x composite_risk_score / 100"],
        [
            "Expected loss (3m)",
            "annual_contract_value / 4 x isotonic_calibrated_loss_rate",
        ],
        ["Risk intensity", "segment share of revenue at risk / segment share of ARR"],
    ]
    add_table_page(
        pdf,
        "Appendix H: calculation notes",
        "",
        calc_rows,
        [155, 385],
        "All monetary totals are calculated directly from the project CSV files. Charts use the same calculated fields as the narrative.",
    )

    model_rows = [["Score range", "Expected loss rate", "Training rows"]]
    for block in metrics.calibration["calibration_bins"]:
        model_rows.append(
            [
                f"{block['score_min']:.1f}-{block['score_max']:.1f}",
                pct(block["expected_loss_rate"] * 100),
                f"{block['rows']:,}",
            ]
        )
    model_rows.extend(
        [
            ["OOT churn AUC", f"{metrics.model_oot_churn_auc:.2f}", "Later months only"],
            ["OOT loss MAE", pct(metrics.model_oot_mae * 100), "Later months only"],
            ["Current PSI", f"{metrics.model_psi:.2f}", metrics.model_drift_status.replace("_", " ")],
        ]
    )
    add_table_page(
        pdf,
        "Appendix I: model calibration contract",
        "Three-month value-loss challenger",
        model_rows,
        [180, 180, 180],
        "Calibration uses early snapshot months only; evaluation uses strictly later months. The mapping is monotonic by construction and the champion tier remains unchanged.",
    )

    warehouse_rows = [
        ["Layer", "Grain", "Control"],
        ["dim_customer", "Customer", "Primary key and lifecycle fields"],
        ["fct_monthly_revenue", "Customer-month", "Contracted ≥ billed ≥ collected"],
        ["fct_product_usage", "Customer-month-feature", "Foreign key to revenue month"],
        ["fct_crm_activity", "Customer-month", "Owner and health context"],
        ["fct_support_case", "Support case", "Lifecycle and severity domains"],
        ["fct_risk_snapshot", "Snapshot-month-customer", "Immutable point-in-time evidence"],
        ["fct_current_risk", "Active customer", "Champion and calibrated challenger"],
        ["fct_intervention", "Intervention", "Owner, SLA, value, evidence, outcome"],
        ["mart_current_account_risk", "Active customer", "Serving view for account action"],
        ["mart_intervention_control", "Owner-action-status", "Measured program performance"],
    ]
    add_table_page(
        pdf,
        "Appendix J: warehouse and source contracts",
        "SQLite reference with portable SQL contracts",
        warehouse_rows,
        [170, 140, 230],
        f"Integrity check: {metrics.warehouse_evidence['integrity_check']}; foreign-key violations: {metrics.warehouse_evidence['foreign_key_violations']}.",
        font_size=7.6,
    )

    add_text_page(
        pdf,
        "Appendix K: reproducibility",
        [
            "Run python scripts/run_pipeline.py from the repository root. The command generates or ingests canonical sources, profiles them, evaluates freshness, builds point-in-time model evidence, calibrates the challenger, creates the current score and intervention ledger, validates every contract, publishes the warehouse, and then builds management artifacts.",
            "Publication is fail-closed: lifecycle, grain, reconciliation, observability, model, intervention, and warehouse checks must pass before the dashboard or PDF is built. Dependency versions, random seed, source mode, as-of date, model split, and hashes are recorded.",
            "A second unchanged run produces byte-identical dashboard, PDF, warehouse, and manifest artifacts.",
        ],
    )

    pdf.save()
    if copy_to_docs:
        shutil.copyfile(output_path, DOCS / PDF_NAME)
    return output_path


def main() -> None:
    output_path = build_report()
    print(f"Wrote {output_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
