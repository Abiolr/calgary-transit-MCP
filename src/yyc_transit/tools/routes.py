"""Turn what a user calls a route ("the 3", "MAX Teal", "Red Line") into a static route."""

import re
from typing import NamedTuple

from mcp.server.mcpserver.exceptions import ToolError
from psycopg import Connection

from yyc_transit.db import queries


class RouteRef(NamedTuple):
    route_id: str
    short_name: str
    long_name: str


_FILLER = re.compile(r"\b(route|the|bus|number|no\.?)\b|#", re.IGNORECASE)
_LABEL_CODE = re.compile(r"\(([^()]+)\)\s*$")  # "Red Line (201)" -> "201"
LRT_ROUTE_TYPE = 0


def route_label(short_name: str, long_name: str | None, route_type: int | None) -> str:
    """How tools show a route: "Red Line (201)", "MAX Teal (MT)", or just "3".

    Riders and the model know CTrain and MAX lines by name; the codes 201/202/MT mean
    nothing to them. Numbered buses stay numbers: their long names ("Sandstone/Elbow Drive")
    aren't what anyone says. The code stays in brackets so it can be passed back to a tool.
    """
    if short_name.isdigit() and route_type != LRT_ROUTE_TYPE:
        return short_name
    name = (long_name or "").strip()
    if " - " in name:  # "Red Line - Somerset - Bridlewood/Tuscany CTrain"
        name = name.split(" - ", 1)[0]
    elif name.startswith("MAX "):  # "MAX Teal Westbrook/Douglas Glen"
        name = " ".join(name.split()[:2])
    return f"{name} ({short_name})" if name else short_name


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _FILLER.sub(" ", text)).strip().casefold()


def match_route(text: str, routes: list[RouteRef]) -> RouteRef:
    """Exact short name, then the static route_id prefix ("306"), then whole words of the
    long name ("teal", "red line"). Raises ToolError (shown to the model) if unknown or
    ambiguous, so it can ask the user or retry.
    """
    code = _LABEL_CODE.search(text)
    query = _clean(code.group(1) if code else text)
    if not query:
        raise ToolError(f"No route matches {text!r}. Use a route number like '3' or a name.")
    for key in (
        lambda r: r.short_name.casefold(),
        lambda r: r.route_id.split("-", 1)[0].casefold(),
    ):
        exact = [r for r in routes if key(r) == query]
        if len(exact) == 1:
            return exact[0]
    words = re.compile(r"\b" + re.escape(query) + r"\b", re.IGNORECASE)
    found = [r for r in routes if words.search(r.long_name)]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ToolError(
            f"No route matches {text!r}. Use a route number like '3' or a name like 'MAX Teal'."
        )
    options = ", ".join(f"{r.short_name} ({r.long_name})" for r in found[:5])
    raise ToolError(f"{text!r} matches several routes: {options}. Which one?")


def resolve_route(conn: Connection, text: str) -> RouteRef:
    rows = conn.execute(queries.ALL_ROUTES).fetchall()
    return match_route(text, [RouteRef(r[0], r[1] or r[0], r[2] or "") for r in rows])


def resolve_stop(conn: Connection, stop: str) -> tuple[str, str]:
    """Accept a stop_id or the stop code posted at the stop; returns (stop_id, name)."""
    row = conn.execute(queries.STOP_BY_ID_OR_CODE, {"stop": stop.strip().lstrip("#")}).fetchone()
    if row is None:
        raise ToolError(f"Unknown stop {stop!r}. Use find_stops first to get a stop_id.")
    return row[0], row[1]
