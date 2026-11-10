"""Smoke test: the MCP server registers the expected tools with descriptions."""

from yyc_transit.server import mcp

EXPECTED_TOOLS = {
    "find_stops",
    "next_arrivals",
    "route_alerts",
    "vehicles_on_route",
    "route_reliability",
    "compare_routes",
}


async def test_tools_registered_with_descriptions() -> None:
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS
    for tool in tools:
        assert tool.description and len(tool.description) > 20, tool.name


def test_server_reports_package_version() -> None:
    # Clients and registries show this; it used to be empty.
    from importlib.metadata import version

    assert mcp.version == version("yyc-transit-mcp")
    assert mcp.title == "Calgary Transit"
