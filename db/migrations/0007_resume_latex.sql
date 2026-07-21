ALTER TABLE resume_uploads
  ADD COLUMN latex_source text;

ALTER TABLE resume_uploads
  ADD CONSTRAINT resume_uploads_latex_not_blank CHECK (
    latex_source IS NULL OR btrim(latex_source) <> ''
  );
