INSERT INTO user_job_discoveries (
  user_id,
  job_id,
  scrape_run_id,
  state,
  discovered_at
)
SELECT
  user_id,
  job_id,
  NULL,
  'reviewed',
  created_at
FROM applications
ON CONFLICT (user_id, job_id) DO NOTHING;
