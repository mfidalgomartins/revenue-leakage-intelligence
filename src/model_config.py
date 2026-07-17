"""Auditable configuration for the deterministic risk-scoring model."""

RISK_WEIGHTS = {
    "churn": 0.30,
    "deterioration": 0.25,
    "discount": 0.20,
    "payment": 0.25,
}

RISK_TIER_BINS = (-1, 20, 40, 60, 100)
RISK_TIER_LABELS = ("Low", "Medium", "High", "Critical")

SILENT_CHURN_LOOKBACK = 3
ENGAGEMENT_THRESHOLD = 30
DETERIORATION_MIN_MONTHS = 6

PRODUCT_FEATURE_WEIGHTS = {
    "Core Platform": 1.15,
    "Analytics": 1.00,
    "API": 0.90,
    "Integrations": 0.85,
    "Support Portal": 0.60,
}

VALID_PAYMENT_STATUSES = frozenset({"paid", "paid_late", "partial", "failed", "pending"})
