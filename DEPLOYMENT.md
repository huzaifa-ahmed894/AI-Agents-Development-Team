# Deployment guide (Vercel frontend + Railway backend)

## One-time setup

### 1. Rotate your keys first
Your `.env` files (real Groq, Langfuse and database credentials) were inside the zip you shared.
Treat them as leaked: regenerate the Groq key, the Langfuse keys and the database password, and never share `.env` files again.

### 2. Railway (backend)
1. New service from your GitHub repo, **Root Directory = `backend`** (Railway uses `Dockerfile` and `railway.json`).
2. Add a Postgres database to the project.
3. Service variables (see `backend/.env.example`):
   - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}`
   - `GROQ_API_KEY`, `GROQ_MODEL`
   - `AUTHENTICATED_KEY` = output of `openssl rand -hex 32`
   - `ENVIRONMENT` = `production`
   - Optional: `REASONING_EFFORT`, `LANGFUSE_*`, `TAVILY_API_KEY`
4. Keep **1 replica** (run progress is held in memory).
5. Settings -> Networking: generate a public domain. `https://<domain>/health` must return `{"status":"ok"}`.
   Every other route returns 403 without the key, and `/docs` is disabled.

### 3. Vercel (frontend)
1. Import the repo, **Root Directory = `frontend`**.
2. Environment variables (Production):
   - `BACKEND_URL` = your Railway URL (https, no trailing path)
   - `BACKEND_API_KEY` = same value as `AUTHENTICATED_KEY`
   - `APP_PASSWORD` = long random password (`openssl rand -base64 24`). The site shows a browser login prompt; without this variable it refuses all requests.
   - `APP_USERNAME` (optional, default `team`)
3. Deploy. Optionally enable Vercel Deployment Protection to hide preview URLs too.

## Do commits deploy automatically?
Yes. Both platforms watch your GitHub branch (usually `main`): `git push` rebuilds the frontend on Vercel and the backend on Railway.
Environment variables live on the platforms, so a push never touches them. Changing a variable needs a redeploy
(Vercel: Redeploy; Railway redeploys by itself). The first push of this version changes the API between both sides
(new `/jobs` endpoints), so expect a minute or two where the old and new halves don't match.

## Checklist
- [ ] Old keys rotated; `git ls-files | grep "\.env"` shows only `.env.example` files
- [ ] `AUTHENTICATED_KEY` (Railway) equals `BACKEND_API_KEY` (Vercel)
- [ ] `APP_PASSWORD` set on Vercel
- [ ] Spending/usage limit set in the Groq console and in Railway
