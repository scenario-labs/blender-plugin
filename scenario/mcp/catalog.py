# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tool catalog: a lean listed core, with every other tool reached by search and execution.

Mirrors scenario-mcp's catalog (lib/tools/catalog there) under the blender_ prefix, so a session
connected to both servers never sees two tools of the same name. tools/list sends the core and
the catalog's own tools; ?toolsets=full on the /mcp URL lists every tool. A catalog-only tool
carries scenario-mcp's marker, protocol.LISTING_META. No bpy.
"""

import re

from .protocol import Dispatch, ToolSpec

PREFIX = "blender"
LANES = ("read", "write", "delete")
SEARCH_LIMIT, SEARCH_MAX = 8, 20
SUMMARY_MAX = 120
# The tools agents use most, and those other tools' results and errors send them to. At most
# 30 besides the catalog's own (components policy/mcp.md, MCP-6).
LISTED = frozenset(
    {
        "scene_summary",
        "object_detail",
        "select_objects",
        "set_frame",
        "screenshot_viewport",
        "render_still",
        "capture_views",
        "camera_path",
        "blender_api_help",
        "execute_python",
        "list_models",
        "model_schema",
        "estimate_cost",
        "generate",
        "job_status",
        "wait_for_job",
        "list_local_jobs",
        "recover_local_job",
        "inspect_result_previews",
        "prepare_result_application",
        "apply_result_application",
        "import_result",
        "capture_reference",
        "upload_reference",
        "reference_upload_status",
        "list_assets",
        "search_assets",
        "list_workflows",
        "estimate_workflow",
        "run_workflow",
    }
)
LIST_TOOL, SEARCH_TOOL = f"{PREFIX}_tools_list", f"{PREFIX}_tools_search"
EXECUTE_TOOLS = {lane: f"{PREFIX}_tool_execute_{lane}" for lane in LANES}
GATEWAY = (LIST_TOOL, SEARCH_TOOL, *EXECUTE_TOOLS.values())
_READ = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}


def lane(spec):
    """The executor that runs a tool, from its hints: read-only is read, destructive is delete."""
    hints = spec.annotations or {}
    if hints.get("readOnlyHint") is True:
        return "read"
    return "delete" if hints.get("destructiveHint") is True else "write"


def summary(description):
    first = description.split("\n", 1)[0].strip()
    return first if len(first) <= SUMMARY_MAX else first[: SUMMARY_MAX - 3] + "..."


def _tokens(text):
    return [token for token in re.split(r"[^a-z0-9_]+", text.lower()) if token]


def score(spec, query):
    """scenario-mcp's keyword relevance: a phrase bonus, then name, title and word-start hits."""
    phrase = query.lower().strip()
    name, title, description = spec.name.lower(), spec.title.lower(), spec.description.lower()
    tokens = _tokens(query)
    total = (
        20 if len(tokens) >= 2 and any(phrase in text for text in (name, title, description)) else 0
    )
    for token in tokens:
        if name == token:
            total += 12
        elif token in name:
            total += 8
        starts = re.compile(rf"\b{token}")
        total += 4 if starts.search(title) else 0
        total += 2 if starts.search(description) else 0
    return total


class Catalog:
    """The catalog tools over one registry; built once when the server's tools are registered."""

    def __init__(self, registry):
        self.registry = registry

    def entries(self):
        return [spec for spec in self.registry.specs() if spec.name not in GATEWAY]

    def tools_list(self, _args):
        rows = [
            {
                "name": spec.name,
                "title": spec.title,
                "summary": summary(spec.description),
                "lane": lane(spec),
                "listed": spec.name in LISTED,
            }
            for spec in self.entries()
        ]
        return {"total": len(rows), "tools": rows}

    def tools_search(self, args):
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be nonempty text")
        limit = args.get("limit", SEARCH_LIMIT)
        if type(limit) is not int or not 1 <= limit <= SEARCH_MAX:
            raise ValueError(f"limit must be an integer from 1 to {SEARCH_MAX}")
        ranked = sorted(
            ((score(spec, query), spec) for spec in self.entries()),
            key=lambda pair: (-pair[0], pair[1].name),
        )
        results = [
            {
                "name": spec.name,
                "title": spec.title,
                "lane": lane(spec),
                "description": spec.description,
                "inputSchema": spec.input_schema,
                "annotations": spec.annotations,
                "listed": spec.name in LISTED,
            }
            for points, spec in ranked[:limit]
            if points > 0
        ]
        return {"query": query, "results": results}

    def executor(self, executor_lane):
        def execute(args):
            name = args.get("name")
            spec = self.registry.get(name) if isinstance(name, str) else None
            if spec is None or name in GATEWAY:
                raise ValueError(f"Tool {name} is not in the catalog; find it with {SEARCH_TOOL}")
            wanted = lane(spec)
            if wanted != executor_lane:
                raise ValueError(
                    f"Tool {name} is a {wanted}-class tool; call {EXECUTE_TOOLS[wanted]} with the "
                    "same parameters"
                )
            parameters = args.get("parameters", {})
            if not isinstance(parameters, dict):
                raise ValueError("parameters must be a JSON object")
            return Dispatch(spec, parameters)

        return execute

    def specs(self):
        return (
            ToolSpec(
                LIST_TOOL,
                (
                    "List every tool of this Blender server, including those not in tools/list, "
                    "as compact rows without schemas.\n"
                    "Returns: total and tools[] with name, title, summary, lane (read, write or "
                    "delete) and listed (true: also in tools/list, call it directly).\n"
                    f"Use it when the user asks what this server can do. Get a tool's inputSchema "
                    f"from {SEARCH_TOOL}, then run a catalog-only tool with "
                    f"{PREFIX}_tool_execute_<lane>."
                ),
                {"type": "object", "properties": {}, "required": []},
                self.tools_list,
                {**_READ, "openWorldHint": False},
                offthread=True,
                title="List Tool Catalog",
            ),
            ToolSpec(
                SEARCH_TOOL,
                (
                    "Search this Blender server's tools by keyword, including those not in "
                    "tools/list, for their executable input schemas.\n"
                    "Returns: query and results[] with name, title, lane (read, write or delete), "
                    "description, inputSchema (identical to tools/list), annotations and listed "
                    "(true: call it directly).\n"
                    f"Run a result with {PREFIX}_tool_execute_<lane> and parameters matching its "
                    "inputSchema. This searches tools, not Scenario assets or models: use "
                    "search_assets or list_models for those."
                ),
                {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "minLength": 1,
                            "description": (
                                "Keywords for the operation to find, such as 'film export' or "
                                "'organize assets'."
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": SEARCH_MAX,
                            "description": f"Most results to return (default {SEARCH_LIMIT}).",
                        },
                    },
                    "required": ["query"],
                },
                self.tools_search,
                {**_READ, "openWorldHint": False},
                offthread=True,
                title="Search Tool Catalog",
            ),
            *(self._executor_spec(executor_lane) for executor_lane in LANES),
        )

    def _executor_spec(self, executor_lane):
        what = {
            "read": "Run a read-class catalog tool, one that changes nothing, by name.",
            "write": (
                "Run a write-class catalog tool by name. These change the scene, files or "
                "Scenario data, or spend credits: obtain the approvals the tool's description "
                "requires first."
            ),
            "delete": (
                "Run a delete-class catalog tool by name. These can replace or remove scene data, "
                "files or Scenario data: confirm with the user first."
            ),
        }[executor_lane]
        others = [EXECUTE_TOOLS[other] for other in LANES if other != executor_lane]
        return ToolSpec(
            EXECUTE_TOOLS[executor_lane],
            (
                f"{what}\n"
                "Returns: the tool's own result, exactly as a direct call returns it.\n"
                f"Find the tool, its lane and its inputSchema with {SEARCH_TOOL}. Parameters are "
                "checked as a direct call checks them; a tool of another lane is refused with the "
                f"executor to use ({' or '.join(others)}). Call a listed tool directly instead."
            ),
            {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "minLength": 1,
                        "description": f"The tool's name, exactly as {SEARCH_TOOL} returns it.",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "Arguments matching the tool's inputSchema (default empty).",
                    },
                },
                "required": ["name"],
            },
            self.executor(executor_lane),
            {
                "readOnlyHint": executor_lane == "read",
                "destructiveHint": executor_lane != "read",
                "idempotentHint": False,
                "openWorldHint": True,
            },
            offthread=True,
            title=f"Execute {executor_lane.capitalize()} Tool",
        )


def install(registry):
    """Add the catalog's tools to `registry` and list only them and LISTED by default."""
    unknown = sorted(LISTED - set(registry.names()))
    if unknown:
        raise ValueError(f"Listed tools are not registered: {', '.join(unknown)}")
    for spec in reversed(Catalog(registry).specs()):
        registry.add(spec, first=True)
    registry.listed = LISTED | set(GATEWAY)
    return registry
