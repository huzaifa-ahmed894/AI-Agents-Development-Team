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
JOB_TTL = 1800   # seconds a finished job stays pollable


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
        except Exception:
            log.exception("run failed")
            job.events.append({"type": "error", "error": "The team couldn\u2019t finish this run. Please try again."})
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
