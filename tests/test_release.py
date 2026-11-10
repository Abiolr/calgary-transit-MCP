"""Release metadata stays consistent: pyproject, server.json (MCP Registry) and README."""

import json
import re
import tomllib
from importlib.resources import files
from pathlib import Path

ROOT = Path(__file__).parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
SERVER = json.loads((ROOT / "server.json").read_text())


def test_server_json_matches_pyproject() -> None:
    [package] = SERVER["packages"]
    assert package["registryType"] == "pypi"
    assert package["identifier"] == PROJECT["name"]
    assert SERVER["version"] == package["version"] == PROJECT["version"]


def test_server_json_within_registry_limits() -> None:
    assert len(SERVER["description"]) <= 100
    assert len(SERVER.get("title", "")) <= 100
    assert re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+", SERVER["name"])


def test_readme_carries_registry_ownership_marker() -> None:
    # The registry proves PyPI ownership by finding "mcp-name: <name>" in the package README.
    readme = (ROOT / PROJECT["readme"]).read_text()
    pattern = re.escape(f"mcp-name: {SERVER['name']}") + r"(?=\s|-->|<|$)"
    assert re.search(pattern, readme)


def test_migrations_ship_inside_the_package() -> None:
    # pip users run yyc-transit-migrate, so the migrations must be package data.
    versions = files("yyc_transit") / "migrations" / "versions"
    names = {p.name for p in versions.iterdir()}
    assert "0001_enable_postgis.py" in names
    assert (files("yyc_transit") / "migrations" / "env.py").is_file()
