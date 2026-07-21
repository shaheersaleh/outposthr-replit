# Auth feature integration

This package owns authentication behavior and is integrated with the
foundation-owned FastAPI application and psycopg connection pool.

## Foundation contracts

`PsycopgUserRepository` implements the `UserRepository` contract from
`contracts.py` against the foundation schema:

- `users`: UUID `id`, case-insensitive unique `email`, `full_name`, nullable
  `password_hash`, `onboarding_completed_at`, `status`, and foundation-owned
  timestamps.
- `oauth_accounts`: `user_id`, `provider`, `provider_account_id`, with a unique
  constraint on `(provider, provider_account_id)`.

Migration `db/migrations/0004_auth_accounts.sql` creates the OAuth account table
and backfills any provider identities previously stored directly on `users`.
Repository creation and account linking run transactionally, and concurrent
duplicate signups are translated to `EmailAlreadyRegistered`.

The auth implementation requires FastAPI and Pydantic from the foundation
dependency manifest. Password hashing uses the standard-library `scrypt`
implementation, and OAuth provider calls use the standard library, so auth adds
no extra runtime dependency.

## Application integration

```python
from fastapi import Depends

# In app/main.py, after create_auth_feature(...)
@app.get("/api/protected-example")
async def protected(user=Depends(auth.require_user)):
    return {"user_id": str(user.id)}
```

`app.main` already mounts the router. Configure it with:

- `AUTH_TOKEN_SECRET` (at least 32 random bytes; never committed)
- `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`
- `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_REDIRECT_URI`
- `FRONTEND_OAUTH_SUCCESS_URL`

OAuth callback URLs are `/api/auth/oauth/google/callback` and
`/api/auth/oauth/github/callback`.

For local development, register these exact provider callback URLs:

```text
http://localhost:4000/api/auth/oauth/google/callback
http://localhost:4000/api/auth/oauth/github/callback
```

Copy `backend/.env.example` to `backend/.env`, fill all three variables for
each enabled provider, and restart FastAPI. `GET /api/auth/providers` reports
which providers were enabled when the process started without exposing any
credentials.

The existing `/api/v1` user, profile, job, application, and skill-gap routers
are mounted with `Depends(auth.require_user)`. Health endpoints remain public.

Apply the auth migration before starting the integrated API:

```bash
cd db
.venv/bin/python -m outpost_db.migrate
```

## API contract

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/signup` | Create password user and session |
| `POST` | `/api/auth/login` | Verify password and create session |
| `GET` | `/api/auth/me` | Resolve the current protected user |
| `POST` | `/api/auth/logout` | Clear the session cookie |
| `GET` | `/api/auth/providers` | Report enabled OAuth providers |
| `GET` | `/api/auth/oauth/{provider}` | Begin Google/GitHub OAuth |
| `GET` | `/api/auth/oauth/{provider}/callback` | Complete OAuth and redirect |

Successful signup, login, and `/me` responses are:

```json
{
  "user": {
    "id": "uuid",
    "email": "alex@example.com",
    "full_name": "Alex Rivera",
    "onboarding_complete": false
  },
  "onboarding_complete": false
}
```

The session is an HTTP-only, SameSite=Lax cookie. Protected routes also accept
the same token as `Authorization: Bearer <token>`. The frontend must use
`credentials: "include"`; the foundation CORS configuration must allow the
exact frontend origin with credentials enabled.

Run the dependency-free domain tests from `backend/`:

```bash
PYTHONPATH=. python3 -m unittest discover -s tests/auth -v
```
