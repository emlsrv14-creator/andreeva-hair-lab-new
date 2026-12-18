-- Prevent overlapping availability windows in the admin calendar.
-- btree_gist is installed by migration 004.
ALTER TABLE booking_slots
  ADD CONSTRAINT booking_slots_no_overlap
  EXCLUDE USING gist (
    tstzrange(starts_at, ends_at, '[)') WITH &&
  );
