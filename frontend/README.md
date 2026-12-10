# Personal Job Search Agent — Frontend

React/Vite dashboard for the backend API hosted on Render. This app lives in
`frontend/` so it matches the Vercel project's configured Root Directory.

## Run locally

```powershell
npm install
npm run dev
```

In development, the UI connects to `http://localhost:8000`. Start the backend
separately. Set `VITE_API_URL` in `.env.local` if your API runs elsewhere.

## Deploy to Vercel

1. Import this repository into Vercel and set the Root Directory to `frontend`.
2. Use build command `npm run build` and output directory `dist`.
3. Optionally set `VITE_API_URL` as a Config variable to
   `https://jobhunt-api.onrender.com`.
4. Ensure the backend's `ALLOWED_ORIGINS` includes the exact Vercel Production
   domain, without a trailing slash.

The login screen is enabled. Set `JOBHUNT_PASSWORD` on Render; never store the
password or backend secrets in frontend environment variables.
