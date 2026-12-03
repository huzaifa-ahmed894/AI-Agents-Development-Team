"""Background runs. A run can take minutes; Vercel/Railway proxies cut long HTTP requests.
So POST starts the run and returns a job id at once, and the browser polls short requests."""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException

from core.config import env_int

log = logging.getLogger(__name__)
JOB_TTL = 1800


def friendly_error(exc: Exception) -> str:
    """A short, safe reason for the browser. The full exception is only written to the server log."""
    name, text = type(exc).__name__, str(exc).lower()
    if name == "RateLimitError":
        return "The AI provider is rate limiting requests (too many tokens per minute). Wait a minute and try again, or ask for something smaller."
    if name in ("APITimeoutError", "APIConnectionError", "ReadTimeout", "ConnectTimeout"):
        return "The AI model took too long to answer. Please try again."
    if name == "AuthenticationError" or "invalid api key" in text:
        return "The AI provider rejected the API key. Check GROQ_API_KEY on Railway."
    if name in ("NotFoundError",) or "model" in text and ("not found" in text or "does not exist" in text or "decommissioned" in text):
        return "The configured AI model isn’t available. Check GROQ_MODEL on Railway."
    if "tool_use_failed" in text or "failed to call a function" in text:
        return "The model failed to format a file write. Please try again."
    if name == "OperationalError":
        return "The database is unavailable right now. Please try again in a moment."
    return "The team couldn’t finish this run. Please try again."   # seconds a finished job stays pollable


@dataclass
class Job:
    id: str
    events: list = field(default_factory=list)
    done: bool = False
    finished_at: float = 0.0
    task: asyncio.Task | None = None


JOBS: dict[str, Job] = {}


def _sweep():
    now = time.time()
    for jid in [j.id for j in JOBS.values() if j.done and now - j.finished_at > JOB_TTL]:
        JOBS.pop(jid, None)


def active() -> int:
    return sum(1 for j in JOBS.values() if not j.done)


def start(runner) -> str:
    """runner(emit) is an async callable that returns the final 'run' dict."""
    _sweep()
    if active() >= env_int("MAX_CONCURRENT_RUNS", 3):
        raise HTTPException(429, "The team is busy. Try again in a minute.")
    job = Job(id=str(uuid.uuid4()))
    JOBS[job.id] = job

    async def main():
        try:
            run = await asyncio.wait_for(runner(job.events.append), timeout=env_int("RUN_TIMEOUT_SECONDS", 420))
            job.events.append({"type": "done", "run": run})
        except asyncio.TimeoutError:
            log.error("run timed out")
            job.events.append({"type": "error", "error": "The run took too long and was stopped. Try a smaller request."})
        except Exception as exc:
            log.exception("run failed")
            job.events.append({"type": "error", "error": friendly_error(exc)})
        finally:
            job.done, job.finished_at = True, time.time()

    job.task = asyncio.create_task(main())
    return job.id


def poll(job_id: str, after: int) -> dict:
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "Job not found (the server may have restarted).")
    after = max(0, min(after, len(job.events)))
    return {"events": job.events[after:], "next": len(job.events), "done": job.done}
