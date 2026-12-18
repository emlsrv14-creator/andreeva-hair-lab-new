-- Apply only to the NEW staging database after 001_initial_schema.sql.
-- Guarantees that concurrent requests cannot create overlapping active appointments.
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE appointments
  ADD CONSTRAINT appointments_no_active_time_overlap
  EXCLUDE USING gist (
    tstzrange(starts_at, ends_at, '[)') WITH &&
  )
  WHERE (status IN ('pending', 'confirmed'));
