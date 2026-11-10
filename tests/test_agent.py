"""The agent loop, with a stub Claude client and stub MCP session (no API, no network)."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from mcp.types import CallToolResult, TextContent, Tool

from yyc_transit.agent import agent as agent_module
from yyc_transit.agent.agent import agent_loop, to_anthropic_tools

MODEL = "claude-haiku-5-5"


def _usage(inp: int = 100, out: int = 20) -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=inp,
        output_tokens=out,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=None,
    )


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _tool_use(id_: str, name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


def _response(stop_reason: str, *content: SimpleNamespace, model: str = MODEL) -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason, content=list(content), usage=_usage(), model=model
    )


@dataclass
class StubMessages:
    responses: list[SimpleNamespace]
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        # Snapshot the messages list: the loop keeps appending to the same list.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


@dataclass
class StubClient:
    messages: StubMessages


@dataclass
class StubSession:
    results: dict[str, CallToolResult]
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        self.calls.append((name, arguments))
        if name == "explode":
            raise RuntimeError("connection lost")
        return self.results[name]


def _ok(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)])


TOOLS = [{"name": "find_stops", "description": "d", "input_schema": {"type": "object"}}]


async def _run(responses: list[SimpleNamespace], session: StubSession, max_turns: int = 8):
    client = StubClient(StubMessages(responses))
    result = await agent_loop(
        client,  # type: ignore[arg-type]
        session,  # type: ignore[arg-type]
        tools=TOOLS,
        question="When's the next 3?",
        model=MODEL,
        effort="medium",
        system="sys",
        max_turns=max_turns,
    )
    return result, client.messages


async def test_tool_call_then_answer() -> None:
    session = StubSession({"find_stops": _ok('{"stops": []}')})
    result, messages = await _run(
        [
            _response("tool_use", _text("Looking."), _tool_use("t1", "find_stops", {"name": "x"})),
            _response("end_turn", _text("No stops found.")),
        ],
        session,
    )
    assert result.answer == "No stops found."
    assert result.stop_reason == "end_turn"
    assert [c.name for c in result.tool_calls] == ["find_stops"]
    assert result.tool_calls[0].args == {"name": "x"}
    assert result.turns == 2
    assert result.usage == {
        "input_tokens": 200,
        "output_tokens": 40,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    # Second request carries the assistant turn and the tool result.
    second = messages.calls[1]["messages"]
    assert second[-1]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "t1",
        "content": '{"stops": []}',
        "is_error": False,
    }
    assert messages.calls[0]["output_config"] == {"effort": "medium"}


async def test_parallel_calls_answered_in_one_message() -> None:
    session = StubSession({"find_stops": _ok("a")})
    _, messages = await _run(
        [
            _response(
                "tool_use",
                _tool_use("t1", "find_stops", {"name": "a"}),
                _tool_use("t2", "find_stops", {"name": "b"}),
            ),
            _response("end_turn", _text("done")),
        ],
        session,
    )
    results_msg = messages.calls[1]["messages"][-1]
    assert [r["tool_use_id"] for r in results_msg["content"]] == ["t1", "t2"]


async def test_tool_errors_flagged_not_raised() -> None:
    err = CallToolResult(content=[TextContent(type="text", text="Unknown stop")], is_error=True)
    session = StubSession({"find_stops": err})
    result, messages = await _run(
        [
            _response(
                "tool_use",
                _tool_use("t1", "find_stops", {}),
                _tool_use("t2", "explode", {}),
            ),
            _response("end_turn", _text("Sorry.")),
        ],
        session,
    )
    sent = messages.calls[1]["messages"][-1]["content"]
    assert [r["is_error"] for r in sent] == [True, True]
    assert "connection lost" in sent[1]["content"]
    assert [c.is_error for c in result.tool_calls] == [True, True]


async def test_turn_cap() -> None:
    session = StubSession({"find_stops": _ok("a")})
    loop_forever = [_response("tool_use", _tool_use(f"t{i}", "find_stops", {})) for i in range(5)]
    result, _ = await _run(loop_forever, session, max_turns=3)
    assert result.stop_reason == "max_turns"
    assert result.turns == 3
    assert result.answer == ""


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
async def test_stops_on_refusal_and_truncation(stop_reason: str) -> None:
    result, _ = await _run([_response(stop_reason, _text("partial"))], StubSession({}))
    assert (result.stop_reason, result.answer) == (stop_reason, "partial")


async def test_trace_in_report_format() -> None:
    session = StubSession({"find_stops": _ok('{"stops": []}')})
    result, _ = await _run(
        [
            _response("tool_use", _tool_use("t1", "find_stops", {"name": "x"})),
            _response("end_turn", _text("None.")),
        ],
        session,
    )
    assert [t["role"] for t in result.trace] == [
        "system",
        "user",
        "tool_call",
        "tool_result",
        "assistant",
    ]
    assert result.trace[2]["name"] == "find_stops"


async def test_served_model_recorded() -> None:
    result, _ = await _run(
        [_response("end_turn", _text("hi"), model="claude-haiku-5-5")], StubSession({})
    )
    assert result.model == "claude-haiku-5-5"


def test_mcp_tools_to_anthropic() -> None:
    tool = Tool(name="find_stops", description="Find stops.", input_schema={"type": "object"})
    assert to_anthropic_tools([tool]) == [
        {"name": "find_stops", "description": "Find stops.", "input_schema": {"type": "object"}}
    ]


def test_server_params_from_repo_checkout() -> None:
    # In the repo, the server runs from src/ (the hidden-.pth workaround in CLAUDE.md).
    root = agent_module.repo_checkout()
    assert root is not None and (root / "pyproject.toml").exists()
    params = agent_module._server_params({"YYC_TRANSIT_NOW": "x"})
    assert params.env is not None
    assert params.env["PYTHONPATH"] == str(root / "src")
    assert params.env["YYC_TRANSIT_NOW"] == "x"
    assert params.args == ["-m", "yyc_transit.server"]


def test_server_params_from_installed_package(monkeypatch: pytest.MonkeyPatch) -> None:
    # Installed from PyPI there is no repo: run the installed server module as-is.
    monkeypatch.setattr(agent_module, "repo_checkout", lambda: None)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    params = agent_module._server_params(None)
    assert params.env is not None and "PYTHONPATH" not in params.env
    assert params.cwd is None
