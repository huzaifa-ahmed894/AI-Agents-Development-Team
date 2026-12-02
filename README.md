# AI Agents Development Team

You describe a Python program, and a team of AI agents plans it, writes it and reviews it. You can watch progress live, read the files, request revisions and download the result as a `.zip`.

## What it is for

- Generating small Python programs (up to 10 files, under 30,000 characters each)
- Revising an earlier result while keeping every version
- Learning how a supervisor-based multi-agent system works

It does **not** run or test the generated code. Review is by reading only.

## Live Links

- **Frontend:** [https://multi-agents-labs.vercel.app/](https://multi-agents-labs.vercel.app/) - **Backend API:** [https://ai-agents-development-team-production-c09ae469.up.railway.app]([https://your-backend-url.com](https://ai-agents-development-team-production-c09ae469.up.railway.app/)) (Swagger docs at /docs)

## Why it is built this way

| Choice | Reason |
|---|---|
| Planner, developer and reviewer | Separating the roles gives a plan with acceptance criteria and an independent check |
| Supervisor | One agent decides who works next and when to stop (approval, or 3 developer passes) |
| Files held in memory per run | Agents cannot touch the server's disk |
| PostgreSQL, one row per run | Each version is an immutable snapshot linked to its parent |
| Server-sent events | A run can take minutes, so the UI shows each step as it happens |
| Context7 (MCP) and Tavily | Current library documentation for the agents |
| Langfuse | Traces every agent, model and tool call |

## High-level design (HLD)

```mermaid
flowchart LR
    U[Browser] -->|login prompt| N[Next.js on Vercel<br/>/api/team/*]
    N -->|X-API-KEY, short requests| F[FastAPI on Railway]
    F --> J[Background job]
    J --> P[planner] --> D[developer] --> R[reviewer]
    P & D & R --> L[LLM: Groq]
    F --> DB[(PostgreSQL)]
    F -.-> LF[Langfuse]
```

The order is **plain code, not an LLM supervisor**: planner -> developer -> reviewer, then back to the developer
(max `MAX_DEVELOPER_PASSES`, default 2) until the reviewer replies `APPROVED`. The reviewer always runs, and each
agent gets a short brief (request, plan, feedback, files) instead of the whole conversation. Greetings and short
questions ("Hi") get one cheap reply and skip the team. Small revisions skip the planner.

`POST /api/team/jobs` returns a job id at once; the browser polls `GET /api/team/jobs/{id}?after=N`.
Every HTTP request is short, so Vercel/Railway time limits no longer kill long runs.

## API (backend)

| Method and path | Purpose |
|---|---|
| `GET /health` | Public healthcheck |
| `POST /api/team/jobs` | Start a run: `{ "message": "...", "parent_id": "<uuid, optional>" }` -> `{ "job_id" }` |
| `GET /api/team/jobs/{id}?after=N` | `{ events, next, done }`; the last event is `done` (with `run`) or `error` |
| `GET /api/team/runs/{id}` | Load a run |
| `GET /api/team/runs/{id}/download` | Download its files as a zip |

All routes except `/health` need the `X-API-KEY` header.

## Files

| Path | Responsibility |
|---|---|
| `backend/main.py` | App, middleware order, `/health`, docs off in production |
| `backend/core/security.py` | API-key auth (constant time, fails closed), rate limits, security headers |
| `backend/core/config.py` | Env helpers and limits |
| `backend/modules/ai_team/graph.py` | Models, prompts, the planner/developer/reviewer pipeline |
| `backend/modules/ai_team/jobs.py` | Background jobs, concurrency cap, timeout |
| `backend/modules/ai_team/service.py` | Start run, save, zip |
| `backend/modules/ai_team/tools.py` | File tools, path safety, doc-result truncation |
| `frontend/src/proxy.ts` | Password gate for the whole site |
| `frontend/next.config.ts` | Security headers (CSP, HSTS, frame-ancestors...) |
| `frontend/src/lib/backend.ts` | Server-side forwarder (adds the key, hides error details) |
| `frontend/src/lib/api.ts` | Starts a run and polls for progress |

## Deploying

See [DEPLOYMENT.md](DEPLOYMENT.md).

## Setup

### Requirements

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22.17+ (also needed by the backend, to run Context7 with `npx`)
- A PostgreSQL database
- A [Groq](https://console.groq.com) API key
- Optional: [Tavily](https://tavily.com) and [Langfuse](https://langfuse.com) keys

### 1. Backend

```bash
cd ai-development-team-agent/backend
uv sync
```

Create `backend/.env`:

```bash
# Required. The +psycopg part is needed.
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME
GROQ_API_KEY=
# Any long random string (openssl rand -hex 32). If unset, every API call is rejected.
AUTHENTICATED_KEY=

# Optional
GROQ_MODEL=openai/gpt-oss-120b
TAVILY_API_KEY=
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_BASE_URL=
```

```bash
ENVIRONMENT=development uv run --env-file .env fastapi dev main.py   # http://localhost:8000, docs at /docs
```

Keep `--env-file .env`: the model settings are read at import time, before `main.py` loads `.env`.

### 2. Frontend

In a second terminal:

```bash
cd ai-development-team-agent/frontend
npm install
cp .env.example .env.local      # set BACKEND_API_KEY to the AUTHENTICATED_KEY value
npm run dev                     # http://localhost:3000
```

Xander Bot uses the same default ports. To run both, start one backend with `--port 8001`, point its `BACKEND_URL` there, and start one frontend with `npm run dev -- -p 3001`.

### Checks

```bash
# frontend/
npm run lint && npm run typecheck && npm run build && npm test
```

## Known limitations

- **One shared API key, no user accounts.** Anyone with the site password can use the API.
- There is no endpoint to list runs. The browser remembers its own, and you can open any run by ID.
- Free model tiers can hit rate limits; the client retries up to 6 times.
