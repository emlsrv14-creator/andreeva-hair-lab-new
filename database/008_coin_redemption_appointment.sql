-- Link coin redemptions to the upcoming appointment they are intended to discount.
-- Apply after the existing coin transaction and appointment tables are present.
ALTER TABLE coin_transactions
    ADD COLUMN IF NOT EXISTS appointment_id BIGINT REFERENCES appointments(id);

CREATE INDEX IF NOT EXISTS idx_coin_transactions_appointment
    ON coin_transactions(appointment_id)
    WHERE appointment_id IS NOT NULL;
