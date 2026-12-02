"""A stand-in for the `claude` CLI, for F-57's end-to-end test.

Parses its argv the way the real CLI's documented flags define it (the flag set is pinned separately, in
tests/cli/test_agent_adapters.py), refuses anything else, then acts as the scripted agent against the one HTTP MCP
server named in `--mcp-config`. Its tool calls come from the FAKE_CLAUDE_SPECS environment variable (a JSON list of
scripted_agent.py specs). It writes the argv it received and its working directory to FAKE_CLAUDE_ARGV_LOG, if set,
so the test can read what Drifter actually ran and where.
"""

import json
import os
import runpy
import sys
from pathlib import Path

argv = sys.argv[1:]
log = os.environ.get("FAKE_CLAUDE_ARGV_LOG")
if log:
    Path(log).write_text(json.dumps({"argv": argv, "cwd": os.getcwd()}), encoding="utf-8")

assert argv[0] == "-p", argv
prompt = argv[1]
assert argv[2] == "--mcp-config", argv
servers = json.loads(argv[3])["mcpServers"]
((name, entry),) = servers.items()
assert entry["type"] == "http" and entry["url"].startswith("http://127.0.0.1:"), entry
rest = argv[4:]
assert rest == [
    "--strict-mcp-config", "--tools", "", "--allowedTools", f"mcp__{name}__*", "--no-session-persistence",
], rest

# The real `claude -p` reads a piped stdin into the prompt and waits for its end; FAKE_CLAUDE_READ_STDIN makes this
# stand-in do the same, so a test can prove Drifter closes it.
if os.environ.get("FAKE_CLAUDE_READ_STDIN"):
    sys.stdin.read()

os.environ["DRIFTER_PROXY_URL"] = entry["url"]
sys.argv = [str(Path(__file__).with_name("scripted_agent.py")), *json.loads(os.environ["FAKE_CLAUDE_SPECS"])]
runpy.run_path(sys.argv[0], run_name="__main__")
print(f"answered: {prompt}")
