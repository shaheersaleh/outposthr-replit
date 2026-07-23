# Outpost database

This directory owns the PostgreSQL schema and forward-only SQL migrations. Application code must not create or alter tables at runtime.

## Local PostgreSQL

From the database directory:

```bash
cd db
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -e .
docker compose --env-file .env up -d
.venv/bin/python -m outpost_db.migrate
.venv/bin/python -m outpost_db.seed
```

Check migration status with:

```bash
.venv/bin/python -m outpost_db.status
```

## Migration rules

- Migration filenames use `NNNN_description.sql` and run in lexical order.
- Applied files are checksummed. Never edit an applied migration; add a new one.
- Each migration runs in its own transaction under a PostgreSQL advisory lock.
- Migration and status commands are Python modules using `psycopg`; they never run as part of FastAPI startup.
- Production credentials belong in the deployment platform, never in Git.

## Core relationships

- A user owns many profile facts and applications.
- A job can be referenced by many users' applications.
- Each user has at most one application per job.
- Skill-gap entries connect a user to a job and optionally to an application.
- Every application status change is validated and written to an append-only transition log. Actor IDs may only be nulled by the user foreign key during account deletion.
- A user can link password, Google, and GitHub login methods through `oauth_accounts`.
- A user owns one mutable `resume_documents` master per normalized career category.
- A `resume_tailoring_sessions` row is a persisted working copy tied to one category
  master and optionally one job. Its base revision prevents stale overwrites.
- `resume_job_matches` stores the per-resume content/category scores and the selected
  category master for a job.
- `user_job_fit_scores` stores versioned LLM assessments per user, job, selected
  category resume revision, job-content hash, scoring version, and model. It keeps
  personalized scores off the shared `jobs` row.
- `user_job_fit_score_tasks` is the lightweight queue that lets job discovery trigger
  automatic scoring without blocking the scrape request.
- `outposthr_integrations` stores active BambooHR client integrations by normalized
  BambooHR company domain. BambooHR API keys are encrypted with `pgp_sym_encrypt`
  and decrypted by the backend with `OUTPOSTHR_INTEGRATION_SECRET`.
