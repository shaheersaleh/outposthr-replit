ALTER TABLE resume_documents
  DROP CONSTRAINT IF EXISTS resume_documents_user_id_key;

ALTER TABLE resume_documents
  DROP CONSTRAINT IF EXISTS resume_documents_version_positive;

ALTER TABLE resume_documents
  RENAME COLUMN version TO revision;

ALTER TABLE resume_documents
  ADD COLUMN full_name text,
  ADD COLUMN category_key text,
  ADD COLUMN category_label text,
  ADD COLUMN category_confidence numeric(4, 3),
  ADD COLUMN classified_by text,
  ADD COLUMN latex_source text,
  ADD COLUMN is_active boolean NOT NULL DEFAULT true;

UPDATE resume_documents AS resume
SET full_name = COALESCE(NULLIF(btrim(users.full_name), ''), 'Candidate'),
    title = 'General Resume',
    category_key = 'general',
    category_label = 'General',
    category_confidence = 0,
    classified_by = 'migration',
    latex_source = '% OUTPOST_LEGACY_REGENERATE'
FROM users
WHERE users.id = resume.user_id;

ALTER TABLE resume_documents
  ALTER COLUMN full_name SET NOT NULL,
  ALTER COLUMN category_key SET NOT NULL,
  ALTER COLUMN category_label SET NOT NULL,
  ALTER COLUMN category_confidence SET NOT NULL,
  ALTER COLUMN classified_by SET NOT NULL,
  ALTER COLUMN latex_source SET NOT NULL,
  ADD CONSTRAINT resume_documents_full_name_not_blank CHECK (btrim(full_name) <> ''),
  ADD CONSTRAINT resume_documents_category_key_format CHECK (
    category_key ~ '^[a-z][a-z0-9_]{1,79}$'
  ),
  ADD CONSTRAINT resume_documents_category_label_not_blank CHECK (
    btrim(category_label) <> ''
  ),
  ADD CONSTRAINT resume_documents_category_confidence_range CHECK (
    category_confidence BETWEEN 0 AND 1
  ),
  ADD CONSTRAINT resume_documents_classified_by_not_blank CHECK (
    btrim(classified_by) <> ''
  ),
  ADD CONSTRAINT resume_documents_latex_source_not_blank CHECK (
    btrim(latex_source) <> ''
  ),
  ADD CONSTRAINT resume_documents_revision_positive CHECK (revision > 0),
  ADD CONSTRAINT resume_documents_user_category_unique UNIQUE (user_id, category_key);

CREATE INDEX resume_documents_user_active_idx
  ON resume_documents (user_id, updated_at DESC)
  WHERE is_active = true;

CREATE TABLE resume_tailoring_sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  resume_id uuid NOT NULL REFERENCES resume_documents(id) ON DELETE CASCADE,
  job_id uuid REFERENCES jobs(id) ON DELETE SET NULL,
  base_revision integer NOT NULL,
  status text NOT NULL DEFAULT 'active',
  draft jsonb NOT NULL,
  latex_source text NOT NULL,
  update_category_resume boolean NOT NULL DEFAULT true,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT resume_tailoring_sessions_base_revision_positive CHECK (
    base_revision > 0
  ),
  CONSTRAINT resume_tailoring_sessions_status_valid CHECK (
    status IN ('active', 'completed', 'discarded')
  ),
  CONSTRAINT resume_tailoring_sessions_draft_object CHECK (
    jsonb_typeof(draft) = 'object'
  ),
  CONSTRAINT resume_tailoring_sessions_latex_not_blank CHECK (
    btrim(latex_source) <> ''
  ),
  CONSTRAINT resume_tailoring_sessions_completion_consistent CHECK (
    (status = 'active' AND completed_at IS NULL)
    OR (status <> 'active' AND completed_at IS NOT NULL)
  )
);

CREATE UNIQUE INDEX resume_tailoring_sessions_one_active_idx
  ON resume_tailoring_sessions (
    user_id,
    resume_id,
    COALESCE(job_id, '00000000-0000-0000-0000-000000000000'::uuid)
  )
  WHERE status = 'active';

CREATE INDEX resume_tailoring_sessions_user_updated_idx
  ON resume_tailoring_sessions (user_id, updated_at DESC);

CREATE TABLE resume_job_matches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  resume_id uuid NOT NULL REFERENCES resume_documents(id) ON DELETE CASCADE,
  resume_revision integer NOT NULL,
  similarity_score numeric(5, 2) NOT NULL,
  content_score numeric(5, 2) NOT NULL,
  category_score numeric(5, 2) NOT NULL,
  selected boolean NOT NULL DEFAULT false,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT resume_job_matches_identity_unique UNIQUE (user_id, job_id, resume_id),
  CONSTRAINT resume_job_matches_revision_positive CHECK (resume_revision > 0),
  CONSTRAINT resume_job_matches_similarity_range CHECK (
    similarity_score BETWEEN 0 AND 100
  ),
  CONSTRAINT resume_job_matches_content_range CHECK (content_score BETWEEN 0 AND 100),
  CONSTRAINT resume_job_matches_category_range CHECK (category_score BETWEEN 0 AND 100),
  CONSTRAINT resume_job_matches_details_object CHECK (jsonb_typeof(details) = 'object')
);

CREATE UNIQUE INDEX resume_job_matches_one_selected_idx
  ON resume_job_matches (user_id, job_id)
  WHERE selected = true;

CREATE INDEX resume_job_matches_job_score_idx
  ON resume_job_matches (user_id, job_id, similarity_score DESC);

CREATE TRIGGER resume_tailoring_sessions_set_updated_at
BEFORE UPDATE ON resume_tailoring_sessions
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER resume_job_matches_set_updated_at
BEFORE UPDATE ON resume_job_matches
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
