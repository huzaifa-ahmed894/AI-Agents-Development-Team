"""Agent tools. Files live in a per-run dict passed through config, then saved to PostgreSQL."""
import os
import re
from pathlib import PurePosixPath

import httpx
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from core.config import MAX_FILE_CHARS, MAX_FILES, MAX_PATH_CHARS

DOC_RESULT_LIMIT = 4_000   # Context7 can return 10k+ tokens per call; this is the biggest token sink
_BAD_PATH = re.compile(r"[\x00-\x1f\\:*?\"<>|]")


def safe_path(path: str) -> str | None:
    """Return a normalised relative POSIX path, or None if it is unsafe. Also used for the zip."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_CHARS or _BAD_PATH.search(path):
        return None
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or str(p) == ".":
        return None
    return str(p)


def run_files(config: RunnableConfig) -> dict:
    return config["configurable"]["files"]


def emit(config: RunnableConfig, event: dict) -> None:
    fn = config["configurable"].get("emit")
    if fn:
        fn(event)


@tool
def list_files(config: RunnableConfig) -> str:
    """List every file in this run."""
    return "\n".join(sorted(run_files(config))) or "No files yet."   # never [], providers reject empty tool results


@tool
def read_file(path: str, config: RunnableConfig) -> str:
    """Read the latest text of a file, e.g. calculator.py."""
    emit(config, {"type": "tool", "agent": config["configurable"].get("agent", "developer"), "name": "read_file", "path": path})
    return run_files(config).get(path, "File not found.")


@tool
def write_file(path: str, content: str, config: RunnableConfig) -> str:
    """Create a file or replace its entire contents. Use a relative path."""
    files = run_files(config)
    clean = safe_path(path)
    if clean is None:
        return "Error: use a relative path like calculator.py."
    if len(content) > MAX_FILE_CHARS:
        return f"Error: files must be under {MAX_FILE_CHARS} characters."
    if clean not in files and len(files) >= MAX_FILES:
        return f"Error: a run supports {MAX_FILES} files."
    files[clean] = content
    config["configurable"]["stats"]["writes"] += 1   # shared dict: config itself gets copied between nodes
    emit(config, {"type": "tool", "agent": "developer", "name": "write_file", "path": clean})
    return f"Saved {clean} ({len(content)} characters)."


@tool
def web_search(query: str) -> str:
    """Search the web for library documentation. Returns up to three URLs with excerpts."""
    response = httpx.post("https://api.tavily.com/search", timeout=20, json={
        "api_key": os.environ["TAVILY_API_KEY"], "query": query[:300], "max_results": 3})
    if response.status_code != 200:
        return f"Search failed ({response.status_code})."
    results = response.json().get("results", [])
    return "\n\n".join(f"{r['url']}\n{r['content'][:500]}" for r in results) or "No results."


def truncate_tool(t: BaseTool, limit: int = DOC_RESULT_LIMIT) -> BaseTool:
    """Wrap an MCP tool so one huge documentation dump can't blow up every later prompt."""
    original = t.coroutine
    if original is None:
        return t

    async def limited(*args, **kwargs):
        result = await original(*args, **kwargs)
        if isinstance(result, tuple):  # (content, artifact)
            content, artifact = result
            return (content[:limit] if isinstance(content, str) else content), artifact
        return result[:limit] if isinstance(result, str) else result

    t.coroutine = limited
    return t
