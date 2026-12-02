"""API-key auth, in-memory rate limiting and security headers (pure ASGI, streaming-safe)."""
import hmac
import time
from collections import defaultdict, deque

from starlette.responses import JSONResponse

from core.config import env

PUBLIC_PATHS = {"/health"}


def _client_ip(scope) -> str:
    # Railway puts the real client first in X-Forwarded-For.
    for name, value in scope.get("headers", []):
        if name == b"x-forwarded-for":
            return value.decode("latin-1").split(",")[0].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


class ApiKeyMiddleware:
    """Rejects every request without a valid X-API-KEY. Fails closed if no key is configured."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        expected = env("AUTHENTICATED_KEY")
        given = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-api-key"), "")
        if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
            response = JSONResponse({"detail": "Forbidden"}, status_code=403)
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)


class RateLimiter:
    """Sliding window per client IP. Single instance only (fine for one Railway service)."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(self.hits) > 10_000:  # bound memory
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > window][:5000]:
                self.hits.pop(k, None)
        return True


limiter = RateLimiter()


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] not in PUBLIC_PATHS and scope["method"] != "OPTIONS":
            # Starting a run is expensive; reading/polling is cheap.
            expensive = scope["method"] == "POST"
            limit, window = (int(env("RATE_LIMIT_RUNS_PER_HOUR", "20")), 3600) if expensive else (
                int(env("RATE_LIMIT_READS_PER_MINUTE", "300")), 60)
            if not limiter.allow(f"{'w' if expensive else 'r'}:{_client_ip(scope)}", limit, window):
                response = JSONResponse({"detail": "Too many requests"}, status_code=429,
                                        headers={"Retry-After": "60"})
                return await response(scope, receive, send)
        return await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers += [(b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"),
                            (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY")]
            await send(message)

        return await self.app(scope, receive, send_wrapper)
