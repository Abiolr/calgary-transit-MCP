"""Minimal agent: Claude + the yyc-transit MCP server.

Week 3. Plan:
1. Start the MCP server as a subprocess over stdio using the MCP client
   (mcp.ClientSession + mcp.client.stdio.stdio_client).
2. list_tools() -> convert to Anthropic tool definitions.
3. Loop: messages.create -> if tool_use, call_tool via MCP -> append tool_result -> repeat.
4. Record every tool call (name, args, latency) so the eval harness can score it.

Write the loop yourself before reaching for helpers: understanding it is the point.
"""

import sys


def main() -> None:
    question = " ".join(sys.argv[1:]) or "When's the next bus at City Hall?"
    print(f"TODO (week 3): answer {question!r} using the MCP tools")


if __name__ == "__main__":
    main()
