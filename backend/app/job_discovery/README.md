# LinkedIn job discovery

This feature discovers public LinkedIn job listings for the authenticated user.
It never signs in to LinkedIn or uses user cookies.

## Flow

1. `POST /api/v1/job-discovery/runs` resolves explicit search values or the
   user's verified target preferences and skills.
2. The API creates a durable run and starts bounded background work.
3. The guest HTTP client reads public search cards and job-detail markup.
4. Playwright is started lazily only when the guest detail response lacks a
   description.
5. Jobs are normalized and upserted by LinkedIn job ID. A separate
   `user_job_discoveries` record controls which users can see each job.
6. The frontend polls `GET /api/v1/job-discovery/runs/{run_id}` and refreshes
   the user-scoped job feed after completion.

Scrape limits, pacing, cache reuse, cooldowns, and the Playwright fallback are
configured with the `JOB_SCRAPE_*` environment variables in `.env.example`.
`JOB_SCRAPE_PAGES_PER_QUERY` is the baseline page depth; when those pages only
return already-known jobs, scraping continues up to `JOB_SCRAPE_MAX_PAGES_PER_QUERY`
to look for fresh listings.
