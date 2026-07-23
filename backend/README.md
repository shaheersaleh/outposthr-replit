# Outpost API

The Outpost API is a Python 3.10+ FastAPI service backed by PostgreSQL.

## Setup

From the repository root:

```bash
npm run dev:backend
```

This local development command creates missing `backend/.env` and `db/.env` files
from the examples, creates `backend/.venv` if needed, installs both backend and
database packages into that virtual environment, starts PostgreSQL with Docker
Compose, applies migrations, and starts the API on port 4000.

If PostgreSQL is already running outside Docker, set `OUTPOST_SKIP_DOCKER=1` before
running the command.

If you prefer to run each step manually:

```bash
cd backend
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

Start PostgreSQL and apply migrations from the separate `db` directory before running the API.

```bash
cd ../db
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -e .
docker compose --env-file .env up -d
.venv/bin/python -m outpost_db.migrate

cd ../backend
.venv/bin/outpost-api
```

On Windows, run `.venv\Scripts\outpost-api.exe`. This launcher selects the
event loop required by Psycopg and serves the API on port 4000 by default.

The API runs at `http://127.0.0.1:4000`. Interactive documentation is available at `/docs`, and the readiness endpoint is `/api/v1/health/ready`.

Authentication endpoints are mounted at `/api/auth`. Copy the auth variables
from `.env.example`, set a random `AUTH_TOKEN_SECRET` of at least 32 bytes, and
optionally configure all three Google or GitHub OAuth values. Provider callback
URLs are documented in `app/auth/README.md`.

Database migrations are intentionally separate from FastAPI startup and are owned by `../db`.

## Supabase deployment and BambooHR clients

Use Supabase for Postgres/Auth/Storage, but keep this FastAPI service deployed as
a Python API. Supabase Edge Functions run on Deno/TypeScript, while this backend
depends on FastAPI, Playwright, PDF rendering, and Python AI/PDF packages.

For deployment, set `DATABASE_URL` to the Supabase Postgres connection string and
set `OUTPOSTHR_INTEGRATION_SECRET` to a long random secret. The OutpostHR
BambooHR routes resolve the client from the extension's
`X-OutpostHR-BambooHR-Host` header, then load that client's encrypted API key
from `outposthr_integrations`. `BAMBOOHR_COMPANY_DOMAIN` and `BAMBOOHR_API_KEY`
are now only a local fallback for one matching BambooHR host.

The browser extension works on any `*.bamboohr.com` workspace. When a workspace
has not been connected yet, the extension shows a setup form where an authorized
BambooHR user can paste an API key. The backend validates that key against the
current BambooHR subdomain, encrypts it with `pgp_sym_encrypt`, and stores it in
`outposthr_integrations`. From then on, every extension request for that BambooHR
company resolves the stored integration by hostname.

Manual SQL inserts are no longer needed for normal onboarding. They are still
useful for admin/debug setup if you want to seed a client directly.

## Job fit scoring API

Fit scoring is authenticated and user-scoped. It first selects the closest active
category resume, sends a bounded contact-free resume snapshot and the job content to
Gemini, validates the structured assessment, and computes the final weighted score
in the backend.

- `POST /api/v1/users/{user_id}/jobs/{job_id}/fit-score` — score or return the
  versioned cached result; pass `?force=true` to intentionally rescore
- `GET /api/v1/users/{user_id}/jobs/{job_id}/fit-score` — return the latest stored
  result without calling a model
- `GET /api/v1/jobs/` — includes the latest per-user `fitScore`, `fitRoute`, and
  `fitAssessment` for each discovered job, plus `fitScoringStatus` while automated
  scoring is queued or running

Apply migrations through `0011_user_job_fit_score_tasks.sql` before using this
feature. LinkedIn discovery enqueues a per-user scoring task for each saved job; the
FastAPI lifespan starts a small background worker when `FIT_SCORING_AUTO_ENABLED`
is true. Set `FIT_SCORING_MODEL` independently from the resume parser model. Cache
identity uses the user, job, selected resume and revision, job-content hash, scoring
version, and model name; shared `jobs` rows never contain user-specific scores.

## Resume onboarding API

Authenticated users can upload and review a PDF resume through the onboarding flow:

- `POST /api/v1/onboarding/resumes` — multipart PDF upload (10 MB by default)
- `GET /api/v1/onboarding/resumes/{id}/status` — parsing state and progress
- `GET /api/v1/onboarding/resumes/{id}/draft` — parsed editable profile draft
- `GET /api/v1/onboarding/resumes/{id}/latex` — stored LaTeX resume source
- `PUT /api/v1/onboarding/resumes/{id}/draft` — save user corrections
- `POST /api/v1/onboarding/resumes/{id}/finalize` — validate facts and save the category resume

Apply migrations through `0009_resume_categories_and_tailoring.sql` before using
these endpoints.
The maximum upload size is configurable with `RESUME_MAX_BYTES`. Finalization writes
verified, resume-sourced JSONB records to `profile_facts`, classifies the reviewed
resume into a controlled career category, and stores both the structured draft and
server-generated LaTeX. There is one mutable master per user and category. Uploading
another resume in the same category replaces that category master and increments its
revision; uploading a different category adds another master. Seniority is explicitly
ignored during normalization, so Associate, Senior, and Staff Software Engineer all
map to `software_engineering`.

The conversion is PDF -> best measured text extraction -> reviewed structured data
-> controlled LaTeX, because a PDF does not contain the original editable LaTeX
source or enough information to reproduce arbitrary layouts. The importer compares
PyPDF with Poppler's coordinate-aware extraction and prefers the higher-quality
result. When native extraction is weak, it renders the pages and uses local
Tesseract OCR only if OCR scores better. This supports both text-based and scanned
resumes without needlessly OCR-ing clean digital PDFs.

Resume extraction uses a Pydantic AI agent with runtime provider fallback in this
order: Gemini, xAI, then Groq. The validated draft and generated LaTeX are stored on
the upload for review; finalization also writes verified `profile_facts` and the
categorized resume document.

## Profile fact-bank CRUD

All profile fact routes require the signed-in user and enforce ownership:

| Method | Path | Operation |
| --- | --- | --- |
| `GET` | `/api/v1/users/{userId}/profile-facts?factType=skill` | List and filter facts |
| `POST` | `/api/v1/users/{userId}/profile-facts` | Create a verified fact |
| `GET` | `/api/v1/users/{userId}/profile-facts/{factId}` | Read one fact |
| `PATCH` | `/api/v1/users/{userId}/profile-facts/{factId}` | Validate and update a fact |
| `DELETE` | `/api/v1/users/{userId}/profile-facts/{factId}` | Delete a fact |

Supported `factType` values are `personal`, `education`, `work_experience`,
`project`, `skill`, and `target_preference`. Education, work, projects, and
combined target preferences require structured JSON values. Only verified
facts can be inserted or updated; resume/import/system facts also require a
`sourceReference`. PostgreSQL independently enforces the verified-only rule.

Authenticated users can also manage a profile photo from onboarding or the
Profile page:

- `PUT /api/v1/users/{userId}/profile-photo` — upload a JPEG, PNG, or WebP image
- `GET /api/v1/users/{userId}/profile-photo` — retrieve the current image
- `DELETE /api/v1/users/{userId}/profile-photo` — remove the current image

Images are limited to 2 MB, checked by both declared type and file signature,
and stored on the user record by migration `0007_profile_photos.sql`.

With the API and PostgreSQL running, exercise all six categories and every CRUD
operation with:

```bash
cd backend
.venv/bin/python scripts/smoke_profile_facts.py
```

The smoke test creates isolated users, checks ownership and both validation
layers, and removes its test data before exiting.

## Resume-tailoring AI

The resume chatbot calls AI providers through FastAPI so cloud API keys are
never shipped to the browser. The protected endpoint is
`POST /api/v1/resume-tailoring/chat`. Providers are attempted in this order:

1. Gemini
2. Groq
3. Local Ollama

Resume parsing during onboarding, category classification, and conversational
tailoring all use this same order. Invalid structured editing output is rejected;
Gemini and Ollama can correct a semantic/schema error before the chain advances.
Provider and model details stay in backend logs and are intentionally not exposed
in the user-facing response.

The assistant is restricted to resume editing, ATS/relevance guidance, and the
resume's generated LaTeX representation. It edits the validated structured draft;
the backend then regenerates the complete canonical LaTeX from that exact result,
and the viewer compiles it. Unrelated requests return the draft unchanged.
Short follow-ups such as **do it on your own**, **go ahead**, **you decide**, or
**use your best judgment** resolve the pending request from recent conversation.
For wording-only decisions, the assistant rewrites from existing resume facts
instead of asking the user to provide the sentence.
There are two tailoring entry points:

1. Opening **Resume Tailoring** directly starts or resumes a working copy. The user
   requests each change conversationally, and every accepted edit refreshes the
   structured preview and persisted LaTeX.
2. Clicking **Customize resume** on a job compares every category master using
   content similarity plus normalized category affinity, opens the closest one as a
   working session, and performs a factual first tailoring pass against the job
   description. The page opens after that result is saved so the user can review it,
   ask for more changes, download the PDF, and approve submission.

Neither workflow changes the category master until the user finishes and explicitly
keeps the **Update category master** option enabled.

| Method | Path | Operation |
| --- | --- | --- |
| `GET` | `/api/v1/users/{userId}/resumes` | List category masters |
| `POST` | `/api/v1/users/{userId}/resumes/select-for-job` | Score all masters and select the closest one |
| `POST` | `/api/v1/users/{userId}/resumes/prepare-for-job` | Select the closest master, run automatic job tailoring, and save the working session |
| `POST` | `/api/v1/users/{userId}/resume-tailoring-sessions` | Open or resume a persisted working copy |
| `PUT` | `/api/v1/users/{userId}/resume-tailoring-sessions/{sessionId}` | Save the live draft and generated LaTeX |
| `POST` | `/api/v1/users/{userId}/resume-tailoring-sessions/{sessionId}/complete` | Complete and optionally replace the category master |
| `DELETE` | `/api/v1/users/{userId}/resume-tailoring-sessions/{sessionId}` | Discard an active working copy |

Completion with `updateCategoryResume: true` atomically overwrites that category
master and increments its revision. `false` preserves the application-specific
working copy without changing the master. A base-revision check prevents one stale
session from silently replacing changes committed by another session.

The protected `POST /api/v1/resume-tailoring/pdf` endpoint renders the validated
structured draft—or the current saved editor source—into a PDF with Tectonic in
untrusted mode. The response is a downloadable `application/pdf`.

1. Create a Gemini key in [Google AI Studio](https://aistudio.google.com/app/apikey)
   and a Groq key in the [Groq console](https://console.groq.com/keys).
2. Open `backend/.env` and add or update these lines:

   ```dotenv
   GEMINI_API_KEY=replace_with_your_real_key
   GEMINI_MODEL=gemini-3.5-flash
   GROQ_API_KEY=replace_with_your_groq_key
   GROQ_MODEL=openai/gpt-oss-120b
   OLLAMA_MODEL=llama3:latest
   OLLAMA_BASE_URL=http://127.0.0.1:11434
   AI_PROVIDER_TIMEOUT_SECONDS=30
   OLLAMA_TIMEOUT_SECONDS=120
   CATEGORY_CLASSIFICATION_TIMEOUT_SECONDS=12
   LATEX_COMPILER=tectonic
   LATEX_COMPILE_TIMEOUT_SECONDS=60
   ```

   Leave `GROQ_API_KEY` blank to skip Groq. Set `OLLAMA_MODEL` blank to disable
   Ollama.
3. To enable the local fallback, install Ollama, then prepare and start the
   configured model:

   ```bash
   ollama pull llama3
   ollama serve
   ```

4. Install the updated backend dependencies:

   ```bash
   cd backend
   .venv/bin/python -m pip install -e .
   ```

   The OutpostHR resume viewer renders PDF pages through the Python `pypdfium2`
   package, so Poppler is not a manual host dependency. For production, use the
   checked-in `backend/Dockerfile`. It installs the official Tectonic 0.16.9 musl
   binary for AMD64 or ARM64, verifies the release SHA-256, pre-warms the exact TeX
   bundle used by the resume template, and installs Tesseract for optional OCR
   fallback.

5. Restart the FastAPI process. Environment changes are read at startup.
6. Sign in to Outpost. Open **Resume Tailoring** for a manual conversational
   workflow, or click **Customize resume** on a job for the automatic first pass.
   The preview and LaTeX source update from the same structured edit; **Download
   PDF** compiles and downloads the current live working copy.

With the local API running, this isolated smoke test verifies two distinct category
uploads, same-category replacement, seniority normalization, job selection, a real
configured-provider automatic job-tailoring response, provider-name privacy, session persistence,
stale-session conflict protection, both completion choices, and PDF output. It
removes its temporary user and job when finished:

```bash
cd backend
.venv/bin/python scripts/smoke_resume_library.py \
  ../docs/checklist.pdf ../tmp/pdfs/tailored-resume.pdf
```

Provider attempts are logged as `resume_ai_attempt` and
`resume_category_attempt` entries with request ID, provider, model, duration, and
status. Jobs-page preparation additionally logs `resume_auto_tailor` start and
success entries without resume content or provider details. Prompts, resume
contents, and API keys are not logged.

Do not add `GEMINI_API_KEY` or `GROQ_API_KEY` to `frontend/.env` or any
`NEXT_PUBLIC_*` variable. The repository ignores `backend/.env`; `.env.example`
contains placeholders only.

## Production backend image

Build the backend from the repository root:

```bash
docker build -t outpost-backend:latest ./backend
```

Run it with production settings supplied by your secret manager or deployment
platform (do not bake `.env` into the image):

```bash
docker run --rm -p 4000:4000 --env-file backend/.env outpost-backend:latest
```

The image runs as an unprivileged user, exposes port 4000, and includes a readiness
health check. Keep database migrations as a separate release step and apply every
pending migration before deploying this API version. Local `npm run dev:backend`
runs the migration command before starting FastAPI, preventing onboarding from
running against a stale `resume_uploads` or `resume_documents` schema. The runtime needs
outbound HTTPS for Gemini/Groq and, if the pre-warmed Tectonic bundle ever changes,
for fetching the replacement bundle. Ollama must be reachable at the configured
`OLLAMA_BASE_URL`; `127.0.0.1` only works when Ollama runs in the same container.
