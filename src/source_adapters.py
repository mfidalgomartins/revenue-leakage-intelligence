"""Canonical source adapters for synthetic and file-based pipeline execution."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pandas as pd

from src.contracts import require_columns
from src.data_generator import DEFAULT_SEED, save_source_bundle


@dataclass(frozen=True)
class SourceBundle:
    customers: pd.DataFrame
    monthly_revenue: pd.DataFrame
    product_usage: pd.DataFrame
    crm_activities: pd.DataFrame
    support_cases: pd.DataFrame

    @property
    def row_counts(self) -> dict[str, int]:
        return {
            "customers": len(self.customers),
            "monthly_revenue": len(self.monthly_revenue),
            "product_usage": len(self.product_usage),
            "crm_activities": len(self.crm_activities),
            "support_cases": len(self.support_cases),
        }


class BillingAdapter(Protocol):
    def load_monthly_revenue(self) -> pd.DataFrame: ...


class CrmAdapter(Protocol):
    def load_customers(self) -> pd.DataFrame: ...

    def load_crm_activities(self) -> pd.DataFrame: ...


class ProductTelemetryAdapter(Protocol):
    def load_product_usage(self) -> pd.DataFrame: ...


class SupportAdapter(Protocol):
    def load_support_cases(self) -> pd.DataFrame: ...


def _read_csv(path: Path, required_columns: list[str], parse_dates: list[str] | None = None) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"Required source file not found: {path}")
    dataframe = pd.read_csv(path, parse_dates=parse_dates)
    require_columns(dataframe, required_columns, path.name)
    if dataframe.empty:
        raise ValueError(f"{path.name}: source table is empty.")
    return dataframe


@dataclass(frozen=True)
class CsvBillingAdapter:
    root: Path

    def load_monthly_revenue(self) -> pd.DataFrame:
        return _read_csv(
            self.root / "monthly_revenue.csv",
            [
                "customer_id",
                "month",
                "mrr_contracted",
                "mrr_billed",
                "mrr_collected",
                "payment_status",
            ],
            ["month"],
        )


@dataclass(frozen=True)
class CsvCrmAdapter:
    root: Path

    def load_customers(self) -> pd.DataFrame:
        return _read_csv(
            self.root / "customers.csv",
            ["customer_id", "onboard_date", "annual_contract_value", "customer_status"],
            ["onboard_date", "churn_date"],
        )

    def load_crm_activities(self) -> pd.DataFrame:
        return _read_csv(
            self.root / "crm_activities.csv",
            ["customer_id", "month", "csm_owner", "touchpoints", "health_status"],
            ["month"],
        )


@dataclass(frozen=True)
class CsvProductTelemetryAdapter:
    root: Path

    def load_product_usage(self) -> pd.DataFrame:
        return _read_csv(
            self.root / "product_usage.csv",
            ["customer_id", "month", "feature", "sessions", "active_users"],
            ["month"],
        )


@dataclass(frozen=True)
class CsvSupportAdapter:
    root: Path

    def load_support_cases(self) -> pd.DataFrame:
        return _read_csv(
            self.root / "support_cases.csv",
            ["case_id", "customer_id", "opened_at", "status", "severity"],
            ["opened_at", "closed_at"],
        )


@dataclass(frozen=True)
class CompositeSourceAdapter:
    billing: BillingAdapter
    crm: CrmAdapter
    product: ProductTelemetryAdapter
    support: SupportAdapter

    def load(self) -> SourceBundle:
        return SourceBundle(
            customers=self.crm.load_customers(),
            monthly_revenue=self.billing.load_monthly_revenue(),
            product_usage=self.product.load_product_usage(),
            crm_activities=self.crm.load_crm_activities(),
            support_cases=self.support.load_support_cases(),
        )


def load_csv_source_bundle(input_dir: str | Path) -> SourceBundle:
    root = Path(input_dir)
    return CompositeSourceAdapter(
        billing=CsvBillingAdapter(root),
        crm=CsvCrmAdapter(root),
        product=CsvProductTelemetryAdapter(root),
        support=CsvSupportAdapter(root),
    ).load()


def write_source_bundle(bundle: SourceBundle, output_dir: str | Path) -> list[Path]:
    """Write normalized source tables to the canonical landing directory."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    tables = {
        "customers.csv": bundle.customers,
        "monthly_revenue.csv": bundle.monthly_revenue,
        "product_usage.csv": bundle.product_usage,
        "crm_activities.csv": bundle.crm_activities,
        "support_cases.csv": bundle.support_cases,
    }
    paths = []
    for filename, dataframe in tables.items():
        path = root / filename
        dataframe.to_csv(path, index=False)
        paths.append(path)
    return paths


def generate_synthetic_source_bundle(
    output_dir: str | Path,
    n_customers: int = 500,
    months: int = 24,
    seed: int = DEFAULT_SEED,
) -> SourceBundle:
    return SourceBundle(*save_source_bundle(output_dir, n_customers, months, seed))
