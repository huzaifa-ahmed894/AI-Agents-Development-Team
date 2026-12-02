from uuid import UUID

from fastapi import APIRouter, Query, Response

from modules.ai_team import jobs, service
from modules.ai_team.schema import ChatRequest

ai_agent_router = APIRouter(prefix="/api/team")


@ai_agent_router.post("/jobs", status_code=202)
async def start_job(payload: ChatRequest):
    """Start a run in the background. Poll GET /jobs/{id} for progress and the final run."""
    return {"job_id": await service.start_chat(payload.message, payload.parent_id)}


@ai_agent_router.get("/jobs/{job_id}")
def poll_job(job_id: UUID, after: int = Query(0, ge=0, le=10_000)):
    return jobs.poll(str(job_id), after)


@ai_agent_router.get("/runs/{run_id}")
def get_run(run_id: UUID):
    return service.get_run(run_id)


@ai_agent_router.get("/runs/{run_id}/download")
def download_run(run_id: UUID):
    return Response(
        service.download_run(run_id),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="run-{run_id}.zip"'},
    )
