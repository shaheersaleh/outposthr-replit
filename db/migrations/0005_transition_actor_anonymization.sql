CREATE OR REPLACE FUNCTION prevent_application_transition_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  IF TG_OP = 'UPDATE'
    AND OLD.actor_id IS NOT NULL
    AND NEW.actor_id IS NULL
    AND (to_jsonb(NEW) - 'actor_id') = (to_jsonb(OLD) - 'actor_id')
  THEN
    RETURN NEW;
  END IF;

  RAISE EXCEPTION 'Application state transitions are append-only'
    USING ERRCODE = 'P0001',
          DETAIL = 'outpost_append_only_transition_log';
END;
$$;
