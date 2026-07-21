CREATE TYPE resume_parse_status AS ENUM (
  'queued',
  'parsing',
  'completed',
  'failed'
);

CREATE TABLE resume_uploads (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  original_filename text NOT NULL,
  content_type text NOT NULL DEFAULT 'application/pdf',
  size_bytes integer NOT NULL,
  sha256 text NOT NULL,
  file_content bytea,
  extracted_text text,
  parsed_draft jsonb,
  status resume_parse_status NOT NULL DEFAULT 'queued',
  progress smallint NOT NULL DEFAULT 0,
  error_message text,
  finalized_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT resume_uploads_filename_not_blank CHECK (btrim(original_filename) <> ''),
  CONSTRAINT resume_uploads_pdf_content_type CHECK (content_type = 'application/pdf'),
  CONSTRAINT resume_uploads_size_positive CHECK (size_bytes > 0),
  CONSTRAINT resume_uploads_progress_range CHECK (progress BETWEEN 0 AND 100),
  CONSTRAINT resume_uploads_sha256_format CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT resume_uploads_draft_object CHECK (
    parsed_draft IS NULL OR jsonb_typeof(parsed_draft) = 'object'
  )
);

CREATE INDEX resume_uploads_user_created_idx
  ON resume_uploads (user_id, created_at DESC);

CREATE TRIGGER resume_uploads_set_updated_at
BEFORE UPDATE ON resume_uploads
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
