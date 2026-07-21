CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TYPE user_status AS ENUM (
  'active',
  'disabled',
  'pending_deletion'
);

CREATE TYPE profile_fact_type AS ENUM (
  'personal',
  'education',
  'work_experience',
  'project',
  'skill',
  'target_preference'
);

CREATE TYPE fact_source AS ENUM (
  'manual',
  'resume',
  'import',
  'system'
);

CREATE TYPE job_status AS ENUM (
  'active',
  'closed',
  'ignored',
  'expired'
);

CREATE TYPE workplace_type AS ENUM (
  'remote',
  'hybrid',
  'onsite',
  'unknown'
);

CREATE TYPE application_status AS ENUM (
  'discovered',
  'scored',
  'tailoring',
  'pending_approval',
  'approved',
  'submitting',
  'needs_action',
  'applied',
  'rejected',
  'failed',
  'withdrawn'
);

CREATE TYPE submission_method AS ENUM (
  'automated_form',
  'email_draft',
  'manual'
);

CREATE TYPE transition_actor_type AS ENUM (
  'system',
  'user',
  'worker',
  'admin'
);

CREATE FUNCTION set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;
