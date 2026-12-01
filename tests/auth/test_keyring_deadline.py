"""A keyring that never answers must not hang `auth status`, `auth logout` or `doctor` (0.3.0 audit finding,
docs/CHANGELOG.md "0.3.0 audit of F-41..F-46").

`TokenStore.summary()` and `.delete()` called the OS keyring on the calling thread, so an unlock prompt nobody
answers (a locked Secret Service, a headless session) blocked these three commands with no deadline: the async
token paths already ran keyring calls in a daemon thread under their callers' deadlines, these three did not. This
is the CLAUDE.md shutdown-hang pattern, so each test is TIMED, in a real process (a hang in-process would hang the
test run itself), against a keyring backend that blocks forever.
"""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

pytest.importorskip("keyring")

_PRELUDE = """
import os, threading, keyring
from pathlib import Path
from keyring.backend import KeyringBackend

class Stuck(KeyringBackend):
    priority = 1
    def get_password(self, service, username):
        threading.Event().wait()          # an unlock prompt nobody answers
    def set_password(self, *args): threading.Event().wait()
    def delete_password(self, *args): threading.Event().wait()

keyring.set_keyring(Stuck())
root = Path(%r)
os.environ["XDG_CONFIG_HOME"] = str(root / "xdg")
os.environ["LOCALAPPDATA"] = str(root / "xdg")
config = root / "drifter.yaml"
config.write_text(
    "version: 1\\nservers:\\n  - name: crm\\n    url: https://mcp.example.com/mcp\\n    auth: {type: oauth}\\n",
    encoding="utf-8",
)
import mcp_drifter.cli.auth_cmd as auth_cmd
auth_cmd.KEYRING_WAIT_S = 0.5
"""


def _run(tmp_path, body: str) -> tuple[subprocess.CompletedProcess, float]:
    script = _PRELUDE % str(tmp_path) + body
    started = time.monotonic()
    try:
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        pytest.fail("the command was still blocked on the keyring after 30 s")
    return result, time.monotonic() - started


def test_auth_status_reports_a_keyring_that_does_not_answer_instead_of_hanging(tmp_path):
    result, elapsed = _run(tmp_path, """
code = auth_cmd.run_auth_status(config, "crm")
print("exit", code)
""")
    assert result.returncode == 0, result.stderr
    assert "logged in   : unknown (the OS keyring did not answer within 0.5 s" in result.stdout
    assert "exit 4" in result.stdout
    assert elapsed < 15, f"took {elapsed:.1f}s"


def test_auth_logout_reports_a_keyring_that_does_not_answer_instead_of_hanging(tmp_path):
    result, elapsed = _run(tmp_path, """
from mcp_drifter.cli.config import ConfigError
try:
    auth_cmd.run_auth_logout(config, "crm")
except ConfigError as exc:
    print("refused:", exc)
""")
    assert result.returncode == 0, result.stderr
    assert "refused: the OS keyring did not answer within 0.5 s" in result.stdout
    assert "nothing was removed" in result.stdout
    assert elapsed < 15, f"took {elapsed:.1f}s"


def test_doctors_login_check_fails_on_a_keyring_that_does_not_answer_instead_of_hanging(tmp_path):
    result, elapsed = _run(tmp_path, """
import anyio
from mcp_drifter.auth.diagnose import diagnose_auth
from mcp_drifter.cli.config import load_config
server = load_config(config, merge_tasks=False).servers[0]
findings = anyio.run(lambda: diagnose_auth(server, runs_dir=root / "runs", environ={}, timeout_seconds=0.5))
login = [f for f in findings if f.check == "login"][0]
print("login", login.level, login.detail)
""")
    assert result.returncode == 0, result.stderr
    assert "login fail the OS keyring did not answer within 0.5 s" in result.stdout
    assert elapsed < 15, f"took {elapsed:.1f}s"
