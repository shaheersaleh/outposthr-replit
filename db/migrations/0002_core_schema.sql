CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  full_name text,
  password_hash text,
  auth_provider text NOT NULL DEFAULT 'local',
  auth_provider_subject text,
  status user_status NOT NULL DEFAULT 'active',
  timezone text NOT NULL DEFAULT 'UTC',
  onboarding_completed_at timestamptz,
  settings jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz,
  CONSTRAINT users_email_not_blank CHECK (btrim(email) <> ''),
  CONSTRAINT users_settings_is_object CHECK (jsonb_typeof(settings) = 'object'),
  CONSTRAINT users_provider_subject_pair CHECK (
    (auth_provider = 'local' AND auth_provider_subject IS NULL)
    OR (auth_provider <> 'local' AND auth_provider_subject IS NOT NULL)
  )
);

CREATE UNIQUE INDEX users_email_unique_idx
  ON users (lower(email))
  WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX users_provider_subject_unique_idx
  ON users (auth_provider, auth_provider_subject)
  WHERE auth_provider_subject IS NOT NULL AND deleted_at IS NULL;

CREATE TABLE profile_facts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  fact_type profile_fact_type NOT NULL,
  label text NOT NULL,
  value jsonb NOT NULL,
  source fact_source NOT NULL DEFAULT 'manual',
  source_reference text,
  is_verified boolean NOT NULL DEFAULT false,
  sort_order integer NOT NULL DEFAULT 0,
  valid_from date,
  valid_to date,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT profile_facts_label_not_blank CHECK (btrim(label) <> ''),
  CONSTRAINT profile_facts_sort_order_nonnegative CHECK (sort_order >= 0),
  CONSTRAINT profile_facts_date_order CHECK (
    valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from
  )
);

CREATE INDEX profile_facts_user_type_idx
  ON profile_facts (user_id, fact_type, sort_order, created_at);

CREATE INDEX profile_facts_unverified_idx
  ON profile_facts (user_id, created_at)
  WHERE is_verified = false;

CREATE TABLE jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source text NOT NULL,
  external_id text,
  source_url text,
  application_url text,
  company_name text NOT NULL,
  title text NOT NULL,
  description text NOT NULL,
  location_text text,
  workplace workplace_type NOT NULL DEFAULT 'unknown',
  employment_type text,
  salary_min numeric(12, 2),
  salary_max numeric(12, 2),
  salary_currency char(3),
  status job_status NOT NULL DEFAULT 'active',
  posted_at timestamptz,
  closes_at timestamptz,
  scraped_at timestamptz NOT NULL DEFAULT now(),
  raw_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT jobs_source_not_blank CHECK (btrim(source) <> ''),
  CONSTRAINT jobs_company_not_blank CHECK (btrim(company_name) <> ''),
  CONSTRAINT jobs_title_not_blank CHECK (btrim(title) <> ''),
  CONSTRAINT jobs_description_not_blank CHECK (btrim(description) <> ''),
  CONSTRAINT jobs_salary_nonnegative CHECK (
    (salary_min IS NULL OR salary_min >= 0)
    AND (salary_max IS NULL OR salary_max >= 0)
  ),
  CONSTRAINT jobs_salary_order CHECK (
    salary_min IS NULL OR salary_max IS NULL OR salary_max >= salary_min
  ),
  CONSTRAINT jobs_salary_currency_present CHECK (
    (salary_min IS NULL AND salary_max IS NULL)
    OR salary_currency IS NOT NULL
  ),
  CONSTRAINT jobs_raw_payload_is_object CHECK (jsonb_typeof(raw_payload) = 'object')
);

CREATE UNIQUE INDEX jobs_source_external_id_unique_idx
  ON jobs (source, external_id)
  WHERE external_id IS NOT NULL;

CREATE UNIQUE INDEX jobs_source_url_unique_idx
  ON jobs (source_url)
  WHERE source_url IS NOT NULL;

CREATE INDEX jobs_status_scraped_idx ON jobs (status, scraped_at DESC);
CREATE INDEX jobs_closing_idx ON jobs (closes_at) WHERE status = 'active';
CREATE INDEX jobs_search_idx ON jobs USING gin (
  to_tsvector(
    'english',
    coalesce(title, '') || ' ' || coalesce(company_name, '') || ' ' || coalesce(description, '')
  )
);

CREATE TABLE applications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
  status application_status NOT NULL DEFAULT 'discovered',
  submission_method submission_method,
  raw_match_score numeric(5, 2),
  tailored_match_score numeric(5, 2),
  score_improvement numeric(5, 2) GENERATED ALWAYS AS (
    tailored_match_score - raw_match_score
  ) STORED,
  match_analysis jsonb NOT NULL DEFAULT '{}'::jsonb,
  tailored_resume_url text,
  cover_letter_url text,
  form_answers jsonb NOT NULL DEFAULT '{}'::jsonb,
  external_application_id text,
  requires_user_action boolean NOT NULL DEFAULT false,
  failure_code text,
  failure_message text,
  applied_at timestamptz,
  version integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT applications_user_job_unique UNIQUE (user_id, job_id),
  CONSTRAINT applications_identity_unique UNIQUE (id, user_id, job_id),
  CONSTRAINT applications_raw_score_range CHECK (
    raw_match_score IS NULL OR raw_match_score BETWEEN 0 AND 100
  ),
  CONSTRAINT applications_tailored_score_range CHECK (
    tailored_match_score IS NULL OR tailored_match_score BETWEEN 0 AND 100
  ),
  CONSTRAINT applications_match_analysis_is_object CHECK (
    jsonb_typeof(match_analysis) = 'object'
  ),
  CONSTRAINT applications_form_answers_is_object CHECK (
    jsonb_typeof(form_answers) = 'object'
  ),
  CONSTRAINT applications_applied_timestamp CHECK (
    status <> 'applied' OR applied_at IS NOT NULL
  ),
  CONSTRAINT applications_failure_details CHECK (
    status <> 'failed' OR failure_message IS NOT NULL
  )
);

CREATE INDEX applications_user_status_idx
  ON applications (user_id, status, updated_at DESC);

CREATE INDEX applications_job_idx ON applications (job_id);
CREATE INDEX applications_needs_action_idx
  ON applications (user_id, updated_at DESC)
  WHERE requires_user_action = true;

CREATE TABLE skill_gap_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  application_id uuid,
  skill_name text NOT NULL,
  normalized_skill_name text NOT NULL,
  occurrence_count integer NOT NULL DEFAULT 1,
  market_demand_percentage numeric(5, 2),
  estimated_score_impact numeric(5, 2),
  evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
  detected_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT skill_gap_user_job_skill_unique UNIQUE (
    user_id,
    job_id,
    normalized_skill_name
  ),
  CONSTRAINT skill_gap_application_identity_fk FOREIGN KEY (
    application_id,
    user_id,
    job_id
  ) REFERENCES applications (id, user_id, job_id) ON DELETE CASCADE,
  CONSTRAINT skill_gap_name_not_blank CHECK (
    btrim(skill_name) <> '' AND btrim(normalized_skill_name) <> ''
  ),
  CONSTRAINT skill_gap_occurrence_positive CHECK (occurrence_count > 0),
  CONSTRAINT skill_gap_market_demand_range CHECK (
    market_demand_percentage IS NULL OR market_demand_percentage BETWEEN 0 AND 100
  ),
  CONSTRAINT skill_gap_score_impact_nonnegative CHECK (
    estimated_score_impact IS NULL OR estimated_score_impact >= 0
  ),
  CONSTRAINT skill_gap_evidence_is_array CHECK (jsonb_typeof(evidence) = 'array')
);

CREATE INDEX skill_gap_user_priority_idx
  ON skill_gap_log (
    user_id,
    occurrence_count DESC,
    market_demand_percentage DESC NULLS LAST
  )
  WHERE resolved_at IS NULL;

CREATE INDEX skill_gap_normalized_skill_idx
  ON skill_gap_log (normalized_skill_name, detected_at DESC);

CREATE TRIGGER users_set_updated_at
BEFORE UPDATE ON users
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER profile_facts_set_updated_at
BEFORE UPDATE ON profile_facts
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER jobs_set_updated_at
BEFORE UPDATE ON jobs
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE FUNCTION set_application_update_metadata()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.updated_at = now();
  NEW.version = OLD.version + 1;
  RETURN NEW;
END;
$$;

CREATE TRIGGER applications_set_update_metadata
BEFORE UPDATE ON applications
FOR EACH ROW EXECUTE FUNCTION set_application_update_metadata();

CREATE TRIGGER skill_gap_log_set_updated_at
BEFORE UPDATE ON skill_gap_log
FOR EACH ROW EXECUTE FUNCTION set_updated_at();
