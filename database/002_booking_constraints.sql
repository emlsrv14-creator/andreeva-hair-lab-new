-- Apply after 001_initial_schema.sql on the NEW staging database only.
-- Prevent two active appointments from occupying the same slot.
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_appointment_slot
ON appointments(slot_id)
WHERE slot_id IS NOT NULL AND status IN ('pending','confirmed');

CREATE INDEX IF NOT EXISTS idx_available_slots_start
ON booking_slots(starts_at)
WHERE is_available = TRUE;
