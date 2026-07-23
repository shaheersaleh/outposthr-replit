# OutpostHR API

OutpostHR is a FastAPI service for BambooHR-native candidate scoring. It supports the browser extension and the optional Next.js dashboard by exposing BambooHR workspace, job, candidate, resume preview, scoring, and draft writeback endpoints.

## Local Development

From the repository root:

```bash
npm run dev:backend
```

This creates `backend/.env` from `.env.example` when missing, creates `backend/.venv`, installs the backend and DB migration utilities, and starts the API on `http://127.0.0.1:4000`.

By default the API runs in `OUTPOSTHR_INTEGRATION_MODE=demo` with BambooHR-shaped sample data. To use live BambooHR data, set:

```dotenv
OUTPOSTHR_INTEGRATION_MODE=bamboohr
BAMBOOHR_COMPANY_DOMAIN=your-company-subdomain
BAMBOOHR_API_KEY=your-bamboohr-api-key
```

For multi-client hosted use, set `DATABASE_URL` and `OUTPOSTHR_INTEGRATION_SECRET`. The extension sends `X-OutpostHR-BambooHR-Host`, and the API resolves the matching encrypted key from `outposthr_integrations`.

## Active Routes

- `GET /api/v1/health/live`
- `GET /api/v1/health/ready`
- `GET /api/v1/outposthr/integrations/bamboohr/current`
- `POST /api/v1/outposthr/integrations/bamboohr`
- `GET /api/v1/outposthr/workspace`
- `GET /api/v1/outposthr/jobs`
- `GET /api/v1/outposthr/jobs/{job_id}/candidates`
- `POST /api/v1/outposthr/jobs/{job_id}/score`
- `GET /api/v1/outposthr/applications/{application_id}/resume`
- `GET /api/v1/outposthr/applications/{application_id}/resume/download`
- `GET /api/v1/outposthr/applications/{application_id}/resume/pages`
- `GET /api/v1/outposthr/applications/{application_id}/resume/pages/{page_number}`
- `POST /api/v1/outposthr/writebacks/drafts`

## Deployment

Use the checked-in `backend/Dockerfile` or `render.yaml`. Production needs:

```dotenv
DATABASE_URL=postgresql://...
OUTPOSTHR_INTEGRATION_MODE=bamboohr
OUTPOSTHR_INTEGRATION_SECRET=long_random_secret
API_HOST=0.0.0.0
GEMINI_API_KEY=optional
GROQ_API_KEY=optional
```

The backend owns BambooHR API calls, scoring, resume parsing/rendering, and integration lookup. The browser extension never stores BambooHR or AI provider credentials.
