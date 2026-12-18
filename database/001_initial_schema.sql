-- ANDREEVA HAIR LAB: initial PostgreSQL schema
-- Apply only to the NEW staging database. Never run against legacy/production DB.

CREATE TABLE IF NOT EXISTS clients (
    id BIGSERIAL PRIMARY KEY,
    telegram_id BIGINT UNIQUE NOT NULL,
    telegram_username TEXT,
    first_name TEXT,
    last_name TEXT,
    phone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS services (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    price_rub INTEGER NOT NULL DEFAULT 0 CHECK (price_rub >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS booking_slots (
    id BIGSERIAL PRIMARY KEY,
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    is_available BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ends_at > starts_at),
    UNIQUE (starts_at, ends_at)
);

CREATE TABLE IF NOT EXISTS appointments (
    id BIGSERIAL PRIMARY KEY,
    client_id BIGINT NOT NULL REFERENCES clients(id),
    slot_id BIGINT REFERENCES booking_slots(id),
    starts_at TIMESTAMPTZ NOT NULL,
    ends_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','confirmed','completed','cancelled','no_show')),
    client_note TEXT NOT NULL DEFAULT '',
    admin_note TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (ends_at > starts_at)
);
CREATE INDEX IF NOT EXISTS idx_appointments_client_date ON appointments(client_id, starts_at DESC);
CREATE INDEX IF NOT EXISTS idx_appointments_status_date ON appointments(status, starts_at);

CREATE TABLE IF NOT EXISTS appointment_services (
    appointment_id BIGINT NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    service_id BIGINT NOT NULL REFERENCES services(id),
    service_name_snapshot TEXT NOT NULL,
    price_snapshot_rub INTEGER NOT NULL CHECK (price_snapshot_rub >= 0),
    duration_snapshot_minutes INTEGER NOT NULL CHECK (duration_snapshot_minutes > 0),
    PRIMARY KEY (appointment_id, service_id)
);

-- A payment is entered by an administrator after the visit.
-- Booking estimates are deliberately not stored as payments.
CREATE TABLE IF NOT EXISTS payments (
    id BIGSERIAL PRIMARY KEY,
    appointment_id BIGINT NOT NULL UNIQUE REFERENCES appointments(id),
    actual_amount_rub INTEGER NOT NULL CHECK (actual_amount_rub >= 0),
    entered_by_telegram_id BIGINT NOT NULL,
    entered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    note TEXT NOT NULL DEFAULT ''
);

-- Append-only ledger: positive amounts are earned, negative amounts are redeemed.
-- Earned lots expire individually after six months.
CREATE TABLE IF NOT EXISTS coin_transactions (
    id BIGSERIAL PRIMARY KEY,
    client_id BIGINT NOT NULL REFERENCES clients(id),
    payment_id BIGINT REFERENCES payments(id),
    transaction_type TEXT NOT NULL CHECK (transaction_type IN ('earn','redeem','adjust','expire')),
    amount INTEGER NOT NULL CHECK (amount <> 0),
    balance_effect INTEGER NOT NULL,
    expires_at TIMESTAMPTZ,
    created_by_telegram_id BIGINT,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
      (transaction_type = 'earn' AND amount > 0 AND balance_effect = amount AND expires_at IS NOT NULL)
      OR (transaction_type = 'redeem' AND amount < 0 AND balance_effect = amount)
      OR (transaction_type IN ('adjust','expire') AND balance_effect = amount)
    )
);
CREATE INDEX IF NOT EXISTS idx_coin_transactions_client_date ON coin_transactions(client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_coin_transactions_expiry ON coin_transactions(client_id, expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS wheel_prizes (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#8edcff',
    weight NUMERIC(10,3) NOT NULL DEFAULT 1 CHECK (weight >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    max_wins INTEGER CHECK (max_wins IS NULL OR max_wins >= 0),
    wins_count INTEGER NOT NULL DEFAULT 0 CHECK (wins_count >= 0),
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS wheel_spins (
    id BIGSERIAL PRIMARY KEY,
    client_id BIGINT NOT NULL REFERENCES clients(id),
    prize_id BIGINT REFERENCES wheel_prizes(id),
    prize_title_snapshot TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS admin_audit_log (
    id BIGSERIAL PRIMARY KEY,
    admin_telegram_id BIGINT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id BIGINT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON admin_audit_log(created_at DESC);
