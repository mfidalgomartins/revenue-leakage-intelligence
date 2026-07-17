"""Feature engineering for the product-usage engagement signal."""

import numpy as np
import pandas as pd

from src.contracts import require_columns, require_unique_key
from src.model_config import PRODUCT_FEATURE_WEIGHTS

SESSION_BASE = 5.0
SESSION_SLOPE = 0.75
EXPECTED_ACTIVE_USER_RATE = 0.30


def derive_product_engagement(usage_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate feature events into a bounded customer-month engagement score."""
    require_columns(
        usage_df,
        ["customer_id", "month", "feature", "sessions", "active_users"],
        "derive_product_engagement",
    )
    require_unique_key(
        usage_df,
        ["customer_id", "month", "feature"],
        "derive_product_engagement",
    )

    monthly = usage_df.groupby(["customer_id", "month"], as_index=False).agg(
        total_sessions=("sessions", "sum"), total_active_users=("active_users", "sum")
    )
    weight_sum = sum(PRODUCT_FEATURE_WEIGHTS.values())
    session_floor = SESSION_BASE * weight_sum
    session_scale = SESSION_SLOPE * weight_sum
    user_floor = session_floor * EXPECTED_ACTIVE_USER_RATE
    user_scale = session_scale * EXPECTED_ACTIVE_USER_RATE

    session_score = (monthly["total_sessions"] - session_floor) / session_scale
    active_user_score = (monthly["total_active_users"] - user_floor) / user_scale
    monthly["engagement_score"] = np.clip(
        session_score * 0.70 + active_user_score * 0.30,
        0,
        100,
    ).round(1)
    return monthly[["customer_id", "month", "engagement_score"]]
