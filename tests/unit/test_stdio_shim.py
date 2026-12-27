# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading

import pytest

SHIM = pathlib.Path(__file__).resolve().parents[2] / "scenario" / "mcp" / "stdio_shim.py"


class _Stub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") is not None:
            self.send_response(400)
            self.end_headers()
            return
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": body.get("id"), "result": {"echo": body.get("method")}}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


# An existing client configuration may still pass --token; the shim ignores it.
@pytest.mark.parametrize("extra", [[], ["--token", "from-an-older-setup"]])
def test_shim_round_trips_requests_and_skips_notifications(extra):
    server = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/mcp"
    try:
        proc = subprocess.run(
            [sys.executable, str(SHIM), "--url", url, *extra],
            input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n',
            capture_output=True,
            text=True,
            timeout=20,
        )
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        assert [message["id"] for message in lines] == [1, 2]
        assert lines[1]["result"] == {"echo": "tools/list"}
        assert proc.returncode == 0
    finally:
        server.shutdown()


def test_shim_reaches_blender_directly_when_a_proxy_is_configured():
    proxied = []

    class Proxy(_Stub):
        def do_POST(self):
            proxied.append(self.path)
            self.send_error(502)

    servers = [http.server.HTTPServer(("127.0.0.1", 0), handler) for handler in (_Stub, Proxy)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    blender, proxy = servers
    # Python also reads the system's proxy settings on macOS and Windows.
    env = {name: value for name, value in os.environ.items() if not name.lower().endswith("_proxy")}
    env["http_proxy"] = f"http://127.0.0.1:{proxy.server_port}"
    try:
        proc = subprocess.run(
            [sys.executable, str(SHIM), "--url", f"http://127.0.0.1:{blender.server_port}/mcp"],
            input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
            capture_output=True,
            text=True,
            timeout=20,
            env=env,
        )
        assert proxied == []
        assert json.loads(proc.stdout)["result"] == {"echo": "ping"}
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
