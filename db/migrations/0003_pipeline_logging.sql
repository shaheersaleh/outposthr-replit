CREATE TABLE application_status_transition_rules (
  from_status application_status NOT NULL,
  to_status application_status NOT NULL,
  PRIMARY KEY (from_status, to_status),
  CONSTRAINT application_status_rule_changes_state CHECK (from_status <> to_status)
);

INSERT INTO application_status_transition_rules (from_status, to_status) VALUES
  ('discovered', 'scored'),
  ('discovered', 'failed'),
  ('discovered', 'withdrawn'),
  ('scored', 'tailoring'),
  ('scored', 'pending_approval'),
  ('scored', 'needs_action'),
  ('scored', 'failed'),
  ('scored', 'withdrawn'),
  ('tailoring', 'pending_approval'),
  ('tailoring', 'failed'),
  ('tailoring', 'withdrawn'),
  ('pending_approval', 'approved'),
  ('pending_approval', 'tailoring'),
  ('pending_approval', 'withdrawn'),
  ('approved', 'submitting'),
  ('approved', 'withdrawn'),
  ('submitting', 'applied'),
  ('submitting', 'needs_action'),
  ('submitting', 'failed'),
  ('needs_action', 'submitting'),
  ('needs_action', 'failed'),
  ('needs_action', 'withdrawn'),
  ('failed', 'tailoring'),
  ('failed', 'submitting'),
  ('failed', 'withdrawn'),
  ('applied', 'rejected'),
  ('applied', 'withdrawn');

CREATE TABLE application_state_transitions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  application_id uuid NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  from_status application_status,
  to_status application_status NOT NULL,
  event_type text NOT NULL,
  note text,
  actor_type transition_actor_type NOT NULL DEFAULT 'system',
  actor_id uuid REFERENCES users(id) ON DELETE SET NULL,
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT application_transition_event_not_blank CHECK (btrim(event_type) <> ''),
  CONSTRAINT application_transition_metadata_is_object CHECK (
    jsonb_typeof(metadata) = 'object'
  ),
  CONSTRAINT application_transition_changes_state CHECK (
    from_status IS NULL OR from_status <> to_status
  )
);

CREATE INDEX application_transitions_timeline_idx
  ON application_state_transitions (application_id, occurred_at DESC, id DESC);

CREATE INDEX application_transitions_state_idx
  ON application_state_transitions (to_status, occurred_at DESC);

CREATE FUNCTION validate_application_status_transition()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  IF NEW.status = OLD.status THEN
    RETURN NEW;
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM application_status_transition_rules
    WHERE from_status = OLD.status AND to_status = NEW.status
  ) THEN
    RAISE EXCEPTION 'Invalid application status transition: % -> %', OLD.status, NEW.status
      USING ERRCODE = 'P0001',
            DETAIL = 'outpost_invalid_application_transition';
  END IF;

  RETURN NEW;
END;
$$;

CREATE FUNCTION log_application_state_transition()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  configured_actor_type text;
  configured_actor_id text;
  configured_metadata text;
BEGIN
  configured_actor_type := nullif(current_setting('outpost.transition_actor_type', true), '');
  configured_actor_id := nullif(current_setting('outpost.transition_actor_id', true), '');
  configured_metadata := nullif(current_setting('outpost.transition_metadata', true), '');

  INSERT INTO application_state_transitions (
    application_id,
    from_status,
    to_status,
    event_type,
    note,
    actor_type,
    actor_id,
    metadata
  ) VALUES (
    NEW.id,
    CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.status END,
    NEW.status,
    coalesce(
      nullif(current_setting('outpost.transition_event_type', true), ''),
      CASE WHEN TG_OP = 'INSERT' THEN 'application.created' ELSE 'application.status_changed' END
    ),
    nullif(current_setting('outpost.transition_note', true), ''),
    coalesce(configured_actor_type::transition_actor_type, 'system'),
    configured_actor_id::uuid,
    coalesce(configured_metadata::jsonb, '{}'::jsonb)
  );

  RETURN NEW;
END;
$$;

CREATE FUNCTION prevent_application_transition_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  RAISE EXCEPTION 'Application state transitions are append-only'
    USING ERRCODE = 'P0001',
          DETAIL = 'outpost_append_only_transition_log';
END;
$$;

CREATE TRIGGER applications_validate_status_transition
BEFORE UPDATE OF status ON applications
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION validate_application_status_transition();

CREATE TRIGGER applications_log_initial_state
AFTER INSERT ON applications
FOR EACH ROW EXECUTE FUNCTION log_application_state_transition();

CREATE TRIGGER applications_log_status_transition
AFTER UPDATE OF status ON applications
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION log_application_state_transition();

CREATE TRIGGER application_transitions_append_only
BEFORE UPDATE OR DELETE ON application_state_transitions
FOR EACH ROW EXECUTE FUNCTION prevent_application_transition_mutation();
