# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tool catalog: a lean default listing, search, and execution exactly like a direct call."""

import http.client
import http.server
import importlib.util
import json
import re
import threading
from pathlib import Path

import pytest

from scenario.mcp import catalog, protocol, server, stdio_shim

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("mcp_tool_sizes", ROOT / "tools/mcp_tool_sizes.py")
sizer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sizer)
# components policy/mcp.md, MCP-5 and MCP-6.
CUT, MAX_LISTED = 2048, 30
READ = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False}
DELETE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False}


def request(method, params=None):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}


def call(registry, name, arguments, executor=None):
    message = request("tools/call", {"name": name, "arguments": arguments})
    return protocol.handle_message(message, registry, {}, executor=executor)["result"]


def text(result):
    return result["content"][0]["text"]


def served():
    """The real tool definitions, rebuilt from source, with the catalog installed."""
    return sizer.server(modules=(protocol, catalog))[1]


@pytest.fixture
def small():
    """One listed tool and one catalog-only tool per lane, recording what each handler ran."""
    ran = []

    def handler(name):
        def run(arguments):
            ran.append((name, arguments))
            return {"ran": name, "arguments": arguments}

        return run

    registry = protocol.Registry()
    for name, hints in (
        ("scene_summary", READ),
        ("look", READ),
        ("change", WRITE),
        ("remove", DELETE),
    ):
        schema = {
            "type": "object",
            "properties": {"target": {"type": "string", "description": "What to act on."}},
            "required": ["target"] if name != "scene_summary" else [],
        }
        registry.add(
            protocol.ToolSpec(
                name,
                f"{name.capitalize()} something.\nReturns: what ran.",
                schema,
                handler(name),
                {**hints, "openWorldHint": False},
                title=name.capitalize(),
            )
        )
    for spec in reversed(catalog.Catalog(registry).specs()):
        registry.add(spec, first=True)
    registry.listed = {"scene_summary", *catalog.GATEWAY}
    registry.ran = ran
    return registry


def test_the_default_listing_is_a_lean_core_and_full_lists_every_tool():
    registry = served()
    listed = protocol.handle_message(request("tools/list"), registry, {})["result"]["tools"]
    every = protocol.handle_message(request("tools/list"), registry, {}, full=True)
    every = every["result"]["tools"]
    names = [tool["name"] for tool in listed]
    assert names[: len(catalog.GATEWAY)] == list(catalog.GATEWAY)
    assert len(names) - len(catalog.GATEWAY) == len(catalog.LISTED) <= MAX_LISTED
    assert set(names) == catalog.LISTED | set(catalog.GATEWAY)
    assert not any("_meta" in tool for tool in listed)
    hidden = [tool for tool in every if tool["name"] not in names]
    assert hidden and all(tool["_meta"] == protocol.LISTING_META for tool in hidden)
    assert [tool for tool in every if tool["name"] in names] == listed


def test_instructions_name_the_catalog_and_fit_the_cut():
    assert len(protocol.INSTRUCTIONS) <= CUT
    for name in catalog.GATEWAY:
        assert name in protocol.INSTRUCTIONS, name
    assert "?toolsets=full" in protocol.INSTRUCTIONS


def test_listed_descriptions_say_when_a_tool_they_name_is_in_the_catalog():
    registry = served()
    hidden = [name for name in registry.names() if not registry.is_listed(name)]
    for spec in registry.specs():
        if not registry.is_listed(spec.name):
            continue
        properties = spec.input_schema["properties"].values()
        shown = "\n".join([spec.description, *(p.get("description", "") for p in properties)])
        for name in hidden:
            for mention in re.finditer(rf"\b{name}\b", shown):
                after = shown[mention.end() : mention.end() + 10]
                assert after == " (catalog)", (spec.name, name)


def test_install_refuses_a_listed_name_that_is_not_registered():
    with pytest.raises(ValueError, match="not registered"):
        catalog.install(protocol.Registry())


def test_list_returns_every_tool_but_the_catalogs_own_with_its_lane():
    registry = served()
    result = json.loads(text(call(registry, catalog.LIST_TOOL, {})))
    rows = {row["name"]: row for row in result["tools"]}
    assert result["total"] == len(rows) == len(registry.names()) - len(catalog.GATEWAY)
    assert not set(rows) & set(catalog.GATEWAY)
    assert rows["scene_summary"] == {
        "name": "scene_summary",
        "title": "Summarize the Scene",
        "summary": catalog.summary(registry.get("scene_summary").description),
        "lane": "read",
        "listed": True,
    }
    assert rows["apply_asset_organization"]["lane"] == "delete"
    assert rows["build_film_shot"]["lane"] == "write"
    assert rows["list_collections"]["listed"] is False
    assert all(len(row["summary"]) <= catalog.SUMMARY_MAX for row in rows.values())


def test_search_returns_the_schema_tools_list_would_send():
    registry = served()
    result = json.loads(text(call(registry, catalog.SEARCH_TOOL, {"query": "film export"})))
    assert result["query"] == "film export"
    assert 0 < len(result["results"]) <= catalog.SEARCH_LIMIT
    first = result["results"][0]
    assert "film" in first["name"] and "export" in first["name"]
    full = protocol.handle_message(request("tools/list"), registry, {}, full=True)
    wire = {tool["name"]: tool for tool in full["result"]["tools"]}[first["name"]]
    assert first["inputSchema"] == wire["inputSchema"]
    assert first["annotations"] == wire["annotations"]
    assert first["lane"] == catalog.lane(registry.get(first["name"]))
    nothing = json.loads(text(call(registry, catalog.SEARCH_TOOL, {"query": "zzzz"})))
    assert nothing["results"] == []


def test_search_finds_every_catalog_tool_by_its_name():
    registry = served()
    catalog_tool = catalog.Catalog(registry)
    for spec in catalog_tool.entries():
        found = catalog_tool.tools_search({"query": spec.name})["results"]
        assert spec.name in [result["name"] for result in found], spec.name


@pytest.mark.parametrize(
    ("arguments", "message"),
    [({"query": " "}, "nonempty"), ({"query": "film", "limit": 21}, "limit")],
)
def test_search_refuses_an_empty_query_or_a_limit_out_of_range(arguments, message):
    result = call(served(), catalog.SEARCH_TOOL, arguments)
    assert result["isError"] is True and message in text(result)


def test_ranking_prefers_names_then_titles_then_descriptions():
    registry = served()
    ranked = sorted(registry.specs(), key=lambda spec: -catalog.score(spec, "list models"))
    assert ranked[0].name == "list_models"
    assert catalog.score(registry.get("scene_summary"), "zzzz") == 0


@pytest.mark.parametrize(
    ("name", "lane"), [("look", "read"), ("change", "write"), ("remove", "delete")]
)
def test_each_lane_runs_its_tools_on_the_main_thread_like_a_direct_call(small, name, lane):
    main = []

    def executor(handler, arguments):
        main.append(handler)
        return handler(arguments)

    routed = call(
        small,
        catalog.EXECUTE_TOOLS[lane],
        {"name": name, "parameters": {"target": "cube", "ignored": None}},
        executor,
    )
    direct = call(small, name, {"target": "cube", "ignored": None}, executor)
    assert routed == direct
    assert small.ran == [(name, {"target": "cube"})] * 2
    assert len(main) == 2  # The executor itself runs off the main thread.


def test_a_tool_sent_to_another_lane_is_refused_with_the_right_executor(small):
    result = call(small, catalog.EXECUTE_TOOLS["read"], {"name": "remove", "parameters": {}})
    assert result["isError"] is True
    assert "delete-class" in text(result) and catalog.EXECUTE_TOOLS["delete"] in text(result)
    assert small.ran == []


@pytest.mark.parametrize("name", ["missing", catalog.SEARCH_TOOL, catalog.EXECUTE_TOOLS["read"]])
def test_unknown_names_and_the_catalogs_own_tools_are_not_executed(small, name):
    result = call(small, catalog.EXECUTE_TOOLS["read"], {"name": name})
    assert result["isError"] is True and "not in the catalog" in text(result)


def test_routed_arguments_get_the_direct_calls_checks(small):
    routed = call(small, catalog.EXECUTE_TOOLS["write"], {"name": "change", "parameters": {}})
    direct = call(small, "change", {})
    assert routed == direct
    assert routed["isError"] is True and "Missing required argument: target" in text(routed)
    bad = call(small, catalog.EXECUTE_TOOLS["write"], {"name": "change", "parameters": []})
    assert "parameters must be a JSON object" in text(bad)
    assert small.ran == []


def test_every_catalog_only_tool_has_a_listed_executor_and_python_keeps_its_lane():
    registry = served()
    for spec in registry.specs():
        assert registry.is_listed(catalog.EXECUTE_TOOLS[catalog.lane(spec)])
    assert catalog.lane(registry.get("execute_python")) == "delete"


@pytest.fixture
def live(small):
    """The small registry behind a started server and a pump draining its main-thread queue."""
    mcp = server.McpServer("127.0.0.1", 0, small, {"name": "fixture"}, timeout=5)
    stop = threading.Event()

    def pump():
        while not stop.is_set():
            mcp.process_pending()
            stop.wait(0.005)

    mcp.start()
    thread = threading.Thread(target=pump, daemon=True)
    thread.start()
    try:
        yield mcp
    finally:
        stop.set()
        thread.join(2)
        mcp.stop()


def post(mcp, path, body):
    raw = json.dumps(body).encode()
    connection = http.client.HTTPConnection("127.0.0.1", mcp.port, timeout=5)
    try:
        connection.request("POST", path, raw, {"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"null")
    finally:
        connection.close()


@pytest.mark.parametrize(
    ("path", "listed"),
    [
        ("/mcp", 6),
        ("/mcp?toolsets=core", 6),
        ("/mcp/?toolsets=full", 9),
        ("/mcp?toolsets=full&other=1", 9),
    ],
)
def test_toolsets_on_the_mcp_url_choose_the_listing(live, path, listed):
    status, body = post(live, path, request("tools/list"))
    assert status == 200 and len(body["result"]["tools"]) == listed
    status, batch = post(live, path, [request("tools/list")])
    assert status == 200 and len(batch[0]["result"]["tools"]) == listed


@pytest.mark.parametrize(
    "query", ["toolsets=all", "toolsets=", "toolsets=full&toolsets=core", "toolsets"]
)
def test_an_invalid_toolsets_value_is_refused_before_any_message(live, query):
    status, body = post(live, f"/mcp?{query}", request("tools/call", {"name": "look"}))
    assert status == 400
    assert (
        body["error"]["code"] == protocol.INVALID_PARAMS and "toolsets" in body["error"]["message"]
    )
    assert live.registry.ran == []


@pytest.mark.parametrize("query", ["", "toolsets=full"])
def test_toolsets_parsing(query):
    assert server.toolsets(query) == (query.split("=")[1] if query else "core")


def test_the_stdio_shim_keeps_the_toolsets_query_of_its_url():
    paths = []

    class Recorder(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            paths.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            payload = b'{"jsonrpc": "2.0", "id": 1, "result": {}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Recorder)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{httpd.server_port}/mcp?toolsets=full"
        assert stdio_shim.forward(url, request("tools/list")) == {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {},
        }
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert paths == ["/mcp?toolsets=full"]
