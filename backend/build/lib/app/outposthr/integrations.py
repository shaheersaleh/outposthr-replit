from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from psycopg_pool import AsyncConnectionPool

from ..config import Settings


@dataclass(frozen=True, slots=True)
class BambooHRIntegration:
    company_domain: str
    api_key: str


def normalize_bamboohr_company_domain(value: str | None) -> str:
    if not value:
        return ""
    raw_value = value.strip().casefold()
    if not raw_value:
        return ""
    candidate = raw_value if "://" in raw_value else f"https://{raw_value}"
    parsed = urlsplit(candidate)
    hostname = (parsed.hostname or raw_value.split("/", 1)[0]).strip(".")
    if hostname.endswith(".bamboohr.com"):
        hostname = hostname[: -len(".bamboohr.com")]
    return hostname


def settings_for_bamboohr_integration(
    settings: Settings, integration: BambooHRIntegration
) -> Settings:
    return settings.model_copy(
        update={
            "outposthr_integration_mode": "bamboohr",
            "bamboohr_company_domain": integration.company_domain,
            "bamboohr_api_key": integration.api_key,
        }
    )


async def find_bamboohr_integration(
    pool: AsyncConnectionPool,
    *,
    company_domain: str,
    integration_secret: str,
) -> BambooHRIntegration | None:
    normalized_domain = normalize_bamboohr_company_domain(company_domain)
    if not normalized_domain:
        return None

    async with pool.connection() as connection:
        cursor = await connection.execute(
            """
            SELECT
              company_domain,
              pgp_sym_decrypt(bamboohr_api_key_ciphertext, %s) AS api_key
            FROM outposthr_integrations
            WHERE provider = 'bamboohr'
              AND status = 'active'
              AND normalized_company_domain = %s
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (integration_secret, normalized_domain),
        )
        row = await cursor.fetchone()

    if row is None or not row["api_key"]:
        return None
    return BambooHRIntegration(company_domain=row["company_domain"], api_key=row["api_key"])


async def upsert_bamboohr_integration(
    pool: AsyncConnectionPool,
    *,
    company_domain: str,
    api_key: str,
    integration_secret: str,
) -> BambooHRIntegration:
    normalized_domain = normalize_bamboohr_company_domain(company_domain)
    if not normalized_domain:
        raise ValueError("A BambooHR company domain is required")
    if not api_key.strip():
        raise ValueError("A BambooHR API key is required")

    async with pool.connection() as connection:
        async with connection.transaction():
            cursor = await connection.execute(
                """
                UPDATE outposthr_integrations
                SET
                  company_domain = %s,
                  bamboohr_api_key_ciphertext = pgp_sym_encrypt(%s, %s),
                  status = 'active',
                  disabled_at = NULL
                WHERE provider = 'bamboohr'
                  AND normalized_company_domain = %s
                  AND status = 'active'
                RETURNING company_domain
                """,
                (
                    normalized_domain,
                    api_key.strip(),
                    integration_secret,
                    normalized_domain,
                ),
            )
            row = await cursor.fetchone()
            if row is None:
                await connection.execute(
                    """
                    INSERT INTO outposthr_integrations (
                      company_domain,
                      normalized_company_domain,
                      bamboohr_api_key_ciphertext
                    ) VALUES (
                      %s,
                      %s,
                      pgp_sym_encrypt(%s, %s)
                    )
                    """,
                    (
                        normalized_domain,
                        normalized_domain,
                        api_key.strip(),
                        integration_secret,
                    ),
                )

    return BambooHRIntegration(company_domain=normalized_domain, api_key=api_key.strip())
