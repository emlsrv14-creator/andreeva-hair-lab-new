-- Track actual business operating expenses for cash-based net profit analytics.
CREATE TABLE IF NOT EXISTS business_expenses (
    id BIGSERIAL PRIMARY KEY,
    amount_rub INTEGER NOT NULL CHECK (amount_rub > 0),
    category TEXT NOT NULL CHECK (length(trim(category)) >= 2),
    description TEXT NOT NULL DEFAULT '',
    expense_date DATE NOT NULL,
    created_by_telegram_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_business_expenses_date
    ON business_expenses(expense_date DESC, created_at DESC);
