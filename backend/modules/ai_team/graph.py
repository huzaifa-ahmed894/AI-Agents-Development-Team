"""AI Development Team: a deterministic pipeline  planner -> developer -> reviewer (-> developer ...).

Why not an LLM supervisor? Every hop of a supervisor costs a full model call over the whole
conversation, and a weak model can simply forget to call the reviewer. Plain code decides the order,
so the reviewer ALWAYS runs after the developer, and each agent only sees a short, targeted brief
instead of the entire message history.
"""
import logging
import os
import re

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI

from core.config import env, env_int
from modules.ai_team.tools import list_files, read_file, web_search, write_file

log = logging.getLogger(__name__)
MAX_DEVELOPER_PASSES = env_int("MAX_DEVELOPER_PASSES", 2)
INLINE_FILES_CHARS = 24_000      # files are pasted into prompts up to this size (saves tool round-trips)
REVIEW_FILES_CHARS = 60_000

# ---- prompts: STATIC text only. Anything that changes per request goes in the user message,
# ---- so the provider can cache the identical prefix (system prompt + tool schemas).
PLANNER_PROMPT = (
    "You are a Python planner on a small dev team. Reply with: 3-6 short requirements, "
    "implementation steps, and numbered acceptance criteria (including edge cases such as bad input). "
    "Maximum 25 lines. Do not write code."
)
DEVELOPER_PROMPT = (
    "You are a senior Python developer on a small dev team. You get a request, an optional plan with "
    "acceptance criteria, optional reviewer feedback, and the current files. Implement it by calling "
    "write_file once per file (several write_file calls in the same turn are fine). Write complete, "
    "runnable files, never snippets or placeholders. Prefer the standard library and the fewest files "
    "the task needs. If reviewer feedback exists, fix every point and rewrite only the files that change. "
    "Finish with one short line per saved file. Never claim you ran the code."
)
REVIEWER_PROMPT = (
    "You are a pragmatic Python code reviewer. You get the request, acceptance criteria and every file. "
    "Check correctness, the acceptance criteria and real edge cases (bad input, division by zero, empty "
    "input). You cannot run code: never claim tests passed. The FIRST line of your reply must be exactly "
    "APPROVED or CHANGES REQUESTED. If approved, add one or two sentences. If changes are requested, give "
    "a numbered list of at most 6 specific, necessary fixes. No style nitpicks."
)
CHAT_PROMPT = (
    "You are the assistant of an AI Development Team (planner, developer, reviewer) that builds small "
    "programs. In this chat you answer questions and explain code clearly and accurately, using Markdown "
    "(short paragraphs, lists, fenced code blocks). Keep answers focused. If project files are provided, "
    "use them when the question is about the code. If the person wants something built or changed, tell "
    "them to describe it as a request (for example: 'Build a ...' or 'Add ... to the code') so the team "
    "can do it. Never claim you ran code."
)

QUESTION_START = re.compile(
    r"^\s*(what|why|how|which|who|whom|when|where|is|are|am|was|were|can|could|would|will|should|do|does|did|"
    r"explain|tell|describe|compare|define|summari[sz]e|recommend|suggest|difference)\b", re.I)
REQUEST = re.compile(
    r"^\s*(please\s+)?(can|could|would|will)\s+you\s+(please\s+)?(build|create|make|write|implement|generate|"
    r"develop|code|fix|add|refactor|update|change|modify|convert|rewrite|optimi[sz]e|improve|debug|port|translate)\b", re.I)
BUILD_VERB = re.compile(
    r"\b(build|create|make|write|implement|generate|develop|code|fix|add|refactor|update|change|modify|remove|"
    r"rename|convert|rewrite|optimi[sz]e|improve|debug|port|translate)\b", re.I)
BUILD_NOUN = re.compile(
    r"\b(calculator|app|script|program|cli|bot|api|game|scraper|parser|converter|server|tool|function|class|"
    r"module|project|website|backend|frontend)\b", re.I)


def route(message: str) -> str:
    """'chat' = answer with one model call (questions, greetings, explaining the current code).
    'build' = run the planner -> developer -> reviewer team. Questions never go to the team,
    even when they mention Python, because the team path is slower and much more likely to fail."""
    m = message.strip()
    if REQUEST.search(m):
        return "build"
    if QUESTION_START.search(m) or m.endswith("?"):
        return "chat"
    if BUILD_VERB.search(m) or BUILD_NOUN.search(m):
        return "build"
    return "chat" if len(m) <= 40 else "build"


def reasoning_effort(model_name: str) -> str | None:
    """Thinking tokens are the #1 cause of slow runs. Keep them low unless overridden."""
    configured = env("REASONING_EFFORT").lower()
    if configured:
        return None if configured == "off" else configured
    if "gpt-oss" in model_name:
        return "low"
    if "qwen3" in model_name:
        return "none"
    return None


def create_chat_model(max_tokens: int = 2500, llm: str | None = None):
    llm = llm or env("LLM_PROVIDER", "groq")
    if llm == "ollama":
        model, kwargs = env("OLLAMA_MODEL", "qwen3:4b"), dict(base_url="http://localhost:11434/v1", api_key="ollama")
    else:
        model = env("GROQ_MODEL", "openai/gpt-oss-120b")
        kwargs = dict(base_url=env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"), api_key=os.getenv("GROQ_API_KEY"))
    effort = reasoning_effort(model)
    return ChatOpenAI(
        model=model, temperature=0, max_tokens=max_tokens,
        timeout=env_int("MODEL_TIMEOUT_SECONDS", 90),   # one slow call must not hang the whole run
        max_retries=env_int("MODEL_MAX_RETRIES", 2),    # was 6: retries multiplied minutes of waiting
        **({"reasoning_effort": effort} if effort else {}), **kwargs)


def as_text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content or [])


def verdict(review: str) -> bool:
    return review.lstrip("*#_ \n").upper().startswith("APPROVED")


def render_files(files: dict, limit: int) -> str:
    out, used = [], 0
    for path in sorted(files):
        block = f"--- {path} ---\n{files[path]}\n"
        if used + len(block) > limit:
            out.append(f"--- {path} --- (omitted: too large, use read_file)\n")
            continue
        out.append(block)
        used += len(block)
    return "\n".join(out) or "(no files yet)"


class Team:
    """Holds the models/agents. Built once; each run only passes its own `files` + `emit`."""

    def __init__(self, docs_tools=(), model=None, dev_model=None):
        self.light = model or create_chat_model(max_tokens=2000)
        self.dev_model = dev_model or model or create_chat_model(max_tokens=env_int("DEV_MAX_TOKENS", 6000))
        planner_tools = [web_search] if os.getenv("TAVILY_API_KEY") else []
        # Documentation (Context7) tools are opt-in: each lookup adds thousands of prompt tokens.
        self.planner = create_agent(self.light, planner_tools, name="planner", system_prompt=PLANNER_PROMPT) if planner_tools else None
        self.developer = create_agent(
            self.dev_model, [list_files, read_file, write_file, *docs_tools], name="developer", system_prompt=DEVELOPER_PROMPT)

    async def _call(self, role_prompt: str, user: str, config: dict, model=None) -> str:
        reply = await (model or self.light).ainvoke([("system", role_prompt), ("user", user)], config)
        return as_text(reply.content).strip()

    async def chat(self, message: str, history: list, files: dict, config: dict) -> str:
        """History goes first (oldest to newest) so the earlier part of the prompt stays cacheable."""
        turns = [("system", CHAT_PROMPT)]
        for item in history[-6:]:
            turns += [("user", item["message"][:2000]), ("assistant", item["answer"][:2000])]
        user = message
        if files:
            user = f"Project files:\n{render_files(files, 12_000)}\n\nQuestion:\n{message}"
        reply = await self.light.ainvoke(turns + [("user", user)], config)
        return as_text(reply.content).strip()

    async def plan(self, request: str, files: dict, config: dict) -> str:
        brief = f"Request:\n{request}\n\nExisting files:\n{render_files(files, 6_000)}"
        if self.planner:
            result = await self.planner.ainvoke({"messages": [("user", brief)]}, {**config, "recursion_limit": 8})
            return as_text(result["messages"][-1].content).strip()
        return await self._call(PLANNER_PROMPT, brief, config)

    async def develop(self, request: str, plan: str, feedback: str, files: dict, config: dict) -> str:
        parts = [f"Request:\n{request}"]
        if plan:
            parts.append(f"Plan and acceptance criteria:\n{plan}")
        if feedback:
            parts.append(f"Reviewer feedback to fix:\n{feedback}")
        total = sum(len(v) for v in files.values())
        parts.append("Current files:\n" + (render_files(files, INLINE_FILES_CHARS) if total <= INLINE_FILES_CHARS
                                          else "\n".join(sorted(files)) + "\n(use read_file to open them)"))
        for attempt in (1, 2):
            try:
                result = await self.developer.ainvoke({"messages": [("user", "\n\n".join(parts))]}, {**config, "recursion_limit": 24})
                return as_text(result["messages"][-1].content).strip()
            except Exception as exc:
                # Models sometimes emit a malformed tool call; one retry with a reminder usually fixes it.
                if attempt == 2 or type(exc).__name__ == "RateLimitError":
                    raise
                log.warning("developer attempt failed (%s), retrying once", type(exc).__name__, exc_info=True)
                parts.append("Your previous attempt failed to produce a valid tool call. Call write_file with valid JSON arguments.")

    async def review(self, request: str, plan: str, files: dict, config: dict) -> str:
        brief = (f"Request:\n{request}\n\nAcceptance criteria:\n{plan or '(none: judge against the request)'}\n\n"
                 f"Files:\n{render_files(files, REVIEW_FILES_CHARS)}")
        return await self._call(REVIEWER_PROMPT, brief, config)


async def run_team(team: Team, message: str, parent: dict | None, files: dict, emit, config: dict) -> dict:
    """Run one request. `files` is mutated in place. Returns plan/review/approved/attempts/answer."""
    context = f"Earlier request in this project: {parent['message'][:500]}" if parent else ""
    agent = lambda name, status, **kw: emit({"type": "agent", "name": name, "status": status, **kw})
    cfg = lambda who: {**config, "configurable": {**config["configurable"], "agent": who}}

    agent("supervisor", "start")
    if route(message) == "chat":
        answer = await team.chat(message, (parent or {}).get("history", []), files, cfg("supervisor"))
        agent("supervisor", "done")
        return {"plan": "", "review": "", "approved": False, "attempts": 0,
                "answer": answer or "I couldn’t come up with an answer. Try rephrasing your question."}

    plan = ""
    if not files or len(message) > 400:   # small revisions skip the planner
        agent("planner", "start")
        plan = await team.plan((context + "\n" if context else "") + message, files, cfg("planner"))
        agent("planner", "done")

    request = (context + "\n\nNew request: " if context else "") + message
    review, approved, attempts, feedback = "", False, 0, ""
    for _ in range(MAX_DEVELOPER_PASSES):
        attempts += 1
        before = config["configurable"]["stats"]["writes"]
        agent("developer", "start")
        note = await team.develop(request, plan, feedback, files, cfg("developer"))
        agent("developer", "done")
        if config["configurable"]["stats"]["writes"] == before and not files:
            review = "The developer did not save any files."
            break
        agent("reviewer", "start")
        review = await team.review(request, plan, files, cfg("reviewer"))
        approved = verdict(review)
        agent("reviewer", "done", approved=approved)
        if approved:
            break
        feedback = review

    names = ", ".join(f"`{p}`" for p in sorted(files)) or "none"
    if approved:
        head = f"**Approved by the reviewer** after {attempts} developer {'pass' if attempts == 1 else 'passes'}."
    else:
        head = f"**Draft, not approved.** {attempts} developer {'pass' if attempts == 1 else 'passes'} done; the reviewer still has open feedback."
    answer = f"{head}\n\nFiles: {names}"
    if not approved and review:
        answer += f"\n\nOpen feedback:\n{review[:600]}"
    agent("supervisor", "done")
    return {"plan": plan, "review": review, "approved": approved, "attempts": attempts, "answer": answer}
