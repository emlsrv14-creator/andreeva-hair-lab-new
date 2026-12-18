-- Apply only after 001_initial_schema.sql to the NEW staging database.
-- Tracks which expiring earn lots were consumed by each redemption.
CREATE TABLE IF NOT EXISTS coin_lot_consumptions (
    id BIGSERIAL PRIMARY KEY,
    earn_transaction_id BIGINT NOT NULL REFERENCES coin_transactions(id),
    redeem_transaction_id BIGINT NOT NULL REFERENCES coin_transactions(id),
    amount INTEGER NOT NULL CHECK (amount > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (earn_transaction_id, redeem_transaction_id)
);
CREATE INDEX IF NOT EXISTS idx_coin_lot_consumptions_earn
ON coin_lot_consumptions(earn_transaction_id);
