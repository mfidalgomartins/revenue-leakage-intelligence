import pandas as pd
import pytest

from src.engagement import derive_product_engagement
from src.model_config import PRODUCT_FEATURE_WEIGHTS


def _usage_fixture():
    return pd.DataFrame(
        [
            {
                "customer_id": "C1",
                "month": "2025-01-01",
                "feature": feature,
                "sessions": 50,
                "active_users": 15,
            }
            for feature in PRODUCT_FEATURE_WEIGHTS
        ]
    )


def test_derive_product_engagement_returns_bounded_customer_month_score():
    result = derive_product_engagement(_usage_fixture())

    assert result[["customer_id", "month"]].to_dict("records") == [{"customer_id": "C1", "month": "2025-01-01"}]
    assert result.loc[0, "engagement_score"] == pytest.approx(67.4, abs=0.1)
    assert result["engagement_score"].between(0, 100).all()


def test_derive_product_engagement_rejects_duplicate_feature_events():
    usage = pd.concat([_usage_fixture(), _usage_fixture().head(1)], ignore_index=True)

    with pytest.raises(ValueError, match="duplicate"):
        derive_product_engagement(usage)
