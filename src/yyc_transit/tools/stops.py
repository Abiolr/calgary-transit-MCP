import re

from mcp.server.mcpserver.exceptions import ToolError
from psycopg import Connection

from yyc_transit.db import queries
from yyc_transit.models import Stop, StopsResult
from yyc_transit.tools.meta import static_meta
from yyc_transit.tools.routes import resolve_route, route_label

MAX_LIMIT = 25

# How people write it -> how Calgary stop names write it ("SB Centre ST N @ 16 AV N").
_ABBREVIATIONS = {
    "street": "st",
    "avenue": "av",
    "ave": "av",
    "trail": "tr",
    "drive": "dr",
    "road": "rd",
    "boulevard": "bv",
    "blvd": "bv",
    "crescent": "cr",
    "gate": "ga",
    "way": "wy",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
    "northwest": "nw",
    "northeast": "ne",
    "southwest": "sw",
    "southeast": "se",
    "ctrain": "lrt",
    "train": "lrt",
}
_ABBREVIATED = set(_ABBREVIATIONS.values()) | {"av", "st", "lrt"}
_SKIP = {"and", "at", "the", "of"}
_OPTIONAL = {"station", "stn", "lrt"}
_ORDINAL = re.compile(r"^(\d+)(st|nd|rd|th)$")
_STOP_CODE = re.compile(r"^#?(\d{4,6})$")


def _tokens(query: str) -> list[tuple[str, str]]:
    """(token, regex) pairs. Numbers and abbreviations must match whole words ("16" never
    matches "116" or "160", "st" never matches "Station"); other words only need to start
    a word ("cent" matches "Centre"). Tokens are alphanumeric only, so nothing user-typed
    reaches regex syntax.
    """
    pairs = []
    for raw in re.findall(r"[a-z0-9]+", query.casefold()):
        token = _ORDINAL.sub(r"\1", raw)
        token = _ABBREVIATIONS.get(token, token)
        if token in _SKIP:
            continue
        whole_word = token.isdigit() or token in _ABBREVIATED
        pairs.append((token, rf"\m{token}\M" if whole_word else rf"\m{token}"))
    return pairs


def stop_name_patterns(query: str) -> list[str]:
    """Postgres regexes that must ALL match a stop name.

    "station"/"LRT" don't filter: CTrain platforms are often named without them
    ("WB City Hall/Bow Valley College"). They still count for ranking.
    """
    return [regex for token, regex in _tokens(query) if token not in _OPTIONAL]


def asks_for_station(query: str) -> bool:
    """True if the query names a station ("station", "LRT", "CTrain", "train")."""
    return any(token in _OPTIONAL for token, _ in _tokens(query))


def ranking_pattern(query: str) -> str:
    """One regex matching all query words (optional ones too) in the query's order."""
    return ".*".join(regex for _, regex in _tokens(query))


def _routes_by_stop(conn: Connection, stop_ids: list[str]) -> dict[str, list[str]]:
    routes: dict[str, list[str]] = {s: [] for s in stop_ids}
    rows = conn.execute(queries.ROUTES_AT_STOPS, {"stop_ids": stop_ids})
    for stop_id, short_name, long_name, route_type in rows:
        routes[stop_id].append(route_label(short_name, long_name, route_type))
    # Numeric routes in number order, then MAX lines etc.
    return {
        s: sorted(names, key=lambda n: (not n.isdigit(), int(n) if n.isdigit() else 0, n))
        for s, names in routes.items()
    }


def find_stops(
    conn: Connection,
    *,
    lat: float | None = None,
    lon: float | None = None,
    name: str | None = None,
    radius_m: int = 500,
    route: str | None = None,
    limit: int = 10,
) -> StopsResult:
    """Stops near (lat, lon) within radius_m and/or matching a name or stop code.

    route keeps only stops that route serves: big stations have more bays than fit in one
    page of results (Brentwood has 23), so the bay a route uses can otherwise be cut off.
    """
    limit = max(1, min(limit, MAX_LIMIT))
    has_point = lat is not None and lon is not None
    if not has_point and not name:
        raise ToolError("Give a stop name or lat and lon.")
    route_id = resolve_route(conn, route).route_id if route else None

    rows: list[tuple] = []
    code = _STOP_CODE.match(name.strip()) if name else None
    if code:
        rows = conn.execute(
            queries.FIND_STOP_BY_CODE, {"code": code.group(1), "limit": limit}
        ).fetchall()
    if not rows:
        patterns = stop_name_patterns(name) if name else None
        if has_point:
            rows = conn.execute(
                queries.FIND_STOPS_NEAR,
                {
                    "lat": lat,
                    "lon": lon,
                    "radius_m": min(max(radius_m, 1), 5000),
                    "patterns": patterns or None,
                    "route_id": route_id,
                    "limit": limit,
                },
            ).fetchall()
        elif patterns:
            rows = conn.execute(
                queries.FIND_STOPS_BY_NAME,
                {
                    "patterns": patterns,
                    "ordered": ranking_pattern(name or ""),
                    "prefer_rail": asks_for_station(name or ""),
                    "route_id": route_id,
                    "limit": limit,
                },
            ).fetchall()

    routes = _routes_by_stop(conn, [r[0] for r in rows])
    stops = [
        Stop(
            stop_id=r[0],
            stop_code=r[1],
            name=r[2],
            lat=round(r[3], 5),
            lon=round(r[4], 5),
            distance_m=r[5],
            routes=routes[r[0]],
        )
        for r in rows
    ]
    return StopsResult(stops=stops, meta=static_meta(conn))
