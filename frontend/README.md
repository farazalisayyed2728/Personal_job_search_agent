# Personal Job Search Agent — Frontend

React/Vite dashboard source for the FastAPI application in this repository.
Vercel builds and serves both parts from one project and domain.

## Run locally

```powershell
npm install
npm run dev
```

In development, the UI connects to `http://localhost:8000`. Start the backend
separately. Leave `VITE_API_URL` unset locally, or set it in `.env.local` only
if your API runs elsewhere.

## Deploy

Import the `Personal_job_search_agent` repository into Vercel with the
repository root (`./`) as the Root Directory, not this `frontend` folder. The
root `vercel.json` builds this frontend, and `server.py` serves its assets and
the API on the same origin. See
[`DEPLOYMENT.md`](../DEPLOYMENT.md) for database and environment setup.

Set `VITE_API_URL=/` in Vercel so the dashboard sends API requests to this
same-origin FastAPI app. Keep passwords and provider keys in Vercel environment
variables, never in frontend variables.
