# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Budget the context that local MCP tool definitions cost every agent session.

A client loads every tools/list entry (name, title, description, input schema
and annotations) before its first call, and keeps it for the whole session. The
default listing sends the listed core and the catalog's own tools; the full
catalog is what ?toolsets=full lists and blender_tools_search returns from.
These budgets sit just above the measured sizes, so growth is a reviewed
decision rather than drift.

Sizes are characters of each entry serialized as the server sends it
(json.dumps with default separators), rebuilt from source by
tools/mcp_tool_sizes.py without importing Blender, which also reports the size
change on each pull request.

To change a budget deliberately, update TOTAL_BUDGET or TOOL_BUDGETS below in
the PR that grows or trims the definitions, and state the old and new sizes in
the PR description. Prefer moving edge-case detail out of a description into
the tool's result or the reference docs.
"""

import importlib.util
import json
import math
from pathlib import Path

import pytest

from scenario.mcp import catalog

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("mcp_tool_sizes", ROOT / "tools/mcp_tool_sizes.py")
sizer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sizer)

# Measured for the default listing of 30 core and 5 catalog tools: 56,834 characters, about
# 14,209 tokens at four characters per token.
TOTAL_BUDGET = 57_000
# Measured for all 93 tools, catalog-only ones included: 139,507 characters.
CATALOG_BUDGET = 139_600
# A budget that the total undercuts by more than this fraction is lowered, so a
# trim is not silently spent by a later addition.
TOTAL_SLACK = 0.03
# Any tool not listed in TOOL_BUDGETS.
DEFAULT_TOOL_BUDGET = 2_500
TOOL_BUDGETS = {
    "prepare_result_application": 5_900,
    "render_form": 4_200,
    "inspect_result_previews": 3_000,
    "decide_workflow_step": 2_900,
    "list_models": 2_900,
    "estimate_cost": 2_700,
    "prepare_asset_organization": 2_700,
    "workflow_job_steps": 2_600,
    "recover_local_job": 2_600,
    "apply_result_application": 2_600,
}
HOW_TO_UPDATE = (
    "Local MCP tool definitions are loaded into every agent session. Shorten the "
    "description (move edge cases into the result or docs/MCP.md), or, if the growth "
    "is deliberate, raise the budget in tests/unit/test_mcp_context_budget.py in the "
    "same PR and state the old and new sizes in the PR description."
)


def sizes(full=True):
    """Each tools/list entry's size: every tool, or with full=False the default listing."""
    return {item["name"]: len(json.dumps(item)) for item in sizer.listing(full=full)}


def _table(measured, limit=12):
    rows = sorted(measured.items(), key=lambda item: -item[1])[:limit]
    return "\n".join(
        f"  {name}: {size} (budget {TOOL_BUDGETS.get(name, DEFAULT_TOOL_BUDGET)})"
        for name, size in rows
    )


@pytest.mark.parametrize(
    ("full", "name", "budget"),
    [(False, "TOTAL_BUDGET", TOTAL_BUDGET), (True, "CATALOG_BUDGET", CATALOG_BUDGET)],
)
def test_total_tool_definitions_stay_within_budget(full, name, budget):
    measured = sizes(full)
    total = sum(measured.values())
    assert total <= budget, (
        f"Tool definitions total {total} characters (about {math.ceil(total / 4)} tokens) "
        f"for {len(measured)} tools, over {name} of {budget}. {HOW_TO_UPDATE}\n"
        f"Largest tools:\n{_table(measured)}"
    )
    floor = math.floor(budget * (1 - TOTAL_SLACK))
    assert total >= floor, (
        f"Tool definitions total {total} characters, more than {TOTAL_SLACK:.0%} under "
        f"{name} of {budget}. Lower {name} in "
        "tests/unit/test_mcp_context_budget.py to just above the new total, so the "
        "saving is kept."
    )


def test_each_tool_definition_stays_within_its_budget():
    measured = sizes()
    over = {
        name: size
        for name, size in measured.items()
        if size > TOOL_BUDGETS.get(name, DEFAULT_TOOL_BUDGET)
    }
    assert not over, (
        "Over their tool budget: "
        + ", ".join(
            f"{name} {size} > {TOOL_BUDGETS.get(name, DEFAULT_TOOL_BUDGET)}"
            for name, size in sorted(over.items())
        )
        + f". {HOW_TO_UPDATE}"
    )


def test_listed_budgets_name_registered_tools_above_the_default():
    measured = sizes()
    unknown = sorted(set(TOOL_BUDGETS) - set(measured))
    assert not unknown, f"TOOL_BUDGETS names unregistered tools: {', '.join(unknown)}"
    redundant = sorted(name for name in TOOL_BUDGETS if measured[name] <= DEFAULT_TOOL_BUDGET)
    assert not redundant, (
        f"Now within DEFAULT_TOOL_BUDGET; remove from TOOL_BUDGETS: {', '.join(redundant)}"
    )


def test_measurement_matches_the_server_payload_shape():
    payload = sizer.listing(full=True)
    names = [item["name"] for item in payload]
    assert len(names) == len(set(names))
    # The catalog's tools come first, then Blender tools before Scenario tools.
    assert names[:6] == [*catalog.GATEWAY, "scene_summary"]
    assert [item["name"] for item in sizer.listing()] == [
        name for name in names if name in catalog.GATEWAY or name in catalog.LISTED
    ]
    for item in payload:
        assert set(item) <= {"name", "title", "description", "inputSchema", "annotations", "_meta"}
        assert item["inputSchema"]["type"] == "object"
