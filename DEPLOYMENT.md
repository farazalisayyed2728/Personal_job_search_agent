# Deploy the public app to Vercel

The React frontend and FastAPI backend deploy from the repository root as one
Vercel project and domain. Public users create their own accounts; Neon stores
password hashes, sessions, search profiles, and per-user job trackers.

## 1. Create a Neon database

Create a Neon Postgres project and copy its pooled connection string. Do not
paste the connection string into source code or chat. Add it in Vercel under
**Settings → Environment Variables** as `DATABASE_URL` for Production and
Preview. The app creates and migrates its tables automatically.

## 2. Import this repository into Vercel

Import `farazalisayyed2728/Personal_job_search_agent`. Set the **Production
Branch** to `main` and **Root Directory** to `./` (the repository root). Keep
the default FastAPI framework detection. The root `vercel.json` installs
frontend dependencies and builds `frontend/`; do not create a separate
frontend project or a Render service.

Add these Vercel environment variables:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Neon pooled PostgreSQL connection string |
| `SMTP_USER` | Sender account, if users want email digests |
| `SMTP_PASS` | Sender password or Gmail App Password |
| `SMTP_HOST` | Optional; defaults to `smtp.gmail.com` |
| `SMTP_PORT` | Optional; defaults to `587` |
| `PUBLIC_APP_URL` | Canonical app URL used in password reset links (for example `https://your-app.vercel.app`) |

Remove stale `JOBHUNT_PASSWORD`, `JOBHUNT_PROFILE_JSON`, and `VITE_API_URL`
variables from the Vercel project if they were copied from the old deployment.

If users will run live searches, add the provider key required by
`jobhunt/providers.py` (for example `GEMINI_API_KEY` or `ANTHROPIC_API_KEY`).
Provider keys are shared by all users and their searches use your provider
account, so configure billing/usage limits before enabling live searches.
Email is opt-in per search and goes only to that signed-in account's email;
users cannot choose another recipient. Configure SMTP before enabling email.
SMTP is also required for forgot-password emails. Set `PUBLIC_APP_URL` to the
canonical Production URL so recovery links always point to your app.

There is no shared login password and no frontend API URL to configure. Users
register with their own email and a password of at least 12 characters. Their
profiles and trackers are stored separately in Neon.

Deploy after setting environment variables. Open `/api/health` to verify the
API and `/` to register a user. Complete the search profile before running a
search. Existing Render disk data is not migrated; each account starts with an
empty tracker.

## Scheduled runs

The existing GitHub Actions workflow is separate from the public dashboard: it
uses the `PROFILE_JSON`, provider, and SMTP GitHub Actions secrets to run the
original private daily digest. It does not read or modify user accounts or
per-user dashboard trackers.

## Local development

Start the backend from the repository root:

```powershell
python -m uvicorn server:app --reload --port 8000
```

In another terminal:

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

In development, leave `VITE_API_URL` unset; Vite connects to
`http://localhost:8000`. Set `DATABASE_URL` in the local `.env` to test
registration and account-backed storage with Neon. Never commit `.env`.
