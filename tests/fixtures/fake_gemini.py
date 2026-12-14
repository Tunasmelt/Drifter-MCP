"""A stand-in for the `gemini` CLI, for the `agent: gemini` end-to-end test.

Accepts only the pinned argv (pinned separately, with its documentation, in tests/cli/test_agent_adapters.py) and
only the pinned `.gemini/settings.json` in its working directory, expanding `${VAR}` in it from the environment as
Gemini CLI does. Its stdin must already be at end of file (`-p` appends a piped stdin to the prompt, so an open pipe
would stall it). Then it acts as the scripted agent against the one HTTP MCP server the settings name, with tool
calls from FAKE_GEMINI_SPECS (a JSON list of scripted_agent.py specs). It writes the argv it received and its working
directory to FAKE_GEMINI_ARGV_LOG, if set.
"""

import json
import os
import re
import runpy
import sys
from pathlib import Path

argv = sys.argv[1:]
log = os.environ.get("FAKE_GEMINI_ARGV_LOG")
if log:
    Path(log).write_text(json.dumps({"argv": argv, "cwd": os.getcwd()}), encoding="utf-8")

assert sys.stdin is None or sys.stdin.read() == "", "stdin is not at end of file"
assert len(argv) == 7, argv
assert argv[0] == "-p" and argv[2:7] == ["--skip-trust", "--extensions", "none", "--allowed-mcp-server-names", argv[6]]
prompt, name = argv[1], argv[6]
raw = Path(".gemini", "settings.json").read_text(encoding="utf-8")
settings = json.loads(re.sub(r"\$\{(\w+)\}", lambda m: os.environ[m.group(1)], raw))
server = settings["mcpServers"][name]
assert server == {"httpUrl": server["httpUrl"], "trust": True}, server
assert server["httpUrl"].startswith("http://127.0.0.1:"), server
assert set(settings) == {"mcpServers", "tools", "skills"} and settings["skills"] == {"enabled": False}, settings
assert "run_shell_command" in settings["tools"]["exclude"], settings

os.environ["DRIFTER_PROXY_URL"] = server["httpUrl"]
sys.argv = [str(Path(__file__).with_name("scripted_agent.py")), *json.loads(os.environ["FAKE_GEMINI_SPECS"])]
runpy.run_path(sys.argv[0], run_name="__main__")
print(f"answered: {prompt}")
