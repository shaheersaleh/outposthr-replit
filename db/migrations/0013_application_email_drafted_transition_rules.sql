INSERT INTO application_status_transition_rules (from_status, to_status) VALUES
  ('pending_approval', 'email_drafted'),
  ('email_drafted', 'tailoring'),
  ('email_drafted', 'submitting'),
  ('email_drafted', 'withdrawn')
ON CONFLICT DO NOTHING;
