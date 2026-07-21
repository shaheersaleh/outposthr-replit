DELETE FROM profile_facts
WHERE is_verified = false;

DROP INDEX IF EXISTS profile_facts_unverified_idx;

ALTER TABLE profile_facts
  ALTER COLUMN is_verified SET DEFAULT true,
  ADD CONSTRAINT profile_facts_verified_only CHECK (is_verified = true);
