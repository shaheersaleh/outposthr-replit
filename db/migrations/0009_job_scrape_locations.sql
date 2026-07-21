ALTER TABLE job_scrape_runs
  ADD COLUMN locations jsonb NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN workplace workplace_type NOT NULL DEFAULT 'unknown';

UPDATE job_scrape_runs
SET locations = jsonb_build_array(location_text)
WHERE location_text IS NOT NULL;

ALTER TABLE job_scrape_runs
  ADD CONSTRAINT job_scrape_runs_locations_array
  CHECK (jsonb_typeof(locations) = 'array');
