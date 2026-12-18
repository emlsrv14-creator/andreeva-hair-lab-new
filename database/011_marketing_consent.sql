ALTER TABLE clients
  ADD COLUMN IF NOT EXISTS marketing_consent BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE clients
  ADD COLUMN IF NOT EXISTS marketing_consent_updated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_clients_marketing_consent
  ON clients (telegram_id) WHERE marketing_consent=TRUE;
