import logging

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()   # before any module reads os.getenv at import time

from core.config import env, is_production                       # noqa: E402
from core.security import ApiKeyMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware  # noqa: E402
from modules.ai_team.router import ai_agent_router                # noqa: E402

logging.basicConfig(level=env("LOG_LEVEL", "INFO"))
if is_production() and len(env("AUTHENTICATED_KEY")) < 24:
    logging.getLogger(__name__).critical("AUTHENTICATED_KEY is missing or shorter than 24 chars: every API call will be rejected.")

# No public API docs in production: they advertise every endpoint to scanners.
app = FastAPI(
    title="AI Development Team",
    docs_url=None if is_production() else "/docs",
    redoc_url=None,
    openapi_url=None if is_production() else "/openapi.json",
)

app.include_router(ai_agent_router, tags=["Dev Team"])


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok"}   # public, no secrets, no database call: used by Railway's healthcheck


# Middleware order: the LAST one added runs FIRST.
# The browser never calls this API (Vercel's server does), so CORS stays closed unless configured.
origins = [o.strip() for o in env("CORS_ORIGINS").split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["X-API-KEY", "Content-Type"])
app.add_middleware(ApiKeyMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
