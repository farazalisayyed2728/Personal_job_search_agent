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

Import the `PWP_jobhunt` repository into Vercel with the repository root as the
Root Directory. The root `vercel.json` builds this frontend, and `server.py`
serves its assets and the API on the same origin. See
[`DEPLOYMENT.md`](../DEPLOYMENT.md) for database and environment setup.

The dashboard uses same-origin API requests in production; no `VITE_API_URL`
setting is needed. User passwords are hashed by the backend and stored in
Neon. Keep database and provider credentials in Vercel environment variables,
never in frontend variables.
