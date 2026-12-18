-- FIFO consumption of expiring earned coin lots.
-- Required by client redemption and administrator manual coin deductions.
CREATE TABLE IF NOT EXISTS coin_lot_consumptions (
    earn_transaction_id BIGINT NOT NULL
      REFERENCES coin_transactions(id) ON DELETE RESTRICT,
    redeem_transaction_id BIGINT NOT NULL
      REFERENCES coin_transactions(id) ON DELETE RESTRICT,
    amount INTEGER NOT NULL CHECK (amount > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (earn_transaction_id, redeem_transaction_id)
);

CREATE INDEX IF NOT EXISTS idx_coin_lot_consumptions_redeem
  ON coin_lot_consumptions(redeem_transaction_id);
