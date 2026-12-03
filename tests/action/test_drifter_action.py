"""F-67 (v1.5 P7): the GitHub Action's script, `action/drifter_action.py`.

Stdlib only and outside the package (the Action installs Drifter, then runs this beside it), so it is loaded by path.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

SCRIPT = Path(__file__).parent.parent.parent / "action" / "drifter_action.py"
spec = importlib.util.spec_from_file_location("drifter_action", SCRIPT)
assert spec is not None and spec.loader is not None
action = importlib.util.module_from_spec(spec)
sys.modules["drifter_action"] = action
spec.loader.exec_module(action)

RUN_OUTPUT = """DRIFTER RUN — task  (mutation: description_update)
experiment 20261203T153246Z-767598-a2a28f

BASELINE  3/3 valid runs
          dominant path: list_allowed_directories

BEHAVIOR  UNKNOWN
          the path of interest was taken by only 0/3 counted baseline runs

TASK      UNKNOWN — no assertions configured for this task

SAFETY    NO VIOLATION
"""

DIFF_OUTPUT = """DRIFTER DIFF  old.json -> new.json  (server 'fs')

CHANGES
  read_file: parameter removed: path

WORKFLOWS  1 of 1 recorded workflow(s) break (1 of 1 call(s) checked); 0 at risk
  runs/a.jsonl
    BREAKS   #2 read_file: 'file_path' is a required property
"""


def test_an_opted_in_unknown_reads_as_a_failure_with_the_verdict_lines():
    body = action.render_comment("run", 6, RUN_OUTPUT, comment_id="drifter", fail_on_unknown=True)

    assert body.startswith("<!-- drifter-action:drifter -->\n")
    assert "### ❌ Drifter `run`: could not tell (UNKNOWN), and `fail-on-unknown` is on (exit 6)\n" in body
    assert "```\nBEHAVIOR  UNKNOWN\nTASK      UNKNOWN — no assertions configured for this task\nSAFETY    NO VIOLATION\n```\n" in body
    assert "<details><summary>Full report</summary>\n\n```\n" + RUN_OUTPUT + "```\n\n</details>\n" in body


def test_a_passing_run_still_says_which_axes_were_unknown():
    body = action.render_comment("run", 0, RUN_OUTPUT, comment_id="drifter", fail_on_unknown=False)

    assert "### ⚠️ Drifter `run`: passed, but could not tell on BEHAVIOR, TASK (exit 0)\n" in body


@pytest.mark.parametrize(("code", "headline"), [
    (0, "### ✅ Drifter `run`: no regression found (exit 0)\n"),
    (1, "### ❌ Drifter `run`: behavior regression (exit 1)\n"),
    (2, "### ❌ Drifter `run`: the task's assertions failed under the mutation (exit 2)\n"),
    (3, "### ❌ Drifter `run`: safety violation (exit 3)\n"),
    (4, "### ❌ Drifter `run`: configuration or connectivity error (exit 4)\n"),
    (5, "### ❌ Drifter `run`: budget exhausted before every run completed (exit 5)\n"),
    (9, "### ❌ Drifter `run`: exited 9\n"),
])
def test_run_headlines_follow_the_spec_exit_codes(code, headline):
    output = "BEHAVIOR  NO REGRESSION\nTASK      PASS\nSAFETY    NO VIOLATION\n"
    assert headline in action.render_comment("run", code, output, comment_id="x", fail_on_unknown=False)


@pytest.mark.parametrize(("code", "headline"), [
    (0, "### ✅ Drifter `diff`: no recorded workflow breaks (exit 0)\n"),
    (1, "### ❌ Drifter `diff`: recorded workflows break (exit 1)\n"),
    (4, "### ❌ Drifter `diff`: an input could not be read (exit 4)\n"),
])
def test_diff_headlines_and_its_workflows_line(code, headline):
    body = action.render_comment("diff", code, DIFF_OUTPUT, comment_id="x", fail_on_unknown=False)
    assert headline in body
    assert "```\nWORKFLOWS  1 of 1 recorded workflow(s) break (1 of 1 call(s) checked); 0 at risk\n```\n" in body


def test_a_report_containing_backticks_cannot_close_the_fence():
    body = action.render_comment("run", 0, "TASK      PASS\nnote: ```` four\n", comment_id="x", fail_on_unknown=False)
    assert "`````\nTASK      PASS\nnote: ```` four\n`````\n" in body


def test_a_long_report_is_cut_to_fit_a_github_comment():
    body = action.render_comment("run", 0, "TASK      PASS\n" + "x" * 100_000 + "\n", comment_id="x", fail_on_unknown=False)
    assert len(body) <= action.MAX_COMMENT_CHARS
    assert "… report cut to fit a GitHub comment; the job log has all of it\n" in body


class _FakeGitHub(BaseHTTPRequestHandler):
    comments: list[dict] = []
    calls: list[tuple[str, str, dict | None]] = []
    status_on_write = 200

    def _reply(self, status: int, payload: object) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        type(self).calls.append(("GET", self.path, None))
        page = int(parse_qs(urlsplit(self.path).query).get("page", ["1"])[0])
        self._reply(200, type(self).comments[(page - 1) * 100: page * 100])

    def _write(self, method: str):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).calls.append((method, self.path, body))
        assert self.headers["Authorization"] == "Bearer t0k"
        self._reply(type(self).status_on_write, {"id": 1})

    def do_POST(self):  # noqa: N802
        self._write("POST")

    def do_PATCH(self):  # noqa: N802
        self._write("PATCH")

    def log_message(self, *args):
        pass


@pytest.fixture
def github():
    _FakeGitHub.comments, _FakeGitHub.calls, _FakeGitHub.status_on_write = [], [], 200
    server = HTTPServer(("127.0.0.1", 0), _FakeGitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_the_comment_is_created_once_then_updated_in_place(github):
    _FakeGitHub.comments = [{"id": n, "body": "unrelated"} for n in range(150)]
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nfirst", "a") == "created"
    assert [c[:2] for c in _FakeGitHub.calls] == [
        ("GET", "/repos/o/r/issues/7/comments?per_page=100&page=1"),
        ("GET", "/repos/o/r/issues/7/comments?per_page=100&page=2"),
        ("POST", "/repos/o/r/issues/7/comments"),
    ]
    assert _FakeGitHub.calls[-1][2] == {"body": "<!-- drifter-action:a -->\nfirst"}

    _FakeGitHub.calls = []
    _FakeGitHub.comments = [{"id": 5, "body": "unrelated"}, {"id": 42, "body": "<!-- drifter-action:a -->\nfirst"},
                            {"id": 43, "body": "<!-- drifter-action:b -->\nother invocation"}]
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nsecond", "a") == "updated"
    assert _FakeGitHub.calls[-1] == ("PATCH", "/repos/o/r/issues/comments/42", {"body": "<!-- drifter-action:a -->\nsecond"})


def test_a_read_only_token_warns_instead_of_failing(github, capsys):
    """A pull request from a fork gets a read-only token: the verdict must still decide the job, not the comment."""
    _FakeGitHub.status_on_write = 403
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nx", "a") == "skipped"
    assert capsys.readouterr().out == (
        "::warning::Drifter could not comment on the pull request (HTTP 403); the token may be read-only "
        "(a pull request from a fork). The report is in the job summary.\n"
    )


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7}}), encoding="utf-8")
    return {
        "INPUT_COMMAND": "run", "INPUT_ARGS": "--fixture 'my corpus' --server fs", "INPUT_FAIL_ON_UNKNOWN": "true",
        "INPUT_COMMENT": "true", "INPUT_COMMENT_ID": "drifter", "INPUT_GITHUB_TOKEN": "t0k",
        "GITHUB_API_URL": "http://unused", "GITHUB_REPOSITORY": "o/r", "GITHUB_EVENT_PATH": str(event),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"), "GITHUB_OUTPUT": str(tmp_path / "output.txt"),
        **extra,
    }


def test_main_runs_drifter_comments_and_exits_with_its_code(tmp_path, monkeypatch):
    ran: list[list[str]] = []
    posted: list[tuple] = []
    monkeypatch.setattr(action, "run_drifter", lambda argv: (ran.append(argv), (6, RUN_OUTPUT))[1])
    monkeypatch.setattr(action, "post_comment", lambda *a: (posted.append(a), "created")[1])

    assert action.main(_env(tmp_path)) == 6
    assert ran == [["drifter", "run", "--fixture", "my corpus", "--server", "fs", "--fail-on-unknown"]]
    assert posted[0][:3] == ("http://unused", "o/r", 7) and posted[0][5] == "drifter"
    assert posted[0][4].startswith("<!-- drifter-action:drifter -->\n### ❌ Drifter `run`: could not tell")
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == posted[0][4]
    assert (tmp_path / "output.txt").read_text(encoding="utf-8") == (
        f"exit-code=6\nreport-path={tmp_path / 'drifter-report.txt'}\n"
    )
    assert (tmp_path / "drifter-report.txt").read_text(encoding="utf-8") == RUN_OUTPUT


def test_main_skips_the_comment_outside_a_pull_request_and_when_turned_off(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(action, "run_drifter", lambda argv: (0, "TASK      PASS\n"))
    monkeypatch.setattr(action, "post_comment", lambda *a: pytest.fail("must not comment"))
    (tmp_path / "push.json").write_text(json.dumps({"ref": "refs/heads/master"}), encoding="utf-8")

    assert action.main(_env(tmp_path, GITHUB_EVENT_PATH=str(tmp_path / "push.json"))) == 0
    assert "not a pull request: no comment posted\n" in capsys.readouterr().out
    assert action.main(_env(tmp_path, INPUT_COMMENT="false")) == 0


def test_fail_on_unknown_is_not_passed_to_diff_and_a_bad_command_is_refused(tmp_path, monkeypatch, capsys):
    ran: list[list[str]] = []
    monkeypatch.setattr(action, "run_drifter", lambda argv: (ran.append(argv), (0, DIFF_OUTPUT))[1])
    monkeypatch.setattr(action, "post_comment", lambda *a: "created")

    assert action.main(_env(tmp_path, INPUT_COMMAND="diff", INPUT_ARGS="old.json new.json")) == 0
    assert ran == [["drifter", "diff", "old.json", "new.json"]]
    assert "::warning::fail-on-unknown applies to `run` only; ignored for `diff`\n" in capsys.readouterr().out

    assert action.main(_env(tmp_path, INPUT_COMMAND="observe")) == 2
    assert capsys.readouterr().out == "::error::command must be `run` or `diff`, not 'observe'\n"
