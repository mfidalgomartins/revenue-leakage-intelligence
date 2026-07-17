PRAGMA foreign_keys = ON;

DROP VIEW IF EXISTS mart_intervention_control;
DROP VIEW IF EXISTS mart_current_account_risk;
DROP TABLE IF EXISTS fct_intervention;
DROP TABLE IF EXISTS fct_current_risk;
DROP TABLE IF EXISTS fct_risk_snapshot;
DROP TABLE IF EXISTS fct_support_case;
DROP TABLE IF EXISTS fct_crm_activity;
DROP TABLE IF EXISTS fct_product_usage;
DROP TABLE IF EXISTS fct_monthly_revenue;
DROP TABLE IF EXISTS dim_customer;

CREATE TABLE dim_customer (
    customer_id TEXT PRIMARY KEY,
    company_name TEXT NOT NULL,
    segment TEXT NOT NULL,
    industry TEXT NOT NULL,
    region TEXT NOT NULL,
    onboard_date TEXT NOT NULL,
    annual_contract_value REAL NOT NULL CHECK (annual_contract_value > 0),
    sales_rep TEXT NOT NULL,
    is_churned INTEGER NOT NULL CHECK (is_churned IN (0, 1)),
    customer_status TEXT NOT NULL CHECK (customer_status IN ('active', 'churned')),
    churn_date TEXT
);

CREATE TABLE fct_monthly_revenue (
    customer_id TEXT NOT NULL,
    month TEXT NOT NULL,
    segment TEXT NOT NULL,
    region TEXT NOT NULL,
    industry TEXT NOT NULL,
    sales_rep TEXT NOT NULL,
    mrr_contracted REAL NOT NULL CHECK (mrr_contracted >= 0),
    discount_pct REAL NOT NULL CHECK (discount_pct BETWEEN 0 AND 100),
    mrr_billed REAL NOT NULL CHECK (mrr_billed BETWEEN 0 AND mrr_contracted + 0.02),
    mrr_collected REAL NOT NULL CHECK (mrr_collected BETWEEN 0 AND mrr_billed + 0.02),
    payment_status TEXT NOT NULL,
    days_to_pay INTEGER NOT NULL CHECK (days_to_pay >= 0),
    leakage_pattern TEXT NOT NULL,
    engagement_score REAL NOT NULL CHECK (engagement_score BETWEEN 0 AND 100),
    PRIMARY KEY (customer_id, month),
    FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id)
);

CREATE TABLE fct_product_usage (
    customer_id TEXT NOT NULL,
    month TEXT NOT NULL,
    feature TEXT NOT NULL,
    sessions INTEGER NOT NULL CHECK (sessions >= 0),
    active_users INTEGER NOT NULL CHECK (active_users BETWEEN 0 AND sessions),
    PRIMARY KEY (customer_id, month, feature),
    FOREIGN KEY (customer_id, month) REFERENCES fct_monthly_revenue (customer_id, month)
);

CREATE TABLE fct_crm_activity (
    customer_id TEXT NOT NULL,
    month TEXT NOT NULL,
    csm_owner TEXT NOT NULL,
    touchpoints INTEGER NOT NULL CHECK (touchpoints >= 0),
    meetings INTEGER NOT NULL CHECK (meetings BETWEEN 0 AND touchpoints),
    days_since_last_contact INTEGER NOT NULL CHECK (days_since_last_contact >= 0),
    health_status TEXT NOT NULL CHECK (health_status IN ('green', 'amber', 'red')),
    PRIMARY KEY (customer_id, month),
    FOREIGN KEY (customer_id, month) REFERENCES fct_monthly_revenue (customer_id, month)
);

CREATE TABLE fct_support_case (
    case_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    resolution_hours REAL NOT NULL CHECK (resolution_hours > 0),
    csat_score REAL CHECK (csat_score BETWEEN 1 AND 5),
    FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id)
);

CREATE TABLE fct_risk_snapshot (
    snapshot_month TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    annual_contract_value REAL NOT NULL CHECK (annual_contract_value > 0),
    risk_score_churn REAL NOT NULL CHECK (risk_score_churn BETWEEN 0 AND 100),
    risk_score_deterioration REAL NOT NULL CHECK (risk_score_deterioration BETWEEN 0 AND 100),
    risk_score_discount REAL NOT NULL CHECK (risk_score_discount BETWEEN 0 AND 100),
    risk_score_payment REAL NOT NULL CHECK (risk_score_payment BETWEEN 0 AND 100),
    composite_risk_score REAL NOT NULL CHECK (composite_risk_score BETWEEN 0 AND 100),
    risk_tier TEXT NOT NULL,
    revenue_at_risk REAL NOT NULL CHECK (revenue_at_risk >= 0),
    outcome_observed INTEGER NOT NULL CHECK (outcome_observed IN (0, 1)),
    outcome_horizon_months INTEGER NOT NULL CHECK (outcome_horizon_months > 0),
    future_collected REAL,
    realized_value_loss REAL,
    realized_loss_rate REAL CHECK (realized_loss_rate BETWEEN 0 AND 1),
    churn_within_horizon INTEGER,
    PRIMARY KEY (snapshot_month, customer_id),
    FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id)
);

CREATE TABLE fct_current_risk (
    customer_id TEXT PRIMARY KEY,
    annual_contract_value REAL NOT NULL CHECK (annual_contract_value > 0),
    composite_risk_score REAL NOT NULL CHECK (composite_risk_score BETWEEN 0 AND 100),
    risk_tier TEXT NOT NULL,
    calibrated_risk_tier TEXT NOT NULL,
    revenue_at_risk REAL NOT NULL CHECK (revenue_at_risk >= 0),
    calibrated_loss_rate REAL NOT NULL CHECK (calibrated_loss_rate BETWEEN 0 AND 1),
    expected_loss_3m REAL NOT NULL CHECK (expected_loss_3m >= 0),
    dominant_driver TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id)
);

CREATE TABLE fct_intervention (
    intervention_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    csm_owner TEXT NOT NULL,
    sales_rep TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    calibrated_risk_tier TEXT NOT NULL,
    composite_risk_score REAL NOT NULL CHECK (composite_risk_score BETWEEN 0 AND 100),
    annual_contract_value REAL NOT NULL CHECK (annual_contract_value > 0),
    dominant_driver TEXT NOT NULL,
    action_type TEXT NOT NULL,
    health_status TEXT NOT NULL,
    days_since_last_contact INTEGER NOT NULL CHECK (days_since_last_contact >= 0),
    open_support_cases INTEGER NOT NULL CHECK (open_support_cases >= 0),
    open_high_priority_cases INTEGER NOT NULL CHECK (open_high_priority_cases >= 0),
    opened_at TEXT NOT NULL,
    due_at TEXT NOT NULL,
    measurement_window_end TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome TEXT NOT NULL,
    closed_at TEXT,
    expected_value REAL NOT NULL CHECK (expected_value >= 0),
    recovered_amount REAL NOT NULL CHECK (recovered_amount >= 0),
    recovery_rate REAL NOT NULL CHECK (recovery_rate >= 0),
    outcome_evidence TEXT NOT NULL,
    is_causal_estimate INTEGER NOT NULL CHECK (is_causal_estimate IN (0, 1)),
    FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id)
);

CREATE INDEX idx_revenue_month ON fct_monthly_revenue (month);
CREATE INDEX idx_usage_month ON fct_product_usage (month);
CREATE INDEX idx_crm_month ON fct_crm_activity (month);
CREATE INDEX idx_support_customer_status ON fct_support_case (customer_id, status);
CREATE INDEX idx_snapshot_customer_month ON fct_risk_snapshot (customer_id, snapshot_month);
CREATE INDEX idx_intervention_owner_status ON fct_intervention (csm_owner, status);

CREATE VIEW mart_current_account_risk AS
WITH latest_crm_month AS (
    SELECT MAX(month) AS month FROM fct_crm_activity
),
support AS (
    SELECT
        customer_id,
        SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END) AS open_support_cases,
        SUM(CASE WHEN status = 'open' AND severity IN ('high', 'critical') THEN 1 ELSE 0 END) AS open_high_priority_cases
    FROM fct_support_case
    GROUP BY customer_id
)
SELECT
    r.customer_id,
    c.company_name,
    c.segment,
    c.region,
    c.industry,
    c.sales_rep,
    crm.csm_owner,
    crm.health_status,
    r.annual_contract_value,
    r.composite_risk_score,
    r.risk_tier,
    r.calibrated_risk_tier,
    r.revenue_at_risk,
    r.calibrated_loss_rate,
    r.expected_loss_3m,
    r.dominant_driver,
    COALESCE(s.open_support_cases, 0) AS open_support_cases,
    COALESCE(s.open_high_priority_cases, 0) AS open_high_priority_cases
FROM fct_current_risk AS r
JOIN dim_customer AS c USING (customer_id)
LEFT JOIN fct_crm_activity AS crm
    ON r.customer_id = crm.customer_id
    AND crm.month = (SELECT month FROM latest_crm_month)
LEFT JOIN support AS s USING (customer_id);

CREATE VIEW mart_intervention_control AS
SELECT
    csm_owner,
    action_type,
    status,
    outcome,
    COUNT(*) AS interventions,
    SUM(expected_value) AS expected_value,
    SUM(recovered_amount) AS recovered_amount,
    CASE
        WHEN SUM(CASE WHEN outcome <> 'pending' THEN expected_value ELSE 0 END) > 0
        THEN SUM(CASE WHEN outcome <> 'pending' THEN recovered_amount ELSE 0 END)
             / SUM(CASE WHEN outcome <> 'pending' THEN expected_value ELSE 0 END)
        ELSE NULL
    END AS measured_recovery_rate
FROM fct_intervention
GROUP BY csm_owner, action_type, status, outcome;
