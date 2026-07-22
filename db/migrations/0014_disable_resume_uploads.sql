ALTER TABLE IF EXISTS resume_documents
  DROP COLUMN IF EXISTS source_upload_id;

DROP TABLE IF EXISTS resume_uploads;

DROP TYPE IF EXISTS resume_parse_status;
