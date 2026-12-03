"""The Drifter GitHub Action's step (F-67, v1.5 P7): run `drifter run` or `drifter diff`, write the report to the job
summary, comment it on the pull request, and exit with Drifter's own exit code.

Standard library only: it runs beside the Drifter it installs, with no dependency of its own. Inputs arrive as
environment variables (`INPUT_*`, set by `action.yml`), never interpolated into a shell, so an input cannot inject a
command. `args` is split with `shlex`, as a POSIX shell would split it.

The comment needs only the job's own `GITHUB_TOKEN` with `pull-requests: write`, never a repository secret (P7's kill
criterion): replay is offline. A pull request from a fork gets a read-only token, so a refused comment is a warning,
never the job's result; the verdict decides that. One comment per `comment-id` is created and then edited in place, so
re-runs do not stack comments.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

MAX_COMMENT_CHARS = 60_000  # GitHub refuses a comment over 65,536 characters
VERDICT_PREFIXES = {"run": ("BEHAVIOR ", "TASK ", "SAFETY "), "diff": ("WORKFLOWS ",)}

# docs/SPEC.md §12's exit codes.
RUN_HEADLINES = {
    0: "no regression found",
    1: "behavior regression",
    2: "the task's assertions failed under the mutation",
    3: "safety violation",
    4: "configuration or connectivity error",
    5: "budget exhausted before every run completed",
    6: "could not tell (UNKNOWN), and `fail-on-unknown` is on",
}
DIFF_HEADLINES = {
    0: "no recorded workflow breaks",
    1: "recorded workflows break",
    2: "usage error",
    4: "an input could not be read",
}


def _fence(text: str) -> str:
    """A code fence longer than any run of backticks in `text`, so the text cannot close it."""
    longest = run = 0
    for ch in text:
        run = run + 1 if ch == "`" else 0
        longest = max(longest, run)
    return "`" * max(3, longest + 1)


def _block(text: str) -> str:
    text = text if text.endswith("\n") else text + "\n"
    fence = _fence(text)
    return f"{fence}\n{text}{fence}\n"


def _verdict_lines(command: str, output: str) -> list[str]:
    prefixes = VERDICT_PREFIXES[command]
    return [line.rstrip() for line in output.splitlines() if line.startswith(prefixes)]


def _unknown_axes(lines: list[str]) -> list[str]:
    return [line.split()[0] for line in lines if len(line.split()) > 1 and line.split()[1] == "UNKNOWN"]


def headline(command: str, code: int, output: str) -> str:
    table = RUN_HEADLINES if command == "run" else DIFF_HEADLINES
    if code == 0:
        unknown = _unknown_axes(_verdict_lines(command, output)) if command == "run" else []
        if unknown:  # exit 0 covers "could not tell" unless fail-on-unknown is on (docs/SPEC.md §12)
            return f"⚠️ Drifter `{command}`: passed, but could not tell on {', '.join(unknown)} (exit 0)"
        return f"✅ Drifter `{command}`: {table[0]} (exit 0)"
    if code in table:
        return f"❌ Drifter `{command}`: {table[code]} (exit {code})"
    return f"❌ Drifter `{command}`: exited {code}"


def render_comment(command: str, code: int, output: str, *, comment_id: str, fail_on_unknown: bool) -> str:
    """The comment (and job summary) body. `fail_on_unknown` is part of how exit 6 came about; the headline reads
    the code itself, so a summary can never claim a pass the job did not have."""
    del fail_on_unknown  # the exit code already carries it; kept in the signature so callers state it
    marker = f"<!-- drifter-action:{comment_id} -->\n"
    head = f"### {headline(command, code, output)}\n\n"
    lines = _verdict_lines(command, output)
    verdicts = _block("\n".join(lines)) + "\n" if lines else ""
    note = "… report cut to fit a GitHub comment; the job log has all of it\n"
    frame = len(marker) + len(head) + len(verdicts) + len("<details><summary>Full report</summary>\n\n") + 40
    room = MAX_COMMENT_CHARS - frame - len(note) - len(_fence(output)) * 2
    report = output if len(output) <= room else output[:room].rsplit("\n", 1)[0] + "\n"
    cut = note if report is not output else ""
    return (
        f"{marker}{head}{verdicts}<details><summary>Full report</summary>\n\n{_block(report)}{cut}\n</details>\n"
    )


def _request(method: str, url: str, token: str, payload: dict | None = None) -> object:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        **({"Content-Type": "application/json"} if data is not None else {}),
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"null")


def post_comment(api: str, repo: str, number: int, token: str, body: str, comment_id: str) -> str:
    """Create the comment, or edit the one this `comment_id` made before. Returns created, updated or skipped."""
    marker = f"<!-- drifter-action:{comment_id} -->"
    try:
        existing = None
        page = 1
        while existing is None:
            comments = _request("GET", f"{api}/repos/{repo}/issues/{number}/comments?per_page=100&page={page}", token)
            if not isinstance(comments, list) or not comments:
                break
            existing = next((c for c in comments if str(c.get("body", "")).startswith(marker)), None)
            if len(comments) < 100:
                break
            page += 1
        if existing is not None:
            _request("PATCH", f"{api}/repos/{repo}/issues/comments/{existing['id']}", token, {"body": body})
            return "updated"
        _request("POST", f"{api}/repos/{repo}/issues/{number}/comments", token, {"body": body})
        return "created"
    except urllib.error.HTTPError as exc:
        print(
            f"::warning::Drifter could not comment on the pull request (HTTP {exc.code}); the token may be read-only "
            "(a pull request from a fork). The report is in the job summary."
        )
        return "skipped"
    except (urllib.error.URLError, OSError) as exc:
        print(f"::warning::Drifter could not comment on the pull request: {exc}. The report is in the job summary.")
        return "skipped"


def run_drifter(argv: list[str]) -> tuple[int, str]:
    """Run Drifter, echoing its output to the job log as it arrives, and return (exit code, output)."""
    process = subprocess.Popen(
        argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"},
    )
    assert process.stdout is not None
    chunks = []
    for line in process.stdout:
        sys.stdout.write(line)
        chunks.append(line)
    return process.wait(), "".join(chunks)


def _pull_request_number(event_path: str | None) -> int | None:
    if not event_path:
        return None
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    number = (event.get("pull_request") or {}).get("number") if isinstance(event, dict) else None
    return number if isinstance(number, int) else None


def _true(value: str | None) -> bool:
    return (value or "").strip().lower() in {"true", "1", "yes"}


def main(env: Mapping[str, str]) -> int:
    command = env.get("INPUT_COMMAND", "").strip()
    if command not in VERDICT_PREFIXES:
        print(f"::error::command must be `run` or `diff`, not {command!r}")
        return 2
    fail_on_unknown = _true(env.get("INPUT_FAIL_ON_UNKNOWN"))
    argv = ["drifter", command, *shlex.split(env.get("INPUT_ARGS", ""))]
    if fail_on_unknown and command == "run":
        argv.append("--fail-on-unknown")
    elif fail_on_unknown:
        print("::warning::fail-on-unknown applies to `run` only; ignored for `diff`")

    code, output = run_drifter(argv)
    comment_id = env.get("INPUT_COMMENT_ID", "").strip() or "drifter"
    body = render_comment(command, code, output, comment_id=comment_id, fail_on_unknown=fail_on_unknown)

    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(body)
    report_dir = Path(summary).parent if summary else Path(env.get("RUNNER_TEMP") or ".")
    report_path = report_dir / "drifter-report.txt"
    report_path.write_text(output, encoding="utf-8")
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            handle.write(f"exit-code={code}\nreport-path={report_path}\n")

    if _true(env.get("INPUT_COMMENT", "true")):
        number = _pull_request_number(env.get("GITHUB_EVENT_PATH"))
        if number is None:
            print("not a pull request: no comment posted")
        else:
            outcome = post_comment(
                env.get("GITHUB_API_URL", "https://api.github.com"), env.get("GITHUB_REPOSITORY", ""), number,
                env.get("INPUT_GITHUB_TOKEN", ""), body, comment_id,
            )
            print(f"pull request comment: {outcome}")
    return code


if __name__ == "__main__":
    raise SystemExit(main(os.environ))
