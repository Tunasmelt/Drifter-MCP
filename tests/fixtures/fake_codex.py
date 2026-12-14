"""A stand-in for the `codex` CLI, for the `agent: codex` end-to-end test.

Accepts only the pinned `codex exec` argv (pinned separately, with its documentation, in
tests/cli/test_agent_adapters.py), then acts as the scripted agent against the one HTTP MCP server its `-c
mcp_servers.<name>.url=...` override names. Its tool calls come from FAKE_CODEX_SPECS (a JSON list of
scripted_agent.py specs). It writes the argv it received and its working directory to FAKE_CODEX_ARGV_LOG, if set.
"""

import json
import os
import runpy
import sys
import tomllib
from pathlib import Path

argv = sys.argv[1:]
log = os.environ.get("FAKE_CODEX_ARGV_LOG")
if log:
    Path(log).write_text(json.dumps({"argv": argv, "cwd": os.getcwd()}), encoding="utf-8")

assert argv[:5] == ["exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox"], argv
assert argv[5] == "read-only", argv
overrides = argv[6:-1]
prompt = argv[-1]
assert len(overrides) % 2 == 0 and overrides[::2] == ["-c"] * (len(overrides) // 2), overrides
# `-c key=value`: "Values parse as TOML if possible" -- parse each the same way.
config: dict = {}
for item in overrides[1::2]:
    key, _, value = item.partition("=")
    parsed = tomllib.loads(f"v = {value}")["v"]
    node = config
    *parents, leaf = key.split(".")
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = parsed
((name, server),) = config.pop("mcp_servers").items()
assert config == {
    "approval_policy": "never", "web_search": "disabled",
    "features": {"shell_tool": False, "view_image": False, "multi_agent": False},
}, config
assert server == {"url": server["url"], "default_tools_approval_mode": "approve"}, server
assert server["url"].startswith("http://127.0.0.1:"), server

os.environ["DRIFTER_PROXY_URL"] = server["url"]
sys.argv = [str(Path(__file__).with_name("scripted_agent.py")), *json.loads(os.environ["FAKE_CODEX_SPECS"])]
runpy.run_path(sys.argv[0], run_name="__main__")
print(f"answered: {prompt}")
