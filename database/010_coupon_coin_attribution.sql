-- Attribute coin lots awarded for money coupons to the wheel spin that issued them.
-- Apply after 001_initial_schema.sql and the wheel/coin tables exist.
ALTER TABLE coin_transactions
    ADD COLUMN IF NOT EXISTS wheel_spin_id BIGINT REFERENCES wheel_spins(id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_coin_transactions_wheel_spin_award
    ON coin_transactions(wheel_spin_id)
    WHERE wheel_spin_id IS NOT NULL;
