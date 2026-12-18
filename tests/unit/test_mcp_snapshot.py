# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""The local MCP server's tools, committed as tests/mcp/tools.json for the shared MCP rules.

The snapshot is the server's own wire format, {"instructions", "tools"}: the initialize result's
instructions, then every tool as tools/list sends it, the default listing first and the
catalog-only tools after it with their marker. CI checks it with components' mcp-check
(policy/mcp.md there, MCP-7), and the Blender contract test checks that the installed server
sends the same tools. Refresh it with `make mcp-docs`.
"""

import importlib.util
import json
import os
from pathlib import Path

from scenario.mcp import catalog, protocol

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests/mcp/tools.json"
SPEC = importlib.util.spec_from_file_location("mcp_tool_sizes", ROOT / "tools/mcp_tool_sizes.py")
sizer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sizer)


def served():
    """The snapshot of the server built from the tool sources, without Blender."""
    modules = (protocol, catalog)
    _, registry = sizer.server(modules=modules)
    started = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    instructions = protocol.handle_message(started, registry, {})["result"]["instructions"]
    listed = sizer.listing(modules=modules)
    shown = {tool["name"] for tool in listed}
    rest = [tool for tool in sizer.listing(full=True, modules=modules) if tool["name"] not in shown]
    return {"instructions": instructions, "tools": listed + rest}


def render(snapshot):
    return json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"


def test_committed_snapshot_matches_the_served_tools():
    expected = render(served())
    if os.environ.get("MCP_SNAPSHOT_WRITE") == "1":
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(expected, encoding="utf-8")
    assert SNAPSHOT.read_text(encoding="utf-8") == expected, (
        "tests/mcp/tools.json differs from the tools the local MCP server sends; run "
        "make mcp-docs and commit the result."
    )


def test_snapshot_lists_the_default_listing_first_then_the_catalog_only_tools():
    modules = (protocol, catalog)
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    hidden = [tool for tool in snapshot["tools"] if "_meta" in tool]
    listed = snapshot["tools"][: len(snapshot["tools"]) - len(hidden)]
    # Each listing is compared on its own, so neither can make up for the other.
    assert listed == sizer.listing(modules=modules)
    every = sizer.listing(full=True, modules=modules)
    assert len(every) == len(snapshot["tools"])
    assert {tool["name"]: tool for tool in every} == {
        tool["name"]: tool for tool in snapshot["tools"]
    }
    assert all(tool["_meta"] == protocol.LISTING_META for tool in hidden)
