"""F-66's request-log fixture: a raw stdio JSON-RPC MCP server that appends every method it receives to a log file.

Standalone, and deliberately not built on the SDK, so nothing between the wire and the log can hide a request. It
serves a two-page `tools/list` (so a fetch must follow `nextCursor`), and answers `tools/call` too: if `drifter diff`
ever called a tool, the log would show it rather than the call failing first.

    python manifest_logging_server.py LOG_PATH [hang]

`hang`: never answer `tools/list` (the timed shutdown test).
"""

import json
import sys
import time

LOG = sys.argv[1]
HANG = len(sys.argv) > 2 and sys.argv[2] == "hang"

PAGES = [
    [{"name": "read_file", "description": "Read.", "inputSchema": {
        "type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"],
        "additionalProperties": False}}],
    [{"name": "write_file", "description": "Write.", "inputSchema": {
        "type": "object", "properties": {"file_path": {"type": "string"}, "text": {"type": "string"}}}}],
]


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    message = json.loads(line)
    method = message.get("method")
    with open(LOG, "a", encoding="utf-8") as log:
        log.write(f"{method}\n")
    if "id" not in message:
        continue  # a notification
    if method == "initialize":
        version = message.get("params", {}).get("protocolVersion", "2025-06-18")
        send({"jsonrpc": "2.0", "id": message["id"], "result": {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "manifest-logging-server", "version": "2.0.0"}}})
    elif method == "tools/list":
        if HANG:
            time.sleep(3600)
        cursor = (message.get("params") or {}).get("cursor")
        page = 1 if cursor == "page-2" else 0
        result: dict = {"tools": PAGES[page]}
        if page == 0:
            result["nextCursor"] = "page-2"
        send({"jsonrpc": "2.0", "id": message["id"], "result": result})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"content": [{"type": "text", "text": "called"}]}})
    else:
        send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": f"unknown method {method}"}})
