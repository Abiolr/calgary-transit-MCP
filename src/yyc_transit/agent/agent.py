"""Claude + the yyc-transit MCP server, as a hand-written tool-use loop.

run_agent() starts the MCP server over stdio, offers its tools to Claude, and loops:
Claude asks for tools -> we call them through MCP -> results go back -> until Claude answers.
Every tool call is recorded (name, args, latency, error) so the eval harness can score it.
"""

import json
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import anthropic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent, Tool

from yyc_transit.config import get_settings
from yyc_transit.gtfs_time import CALGARY_TZ


def repo_checkout() -> Path | None:
    """The repo root when running from a source checkout (src/ layout), else None."""
    src = Path(__file__).resolve().parents[2]
    root = src.parent
    if src.name == "src" and (root / "pyproject.toml").exists():
        return root
    return None


MAX_TOKENS = 16000

SYSTEM_PROMPT = """\
You answer questions about Calgary Transit buses and CTrains using the tools provided.
The current time in Calgary is {now}.

- Use the tools for every schedule, live, alert or reliability fact. Never guess times, \
stops or numbers.
- If the tools can't answer (trip plans with transfers, fares, weather, other cities), \
say so briefly instead of guessing.
- If a result has meta.is_stale true, or a reliability result has enough_data false, \
tell the user.
- Answer in a few sentences. Give times as clock times, e.g. 11:52 PM."""


# An anthropic.AsyncAnthropic, or any object with an async `messages.create` (test stubs).
AnthropicLike = Any


class ToolSession(Protocol):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult: ...


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    latency_s: float
    is_error: bool


@dataclass
class AgentResult:
    question: str
    answer: str
    stop_reason: str
    model: str | None
    turns: int
    latency_s: float
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    trace: list[dict[str, Any]] = field(default_factory=list)


def system_prompt(now: datetime) -> str:
    local = now.astimezone(CALGARY_TZ)
    return SYSTEM_PROMPT.format(now=local.strftime("%A, %B %-d %Y, %-I:%M %p"))


def to_anthropic_tools(tools: Sequence[Tool]) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
        for t in tools
    ]


def _result_text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


async def _call(session: ToolSession, name: str, args: dict[str, Any]) -> tuple[str, bool]:
    try:
        result = await session.call_tool(name, args)
    except Exception as exc:
        # A broken tool is the model's problem to explain, not a crash of the loop.
        return f"Tool {name} failed: {exc}", True
    return _result_text(result), bool(result.is_error)


async def agent_loop(
    client: AnthropicLike,
    session: ToolSession,
    *,
    tools: list[dict[str, Any]],
    question: str,
    model: str,
    effort: str,
    system: str,
    max_turns: int = 8,
) -> AgentResult:
    """The tool-use loop itself, independent of how the client and session were made."""
    started = time.perf_counter()
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    trace: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
    ]
    calls: list[ToolCall] = []
    usage: dict[str, int] = {
        key: 0
        for key in (
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
    }
    served_model: str | None = None
    stop_reason = "max_turns"
    answer = ""

    turns = 0
    while turns < max_turns:
        turns += 1
        response = await client.messages.create(
            model=model,
            max_tokens=MAX_TOKENS,
            system=system,
            tools=tools,
            messages=messages,
            output_config={"effort": effort},
        )
        served_model = response.model
        for key in usage:
            usage[key] += getattr(response.usage, key, 0) or 0

        text = "".join(b.text for b in response.content if b.type == "text").strip()
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        # Keep every block (thinking included) so the next request carries the full turn.
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use" or not tool_uses:
            stop_reason = response.stop_reason
            answer = text
            if text:
                trace.append({"role": "assistant", "content": text})
            break

        if text:
            trace.append({"role": "assistant", "content": text})
        results = []
        for block in tool_uses:
            t0 = time.perf_counter()
            content, is_error = await _call(session, block.name, block.input)
            calls.append(ToolCall(block.name, block.input, time.perf_counter() - t0, is_error))
            trace.append(
                {
                    "role": "tool_call",
                    "name": block.name,
                    "content": json.dumps(block.input, indent=2),
                }
            )
            trace.append({"role": "tool_result", "content": content})
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": content,
                    "is_error": is_error,
                }
            )
        # All results for one assistant turn go back in a single user message.
        messages.append({"role": "user", "content": results})

    return AgentResult(
        question=question,
        answer=answer,
        stop_reason=stop_reason,
        model=served_model,
        turns=turns,
        latency_s=time.perf_counter() - started,
        tool_calls=calls,
        usage=usage,
        trace=trace,
    )


def _server_params(extra_env: dict[str, str] | None) -> StdioServerParameters:
    """Run the MCP server with this interpreter: the same install, so the same version."""
    env = dict(os.environ)
    root = repo_checkout()
    if root is not None:
        # Don't rely on the editable-install .pth: macOS can hide it (see CLAUDE.md).
        env["PYTHONPATH"] = str(root / "src")
    env.update(extra_env or {})
    return StdioServerParameters(
        command=sys.executable, args=["-m", "yyc_transit.server"], env=env, cwd=root
    )


async def run_agent(
    question: str,
    *,
    model: str | None = None,
    effort: str = "medium",
    now: datetime | None = None,
    server_env: dict[str, str] | None = None,
    client: AnthropicLike | None = None,
    max_turns: int = 8,
) -> AgentResult:
    """Answer one question end to end through a fresh MCP server process.

    `now` and `server_env` let evals point at a frozen snapshot: pass the snapshot instant
    as `now` and set DATABASE_URL / YYC_TRANSIT_NOW in `server_env`.
    """
    settings = get_settings()
    model = model or settings.agent_model
    if client is None:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key or None)
    system = system_prompt(now or datetime.now(CALGARY_TZ))
    with open(os.devnull, "w") as server_log:
        async with (
            stdio_client(_server_params(server_env), errlog=server_log) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = to_anthropic_tools((await session.list_tools()).tools)
            return await agent_loop(
                client,
                session,  # type: ignore[arg-type]  # ClientSession.call_tool has a wider return type
                tools=tools,
                question=question,
                model=model,
                effort=effort,
                system=system,
                max_turns=max_turns,
            )
