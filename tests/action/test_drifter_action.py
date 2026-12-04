"""F-67 (v1.5 P7): the GitHub Action's script, `action/drifter_action.py`.

Stdlib only and outside the package (the Action installs Drifter, then runs this beside it), so it is loaded by path.
"""

from __future__ import annotations

import importlib.util
import io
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
    assert len(body.encode("utf-8")) <= action.MAX_COMMENT_BYTES
    assert "… report cut to fit a GitHub comment; the job log has all of it\n" in body


class _FakeGitHub(BaseHTTPRequestHandler):
    comments: list[dict] = []
    calls: list[tuple[str, str, dict | None]] = []
    status_on_write = 200
    user: str | None = None  # None: GET /user is refused, as it is for the job's GITHUB_TOKEN

    def _reply(self, status: int, payload: object) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        type(self).calls.append(("GET", self.path, None))
        if self.path == "/user":
            login = type(self).user
            self._reply(200, {"login": login}) if login else self._reply(403, {"message": "Resource not accessible"})
            return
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
    _FakeGitHub.comments, _FakeGitHub.calls, _FakeGitHub.status_on_write, _FakeGitHub.user = [], [], 200, None
    server = HTTPServer(("127.0.0.1", 0), _FakeGitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_the_comment_is_created_once_then_updated_in_place(github):
    _FakeGitHub.comments = [{"id": n, "body": "unrelated"} for n in range(150)]
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nfirst", "a") == "created"
    assert [c[:2] for c in _FakeGitHub.calls] == [
        ("GET", "/user"),
        ("GET", "/repos/o/r/issues/7/comments?per_page=100&page=1"),
        ("GET", "/repos/o/r/issues/7/comments?per_page=100&page=2"),
        ("POST", "/repos/o/r/issues/7/comments"),
    ]
    assert _FakeGitHub.calls[-1][2] == {"body": "<!-- drifter-action:a -->\nfirst"}

    _FakeGitHub.calls = []
    _FakeGitHub.comments = [{"id": 5, "body": "unrelated"}, {"id": 42, "body": "<!-- drifter-action:a -->\nfirst",
                                                                   "user": {"login": "github-actions[bot]"}},
                            {"id": 43, "body": "<!-- drifter-action:b -->\nother invocation",
                             "user": {"login": "github-actions[bot]"}}]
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
        "RUNNER_TEMP": str(tmp_path), **extra,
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
        f"exit-code=6\nreport-path={tmp_path / 'drifter-report-drifter.txt'}\ncomment=created\n"
    )
    assert (tmp_path / "drifter-report-drifter.txt").read_text(encoding="utf-8") == RUN_OUTPUT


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


# --- Audit findings (F-67) ---------------------------------------------------------------------------------------


def test_a_usage_error_on_run_is_not_reported_as_failed_assertions():
    """Found by audit: SPEC §12 gives exit 2 to argparse too; with no verdict line it is a usage error."""
    output = "usage: drifter run [-h] ...\ndrifter run: error: the following arguments are required: --fixture\n"
    body = action.render_comment("run", 2, output, comment_id="x", fail_on_unknown=False)
    assert "### ❌ Drifter `run`: usage error (exit 2)\n" in body


def test_unknown_axes_are_named_once_each():
    output = "BEHAVIOR  UNKNOWN\nTASK      UNKNOWN\nBEHAVIOR  UNKNOWN\nTASK      UNKNOWN\nSAFETY    NO VIOLATION\n"
    body = action.render_comment("run", 0, output, comment_id="x", fail_on_unknown=False)
    assert "### ⚠️ Drifter `run`: passed, but could not tell on BEHAVIOR, TASK (exit 0)\n" in body


@pytest.mark.parametrize("output", [
    "".join(f"TASK      UNKNOWN — task {n}\n" for n in range(1000)),  # verdict lines alone exceed the limit
    "TASK      PASS\n" + "`" * 40_000 + "\n" + "x" * 30_000 + "\n",  # the fence itself is huge
    "TASK      PASS\n" + ("→ é 漢 \n" * 30_000),  # multi-byte: a character count would undercount
    "TASK      PASS\n" + "x" * 100_000,  # no newline to cut at
], ids=["many-verdicts", "huge-fence", "multi-byte", "one-long-line"])  # short ids: Windows caps an env var (and so
# PYTEST_CURRENT_TEST, which carries the id) at 32,767 characters
def test_the_comment_never_exceeds_the_byte_limit(output):
    """Found by audit: a large frame made the room negative and the body ballooned past GitHub's limit."""
    body = action.render_comment("run", 0, output, comment_id="x", fail_on_unknown=False)
    assert len(body.encode("utf-8")) <= action.MAX_COMMENT_BYTES
    assert body.startswith("<!-- drifter-action:x -->\n### ")
    assert body.endswith("\n</details>\n")


def test_a_report_without_a_newline_keeps_its_prefix_when_cut():
    body = action.render_comment("run", 0, "TASK      PASS\n" + "x" * 100_000, comment_id="x", fail_on_unknown=False)
    assert "x" * 50_000 in body


def test_a_marker_comment_by_someone_else_is_not_edited(github):
    """Found by audit: anyone could pre-post the marker and have the verdict live in their comment."""
    _FakeGitHub.comments = [{"id": 9, "body": "<!-- drifter-action:a -->\n✅ forged", "user": {"login": "mallory"}}]
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nreal", "a") == "created"
    assert _FakeGitHub.calls[-1] == ("POST", "/repos/o/r/issues/7/comments", {"body": "<!-- drifter-action:a -->\nreal"})


def test_a_personal_token_edits_its_own_comment(github):
    """With a user token, GET /user names the author; with the job's token it is refused and the bot is the author."""
    _FakeGitHub.user = "octocat"
    _FakeGitHub.comments = [{"id": 3, "body": "<!-- drifter-action:a -->\nold", "user": {"login": "octocat"}}]
    assert action.post_comment(github, "o/r", 7, "t0k", "<!-- drifter-action:a -->\nnew", "a") == "updated"
    assert _FakeGitHub.calls[-1] == ("PATCH", "/repos/o/r/issues/comments/3", {"body": "<!-- drifter-action:a -->\nnew"})


def test_echoing_unicode_to_a_legacy_encoded_stdout_does_not_crash(monkeypatch):
    """Found by audit: Windows runners give the step a cp1252 stdout, and the report contains '→'."""
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", errors="strict"))
    code, output = action.run_drifter([sys.executable, "-c", "print('path → here')"])
    sys.stdout.flush()
    assert (code, output) == (0, "path → here\n")
    assert raw.getvalue().replace(b"\r\n", b"\n") == "path → here\n".encode("utf-8")


def test_a_missing_drifter_binary_is_a_configuration_error_with_outputs(tmp_path, monkeypatch, capsys):
    """Found by audit: a traceback and exit 1 (which SPEC §12 reserves for a behavior regression), and no outputs."""
    monkeypatch.setattr(action, "post_comment", lambda *a: "created")
    monkeypatch.setattr(action, "DRIFTER", str(tmp_path / "no-such-drifter"))
    assert action.main(_env(tmp_path)) == 4
    out = capsys.readouterr().out
    assert "::error::could not start Drifter: FileNotFoundError" in out
    assert (tmp_path / "output.txt").read_text(encoding="utf-8").startswith("exit-code=4\n")
    assert "### ❌ Drifter `run`: configuration or connectivity error (exit 4)\n" in (
        tmp_path / "summary.md").read_text(encoding="utf-8")


def test_unbalanced_quotes_in_args_are_a_configuration_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(action, "run_drifter", lambda argv: pytest.fail("must not run"))
    monkeypatch.setattr(action, "post_comment", lambda *a: "created")
    assert action.main(_env(tmp_path, INPUT_ARGS="--prompt it's")) == 4
    assert "::error::args could not be split as a shell would: No closing quotation\n" in capsys.readouterr().out
    assert (tmp_path / "output.txt").read_text(encoding="utf-8").startswith("exit-code=4\n")


def test_a_signal_kill_exits_128_plus_the_signal(tmp_path, monkeypatch):
    """A negative return code (killed by signal 9) became exit 247 via SystemExit(-9)."""
    monkeypatch.setattr(action, "run_drifter", lambda argv: (-9, "killed\n"))
    monkeypatch.setattr(action, "post_comment", lambda *a: "created")
    assert action.main(_env(tmp_path)) == 137
    assert (tmp_path / "output.txt").read_text(encoding="utf-8").startswith("exit-code=137\n")


def test_each_step_gets_its_own_report_file_and_the_comment_outcome_is_an_output(tmp_path, monkeypatch):
    """Found by audit: every step wrote the same file beside the summary, so a second step overwrote the first; and
    the sample's verify step could pass on a stale comment because a skipped comment was invisible to it."""
    monkeypatch.setattr(action, "run_drifter", lambda argv: (0, f"WORKFLOWS  {argv[1]}\n"))
    monkeypatch.setattr(action, "post_comment", lambda *a: "skipped")
    action.main(_env(tmp_path, INPUT_COMMAND="diff", INPUT_FAIL_ON_UNKNOWN="false", INPUT_COMMENT_ID="one/two"))
    action.main(_env(tmp_path, INPUT_COMMAND="run", INPUT_FAIL_ON_UNKNOWN="false", INPUT_COMMENT_ID="three"))
    first, second = tmp_path / "drifter-report-one_two.txt", tmp_path / "drifter-report-three.txt"
    assert first.read_text(encoding="utf-8") == "WORKFLOWS  diff\n"
    assert second.read_text(encoding="utf-8") == "WORKFLOWS  run\n"
    assert (tmp_path / "output.txt").read_text(encoding="utf-8") == (
        f"exit-code=0\nreport-path={first}\ncomment=skipped\nexit-code=0\nreport-path={second}\ncomment=skipped\n"
    )
