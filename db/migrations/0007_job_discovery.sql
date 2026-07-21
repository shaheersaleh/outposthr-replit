CREATE TYPE job_scrape_run_status AS ENUM (
  'queued',
  'running',
  'completed',
  'partial',
  'failed'
);

CREATE TYPE user_job_discovery_state AS ENUM (
  'scraped',
  'reviewed',
  'ignored'
);

CREATE TABLE job_scrape_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  source text NOT NULL DEFAULT 'linkedin',
  status job_scrape_run_status NOT NULL DEFAULT 'queued',
  keywords jsonb NOT NULL,
  location_text text,
  found_count integer NOT NULL DEFAULT 0,
  inserted_count integer NOT NULL DEFAULT 0,
  updated_count integer NOT NULL DEFAULT 0,
  skipped_count integer NOT NULL DEFAULT 0,
  error_count integer NOT NULL DEFAULT 0,
  error_message text,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT job_scrape_runs_source_not_blank CHECK (btrim(source) <> ''),
  CONSTRAINT job_scrape_runs_keywords_array CHECK (jsonb_typeof(keywords) = 'array'),
  CONSTRAINT job_scrape_runs_counts_nonnegative CHECK (
    found_count >= 0 AND inserted_count >= 0 AND updated_count >= 0
    AND skipped_count >= 0 AND error_count >= 0
  )
);

CREATE UNIQUE INDEX job_scrape_runs_one_active_per_user_idx
  ON job_scrape_runs (user_id)
  WHERE status IN ('queued', 'running');

CREATE INDEX job_scrape_runs_user_created_idx
  ON job_scrape_runs (user_id, created_at DESC);

CREATE TRIGGER job_scrape_runs_set_updated_at
BEFORE UPDATE ON job_scrape_runs
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE user_job_discoveries (
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  scrape_run_id uuid REFERENCES job_scrape_runs(id) ON DELETE SET NULL,
  state user_job_discovery_state NOT NULL DEFAULT 'scraped',
  discovered_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, job_id)
);

CREATE INDEX user_job_discoveries_user_state_idx
  ON user_job_discoveries (user_id, state, discovered_at DESC);

CREATE INDEX user_job_discoveries_job_idx
  ON user_job_discoveries (job_id);

CREATE TRIGGER user_job_discoveries_set_updated_at
BEFORE UPDATE ON user_job_discoveries
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
