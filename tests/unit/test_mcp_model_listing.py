# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the actual MCP list_models handler without importing Blender."""

import ast
from pathlib import Path
from types import SimpleNamespace

from scenario.core.api import catalog
from scenario.core.ui import capability_status

SOURCE = Path(__file__).resolve().parents[2] / "scenario/mcp/tools_scenario.py"


def list_models(records, *, form_task, recommended):
    """The handler, beside an Edit 3D form that shows `form_task`."""
    node = next(
        item
        for item in ast.parse(SOURCE.read_text()).body
        if isinstance(item, ast.FunctionDef) and item.name == "list_models"
    )
    ranking = {"recommended": recommended}
    state = SimpleNamespace(
        records={record.id: record for record in records},
        lane_models={"edit3d": catalog.edit3d_models(form_task, records, **ranking)},
    )
    namespace = {
        "_catalog_ready": lambda: None,
        "LANES": catalog.GENERATION_LANES,
        "SOURCES": ("catalog", "trained", "all"),
        "trained_models": SimpleNamespace(LANES=("image", "render_image")),
        "runtime": SimpleNamespace(state=state),
        "generation": SimpleNamespace(lane_ranking=lambda: ranking),
        "models_for_lane": catalog.models_for_lane,
        "panorama_contract": None,
        "capability_status": capability_status,
    }
    exec(compile(ast.Module([node], []), str(SOURCE), "exec"), namespace)
    return namespace["list_models"]


def record(model_id, name, capability="3d23d"):
    return catalog.ModelRecord(id=model_id, name=name, capabilities=(capability,))


def test_edit3d_lists_every_task_whatever_the_form_shows():
    records = [
        record("model_meshy-7-retexture", "Retexture"),
        record("model_meshy-rigging", "Rigging"),
        record("model_tripo-retopology-v3", "Retopology"),
        record("model_text", "Text to image", "txt2img"),
    ]
    listing = list_models(
        records,
        form_task="RETEXTURE",
        recommended={"edit3d": ["model_tripo-retopology-v3"]},
    )

    assert [row["id"] for row in listing({"lane": "edit3d"})["models"]] == [
        "model_tripo-retopology-v3",
        "model_meshy-7-retexture",
        "model_meshy-rigging",
    ]
    assert [row["id"] for row in listing({"lane": "edit3d", "query": "rigging"})["models"]] == [
        "model_meshy-rigging"
    ]
