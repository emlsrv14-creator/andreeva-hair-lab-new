ALTER TABLE wheel_spins ADD COLUMN IF NOT EXISTS request_id UUID;
CREATE UNIQUE INDEX IF NOT EXISTS uq_wheel_spins_client_request
ON wheel_spins (client_id, request_id) WHERE request_id IS NOT NULL;