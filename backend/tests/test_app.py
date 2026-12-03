"""Offline tests: fake model, real Postgres (set DATABASE_URL). Run: uv run --env-file .env pytest"""
import asyncio
import os
import time
import uuid

os.environ.setdefault("AUTHENTICATED_KEY", "k" * 32)
os.environ.setdefault("ENVIRONMENT", "production")

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from fastapi.testclient import TestClient

from modules.ai_team import service
from modules.ai_team.graph import Team, route, verdict
from modules.ai_team.jobs import friendly_error
from modules.ai_team.tools import safe_path

KEY = {"X-API-KEY": os.environ["AUTHENTICATED_KEY"]}


class FakeModel(BaseChatModel):
    approve_on: int = 2          # reviewer approves on this review round
    calls: list = []
    reviews: int = 0

    @property
    def _llm_type(self):
        return "fake"

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        system = str(messages[0].content)
        self.calls.append(system[:12])
        if "senior Python developer" in system:
            if any(isinstance(m, ToolMessage) for m in messages):
                msg = AIMessage(content="saved calc.py")
            else:
                msg = AIMessage(content="", tool_calls=[
                    {"name": "write_file", "args": {"path": "calc.py", "content": "print(1)"}, "id": "t1"},
                    {"name": "write_file", "args": {"path": "../evil.py", "content": "x"}, "id": "t2"}])
        elif "code reviewer" in system:
            self.reviews += 1
            msg = AIMessage(content="APPROVED\nlooks fine" if self.reviews >= self.approve_on else "CHANGES REQUESTED\n1. handle zero")
        elif "Python planner" in system:
            msg = AIMessage(content="1. calculator")
        else:
            msg = AIMessage(content="Hello!")
        return ChatResult(generations=[ChatGeneration(message=msg)])


CLIENTS = []


def make_client(model):
    service._team = Team(model=model)
    from main import app
    client = TestClient(app).__enter__()   # keeps one event loop alive so background jobs finish
    CLIENTS.append(client)
    return client


def wait(client, job_id):
    after, events = 0, []
    for _ in range(100):
        r = client.get(f"/api/team/jobs/{job_id}?after={after}", headers=KEY).json()
        events += r["events"]; after = r["next"]
        if r["done"]:
            return events
        time.sleep(0.05)
    raise AssertionError("job never finished")


def test_auth_and_health():
    c = make_client(FakeModel())
    assert c.get("/health").status_code == 200
    assert c.get("/docs").status_code in (403, 404) and c.get("/docs", headers=KEY).status_code == 404
    assert c.get(f"/api/team/runs/{uuid.uuid4()}").status_code == 403
    assert c.get(f"/api/team/runs/{uuid.uuid4()}", headers={"X-API-KEY": "wrong"}).status_code == 403
    assert c.get(f"/api/team/runs/{uuid.uuid4()}", headers=KEY).status_code == 404


def test_validation():
    c = make_client(FakeModel())
    assert c.post("/api/team/jobs", headers=KEY, json={"message": "x" * 12001}).status_code == 422
    assert c.post("/api/team/jobs", headers=KEY, json={"message": "hi", "extra": 1}).status_code == 422
    assert c.post("/api/team/jobs", headers=KEY, json={"message": "hi", "parent_id": str(uuid.uuid4())}).status_code == 404


def test_routing():
    for chat in ["Hi", "hello there", "what are top 5 most popular libraries of python?", "how do I write a loop in python?",
                 "what is the difference between a list and a tuple", "explain this code", "why does it fail on empty input?"]:
        assert route(chat) == "chat", chat
    for build in ["build a CLI calculator", "can you write a calculator in python", "Make this in java now",
                  "add unit tests", "a CLI calculator with history and colors", "Write a function that reverses a string"]:
        assert route(build) == "build", build


def test_error_messages_are_specific_and_safe():
    import httpx, openai
    req = httpx.Request("POST", "http://x")
    assert "rate limiting" in friendly_error(openai.RateLimitError("secret", response=httpx.Response(429, request=req), body=None))
    assert "API key" in friendly_error(openai.AuthenticationError("secret", response=httpx.Response(401, request=req), body=None))
    assert friendly_error(ValueError("secret db password")) == "The team couldn\u2019t finish this run. Please try again."


def test_small_talk_skips_team():
    m = FakeModel(); c = make_client(m)
    events = wait(c, c.post("/api/team/jobs", headers=KEY, json={"message": "Hi"}).json()["job_id"])
    assert events[-1]["type"] == "done" and events[-1]["run"]["result"]["answer"] == "Hello!"
    assert not any(e.get("name") == "developer" for e in events if e["type"] == "agent")


def test_full_pipeline_always_reaches_reviewer_and_revises():
    m = FakeModel(approve_on=2, calls=[]); c = make_client(m)
    events = wait(c, c.post("/api/team/jobs", headers=KEY, json={"message": "build a CLI calculator"}).json()["job_id"])
    names = [(e["name"], e["status"]) for e in events if e["type"] == "agent"]
    assert ("reviewer", "start") in names
    assert [n for n, s in names if s == "start"] == ["supervisor", "planner", "developer", "reviewer", "developer", "reviewer"]
    run = events[-1]["run"]
    assert run["result"]["approved"] is True and run["result"]["attempts"] == 2
    assert list(run["result"]["files"]) == ["calc.py"]          # ../evil.py was rejected
    # the run is saved and downloadable; and a revision starts from its files
    assert c.get(f"/api/team/runs/{run['id']}", headers=KEY).status_code == 200
    z = c.get(f"/api/team/runs/{run['id']}/download", headers=KEY)
    assert z.status_code == 200 and z.content[:2] == b"PK"
    m2 = FakeModel(approve_on=1, calls=[]); c2 = make_client(m2)
    ev = wait(c2, c2.post("/api/team/jobs", headers=KEY, json={"message": "rename it", "parent_id": run["id"]}).json()["job_id"])
    assert "planner" not in [e["name"] for e in ev if e["type"] == "agent"]   # small revision skips planner


def test_draft_after_max_passes():
    m = FakeModel(approve_on=99, calls=[]); c = make_client(m)
    events = wait(c, c.post("/api/team/jobs", headers=KEY, json={"message": "build a CLI calculator"}).json()["job_id"])
    r = events[-1]["run"]["result"]
    assert r["approved"] is False and r["attempts"] == 2 and "Draft" in r["answer"]


def test_helpers():
    assert verdict("**APPROVED** ok") and not verdict("CHANGES REQUESTED")
    for bad in ["../x", "/etc/passwd", "a\\b", "", ".", "a/../b", "x" * 500, "a\x00b"]:
        assert safe_path(bad) is None, bad
    assert safe_path("pkg/mod.py") == "pkg/mod.py"
