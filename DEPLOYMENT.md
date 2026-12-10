# Deploy the complete app to Vercel

The frontend and FastAPI backend are in this repository. Vercel builds the
React app and serves its assets alongside the API from one project and domain.
The tracker and login sessions use Neon Postgres because Vercel Functions do
not have persistent local storage.

## 1. Create a Neon database

Create a Neon Postgres project and copy its pooled connection string from the
Neon dashboard. Add it to the Vercel project as `DATABASE_URL` for Production
and Preview. The app creates its required tables automatically on first use.

## 2. Import this repository into Vercel

Import the `Personal_job_search_agent` Git repository and set Vercel's Root
Directory to `./` (the repository root), not `frontend`. Keep the default
FastAPI framework detection. The root `vercel.json` builds `frontend/`; no
separate Vercel frontend project or Render backend is needed.

Set these Vercel environment variables:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Neon pooled PostgreSQL connection string |
| `JOBHUNT_PASSWORD` | Strong password for dashboard login |
| `JOBHUNT_PROFILE_JSON` | Private profile JSON, pasted as a JSON object |
| `VITE_API_URL` | Set to `/` so the dashboard calls this Vercel domain |
| `ANTHROPIC_API_KEY` | Or the key for the configured LLM provider |
| `SMTP_USER` | Sender email account, if sending digests |
| `SMTP_PASS` | Gmail App Password, if sending digests |
| `MAIL_TO` | Digest recipient, if sending digests |

Add any provider configuration variables required by `jobhunt/providers.py`.
Never commit database URLs, passwords, API keys, or the private profile.

Deploy after setting the variables. Open `/api/health` to verify the API; the
dashboard is at `/`. The login, job tracker, and daily pipeline all use the
same Vercel project. A first deployment starts with an empty Neon tracker; the
old Render disk cannot be mounted by Vercel.

## Scheduled runs

The existing GitHub Actions workflow still runs the daily email digest. Add
`DATABASE_URL` as a GitHub Actions secret so scheduled runs share the same
Neon tracker as the dashboard. Keep `PROFILE_JSON`, your LLM key, and SMTP
secrets configured in GitHub Actions as documented in the root README.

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

For local development, leave `VITE_API_URL` unset; Vite connects to
`http://localhost:8000`. Configure `DATABASE_URL` locally only if you want to
use Neon instead of the local `seen.json` file.
