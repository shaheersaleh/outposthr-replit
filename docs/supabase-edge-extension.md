# Supabase Edge Function Backend

This is the free hosted MVP path. It keeps the Python FastAPI backend for local
development, but adds a separate Supabase Edge Function backend for the extension.

## What This Supports

The Edge Function supports the core BambooHR extension flow:

- connect any BambooHR workspace by API key
- store the API key encrypted in Supabase
- list BambooHR jobs
- list candidates for a job
- rank candidates with Gemini when `GEMINI_API_KEY` is configured
- fall back to a lightweight deterministic scorer if Gemini is unavailable
- create local OutpostHR draft records for extension UX

The Edge MVP does not do Python-only features:

- PDF resume rendering
- Playwright scraping
- Python AI/PDF tooling

Use the local Python backend when you need those.

## Apply The Database RPC Migration

Run this from the repo root using your Supabase database URL:

```bash
DATABASE_URL='your_supabase_database_url' backend/.venv/bin/python -m outpost_db.migrate
```

This applies `db/migrations/0016_outposthr_edge_rpc.sql`, which adds the RPC
helpers used by the Edge Function.

## Deploy The Function

Install/use the Supabase CLI. If you do not have it installed globally, use `npx`:

```bash
npx supabase functions deploy outposthr --project-ref sfzsirqmaasxmyubhmuo --use-api
```

Supabase docs note that `--use-api` deploys without needing Docker locally.

## Set Function Secrets

In Supabase Dashboard, open:

```text
Project Settings -> Edge Functions -> Secrets
```

Add:

```dotenv
OUTPOSTHR_INTEGRATION_SECRET=your_long_secret
GEMINI_API_KEY=your_google_gemini_api_key
GEMINI_MODEL=gemini-3.1-flash-lite
```

Supabase already provides `SUPABASE_URL` and service/secret keys to Edge
Functions. If your project does not show a service key secret, add:

```dotenv
SUPABASE_SERVICE_ROLE_KEY=your_service_role_key
```

Never put the service role key in the extension.

## Hosted API URL

After deploy, the API base is:

```text
https://sfzsirqmaasxmyubhmuo.supabase.co/functions/v1/outposthr
```

Health check:

```text
https://sfzsirqmaasxmyubhmuo.supabase.co/functions/v1/outposthr/api/v1/health/ready
```

## Package The Extension For Users

From the repo root:

```bash
OUTPOSTHR_EXTENSION_API_BASE='https://sfzsirqmaasxmyubhmuo.supabase.co/functions/v1/outposthr' \
  node scripts/package-extension.mjs
```

This creates:

```text
output/extension
```

Users load that generated folder as an unpacked extension. The source
`extension/` folder still defaults to `http://localhost:4000` for local
development.
