ALTER TABLE resume_tailoring_sessions
  ADD COLUMN chat_messages jsonb NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN chat_summary text NOT NULL DEFAULT '';

ALTER TABLE resume_tailoring_sessions
  ADD CONSTRAINT resume_tailoring_sessions_chat_messages_array CHECK (
    jsonb_typeof(chat_messages) = 'array'
  ),
  ADD CONSTRAINT resume_tailoring_sessions_chat_summary_length CHECK (
    length(chat_summary) <= 12000
  );
