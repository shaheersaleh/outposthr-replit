# OutpostHR database

This directory owns forward-only PostgreSQL migrations for OutpostHR. Application code must not create or alter tables at runtime.

The migration chain still includes the original Outpost foundation tables because the OutpostHR integration table depends on shared database primitives such as `users`, `pgcrypto`, and the `set_updated_at` trigger function.

## Local PostgreSQL

```bash
cd db
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -e .
docker compose --env-file .env up -d
.venv/bin/python -m outpost_db.migrate
```

Check migration status with:

```bash
.venv/bin/python -m outpost_db.status
```

## OutpostHR Tables

- `outposthr_integrations` stores active BambooHR client integrations by normalized BambooHR company domain.
- BambooHR API keys are encrypted with `pgp_sym_encrypt` and decrypted only by the backend or Supabase Edge function using `OUTPOSTHR_INTEGRATION_SECRET`.
- `0016_outposthr_edge_rpc.sql` adds the RPC helpers used by the Supabase Edge Function MVP.

## Migration Rules

- Migration filenames use `NNNN_description.sql` and run in lexical order.
- Applied files are checksummed. Never edit an applied migration; add a new one.
- Each migration runs in its own transaction under a PostgreSQL advisory lock.
- Production credentials belong in the deployment platform, never in Git.
