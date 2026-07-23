CREATE OR REPLACE FUNCTION normalize_bamboohr_company_domain(value text)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT trim(
    both '.'
    FROM regexp_replace(
      regexp_replace(
        regexp_replace(lower(coalesce(value, '')), '^https?://', ''),
        '/.*$',
        ''
      ),
      '\.bamboohr\.com$',
      ''
    )
  )
$$;

CREATE OR REPLACE FUNCTION get_outposthr_bamboohr_integration(
  p_company_domain text,
  p_secret text
)
RETURNS TABLE (
  company_domain text,
  api_key text
)
LANGUAGE sql
STABLE
AS $$
  SELECT
    integration.company_domain,
    pgp_sym_decrypt(integration.bamboohr_api_key_ciphertext, p_secret) AS api_key
  FROM outposthr_integrations AS integration
  WHERE integration.provider = 'bamboohr'
    AND integration.status = 'active'
    AND integration.normalized_company_domain = normalize_bamboohr_company_domain(p_company_domain)
  ORDER BY integration.created_at DESC
  LIMIT 1
$$;

CREATE OR REPLACE FUNCTION upsert_outposthr_bamboohr_integration(
  p_company_domain text,
  p_api_key text,
  p_secret text
)
RETURNS TABLE (
  company_domain text
)
LANGUAGE plpgsql
AS $$
DECLARE
  normalized_domain text := normalize_bamboohr_company_domain(p_company_domain);
BEGIN
  IF normalized_domain = '' THEN
    RAISE EXCEPTION 'A BambooHR company domain is required';
  END IF;

  IF btrim(coalesce(p_api_key, '')) = '' THEN
    RAISE EXCEPTION 'A BambooHR API key is required';
  END IF;

  INSERT INTO outposthr_integrations (
    company_domain,
    normalized_company_domain,
    bamboohr_api_key_ciphertext
  ) VALUES (
    normalized_domain,
    normalized_domain,
    pgp_sym_encrypt(btrim(p_api_key), p_secret)
  )
  ON CONFLICT (provider, normalized_company_domain)
  WHERE status = 'active'
  DO UPDATE SET
    company_domain = EXCLUDED.company_domain,
    bamboohr_api_key_ciphertext = EXCLUDED.bamboohr_api_key_ciphertext,
    disabled_at = NULL
  RETURNING outposthr_integrations.company_domain
  INTO company_domain;

  RETURN NEXT;
END;
$$;

REVOKE EXECUTE ON FUNCTION get_outposthr_bamboohr_integration(text, text) FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION upsert_outposthr_bamboohr_integration(text, text, text) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION get_outposthr_bamboohr_integration(text, text) TO service_role;
GRANT EXECUTE ON FUNCTION upsert_outposthr_bamboohr_integration(text, text, text) TO service_role;
