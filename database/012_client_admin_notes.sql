CREATE TABLE IF NOT EXISTS client_admin_notes (
    id BIGSERIAL PRIMARY KEY,
    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    admin_telegram_id BIGINT NOT NULL,
    note TEXT NOT NULL CHECK (char_length(note) BETWEEN 1 AND 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_client_admin_notes_client_created
    ON client_admin_notes (client_id, created_at DESC);
