CREATE TABLE resume_documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  source_upload_id uuid REFERENCES resume_uploads(id) ON DELETE SET NULL,
  title text NOT NULL DEFAULT 'Primary resume',
  draft jsonb NOT NULL,
  version integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT resume_documents_title_not_blank CHECK (btrim(title) <> ''),
  CONSTRAINT resume_documents_draft_object CHECK (jsonb_typeof(draft) = 'object'),
  CONSTRAINT resume_documents_version_positive CHECK (version > 0)
);

CREATE INDEX resume_documents_source_upload_idx
  ON resume_documents (source_upload_id)
  WHERE source_upload_id IS NOT NULL;

CREATE TRIGGER resume_documents_set_updated_at
BEFORE UPDATE ON resume_documents
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
