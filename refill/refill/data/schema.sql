-- Refill data model (DuckDB).
-- All TIMESTAMP columns are local Asia/Tashkent time. Money is integer UZS (so'm).
-- Guests are pseudonymous (guest_ref). No phone numbers are ever stored here.

CREATE TABLE IF NOT EXISTS restaurants (
    restaurant_id     VARCHAR PRIMARY KEY,
    name              VARCHAR NOT NULL,
    currency          VARCHAR DEFAULT 'UZS',
    margin_floor_pct  DOUBLE DEFAULT 0.30,   -- owner's minimum contribution margin after discount
    courier_cost_uzs  INTEGER DEFAULT 0,     -- variable delivery cost per order borne by the restaurant
    source            VARCHAR DEFAULT 'simulator'  -- simulator | delever | csv
);

CREATE TABLE IF NOT EXISTS branches (
    branch_id          VARCHAR PRIMARY KEY,
    restaurant_id      VARCHAR NOT NULL,
    name               VARCHAR NOT NULL,
    district           VARCHAR,
    open_hour          INTEGER DEFAULT 9,     -- local hour, inclusive
    close_hour         INTEGER DEFAULT 24,    -- local hour, exclusive (24 = midnight)
    capacity_override  INTEGER                -- orders/hour set by the manager; NULL = learned from history
);

CREATE TABLE IF NOT EXISTS menu_items (
    item_id        VARCHAR PRIMARY KEY,
    restaurant_id  VARCHAR NOT NULL,
    name           VARCHAR NOT NULL,
    category       VARCHAR,
    price_uzs      INTEGER NOT NULL,
    cost_uzs       INTEGER NOT NULL,        -- food cost (COGS)
    active         BOOLEAN DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS stop_list (
    branch_id  VARCHAR NOT NULL,
    item_id    VARCHAR NOT NULL,
    day        DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS guests (
    guest_ref         VARCHAR PRIMARY KEY,   -- pseudonymous id, e.g. g_000123
    restaurant_id     VARCHAR NOT NULL,
    home_branch_id    VARCHAR,
    first_order_at    TIMESTAMP,
    language          VARCHAR DEFAULT 'uz_latn',  -- uz_latn | uz_cyrl | ru
    consent_push      BOOLEAN DEFAULT FALSE,      -- app installed + push enabled
    consent_telegram  BOOLEAN DEFAULT FALSE,      -- guest started the restaurant's Telegram bot
    consent_sms       BOOLEAN DEFAULT FALSE,      -- advertising SMS consent (law since 2026-11-01)
    consent_call      BOOLEAN DEFAULT FALSE,      -- advertising call consent
    opted_out_sms     BOOLEAN DEFAULT FALSE,
    opted_out_call    BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS orders (
    order_id          VARCHAR PRIMARY KEY,
    restaurant_id     VARCHAR NOT NULL,
    branch_id         VARCHAR NOT NULL,
    guest_ref         VARCHAR NOT NULL,
    created_at        TIMESTAMP NOT NULL,
    status            VARCHAR NOT NULL,       -- delivered | cancelled
    cancel_reason     VARCHAR,                -- e.g. 'overload' when the kitchen was over capacity
    subtotal_uzs      INTEGER NOT NULL,
    discount_uzs      INTEGER DEFAULT 0,
    total_uzs         INTEGER NOT NULL,
    cost_uzs          INTEGER NOT NULL,       -- food cost of the items
    promo_code        VARCHAR,
    campaign_id       VARCHAR,
    delivery_minutes  INTEGER,
    source            VARCHAR                 -- app | telegram | web | phone
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id   VARCHAR NOT NULL,
    item_id    VARCHAR NOT NULL,
    qty        INTEGER NOT NULL,
    price_uzs  INTEGER NOT NULL,
    cost_uzs   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id    VARCHAR PRIMARY KEY,
    restaurant_id  VARCHAR NOT NULL,
    name           VARCHAR NOT NULL,
    source         VARCHAR DEFAULT 'refill',    -- history (made before Refill) | refill
    goal           VARCHAR,
    created_at     TIMESTAMP,
    start_at       TIMESTAMP,
    end_at         TIMESTAMP,
    budget_uzs     INTEGER,
    has_control    BOOLEAN DEFAULT TRUE,
    status         VARCHAR DEFAULT 'draft',   -- draft | pending_approval | running | done | rejected
    plan_json      VARCHAR                    -- the approved plan, for audit
);

CREATE TABLE IF NOT EXISTS campaign_assignments (
    campaign_id   VARCHAR NOT NULL,
    guest_ref     VARCHAR NOT NULL,
    variant       VARCHAR NOT NULL,           -- control | A | B ... (control is never contacted)
    channel       VARCHAR,                    -- push | telegram | sms | call
    discount_pct  INTEGER DEFAULT 0,
    promo_code    VARCHAR,
    assigned_at   TIMESTAMP
);

CREATE TABLE IF NOT EXISTS outreach_events (
    event_id      VARCHAR PRIMARY KEY,
    request_id    VARCHAR NOT NULL,
    campaign_id   VARCHAR,
    guest_ref     VARCHAR NOT NULL,
    channel       VARCHAR NOT NULL,
    variant       VARCHAR,
    status        VARCHAR NOT NULL,           -- blocked | queued | sent | delivered | failed | answered | ...
    reason        VARCHAR,
    cost_uzs      INTEGER DEFAULT 0,
    outcome       VARCHAR,
    event_at      TIMESTAMP NOT NULL,
    dry_run       BOOLEAN DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id  VARCHAR PRIMARY KEY,
    created_at   TIMESTAMP NOT NULL,
    kind         VARCHAR NOT NULL,            -- launch_campaign | delever_write | ...
    summary      VARCHAR,
    payload      VARCHAR NOT NULL,            -- JSON
    status       VARCHAR DEFAULT 'pending',   -- pending | approved | rejected | executed | failed
    decided_at   TIMESTAMP,
    decided_by   VARCHAR
);

-- Simulator only: the hidden truth, used by tests and to validate the models.
CREATE TABLE IF NOT EXISTS sim_truth_uplift (
    guest_ref     VARCHAR NOT NULL,
    as_of         DATE NOT NULL,
    channel       VARCHAR NOT NULL,
    discount_pct  INTEGER NOT NULL,
    p0_true       DOUBLE NOT NULL,            -- P(order within 7 days) with no contact
    uplift_true   DOUBLE NOT NULL             -- added probability from this offer on this channel
);

CREATE TABLE IF NOT EXISTS sim_truth_capacity (
    branch_id         VARCHAR PRIMARY KEY,
    true_capacity     INTEGER NOT NULL
);
