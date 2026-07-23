CREATE TABLE outposthr_integrations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
  provider text NOT NULL DEFAULT 'bamboohr',
  company_domain text NOT NULL,
  normalized_company_domain text NOT NULL,
  bamboohr_api_key_ciphertext bytea NOT NULL,
  status text NOT NULL DEFAULT 'active',
  settings jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  disabled_at timestamptz,
  CONSTRAINT outposthr_integrations_provider_supported CHECK (provider IN ('bamboohr')),
  CONSTRAINT outposthr_integrations_status_supported CHECK (status IN ('active', 'disabled')),
  CONSTRAINT outposthr_integrations_company_domain_not_blank CHECK (btrim(company_domain) <> ''),
  CONSTRAINT outposthr_integrations_normalized_domain_not_blank CHECK (
    btrim(normalized_company_domain) <> ''
  ),
  CONSTRAINT outposthr_integrations_settings_is_object CHECK (
    jsonb_typeof(settings) = 'object'
  ),
  CONSTRAINT outposthr_integrations_disabled_timestamp CHECK (
    status <> 'disabled' OR disabled_at IS NOT NULL
  )
);

ALTER TABLE outposthr_integrations ENABLE ROW LEVEL SECURITY;

CREATE UNIQUE INDEX outposthr_integrations_active_domain_unique_idx
  ON outposthr_integrations (provider, normalized_company_domain)
  WHERE status = 'active';

CREATE INDEX outposthr_integrations_owner_idx
  ON outposthr_integrations (owner_user_id, created_at DESC);

CREATE TRIGGER outposthr_integrations_set_updated_at
BEFORE UPDATE ON outposthr_integrations
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();

-- Example setup:
-- INSERT INTO outposthr_integrations (
--   company_domain,
--   normalized_company_domain,
--   bamboohr_api_key_ciphertext
-- ) VALUES (
--   'ceoultras',
--   'ceoultras',
--   pgp_sym_encrypt('replace_with_bamboohr_api_key', 'replace_with_OUTPOSTHR_INTEGRATION_SECRET')
-- );
