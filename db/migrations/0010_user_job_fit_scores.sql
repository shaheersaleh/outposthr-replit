ALTER TABLE resume_documents
  ADD CONSTRAINT resume_documents_fit_identity_unique UNIQUE (id, user_id);

CREATE TABLE user_job_fit_scores (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  resume_id uuid NOT NULL,
  resume_revision integer NOT NULL,
  job_content_hash char(64) NOT NULL,
  scoring_version text NOT NULL,
  model_name text NOT NULL,
  final_score numeric(5, 2) NOT NULL,
  route text NOT NULL,
  assessment jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT user_job_fit_scores_resume_identity_fk FOREIGN KEY (resume_id, user_id)
    REFERENCES resume_documents(id, user_id) ON DELETE CASCADE,
  CONSTRAINT user_job_fit_scores_revision_positive CHECK (resume_revision > 0),
  CONSTRAINT user_job_fit_scores_hash_format CHECK (
    job_content_hash ~ '^[0-9a-f]{64}$'
  ),
  CONSTRAINT user_job_fit_scores_version_not_blank CHECK (
    btrim(scoring_version) <> ''
  ),
  CONSTRAINT user_job_fit_scores_model_not_blank CHECK (btrim(model_name) <> ''),
  CONSTRAINT user_job_fit_scores_score_range CHECK (final_score BETWEEN 0 AND 100),
  CONSTRAINT user_job_fit_scores_route_valid CHECK (
    route IN ('strong_match', 'tailoring_recommended', 'sub_threshold')
  ),
  CONSTRAINT user_job_fit_scores_assessment_object CHECK (
    jsonb_typeof(assessment) = 'object'
  ),
  CONSTRAINT user_job_fit_scores_cache_unique UNIQUE (
    user_id, job_id, resume_id, resume_revision, job_content_hash,
    scoring_version, model_name
  )
);

CREATE INDEX user_job_fit_scores_user_score_idx
  ON user_job_fit_scores (user_id, final_score DESC, updated_at DESC);

CREATE INDEX user_job_fit_scores_user_job_latest_idx
  ON user_job_fit_scores (user_id, job_id, updated_at DESC);

CREATE TRIGGER user_job_fit_scores_set_updated_at
BEFORE UPDATE ON user_job_fit_scores
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
