# OutpostHR Deployment

The browser extension should talk to a hosted API, not to a local machine.
Supabase stores the database rows and encrypted BambooHR integrations. The Python
FastAPI backend must run on a Python/container host such as Render, Fly.io, or
Railway.

## Recommended MVP: Render

The repo includes `render.yaml` and `backend/Dockerfile`. Render can build the
backend Docker image and give it a public HTTPS URL.

1. Push this repository to GitHub.
2. In Render, create a new Blueprint from the repository, or create a Docker Web
   Service manually.
3. If creating manually, use:
   - Root directory: `backend`
   - Dockerfile path: `./Dockerfile`
   - Health check path: `/api/v1/health/ready`
4. Set environment variables:

```dotenv
DATABASE_URL=postgresql://...
OUTPOSTHR_INTEGRATION_MODE=bamboohr
OUTPOSTHR_INTEGRATION_SECRET=the_same_secret_used_to_encrypt_integrations
AUTH_TOKEN_SECRET=a_different_random_secret_at_least_32_chars
API_HOST=0.0.0.0
AUTH_SECURE_COOKIES=true
GEMINI_API_KEY=optional_if_you_want_ai_scoring
GROQ_API_KEY=optional
XAI_API_KEY=optional
```

Render provides `PORT`; the backend reads it automatically.

## After Deploy

1. Open the deployed health endpoint:

```text
https://your-render-service.onrender.com/api/v1/health/ready
```

2. It should return JSON with:

```json
{
  "data": {
    "status": "ready",
    "integrationMode": "bamboohr",
    "databaseConnected": true
  }
}
```

3. Reload the browser extension.
4. In the extension API field, set:

```text
https://your-render-service.onrender.com
```

5. Open any BambooHR workspace. If that workspace is not connected yet, OutpostHR
   will ask for a BambooHR API key, validate it, encrypt it, and store it in
   Supabase.

## What Supabase Does

Supabase is the hosted Postgres database. It is not running the Python backend.
The hosted backend uses `DATABASE_URL` to read and write Supabase data.

## What The Backend Host Does

The backend host runs:

```text
FastAPI + BambooHR API calls + PDF rendering + AI scoring
```

The extension only needs the hosted backend URL.
