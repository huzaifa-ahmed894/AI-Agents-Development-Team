import asyncio
import io
import logging
import os
import zipfile

from fastapi import HTTPException
from sqlmodel import Session

from core.config import env, env_bool
from core.database.postgres import Run, engine
from core.mcp import load_mcp_tools
from modules.ai_team import jobs
from modules.ai_team.graph import Team, run_team
from modules.ai_team.tools import safe_path, truncate_tool

_team = None
_team_lock = asyncio.Lock()
log = logging.getLogger(__name__)


async def get_team():
    global _team  # built on the first request, so the server can start without a model key
    async with _team_lock:
        if _team is None:
            docs_tools = []
            if env_bool("ENABLE_DOCS_TOOLS", False):   # Context7 via npx: needs Node, adds many tokens
                try:
                    docs_tools = [truncate_tool(t) for t in await asyncio.wait_for(load_mcp_tools(), 60)]
                except Exception:
                    log.warning("Unable to load Context7 tools; continuing without them", exc_info=True)
            _team = Team(docs_tools=docs_tools)
    return _team


def to_response(run):
    return {
        "id": run.id,
        "parent_id": run.parent_id,
        "message": run.message,
        "created_at": run.created_at,
        "result": {k: getattr(run, k) for k in ["answer", "plan", "files", "review", "approved", "attempts"]},
    }


def load_parent(parent_id):
    """The parent run's files plus the last few turns of its chain (for chat context)."""
    with Session(engine()) as session:
        chain, current = [], parent_id
        while current and len(chain) < 8:
            run = session.get(Run, current)
            if run is None:
                break
            chain.append(run)
            current = run.parent_id
        if not chain:
            raise HTTPException(404, "Parent run not found.")
        return {"message": chain[0].message, "files": dict(chain[0].files),   # a copy: snapshots never change
                "history": [{"message": r.message, "answer": r.answer} for r in reversed(chain)]}


def save(message, parent_id, files, result):
    with Session(engine()) as session:
        run = Run(parent_id=parent_id, message=message, files=files, **result)
        session.add(run)
        session.commit()
        session.refresh(run)
        return to_response(run)


def _callbacks():
    if env("LANGFUSE_PUBLIC_KEY") and env("LANGFUSE_SECRET_KEY"):
        try:
            from langfuse.langchain import CallbackHandler
            return [CallbackHandler()]
        except Exception:
            log.warning("Langfuse unavailable; tracing disabled", exc_info=True)
    return []


async def start_chat(message, parent_id=None) -> str:
    """Validates the parent (a real 404), then starts the run as a background job."""
    parent = await asyncio.to_thread(load_parent, parent_id) if parent_id else None

    async def runner(emit):
        files = dict(parent["files"]) if parent else {}
        config = {"callbacks": _callbacks(), "run_name": "ai-development-team-agent",
                  "configurable": {"files": files, "emit": emit, "stats": {"writes": 0}}}
        team = await get_team()
        result = await run_team(team, message, parent, files, emit, config)
        return await asyncio.to_thread(save, message, parent_id, files, result)

    return jobs.start(runner)


def get_run(run_id):
    with Session(engine()) as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        return to_response(run)


def download_run(run_id):
    with Session(engine()) as session:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        files = dict(run.files)

    buffer = io.BytesIO()  # build the zip in memory, not on disk
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in files.items():
            clean = safe_path(path)  # never trust stored names: blocks ../ and absolute paths
            if clean:
                z.writestr(clean, content)
    return buffer.getvalue()
