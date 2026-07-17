"""Shared input contracts for dataframe-based pipeline stages."""

from collections.abc import Iterable

import pandas as pd


def require_columns(df: object, required_columns: Iterable[str], context: str) -> None:
    """Raise a clear error when a stage receives an invalid dataframe contract."""
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"{context}: expected a pandas DataFrame.")
    missing = [column for column in required_columns if column not in df.columns]
    if missing:
        raise ValueError(f"{context}: missing required columns: {', '.join(missing)}")


def require_positive_int(value: object, name: str) -> None:
    """Validate integer configuration values without accepting booleans."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer.")


def require_unique_key(df: object, key_columns: Iterable[str], context: str) -> None:
    """Require a dataframe key to be present, non-null, and unique."""
    key = list(key_columns)
    require_columns(df, key, context)
    if df[key].isna().any(axis=None):
        raise ValueError(f"{context}: key columns contain null values: {', '.join(key)}")
    duplicate_count = int(df.duplicated(key).sum())
    if duplicate_count:
        raise ValueError(
            f"{context}: expected a unique key ({', '.join(key)}); found {duplicate_count} duplicate rows."
        )
