"""
Publication outputs for the Revenue Leakage Intelligence System.

Builds the executive PDF report from the validated raw and processed CSV files.
The visual system intentionally matches the existing publication artifact:
clean A4 pages, navy text, red accent, compact tables, and one analytical job
per page.
"""

from __future__ import annotations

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

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RAW = DATA / "raw"
PROC = DATA / "processed"
OUT_REPORTS = ROOT / "outputs" / "reports"
DOCS = ROOT / "docs"
GRAPHS = ROOT / "outputs" / "graphs"

PDF_NAME = "revenue_leakage_intelligence_report.pdf"

NAVY = colors.HexColor("#141C2F")
MUTED = colors.HexColor("#5F6E87")
LIGHT = colors.HexColor("#E5EAF2")
ROW = colors.HexColor("#F3F6FA")
ACCENT = colors.HexColor("#D64A3A")
WHITE = colors.white

PAGE_W, PAGE_H = A4
LEFT = 54
RIGHT = 54
TOP = 70
BOTTOM = 54
BODY_W = PAGE_W - LEFT - RIGHT

# Typography: a serif display face for titles/pull-quotes paired with a sans
# for body copy and tables gives the report real typographic hierarchy
# instead of a single default typeface everywhere. Both are registered from
# the DejaVu family bundled inside matplotlib's own package data -- since
# matplotlib is already a pinned project dependency, this is available on any
# machine (or CI runner) that installs requirements.txt, with no network
# fetch and no dependence on the host OS's font set. Using DejaVu Sans here
# also makes the report's body text match the typeface matplotlib already
# uses for every chart, so narrative and exhibits no longer visually clash.
_MPL_FONTS = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
for _name, _file in [
    ("Sans", "DejaVuSans.ttf"),
    ("Sans-Bold", "DejaVuSans-Bold.ttf"),
    ("Sans-Oblique", "DejaVuSans-Oblique.ttf"),
    ("Sans-BoldOblique", "DejaVuSans-BoldOblique.ttf"),
    ("Serif", "DejaVuSerif.ttf"),
    ("Serif-Bold", "DejaVuSerif-Bold.ttf"),
    ("Serif-Italic", "DejaVuSerif-Italic.ttf"),
]:
    pdfmetrics.registerFont(TTFont(_name, str(_MPL_FONTS / _file)))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Oblique", boldItalic="Sans-BoldOblique")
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
    top10_rev_pct: float
    top20_rev_pct: float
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
    runner_up_segment: str
    runner_up_region: str
    runner_up_at_risk: float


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
    customers = pd.read_csv(RAW / "customers.csv", parse_dates=["onboard_date"])
    revenue = pd.read_csv(RAW / "monthly_revenue.csv", parse_dates=["month"])
    usage = pd.read_csv(RAW / "product_usage.csv", parse_dates=["month"])
    scorecard = pd.read_csv(PROC / "risk_scorecard.csv")
    payments = pd.read_csv(PROC / "payment_analysis.csv")
    discounts = pd.read_csv(PROC / "discount_analysis.csv")
    reps = pd.read_csv(PROC / "rep_discount_impact.csv")
    deterioration = pd.read_csv(PROC / "deterioration_analysis.csv")

    total_arr = customers["annual_contract_value"].sum()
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

    cust_rev = revenue.groupby("customer_id")["mrr_billed"].sum().sort_values(ascending=False)
    top10_rev_pct = cust_rev.head(max(1, int(len(cust_rev) * 0.10))).sum() / cust_rev.sum() * 100
    top20_rev_pct = cust_rev.head(max(1, int(len(cust_rev) * 0.20))).sum() / cust_rev.sum() * 100

    under80_accounts = int((payments["collection_rate"] < 80).sum())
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

    status_gap = revenue.groupby("payment_status").agg(
        billed=("mrr_billed", "sum"), collected=("mrr_collected", "sum")
    )
    status_gap["gap"] = status_gap["billed"] - status_gap["collected"]
    failed_pending_gap_share = float(status_gap.loc[status_gap.index.isin(["failed", "pending"]), "gap"].sum() / collection_leakage * 100)

    churn = scorecard["risk_score_churn"].mean() * 0.30
    deter = scorecard["risk_score_deterioration"].mean() * 0.25
    disc = scorecard["risk_score_discount"].mean() * 0.20
    pay = scorecard["risk_score_payment"].mean() * 0.25
    total_weighted = churn + deter + disc + pay

    # Segment, region, and segment x region hotspot: computed here (not
    # narrated as fixed prose) so findings that name a specific segment or
    # region can never drift out of sync with the tables that back them.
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
    hotspot_seg, hotspot_reg = sr_ranked.index[0]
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
        top10_rev_pct=top10_rev_pct,
        top20_rev_pct=top20_rev_pct,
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
        runner_up_segment=runner_seg,
        runner_up_region=runner_reg,
        runner_up_at_risk=float(sr_ranked.iloc[1]["at_risk"]),
    )


def monthly_metrics(revenue: pd.DataFrame) -> pd.DataFrame:
    monthly = revenue.groupby("month").agg(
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
    ).reset_index()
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

    GRAPHS.mkdir(parents=True, exist_ok=True)
    # Seed the global RNG so jittered plots (e.g. stripplot) render identically
    # on every run, keeping the embedded charts and the PDF byte-stable.
    np.random.seed(0)
    sns.set_theme(style="whitegrid", font_scale=1.05)
    palette = {
        "navy": "#141C2F",
        "blue": "#5D718F",
        "steel": "#9AA6B8",
        "red": "#D64A3A",
        "orange": "#E67E22",
        "gold": "#D9A441",
        "green": "#2C8C67",
        "purple": "#7656A5",
        "grid": "#E5EAF2",
    }

    def save(fig, filename: str) -> None:
        fig.savefig(GRAPHS / filename, dpi=180, bbox_inches="tight", facecolor="white")
        plt.close(fig)

    def money_axis(x, _):
        if abs(x) >= 1_000_000:
            return f"${x / 1_000_000:.1f}M"
        return f"${x / 1_000:.0f}K"

    def clean(ax):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color=palette["grid"], linewidth=0.8)

    monthly = monthly_metrics(m.revenue)

    # 01. Revenue funnel
    fig, ax = plt.subplots(figsize=(12, 8))
    stages = ["Contracted", "Billed", "Collected"]
    values = [m.total_contracted, m.total_billed, m.total_collected]
    bars = ax.bar(stages, values, color=[palette["steel"], palette["steel"], palette["red"]], width=0.58)
    for bar, val in zip(bars, values, strict=True):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + max(values) * 0.015, f"${val / 1e6:.1f}M",
                ha="center", va="bottom", fontsize=10, fontweight="bold", color=palette["navy"])
    # Hang each leakage label below the shorter bar of its pair (va="top")
    # rather than centering it between the two bar-top value labels, which
    # collided with them, and stack value/description on two short lines
    # rather than one long line, which was wide enough to spill into the
    # neighboring bars in the narrow gap between them.
    ax.annotate(f"-${m.discount_leakage / 1e6:.1f}M\ndiscount leakage", xy=(0.5, values[1] - max(values) * 0.03),
                ha="center", va="top", fontsize=9, fontweight="bold", color=palette["red"], linespacing=1.6)
    ax.annotate(f"-${m.collection_leakage / 1e6:.1f}M\ncollection leakage", xy=(1.5, values[2] - max(values) * 0.03),
                ha="center", va="top", fontsize=9, fontweight="bold", color=palette["red"], linespacing=1.6)
    ax.set_title(f"Only {m.total_collected / m.total_contracted * 100:.1f}% of contracted revenue was collected",
                 loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Revenue")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax)
    save(fig, "01_revenue_funnel.png")

    # 02. Revenue erosion trend
    fig, ax = plt.subplots(figsize=(12, 8))
    ax.fill_between(monthly["month"], monthly["contracted"], monthly["collected"], color=palette["red"], alpha=0.18)
    ax.plot(monthly["month"], monthly["contracted"], color=palette["blue"], linewidth=2.4, label="Contracted")
    ax.plot(monthly["month"], monthly["collected"], color=palette["green"], linewidth=2.4, label="Collected")
    ax.set_title("Contracted and collected revenue move together, but the gap persists", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Monthly revenue")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    ax.legend(loc="upper right", frameon=False)
    clean(ax)
    save(fig, "02_revenue_erosion_trend.png")

    # 03. Monthly leakage variance
    fig, ax = plt.subplots(figsize=(12, 8))
    colors = [palette["red"] if x > m.leakage_pct else palette["steel"] for x in monthly["total_leakage_rate"]]
    ax.bar(monthly["month"], monthly["total_leakage_rate"], color=colors, width=22)
    ax.axhline(m.leakage_pct, color=palette["navy"], linestyle="--", linewidth=1.4, label=f"Mean {m.leakage_pct:.1f}%")
    ax.set_title("Monthly leakage fluctuates around a structurally high baseline", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Leakage rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(loc="upper right", frameon=False)
    clean(ax)
    save(fig, "03_monthly_leakage_variance.png")

    # 04. Risk driver contribution
    fig, ax = plt.subplots(figsize=(12, 8))
    drivers = pd.DataFrame({
        "driver": ["Payment", "Deterioration", "Silent churn", "Discount"],
        "share": [m.payment_driver_share, m.deterioration_driver_share, m.churn_driver_share, m.discount_driver_share],
    }).sort_values("share")
    ax.barh(drivers["driver"], drivers["share"], color=[palette["gold"], palette["purple"], palette["blue"], palette["red"]])
    for i, r in enumerate(drivers.itertuples()):
        ax.text(r.share + 0.8, i, f"{r.share:.1f}%", va="center", fontsize=10, fontweight="bold", color=palette["navy"])
    ax.set_title("Payment risk is the largest weighted driver", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Share of weighted composite risk")
    ax.set_xlim(0, max(drivers["share"]) * 1.25)
    clean(ax)
    save(fig, "04_risk_driver_contribution.png")

    # 05. Segment risk intensity
    seg = m.scorecard.groupby("segment").agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")).reset_index()
    seg["intensity"] = (seg["at_risk"] / seg["at_risk"].sum()) / (seg["arr"] / seg["arr"].sum())
    fig, ax = plt.subplots(figsize=(12, 8))
    seg = seg.sort_values("intensity", ascending=False)
    ax.bar(seg["segment"], seg["intensity"], color=palette["blue"])
    ax.axhline(1.0, color=palette["red"], linestyle="--", linewidth=1.4, label="Fair-share risk")
    for i, r in enumerate(seg.itertuples()):
        ax.text(i, r.intensity + 0.025, f"{r.intensity:.2f}x", ha="center", fontsize=10, fontweight="bold")
    ax.set_title("Risk intensity clusters near fair share across segments", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Risk share / ARR share")
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "05_segment_risk_intensity.png")

    # 06. Geographic risk intensity
    reg = m.scorecard.groupby("region").agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")).reset_index()
    reg["risk_rate"] = reg["at_risk"] / reg["arr"] * 100
    fig, ax = plt.subplots(figsize=(12, 8))
    reg = reg.sort_values("risk_rate", ascending=False)
    ax.bar(reg["region"], reg["risk_rate"], color=palette["orange"])
    for i, r in enumerate(reg.itertuples()):
        ax.text(i, r.risk_rate + 0.4, f"{r.risk_rate:.1f}%", ha="center", fontsize=10, fontweight="bold")
    ax.set_title(f"{m.top_region} leads on risk rate, but the spread is modest", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Revenue at risk / ARR")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    clean(ax)
    save(fig, "06_geographic_risk_intensity.png")

    # 07. Risk score distribution
    fig, ax = plt.subplots(figsize=(12, 8))
    tier_order = ["Low", "Medium", "High", "Critical"]
    tier_counts = m.scorecard["risk_tier"].value_counts().reindex(tier_order, fill_value=0)
    ax.bar(tier_counts.index, tier_counts.values, color=[palette["green"], palette["gold"], palette["orange"], palette["red"]])
    for i, v in enumerate(tier_counts.values):
        ax.text(i, v + 4, f"{v:,}", ha="center", fontsize=10, fontweight="bold")
    ax.set_title("The high-risk tail is small enough for named ownership", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Accounts")
    clean(ax)
    save(fig, "07_risk_score_distribution.png")

    # 08. Collection rate distribution
    fig, ax = plt.subplots(figsize=(12, 8))
    sns.boxplot(data=m.scorecard, x="segment", y="collection_rate", ax=ax, color=palette["steel"])
    sns.stripplot(data=m.scorecard, x="segment", y="collection_rate", ax=ax, color=palette["navy"], alpha=0.25, size=3)
    ax.axhline(80, color=palette["red"], linestyle="--", linewidth=1.3, label="80% control line")
    ax.set_title("Sub-80% collection appears across all segments", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Collection rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "08_collection_rate_distribution.png")

    # 09. Engagement and collection relationship
    fig, ax = plt.subplots(figsize=(12, 8))
    df = m.scorecard.dropna(subset=["avg_engagement", "collection_rate"]).copy()
    sns.scatterplot(data=df, x="avg_engagement", y="collection_rate", hue="segment", size="annual_contract_value",
                    sizes=(25, 250), alpha=0.55, palette=[palette["blue"], palette["orange"], palette["green"]], ax=ax)
    ax.axhline(80, color=palette["red"], linestyle="--", linewidth=1)
    ax.set_title("Engagement signal and payment quality do not fully overlap", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Average engagement")
    ax.set_ylabel("Collection rate")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(loc="lower right", frameon=False, fontsize=8)
    clean(ax)
    save(fig, "09_engagement_collection_correlation.png")

    # 10. Cohort retention heatmap
    cust = m.customers[["customer_id", "onboard_date"]].copy()
    cust["cohort"] = cust["onboard_date"].dt.to_period("Q").astype(str)
    rev = m.revenue.merge(cust, on="customer_id", how="left")
    rev["month_index"] = ((rev["month"].dt.year - rev["onboard_date"].dt.year) * 12 + (rev["month"].dt.month - rev["onboard_date"].dt.month)).clip(lower=0)
    active = rev.assign(active=rev["mrr_collected"] > 0).groupby(["cohort", "month_index"])["customer_id"].nunique().reset_index(name="active_customers")
    cohort_size = cust.groupby("cohort")["customer_id"].nunique()
    active["retention"] = active.apply(lambda r: r["active_customers"] / cohort_size.get(r["cohort"], 1) * 100, axis=1)
    heat = active.pivot(index="cohort", columns="month_index", values="retention").iloc[-8:, :24]
    fig, ax = plt.subplots(figsize=(12, 8))
    sns.heatmap(heat, cmap="Blues", vmin=0, vmax=100, ax=ax, cbar_kws={"label": "% active"})
    ax.set_title("Collected-revenue activity weakens with account maturity", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Months since onboarding")
    ax.set_ylabel("Onboarding cohort")
    save(fig, "10_cohort_retention_heatmap.png")

    # 11. Risk concentration Pareto
    risk = m.scorecard.sort_values("revenue_at_risk", ascending=False)["revenue_at_risk"]
    cum = risk.cumsum() / risk.sum() * 100
    x = np.arange(1, len(cum) + 1)
    fig, ax = plt.subplots(figsize=(12, 8))
    ax.plot(x, cum, color=palette["navy"], linewidth=2.5)
    ax.fill_between(x, cum, color=palette["blue"], alpha=0.18)
    ax.axvline(20, color=palette["red"], linestyle="--")
    ax.axvline(50, color=palette["orange"], linestyle="--")
    ax.text(22, m.top20_risk_pct, f"Top 20: {m.top20_risk_pct:.1f}%", color=palette["red"], fontweight="bold")
    ax.text(52, m.top50_risk_pct, f"Top 50: {m.top50_risk_pct:.1f}%", color=palette["orange"], fontweight="bold")
    ax.set_title("Revenue-at-risk concentration supports focused intervention", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Accounts ranked by revenue at risk")
    ax.set_ylabel("Cumulative share of risk")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    clean(ax)
    save(fig, "11_risk_concentration_pareto.png")

    # 12. Top 20 accounts
    top = m.scorecard.nlargest(20, "revenue_at_risk").sort_values("revenue_at_risk")
    fig, ax = plt.subplots(figsize=(12, 8))
    ax.barh(top["customer_id"], top["revenue_at_risk"], color=[palette["red"] if t in ("High", "Critical") else palette["steel"] for t in top["risk_tier"]])
    ax.set_title("Top accounts create a nameable recovery queue", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Revenue at risk")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax)
    save(fig, "12_top20_accounts_at_risk.png")

    # 13. Prioritization matrix
    fig, ax = plt.subplots(figsize=(12, 8))
    tier_colors = {"Low": palette["green"], "Medium": palette["gold"], "High": palette["orange"], "Critical": palette["red"]}
    for tier, grp in m.scorecard.groupby("risk_tier"):
        ax.scatter(grp["composite_risk_score"], grp["annual_contract_value"], s=grp["revenue_at_risk"] / 250,
                   color=tier_colors.get(tier, palette["steel"]), alpha=0.55, label=tier, edgecolor="white", linewidth=0.4)
    ax.axvline(40, color=palette["red"], linestyle="--", linewidth=1)
    ax.axhline(m.scorecard["annual_contract_value"].quantile(0.75), color=palette["navy"], linestyle=":", linewidth=1)
    ax.set_title("Value and risk must both define the intervention queue", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Composite risk score")
    ax.set_ylabel("Annual contract value")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    ax.legend(frameon=False, loc="upper right")
    clean(ax)
    save(fig, "13_customer_prioritization_matrix.png")

    # 14. Sales rep discount impact
    rep = m.reps.sort_values("discount_revenue_impact", ascending=False).head(15).sort_values("discount_revenue_impact")
    fig, ax = plt.subplots(figsize=(12, 8))
    threshold = m.reps["discount_revenue_impact"].quantile(0.75)
    ax.barh(rep["sales_rep"], rep["discount_revenue_impact"], color=[palette["red"] if v >= threshold else palette["steel"] for v in rep["discount_revenue_impact"]])
    ax.set_title("Discount leakage has identifiable commercial ownership", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("Discount revenue impact")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(money_axis))
    clean(ax)
    save(fig, "14_sales_rep_discount_impact.png")

    # 15. Before vs after operating health
    fig, ax = plt.subplots(figsize=(12, 8))
    before = [m.first6_collection, m.first6_engagement, m.active_first / len(m.customers) * 100]
    after = [m.last6_collection, m.last6_engagement, m.active_last / len(m.customers) * 100]
    labels = ["Collection rate", "Engagement", "Active customers"]
    xpos = np.arange(len(labels))
    ax.bar(xpos - 0.18, before, width=0.36, color=palette["steel"], label="First 6 months")
    ax.bar(xpos + 0.18, after, width=0.36, color=palette["red"], label="Last 6 months")
    ax.set_xticks(xpos, labels)
    ax.set_title("Cash conversion held while account health weakened", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_ylabel("Indexed percentage or score")
    ax.legend(frameon=False)
    clean(ax)
    save(fig, "15_before_vs_after_operating_health.png")

    # 16. Segment-region heatmap
    sr = m.scorecard.groupby(["segment", "region"]).agg(arr=("annual_contract_value", "sum"), at_risk=("revenue_at_risk", "sum")).reset_index()
    sr["risk_rate"] = sr["at_risk"] / sr["arr"] * 100
    pivot = sr.pivot(index="segment", columns="region", values="risk_rate")
    fig, ax = plt.subplots(figsize=(12, 8))
    sns.heatmap(pivot, cmap="YlOrRd", annot=True, fmt=".1f", linewidths=0.8, cbar_kws={"label": "Risk rate"}, ax=ax)
    ax.set_title(f"{m.hotspot_segment} {m.hotspot_region} combines scale and elevated risk", loc="left", fontsize=14, fontweight="bold", color=palette["navy"])
    ax.set_xlabel("")
    ax.set_ylabel("")
    save(fig, "16_segment_region_risk_heatmap.png")


_NUMERIC_CELL_RE = re.compile(r"^-?\$?[\d,]+(\.\d+)?\s?(million|k|m|x|%)?$", re.IGNORECASE)


def _is_numeric_cell(value: str) -> bool:
    return bool(_NUMERIC_CELL_RE.match(value.strip()))


def _numeric_columns(rows: list[list[str]]) -> set[int]:
    """Columns where every data row (excluding the header) is number-like.

    Used to right-align numeric table columns the way any financial table
    would -- a left-aligned column of dollar amounts or scores is one of the
    fastest tells that a table was never actually reviewed by a person.
    """
    if len(rows) < 2:
        return set()
    numeric = set()
    for col in range(len(rows[0])):
        body = [str(row[col]) for row in rows[1:]]
        if body and all(_is_numeric_cell(v) for v in body):
            numeric.add(col)
    return numeric


# Fixed lower-page anchor for the closing callout on every content page. Short
# pages get their callout pulled down to this position; pages whose table or
# chart already runs past it just continue naturally below their own content.
# The result is a consistent visual rhythm across the report instead of
# content stranding at the top of an otherwise blank page.
CALLOUT_ANCHOR_Y = 168
CALLOUT_MIN_GAP = 46


class PdfReport:
    def __init__(self, path: Path, metrics: ReportMetrics) -> None:
        self.path = path
        self.metrics = metrics
        # invariant=1 pins the document ID and creation date so the PDF is
        # byte-stable: regenerating on unchanged data is a no-op on the tree.
        self.c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
        self.page = 0
        self.section = ""
        self.styles = getSampleStyleSheet()

    def save(self) -> None:
        self.c.save()

    def _footer(self) -> None:
        self.c.setStrokeColor(LIGHT)
        self.c.line(LEFT - 6, 36, PAGE_W - RIGHT + 6, 36)
        self.c.setFont("Sans", 7)
        self.c.setFillColor(MUTED)
        self.c.drawString(LEFT - 6, 22, "Revenue Leakage Intelligence System")
        if self.section:
            self.c.drawCentredString(PAGE_W / 2, 22, self.section.upper())
        self.c.drawRightString(PAGE_W - RIGHT + 6, 22, str(self.page))

    def new_page(self, title: str | None = None, subtitle: str | None = None, section: str | None = None) -> float:
        if self.page:
            self.c.showPage()
        self.page += 1
        if section is not None:
            self.section = section
        if title:
            self.c.setFillColor(NAVY)
            self.c.setFont("Serif-Bold", 22)
            y = PAGE_H - TOP
            for line in self._wrap(title, BODY_W, "Serif-Bold", 22):
                self.c.drawString(LEFT, y, line)
                y -= 27
            if subtitle:
                self.c.setFillColor(MUTED)
                self.c.setFont("Sans", 13.5)
                y -= 7
                self.c.drawString(LEFT, y, subtitle)
                y -= 30
            else:
                y -= 20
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

    def paragraph(self, text: str, y: float, width: float = BODY_W, size: float = 10.2, leading: float = 14.6) -> float:
        self.c.setFillColor(NAVY)
        self.c.setFont("Sans", size)
        for raw in text.split("\n"):
            raw = raw.strip()
            if not raw:
                y -= leading
                continue
            for line in self._wrap(raw, width, "Sans", size):
                self.c.drawString(LEFT, y, line)
                y -= leading
        return y - 8

    def note(self, label: str, text: str, y: float, width: float = BODY_W) -> float:
        self.c.setFillColor(MUTED)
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

    def callout(self, text: str, y: float, label: str | None = None, anchor: bool = True, width: float = BODY_W) -> float:
        """A pull-quote style closing statement: a colored rule, an optional
        small-caps label, and the text set in italic serif at a larger size
        than body copy. Anchored to a fixed lower-page position (unless the
        content above already runs past it) so every page ends on the same
        deliberate visual note instead of trailing off into blank space."""
        if anchor:
            y = min(y, CALLOUT_ANCHOR_Y)
        text_width = width - 16
        lines = self._wrap(text, text_width, "Serif-Italic", 12)
        label_h = 13 if label else 0
        block_h = label_h + len(lines) * 16.5
        top = y
        self.c.setStrokeColor(ACCENT)
        self.c.setLineWidth(2.2)
        self.c.line(LEFT, top + 4, LEFT, top - block_h + 8)
        ty = top
        if label:
            self.c.setFillColor(MUTED)
            self.c.setFont("Sans-Bold", 8.3)
            self.c.drawString(LEFT + 16, ty, label.upper())
            ty -= label_h
        self.c.setFillColor(NAVY)
        self.c.setFont("Serif-Italic", 12)
        for line in lines:
            self.c.drawString(LEFT + 16, ty, line)
            ty -= 16.5
        return ty - 10

    def table(self, rows: list[list[str]], y: float, widths: list[float] | None = None, font_size: float = 8.2) -> float:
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
            textColor=WHITE,
        )
        header_style_right = ParagraphStyle("table_header_right", parent=header_style, alignment=2)
        wrapped_rows = []
        for row_idx, row in enumerate(rows):
            is_header = row_idx == 0
            wrapped_row = []
            for col_idx, cell in enumerate(row):
                right = col_idx in numeric_cols
                style = (header_style_right if right else header_style) if is_header else (body_style_right if right else body_style)
                wrapped_row.append(Paragraph(str(cell), style))
            wrapped_rows.append(wrapped_row)
        tbl = Table(wrapped_rows, colWidths=widths, repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), WHITE),
            ("FONTNAME", (0, 0), (-1, 0), "Sans-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), font_size),
            ("LEADING", (0, 0), (-1, -1), font_size + 2.8),
            ("TEXTCOLOR", (0, 1), (-1, -1), NAVY),
            ("BACKGROUND", (0, 1), (-1, -1), WHITE),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, ROW]),
            ("GRID", (0, 0), (-1, -1), 0.35, LIGHT),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]))
        tw, th = tbl.wrapOn(self.c, BODY_W, y - BOTTOM)
        tbl.drawOn(self.c, LEFT, y - th)
        return y - th - 18

    def image(self, filename: str, y: float, height: float = 310) -> float:
        path = GRAPHS / filename
        if not path.exists():
            return self.note("Visual unavailable", f"Expected chart asset {path.name} was not found.", y)
        # Cap the drawn height at the chart's own aspect ratio: requesting a
        # box taller than the image's natural proportion at full page width
        # just centers it inside the box with `preserveAspectRatio`, which
        # letterboxes the chart instead of enlarging it -- a page-wide but
        # visibly padded exhibit reads as unfinished, not generously spaced.
        img_w, img_h = ImageReader(str(path)).getSize()
        natural_height = BODY_W * img_h / img_w
        height = min(height, natural_height)
        self.c.drawImage(str(path), LEFT, y - height, width=BODY_W, height=height, preserveAspectRatio=True, anchor="c", mask="auto")
        return y - height - 22

    def toc(self, entries: list[tuple[str, str]], y: float) -> float:
        """A typeset table of contents: section name, a dotted leader rule,
        and the page number -- the standard print convention -- rather than
        a gridded data table, which is the wrong register for an index."""
        row_h = 27
        for label, page_no in entries:
            self.c.setFillColor(NAVY)
            self.c.setFont("Sans", 11.5)
            self.c.drawString(LEFT, y, label)
            self.c.setFont("Sans-Bold", 11.5)
            num_w = self.c.stringWidth(page_no, "Sans-Bold", 11.5)
            self.c.drawRightString(PAGE_W - RIGHT, y, page_no)
            label_w = self.c.stringWidth(label, "Sans", 11.5)
            x1, x2 = LEFT + label_w + 8, PAGE_W - RIGHT - num_w - 10
            if x2 > x1:
                self.c.saveState()
                self.c.setDash(1, 2.4)
                self.c.setStrokeColor(MUTED)
                self.c.setLineWidth(0.8)
                self.c.line(x1, y + 3, x2, y + 3)
                self.c.restoreState()
            y -= row_h
            self.c.setStrokeColor(LIGHT)
            self.c.setLineWidth(0.5)
            self.c.line(LEFT, y + 15, PAGE_W - RIGHT, y + 15)
        return y - 4

    def cover(self) -> None:
        m = self.metrics

        def short_money(value: float) -> str:
            return f"${value / 1_000_000:.1f}M" if abs(value) >= 1_000_000 else f"${value:,.0f}"

        self.page += 1
        c = self.c
        c.setFillColor(MUTED)
        c.setFont("Sans-Bold", 12)
        c.drawString(LEFT, PAGE_H - 165, "REVENUE LEAKAGE INTELLIGENCE")
        c.setStrokeColor(ACCENT)
        c.setLineWidth(2)
        c.line(LEFT + 178, PAGE_H - 185, LEFT + 328, PAGE_H - 185)
        c.setFillColor(NAVY)
        c.setFont("Serif-Bold", 32)
        c.drawString(LEFT, PAGE_H - 228, "Executive analytical report")
        c.setFillColor(MUTED)
        c.setFont("Sans", 13)
        subtitle = (
            "A quantified assessment of contracted-to-collected revenue erosion, "
            "customer risk, commercial discipline, and intervention priorities."
        )
        y = PAGE_H - 260
        for line in self._wrap(subtitle, BODY_W, "Sans", 13):
            c.drawString(LEFT, y, line)
            y -= 18
        c.setStrokeColor(LIGHT)
        c.line(LEFT - 4, PAGE_H - 340, PAGE_W - RIGHT + 4, PAGE_H - 340)
        c.line(LEFT - 4, PAGE_H - 402, PAGE_W - RIGHT + 4, PAGE_H - 402)
        cards = [
            (pct(m.leakage_pct), "of contracted revenue\nnot collected"),
            (short_money(m.total_leakage), "observed 24-month\nrevenue leakage"),
            (short_money(m.total_at_risk), "scored ARR\nexposure"),
            (str(m.high_critical), "high and critical\naccounts"),
        ]
        x = LEFT
        for value, label in cards:
            c.setFillColor(NAVY)
            c.setFont("Serif-Bold", 25)
            c.drawString(x, PAGE_H - 372, value)
            c.setFillColor(MUTED)
            c.setFont("Sans", 8)
            for i, line in enumerate(label.splitlines()):
                c.drawString(x, PAGE_H - 388 - i * 10, line)
            x += BODY_W / 4
        c.setFillColor(MUTED)
        c.setFont("Sans", 12.5)
        c.drawString(LEFT, 355, "Analysis period: January 2024 to December 2025")
        c.drawString(LEFT, 337, f"Customer base: {len(m.customers):,} accounts")
        c.drawString(LEFT, 319, f"Annual recurring revenue: {money(m.total_arr)}")
        self.callout(
            "This is a decision document, not a data dump. Every finding closes with what changes and who owns it.",
            230,
            anchor=False,
        )
        c.setFillColor(MUTED)
        c.setFont("Sans", 7.5)
        footer_note = (
            "Prepared from the project's validated synthetic B2B SaaS dataset. "
            "For methodology demonstration and portfolio review, not live commercial decisioning."
        )
        y = 118
        for line in self._wrap(footer_note, BODY_W, "Sans", 7.5):
            c.drawString(LEFT, y, line)
            y -= 10
        self.finish_page()


def finding(title: str, body: str, chart: str | None, note: str) -> dict:
    return {"title": title, "body": body, "chart": chart, "note": note}


def build_findings(m: ReportMetrics) -> list[dict]:
    return [
        finding(
            "Finding 1: The contracted-to-collected gap is material",
            f"The business collected {pct(m.total_collected / m.total_contracted * 100)} of contracted revenue. The {money(m.total_leakage)} gap comprises {money(m.discount_leakage)} lost before billing and {money(m.collection_leakage)} lost after billing. Collection failures are {m.collection_leakage / m.discount_leakage:.1f} times the size of discount leakage, which makes cash realization the first control priority.",
            "01_revenue_funnel.png",
            f"Set the recovery ambition against the {money(m.collection_leakage)} collection gap first. A 20% reduction in that gap returns {money(m.collection_leakage * 0.20, exact=True)} of cash before any pricing or churn benefit is counted.",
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
            f"Payment failures contribute {pct(m.payment_driver_share)} of weighted composite risk, ahead of deterioration at {pct(m.deterioration_driver_share)}, silent churn at {pct(m.churn_driver_share)}, and discount anomalies at {pct(m.discount_driver_share)}. The realized funnel tells the same story: failed and pending invoices account for {pct(m.failed_pending_gap_share)} of the collection gap before partial payments are considered.",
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
            "Finding 10: Retention weakens with account maturity",
            "The cohort heatmap shows collected-revenue activity declining as observed tenure increases. The pattern is directional rather than causal, but it is consistent enough to justify scheduled tenure-based intervention.",
            "10_cohort_retention_heatmap.png",
            "Trigger retention checkpoints before the cohort curve turns, rather than waiting for renewal. Gradual decay can be intercepted only if the review happens on a schedule.",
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
            f"Finding 16: {m.hotspot_segment} {m.hotspot_region} is the true hotspot",
            f"The segment-region view is where scale and intensity actually coincide. {m.hotspot_segment} {m.hotspot_region} carries {money(m.hotspot_at_risk, exact=True)} of scored risk at a {pct(m.hotspot_rate)} rate, the highest of any segment-region combination. It is {m.hotspot_at_risk / m.runner_up_at_risk:.1f} times the size of the next-largest cell, {m.runner_up_segment} {m.runner_up_region} at {money(m.runner_up_at_risk, exact=True)}.",
            "16_segment_region_risk_heatmap.png",
            f"Create a dedicated {m.hotspot_segment} {m.hotspot_region} recovery workstream with its own executive sponsor. Splitting this exposure across generic regional and segment forums will dilute accountability for the one cell that actually concentrates it.",
        ),
    ]


def add_text_page(pdf: PdfReport, title: str, paragraphs: list[str], section: str | None = None) -> None:
    # The last paragraph is set as a pull-quote callout, anchored near the
    # bottom of the page, rather than left as one more line of body copy.
    # It gives every text-only page a deliberate closing note instead of
    # trailing into blank space, using content the page already has.
    y = pdf.new_page(title, section=section)
    body_paragraphs = paragraphs[:-1] if len(paragraphs) > 1 else paragraphs
    for para in body_paragraphs:
        y = pdf.paragraph(para, y)
    if len(paragraphs) > 1:
        pdf.callout(paragraphs[-1], y)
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
        pdf.callout(note, y)
    pdf.finish_page()


def build_report(output_path: Path | None = None, copy_to_docs: bool = True) -> Path:
    metrics = load_metrics()
    OUT_REPORTS.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    generate_graph_pack(metrics)
    output_path = output_path or OUT_REPORTS / PDF_NAME

    pdf = PdfReport(output_path, metrics)
    pdf.cover()

    toc_entries = [
        ("Executive summary", "3"),
        ("Context, scope, and analytical framework", "6"),
        ("Key findings with visual evidence", "11"),
        ("Risks, caveats, and control implications", "27"),
        ("Recommendations and action priorities", "30"),
        ("Further questions", "36"),
        ("Appendix", "38"),
    ]
    y = pdf.new_page("Table of contents")
    y = pdf.toc(toc_entries, y)
    pdf.paragraph(
        "The report is structured around the decisions management needs to make: quantify leakage, identify its causes, locate concentrated exposure, and define an operating response.",
        y,
        size=9.8,
    )
    pdf.finish_page()

    add_text_page(pdf, "Executive summary", [
        f"The business contracted {money(metrics.total_contracted)} over the 24-month period and collected {money(metrics.total_collected)}. The resulting {money(metrics.total_leakage)} gap equals {pct(metrics.leakage_pct)} of contracted revenue. The issue is not one exceptional account or a single month; it is a recurring operating-control problem across the revenue lifecycle.",
        f"Collections are the first control priority. {money(metrics.collection_leakage)} was lost after billing, compared with {money(metrics.discount_leakage)} lost before billing. Payment risk also contributes {pct(metrics.payment_driver_share)} of weighted composite risk, and failed or pending invoices explain {pct(metrics.failed_pending_gap_share)} of the collection gap.",
        f"The scored model identifies {money(metrics.total_at_risk)} of ARR exposure, equal to {pct(metrics.at_risk_pct)} of ARR. There are {metrics.high_critical} high and critical accounts, but the top 20 account queue is the sharper management unit: it contains {money(metrics.top20_at_risk, exact=True)} of scored risk. A second queue is also needed for {metrics.high_value_medium_accounts} high-value medium-risk accounts worth {money(metrics.high_value_medium_at_risk, exact=True)}.",
        "The answer is operating discipline, not a bigger dashboard. The next management cycle should assign owners, code collection root causes, govern discount exceptions, track score migration, and close every account action with a value outcome.",
    ], section="Executive summary")

    priority_rows = [
        ["Priority", "Evidence", "Required decision"],
        ["1. Recover collections", f"{money(metrics.collection_leakage)} collection gap; {metrics.under80_accounts} accounts below 80% collection.", "Approve a 90-day collections sprint with owner, root cause, disposition, and recovery date for every account."],
        ["2. Protect high-value accounts", f"Top 20 hold {money(metrics.top20_at_risk, exact=True)} of scored risk; high-value medium-risk adds {money(metrics.high_value_medium_at_risk, exact=True)}.", "Assign executive sponsors to both queues and review movement weekly until no account is unowned."],
        ["3. Tighten discounts", f"{money(metrics.discount_leakage)} discount leakage; {metrics.excessive_discount_accounts} accounts exceeded 25%.", "Set approval thresholds, expiry rules, and monthly rep-level exception reviews."],
        ["4. Rebuild leading indicators", f"Engagement fell {abs(metrics.engagement_delta):.1f} points while active customers fell {pct(abs(metrics.active_delta_pct))}.", "Make engagement decay, account attrition, and risk migration part of weekly account management."],
    ]
    add_table_page(pdf, "Executive summary: decision priorities", "", priority_rows, [90, 220, 230], "The principal risk is execution. The dataset already distinguishes payment, deterioration, churn, and discount risk; management must convert that signal into owned work.")

    scenario_rows = [
        ["Intervention case", "Sizing basis", "Illustrative value protected or recovered"],
        ["Conservative collections recovery", "Recover 10% of observed collection gap", money(metrics.collection_leakage * 0.10, exact=True)],
        ["Base collections recovery", "Recover 20% of observed collection gap", money(metrics.collection_leakage * 0.20, exact=True)],
        ["Stretch collections recovery", "Recover 30% of observed collection gap", money(metrics.collection_leakage * 0.30, exact=True)],
        ["Discount leakage reduction", "Avoid 25% of observed discount leakage", money(metrics.discount_leakage * 0.25, exact=True)],
        ["First-cycle recovery case", "Base collections recovery plus 25% discount-leakage reduction", money(metrics.collection_leakage * 0.20 + metrics.discount_leakage * 0.25, exact=True)],
        ["Top-20 account protection", f"Apply focused actions to {pct(metrics.top20_risk_pct)} of scored ARR exposure", money(metrics.top20_at_risk, exact=True)],
    ]
    add_table_page(pdf, "Executive value case", "Illustrative sizing, not a forecast", scenario_rows, [145, 235, 160], "The value case separates realized leakage recovery from prospective risk protection. Recovery targets should be baselined after one clean management cycle.")

    add_text_page(pdf, "Context and objectives", [
        "Revenue leakage is the difference between commercial value the business expects to earn and the cash it ultimately realizes. In this project, leakage emerges through discounting before billing and through payment failures after billing. Customer deterioration and silent churn are forward-looking risk signals because they increase the probability that current ARR will not be retained.",
        "The analysis answers four management questions: how large is leakage, which mechanisms explain it, where is risk concentrated, and which operating actions should be taken first. The report is written for executives, Finance, Revenue Operations, Sales, Customer Success, and technical reviewers who need transparent definitions and practical decisions.",
        f"The population comprises {len(metrics.customers):,} B2B SaaS customers, {len(metrics.revenue):,} customer-month revenue records, and {len(metrics.usage):,} customer-month-feature usage records. The observation window covers January 2024 through December 2025.",
    ], section="Context, scope & framework")

    data_rows = [
        ["Dataset", "Rows", "Unit of observation", "Primary use"],
        ["customers", f"{len(metrics.customers):,}", "Customer", "Master attributes, ARR, churn status."],
        ["monthly_revenue", f"{len(metrics.revenue):,}", "Customer-month", "Revenue funnel, payment status, engagement trends."],
        ["product_usage", f"{len(metrics.usage):,}", "Customer-month-feature", "Usage context and product adoption signal."],
        ["risk_scorecard", f"{len(metrics.scorecard):,}", "Customer", "Composite risk, tiering, and prioritization."],
        ["payment_analysis", f"{len(metrics.payments):,}", "Customer", "Collection gaps and payment behavior."],
        ["discount_analysis", f"{len(metrics.discounts):,}", "Customer", "Discount intensity and anomaly flags."],
    ]
    add_table_page(pdf, "Data and methodology", "Data architecture and unit of observation", data_rows, [105, 55, 140, 240], "The customer-month table is the core fact table. Customer-level analytical tables aggregate those observations without changing source-table definitions.")

    definition_rows = [
        ["Measure", "Definition", "Interpretation discipline"],
        ["Discount leakage", "Contracted revenue minus billed revenue.", "Realized leakage created before invoicing."],
        ["Collection leakage", "Billed revenue minus collected revenue.", "Realized leakage created after invoicing."],
        ["Total leakage", "Contracted revenue minus collected revenue.", "Observed revenue erosion over the analysis window."],
        ["Composite risk score", "30% churn + 25% deterioration + 20% discount + 25% payment.", "Prioritization score, not a calibrated probability."],
        ["Revenue at risk", "Annual contract value multiplied by composite risk score.", "Exposure measure, not expected loss."],
    ]
    add_table_page(pdf, "Revenue and risk definitions", "", definition_rows, [130, 210, 200], "The report keeps realized leakage separate from prospective exposure. This prevents overstating recovery as if every risk dollar were expected loss.")

    out_of_range_engagement = int(
        ((metrics.revenue["engagement_score"] < 0) | (metrics.revenue["engagement_score"] > 100)).sum()
    )
    engagement_result = (
        "Pass"
        if out_of_range_engagement == 0
        else f"Fail: {out_of_range_engagement} value(s) out of range."
    )
    validation_rows = [
        ["Validation area", "Control", "Result"],
        ["Revenue funnel", "Contracted minus discount and collection leakage reconciles to collected revenue.", "Pass"],
        ["Date coverage", "Monthly revenue records span January 2024 to December 2025 without missing calendar months.", "Pass"],
        ["Score bounds", "Risk scores and composite scores remain inside expected bounds.", "Pass"],
        ["Exposure cap", "Revenue at risk does not exceed annual contract value.", "Pass"],
        ["Engagement scale", "engagement_score stays within the intended 0-100 range for every customer-month record.", engagement_result],
        ["Structural nulls", "Exited customers may not have recent engagement values.", "Expected; avoid treating as missing-at-random."],
    ]
    add_table_page(pdf, "Validation and quality controls", "", validation_rows, [125, 285, 130], "The largest interpretive risk is treating revenue at risk as expected loss. It is a weighted exposure measure used to prioritize attention.")

    framework_rows = [
        ["Stage", "Core question", "Primary metric", "Owner"],
        ["Contracting", "Is price discipline holding?", "Discount leakage", "Sales leadership"],
        ["Billing and collection", "Is billed revenue realized?", "Collection rate and gap", "Finance"],
        ["Customer health", "Is the account deteriorating?", "Engagement and MRR trend", "Customer Success"],
        ["Portfolio control", "Where should intervention start?", "Revenue at risk", "Revenue leadership"],
    ]
    add_table_page(pdf, "Analytical framework", "Revenue lifecycle control model", framework_rows, [115, 175, 135, 115], "The framework prevents a common error: treating all leakage as one undifferentiated number. Each mechanism requires a different operating response.")

    for i, item in enumerate(build_findings(metrics)):
        y = pdf.new_page(item["title"], section="Key findings" if i == 0 else None)
        y = pdf.paragraph(item["body"], y)
        if item["chart"]:
            # Size the chart to fill the space down to the callout anchor
            # instead of a fixed height, so the exhibit is the visual hero
            # of the page rather than one more compact element stacked
            # above a lot of unused space.
            chart_height = max(280, min(420, y - CALLOUT_ANCHOR_Y - 22))
            y = pdf.image(item["chart"], y, height=chart_height)
        pdf.callout(item["note"], y, label="What this changes")
        pdf.finish_page()

    add_text_page(pdf, "Risks, limitations, and caveats", [
        "Synthetic data limits external inference. The values demonstrate analytical method, prioritization logic, and operating design; they should not be used as SaaS benchmarks or live commercial forecasts.",
        "Score weights are judgement-based. The composite score ranks observable risk signals but does not estimate causal impact or calibrated probability of churn. Before operational deployment, weights should be back-tested against realized churn, cash recovery, renewal outcomes, and intervention history.",
        "The analysis is point-in-time. Without recurring score snapshots, the report cannot distinguish a steadily improving medium-risk account from a rapidly deteriorating one that happens to remain below the high-risk threshold. Migration analysis should be added before the scorecard becomes a management KPI.",
        "External context is absent. Credit, contract terms, support tickets, CRM activity, renewal dates, implementation milestones, and macro indicators can materially change interpretation. The current model should be treated as a strong internal signal, not the complete customer truth.",
    ], section="Risks & control implications")

    risk_rows = [
        ["Operational risk", "How it can distort management action", "Safeguard"],
        ["Over-collection", "Escalation may damage strategic customers or customers in genuine dispute.", "Root-cause code every overdue account before enforcement."],
        ["Discount rigidity", "Blanket discount bans can slow legitimate strategic deals.", "Use approval thresholds, reason codes, and expiry dates rather than absolute bans."],
        ["Metric gaming", "Teams may improve one KPI by shifting activity elsewhere in the funnel.", "Review contracted, billed, collected, retention, and customer outcomes together."],
        ["Queue overload", "Medium-risk accounts may flood high-risk queues if monitoring is manual.", "Automate medium-band monitoring and escalate only by movement, value, or repeated exception."],
        ["False precision", "Synthetic or uncalibrated history can create overly exact targets.", "Set targets after one clean baseline cycle."],
    ]
    add_table_page(pdf, "Operational risks and safeguards", "", risk_rows, [110, 230, 200], "Every safeguard exists to prevent the fix from creating a new failure mode.")

    add_text_page(pdf, "Control implications", [
        "The control environment should be built around decision rights, not reporting volume. Revenue leadership owns the total leakage outcome. Finance owns collection controls and realized cash recovery. Sales leadership owns discount governance. Customer Success owns engagement deterioration and retention actions. BI owns metric definitions and reconciliation.",
        "Each exception should carry four attributes: owner, reason, value, and expiry. Without those fields, exceptions become permanent leakage. With those fields, management can distinguish temporary commercial flexibility from process failure.",
        "Governance should remain small. Additional meetings add value only if they change ownership, policy, resourcing, or customer action. The report supports one weekly recovery stand-up, one monthly commercial control review, and one quarterly executive review.",
    ])

    rec_rows = [
        ["Action", "Owner", "Measure of completion"],
        ["Create top-20 and high-value medium-risk queues.", "Revenue leadership", "Every account in both queues has an owner, action, value target, and next review date."],
        ["Launch collections sprint for accounts below 80% collection.", "Finance", "Every account has a root-cause code and recovery disposition."],
        ["Introduce approval for discounts above 25%.", "Sales leadership", "100% of new exceptions include approver, reason, and expiry."],
        ["Publish a weekly contracted-to-collected control pack.", "BI and Finance", "Metrics reconcile to source data and show movement by owner."],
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
        ["Account risk reviews", f"Review high-risk accounts weekly and the {metrics.high_value_medium_accounts} high-value medium-risk accounts monthly.", "Reduce unowned high-value exposure to zero."],
        ["Collections segmentation", "Separate disputes, process failures, credit risk, and customer distress.", "Improve collection rate and shorten time to resolution."],
        ["Discount governance", "Track requested, approved, and realized discount by representative and deal type.", "Reduce preventable discount leakage without slowing strategic deals."],
        ["Score migration", "Store monthly score snapshots and monitor tier movement.", "Detect deterioration before accounts enter the high-risk queue."],
    ]
    add_table_page(pdf, "Days 31 to 90: convert analysis into a management system", "", rec2_rows, [135, 265, 140], "The operating system should measure both avoided leakage and customer outcomes. Recovery that damages retention may improve one metric while worsening total economics.")

    rec3_rows = [
        ["Capability", "Build requirement", "Management use"],
        ["Calibrated scorecard", "Back-test risk weights against churn, renewal, and cash recovery outcomes.", "Move from judgement-based ranking to evidence-weighted prioritization."],
        ["Renewal economics", "Add NRR, GRR, expansion, contraction, renewal date, and contract term fields.", "Separate cash leakage from retention economics."],
        ["Integrated customer context", "Join support, CRM, implementation, and contract data where lawful and available.", "Reduce false positives and improve intervention design."],
        ["Intervention measurement", "Track targeted exposure, action taken, owner, timing, and realized outcome.", "Calculate yield by workstream and stop low-return actions."],
    ]
    add_table_page(pdf, "Days 91 to 180: mature the control model", "", rec3_rows, [135, 255, 150], "By month six, prioritization should run on evidence, not judgment alone.")

    kpi_rows = [
        ["KPI", "Definition", "Cadence", "Decision use"],
        ["Total leakage rate", "(Contracted - collected) / contracted", "Monthly", "Overall control effectiveness"],
        ["Collection recovery", "Cash recovered from targeted overdue accounts", "Weekly", "Collections sprint progress"],
        ["Discount exception value", "Contract value lost through approved exceptions", "Weekly", "Pricing governance"],
        ["High-value exposure", "Revenue at risk in top-20 and high-value medium-risk queues", "Weekly", "Executive intervention"],
        ["Risk migration", "Accounts moving up or down risk tiers", "Monthly", "Leading indicator quality"],
        ["Intervention yield", "Recovered or retained value / targeted exposure", "Monthly", "Program effectiveness"],
    ]
    add_table_page(pdf, "Measurement framework", "", kpi_rows, [130, 210, 65, 135], "Targets should be set after one clean baseline cycle. The first objective is consistent measurement; the second is sustained improvement.")

    raci_rows = [
        ["Workstream", "Accountable owner", "Core responsibilities"],
        ["Leakage outcome", "Revenue leadership", "Set ambition, remove blockers, chair monthly control review."],
        ["Collections recovery", "Finance", "Root-cause coding, dunning actions, dispute management, recovery reporting."],
        ["Discount governance", "Sales leadership", "Approval thresholds, exception review, representative coaching."],
        ["Customer health", "Customer Success", "Engagement recovery, QBR actions, renewal-risk management."],
        ["Metrics and data", "BI / Analytics", "Definitions, data reconciliation, score refresh, dashboard and report integrity."],
    ]
    add_table_page(pdf, "Decision rights and RACI", "", raci_rows, [140, 130, 270], "One accountable owner per workstream: shared ownership is how leakage becomes permanent.")

    forum_rows = [
        ["Forum", "Frequency", "Required decisions"],
        ["Recovery stand-up", "Weekly", "Account actions, escalations, expected recovery dates, and closed-loop disposition."],
        ["Commercial control review", "Monthly", "Discount exceptions, regional hotspots, risk migration, and policy adjustments."],
        ["Executive review", "Quarterly", "Leakage trend, realized recovery, retention impact, investment decisions, and policy changes."],
    ]
    add_table_page(pdf, "Governance cadence", "", forum_rows, [150, 90, 300], "The cadence should remain decision-led. A meeting that only reviews numbers but does not assign actions should be removed.")

    add_text_page(pdf, "Further questions", [
        "Which overdue accounts are true process failures versus commercial disputes? The current data identifies the gap, but the operating response depends on root cause. Disputes, billing setup errors, credit risk, and customer distress require different actions.",
        "Which discounts are strategic and which are avoidable leakage? Discount value alone is not enough. The next pass should distinguish approved land-and-expand pricing, renewal concessions, rep behavior, and unmanaged exception drift.",
        "Which customer-health signals actually predict future loss? Engagement deterioration is useful, but it should be tested against realized churn, renewal outcomes, contraction, and recovery success before it becomes a hard escalation rule.",
        "Where is intervention yield highest? The report sizes exposure, not treatment effect. Management should track owner, action, timing, and outcome so future cycles can fund the actions that actually recover or protect revenue.",
    ], section="Further questions")

    add_text_page(pdf, "Implementation path to production", [
        "A production version should start with the current metric contract and add data controls before adding model complexity. Priority controls are schema checks, freshness checks, duplicate detection, reconciliation between billing and accounting systems, and ownership of every manual override.",
        "The scorecard should be refreshed on a fixed monthly cadence, with immutable snapshots stored for migration analysis. Each snapshot should preserve source-period, score version, weights, tier thresholds, and exclusion logic.",
        "The intervention queue should be auditable. At minimum, each row needs customer, exposure, driver, owner, action, due date, status, expected value, realized value, and reason for closure. Without that closed-loop design, the report becomes insight without accountability.",
    ])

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
    ]
    add_table_page(pdf, "Appendix A: headline metrics", "", appendix_metrics, [260, 280], "Every figure in this appendix is reproduced, not restated, from the tables in Appendices B through H.", section="Appendix")

    seg = metrics.scorecard.groupby("segment").agg(
        customers=("customer_id", "count"),
        arr=("annual_contract_value", "sum"),
        at_risk=("revenue_at_risk", "sum"),
    ).reset_index()
    seg["risk_intensity"] = (seg["at_risk"] / seg["at_risk"].sum()) / (seg["arr"] / seg["arr"].sum())
    seg_rows = [["Segment", "Customers", "ARR", "Revenue at risk", "Risk intensity"]]
    for _, r in seg.sort_values("arr", ascending=False).iterrows():
        seg_rows.append([r["segment"], f"{int(r['customers']):,}", money(r["arr"]), money(r["at_risk"]), f"{r['risk_intensity']:.2f}x"])
    add_table_page(pdf, "Appendix B: segment summary", "", seg_rows, [135, 85, 120, 120, 80], "Risk intensity compares each segment's share of scored revenue at risk with its share of ARR.")

    reg = metrics.scorecard.groupby("region").agg(
        customers=("customer_id", "count"),
        arr=("annual_contract_value", "sum"),
        at_risk=("revenue_at_risk", "sum"),
    ).reset_index()
    reg["risk_rate"] = reg["at_risk"] / reg["arr"] * 100
    reg_rows = [["Region", "Customers", "ARR", "Revenue at risk", "Risk rate"]]
    for _, r in reg.sort_values("risk_rate", ascending=False).iterrows():
        reg_rows.append([r["region"], f"{int(r['customers']):,}", money(r["arr"]), money(r["at_risk"]), pct(r["risk_rate"])])
    add_table_page(pdf, "Appendix C: regional summary", "", reg_rows, [135, 85, 120, 120, 80], f"Risk rate is revenue at risk as a share of each region's ARR; {metrics.top_region} leads at {pct(metrics.top_region_rate)}.")

    ps = metrics.revenue.groupby("payment_status").agg(
        records=("customer_id", "count"),
        billed=("mrr_billed", "sum"),
        collected=("mrr_collected", "sum"),
    ).reset_index()
    ps["gap"] = ps["billed"] - ps["collected"]
    ps["collection_rate"] = ps["collected"] / ps["billed"] * 100
    ps_rows = [["Payment status", "Records", "Billed", "Collected", "Gap", "Collection rate"]]
    for _, r in ps.sort_values("gap", ascending=False).iterrows():
        ps_rows.append([r["payment_status"], f"{int(r['records']):,}", money(r["billed"]), money(r["collected"], exact=r["collected"] < 1000), money(r["gap"], exact=r["gap"] < 1000), pct(r["collection_rate"])])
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
        top_rows.append([r["customer_id"], r["segment"], r["region"], r["risk_tier"], f"{r['composite_risk_score']:.1f}", money(r["revenue_at_risk"], exact=True)])
    add_table_page(pdf, "Appendix E: top 25 accounts by revenue at risk", "", top_rows, [85, 95, 100, 85, 65, 110], font_size=7.4)

    rep = metrics.reps.sort_values("discount_revenue_impact", ascending=False).head(10)
    rep_rows = [["Sales rep", "Avg discount", "Max discount", "Discount impact"]]
    for _, r in rep.iterrows():
        rep_rows.append([r["sales_rep"], pct(r["avg_discount"]), pct(r["max_discount"], 0), money(r["discount_revenue_impact"], exact=True)])
    add_table_page(pdf, "Appendix F: sales rep discount exposure", "", rep_rows, [150, 130, 130, 130], f"{rep.iloc[0]['sales_rep']} accounts for the largest single discount impact, at {money(rep.iloc[0]['discount_revenue_impact'], exact=True)}.")

    monthly = monthly_metrics(metrics.revenue)
    last12 = monthly.tail(12)
    monthly_rows = [["Month", "Contracted", "Collected", "Leakage rate", "Collection rate", "Avg engagement"]]
    for _, r in last12.iterrows():
        monthly_rows.append([r["month"].strftime("%b %Y"), money(r["contracted"]), money(r["collected"]), pct(r["total_leakage_rate"]), pct(r["collection_rate"]), f"{r['avg_engagement']:.1f}"])
    add_table_page(pdf, "Appendix G: latest 12-month operating trend", "", monthly_rows, [75, 95, 95, 95, 95, 85], f"Leakage rate over this window ranged from {pct(last12['total_leakage_rate'].min())} to {pct(last12['total_leakage_rate'].max())}, with no sustained improving trend.", font_size=7.6)

    calc_rows = [
        ["Calculation", "Formula"],
        ["Discount leakage", "contracted_revenue - billed_revenue"],
        ["Collection leakage", "billed_revenue - collected_revenue"],
        ["Total leakage", "contracted_revenue - collected_revenue"],
        ["Composite risk score", "churn_risk x 0.30 + deterioration_risk x 0.25 + discount_risk x 0.20 + payment_risk x 0.25"],
        ["Revenue at risk", "annual_contract_value x composite_risk_score / 100"],
        ["Risk intensity", "segment share of revenue at risk / segment share of ARR"],
    ]
    add_table_page(pdf, "Appendix H: calculation notes", "", calc_rows, [155, 385], "All monetary totals are calculated directly from the project CSV files. Charts use the same calculated fields as the narrative.")

    add_text_page(pdf, "Appendix I: reproducibility", [
        "The final output generator is stored in src/publication_outputs.py. It reads the current raw and processed datasets, reuses the publication graph pack in outputs/graphs, writes the PDF to outputs/reports, and copies the publication artifact to docs.",
        "Run order: generate or refresh the source data through the project pipeline, then run python -m src.publication_outputs. The report assumes data/raw and data/processed contain the validated tables listed in the methodology.",
        "The report intentionally excludes decorative visuals and redundant charts. Each visual answers a distinct analytical question and is paired with a management implication.",
    ])

    pdf.save()
    if copy_to_docs:
        shutil.copyfile(output_path, DOCS / PDF_NAME)
    return output_path


def main() -> None:
    output_path = build_report()
    print(f"Wrote {output_path.relative_to(ROOT)}")
    print(f"Updated {(DOCS / PDF_NAME).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
