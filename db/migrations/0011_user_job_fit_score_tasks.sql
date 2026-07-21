CREATE TABLE user_job_fit_score_tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  scrape_run_id uuid REFERENCES job_scrape_runs(id) ON DELETE SET NULL,
  status text NOT NULL DEFAULT 'pending',
  attempts integer NOT NULL DEFAULT 0,
  last_error text,
  locked_at timestamptz,
  completed_score_id uuid REFERENCES user_job_fit_scores(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT user_job_fit_score_tasks_attempts_nonnegative CHECK (attempts >= 0),
  CONSTRAINT user_job_fit_score_tasks_status_valid CHECK (
    status IN ('pending', 'running', 'completed', 'failed', 'skipped')
  ),
  CONSTRAINT user_job_fit_score_tasks_unique_user_job UNIQUE (user_id, job_id)
);

CREATE INDEX user_job_fit_score_tasks_work_idx
  ON user_job_fit_score_tasks (status, updated_at)
  WHERE status IN ('pending', 'running');

CREATE INDEX user_job_fit_score_tasks_user_job_idx
  ON user_job_fit_score_tasks (user_id, job_id, updated_at DESC);

CREATE TRIGGER user_job_fit_score_tasks_set_updated_at
BEFORE UPDATE ON user_job_fit_score_tasks
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
