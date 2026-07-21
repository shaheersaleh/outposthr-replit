CREATE TABLE oauth_accounts (
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider text NOT NULL,
  provider_account_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (provider, provider_account_id),
  CONSTRAINT oauth_accounts_user_provider_unique UNIQUE (user_id, provider),
  CONSTRAINT oauth_accounts_provider_not_blank CHECK (btrim(provider) <> ''),
  CONSTRAINT oauth_accounts_subject_not_blank CHECK (btrim(provider_account_id) <> '')
);

INSERT INTO oauth_accounts (user_id, provider, provider_account_id)
SELECT id, auth_provider, auth_provider_subject
FROM users
WHERE auth_provider <> 'local'
  AND auth_provider_subject IS NOT NULL
  AND deleted_at IS NULL
ON CONFLICT DO NOTHING;

CREATE INDEX oauth_accounts_user_idx ON oauth_accounts (user_id);

CREATE TRIGGER oauth_accounts_set_updated_at
BEFORE UPDATE ON oauth_accounts
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();
