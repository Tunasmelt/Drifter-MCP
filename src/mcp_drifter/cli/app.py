"""`drifter` CLI dispatch (docs/SPEC.md §12).

`init`, `observe`, `stats`, `score`, `report`, `run`, `replay-serve`, and
`doctor` are wired up — the rest of docs/SPEC.md §12's command list (`tasks
mine`, `tasks approve`, doctor's classification-sanity checks) lands in later
gates. `init` is F-33, deliberately narrower than its own spec text (see
cli/init.py's docstring for why — found missing while sanity-checking Gate 4's
own handoff checklist, not planned this way). `run` is F-35's orchestration,
widened since Gate 3 (see cli/run.py's own docstring) with F-31's blast-radius
preview/confirmation gate and F-32's `--budget`/`--dry-run`/`--max-wall-time`,
though still not the full v1 report format (adaptive scheduling, F-27, is
still unbuilt). `report` (F-36's own second half, `cli/report.py`) re-renders
a prior `run`'s full BEHAVIOR/TASK/SAFETY report from stored sessions alone,
zero new execution — `score` already met F-36's own Gate 2 exit test
(re-analyze with zero execution) but never rendered this fuller format.
`replay-serve` is not itself an F-number — it's the real-agent connection
mechanism `run` needed but never had (see cli/replay_serve.py's own docstring
for why: found blocking the real Gate 0 dogfood run, not planned in advance).
Unregistered subcommands fail with argparse's own "invalid choice" error
rather than a stub pretending to be implemented.

docs/SPEC.md §12's verdict-specific exit codes (`1` behavior regression,
`2` assertion failure, `3` safety violation, `5` budget exceeded, on top
of the `0`/`4` clean/config-error split every command already had) are
now wired for `run` and `report` — the two commands that produce a full
`RunResult` with real verdicts to read (`cli.report_format.
compute_exit_code`). `score` still exits `0`/`4` only: it produces a bare
`BaselineResult`, not a `RunResult` — there is no BEHAVIOR/TASK/SAFETY
verdict for it to report an exit code about. Exit code `2` is real,
wired code with nothing that can ever trigger it yet: TASK is
unconditionally UNKNOWN today (no assertion engine reads into
`RunResult`) — see `compute_exit_code`'s own docstring.
"""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import version
from pathlib import Path

from mcp_drifter.cli.config import ConfigError


def _ensure_utf8_console_streams() -> None:
    """Windows' default console codepage isn't UTF-8. cli/observe.py's
    live status line (stderr) and cli/stats.py's report (stdout) both use
    an em dash; without this, that byte encodes as whatever the ambient
    codepage is (observed: cp1252's 0x97) rather than UTF-8 — silently
    wrong when the caller (a real MCP client spawning `drifter observe`, a
    terminal, or a test) reads the stream expecting UTF-8. Originally
    fixed for stderr only (Prompt 7); extended to stdout in Prompt 8 once
    `stats`/`doctor` started writing user-facing text there too — observe
    itself never touches stdout directly (stdio_server() diverts the real
    OS-level stdout away from it, see cli/observe.py's docstring), so this
    is a no-op for that command, not a risk to the wire protocol.
    `errors="replace"` means a future genuinely unencodable character
    degrades to a placeholder instead of crashing mid-session.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drifter")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('mcp-drifter')}",
                        help="Print the installed Drifter version and exit")
    subparsers = parser.add_subparsers(dest="command")

    init_parser = subparsers.add_parser("init", help="Scan known MCP client configs and write a starter drifter.yaml")
    init_parser.add_argument("--output", type=Path, default=Path("drifter.yaml"), help="Where to write the generated config")
    init_parser.add_argument("--search-root", type=Path, default=Path("."), help="Directory to look for .mcp.json / .cursor/mcp.json in")
    init_parser.add_argument("--force", action="store_true", help="Overwrite an existing config at --output")

    init_parser.add_argument("--classify", action="store_true", help="Start discovered stdio servers and show tool risk classifications")

    observe_parser = subparsers.add_parser("observe", help="Passthrough proxy, record only")
    observe_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    observe_parser.add_argument("--server", default=None, help="Server name from drifter.yaml (required if more than one is defined)")

    stats_parser = subparsers.add_parser("stats", help="Summarize the recorded JSONL corpus")
    stats_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    stats_parser.add_argument("--runs-dir", type=Path, default=None, help="Corpus directory to read directly, bypassing drifter.yaml")
    stats_parser.add_argument("--server", default=None, help="Restrict the summary to one server's tools")

    doctor_parser = subparsers.add_parser("doctor", help="Config + connectivity pre-flight checks")
    doctor_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")

    score_parser = subparsers.add_parser("score", help="Re-analyze recorded sessions, zero new execution")
    score_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    score_parser.add_argument("--runs-dir", type=Path, default=None, help="Corpus directory to read directly, bypassing drifter.yaml")

    coverage_parser = subparsers.add_parser(
        "coverage", help="Projected replay coverage from recordings alone, zero new execution (DEC-027(c))"
    )
    coverage_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    coverage_parser.add_argument("--runs-dir", type=Path, default=None, help="Corpus directory to read directly, bypassing drifter.yaml")
    coverage_parser.add_argument("--server", default=None, help="Server name (required if drifter.yaml defines more than one)")
    coverage_parser.add_argument("--curve", action="store_true", help="Also show coverage as a function of corpus size, to test for a plateau")
    coverage_parser.add_argument("--samples-per-size", type=int, default=12, help="Subsets sampled per corpus size for --curve")
    coverage_parser.add_argument("--seed", type=int, default=0, help="Sampling seed for --curve, so a reported curve is reproducible")

    report_parser = subparsers.add_parser(
        "report", help="Re-render a prior `drifter run`'s full report from stored sessions, zero new execution (F-36)"
    )
    report_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    report_parser.add_argument("--runs-dir", type=Path, default=None, help="Corpus directory to read directly, bypassing drifter.yaml")
    report_parser.add_argument("--task-id", default="task", help="The --task-id a prior `drifter run` was invoked with")
    report_parser.add_argument(
        "--experiment", default=None,
        help="Experiment id under run/<task-id>/ to rebuild (default: the latest)",
    )

    run_parser = subparsers.add_parser("run", help="Baseline + one mutation operator, replay mode (F-35, Gate 3 minimal scope)")
    run_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml (needs an agent: block)")
    run_parser.add_argument(
        "--fixture", type=Path, required=True, nargs="+",
        help="Already-recorded session JSONL(s) to replay from, and/or directories of them "
             "(DEC-027: coverage across a corpus is what keeps replay fidelity up)",
    )
    run_parser.add_argument("--server", required=True, help="Server name the fixture session was recorded against")
    run_parser.add_argument("--task-id", default="task", help="A task id from drifter.yaml's `tasks:` (its prompt and assertions are then used); any other value is only a label")
    run_parser.add_argument("--prompt", default="", help="Substituted into agent.command's {task.prompt} token")
    run_parser.add_argument(
        "--operator",
        choices=[
            "description_update", "tool_addition", "parameter_rename", "tool_removal", "tool_rename", "param_now_required",
            "type_or_enum_change",
        ],
        default="description_update",
    )
    run_parser.add_argument(
        "--param",
        default=None,
        metavar="TOOL.PARAM",
        help="With --operator parameter_rename: the one property to rename (default: each tool's alphabetically "
        "first snake_case property); with param_now_required: the optional property to make required; with "
        "type_or_enum_change: the property whose type or enum changes (default for both: chosen by --seed)",
    )
    run_parser.add_argument(
        "--tool",
        default=None,
        metavar="NAME",
        help="With --operator tool_removal or tool_rename: the tool to remove or rename (default: chosen by --seed)",
    )
    run_parser.add_argument("--runs-dir", type=Path, default=None, help="Where to write new session JSONL, bypassing drifter.yaml")
    run_parser.add_argument("--seed", type=int, default=42, help="Mutation seed (reproducible)")
    run_parser.add_argument("--replay-discovered-values", action="store_true", help="Deprecated (removed in the next minor release; use --replay-recorded-payloads). R0/limitation 17: replay hands back the argument values this corpus witnessed being used after each call (experimental)")
    run_parser.add_argument("--replay-recorded-payloads", action="store_true", help="Serve each recorded response's payload, read from the corpus's local .frames files, so an agent that reads results stays on its recorded path (experimental; payloads may hold sensitive data, keep the run local)")
    run_parser.add_argument("--response-fixture", type=Path, default=None, help="Explicit YAML CallToolResult payloads for exact recorded requests (experimental; may contain sensitive test data)")
    run_parser.add_argument("--force", action="store_true", help="Deprecated and has no effect. Each run uses a new experiment directory.")
    run_parser.add_argument("--repeats", type=int, default=None, help="Overrides calibration.yaml's baseline.repeats")
    run_parser.add_argument("--timeout", type=float, default=60.0, help="Per-agent-run timeout in seconds")
    run_parser.add_argument(
        "--yes", "-y", dest="assume_yes", action="store_true",
        help="Skip the blast-radius preview confirmation prompt (F-31, docs/SPEC.md §10)",
    )
    run_parser.add_argument(
        "--no-adaptive", dest="adaptive", action="store_false",
        help="Always run the mutated arm, even when the baseline has too few valid runs for "
             "any Behavior verdict (F-27). Verdicts are identical either way; this only spends "
             "more real agent runs.",
    )
    run_parser.add_argument(
        "--fail-on-unknown", dest="fail_on_unknown", action="store_true",
        help="Exit 6 instead of 0 when Behavior or the mutated arm's Task is UNKNOWN "
             "(F-55). A task with no assertions is always UNKNOWN on Task.",
    )
    run_parser.add_argument(
        "--dry-run", dest="dry_run", action="store_true",
        help="Show the blast-radius preview and exit without running anything (F-32)",
    )
    run_parser.add_argument(
        "--budget", type=int, default=None,
        help="Max total tool calls across both arms before remaining repeats are skipped (F-32) — "
             "not a literal model-call count, see policy/budget.py",
    )
    run_parser.add_argument(
        "--max-wall-time", type=float, default=None, dest="max_wall_time_s",
        help="Max wall-clock seconds across both arms before remaining repeats are skipped (F-32)",
    )

    fixture_parser = subparsers.add_parser("fixture", help="Author and maintain response fixtures from the live server (read-only tools only)")
    fixture_sub = fixture_parser.add_subparsers(dest="fixture_command")
    for name, help_text in (
        ("capture", "Call the live server with each recorded request and write a response fixture"),
        ("check", "Re-call the live server for each fixture entry and report FRESH / STALE / UNBOUND"),
    ):
        sub = fixture_sub.add_parser(name, help=help_text)
        sub.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
        sub.add_argument("--server", default=None, help="Server name from drifter.yaml (required if more than one)")
        sub.add_argument("--fixture", type=Path, nargs="+", required=True, help="Recorded session file(s) or directory: the corpus")
        sub.add_argument("--allow-tool", action="append", default=[], dest="allow_tools",
                         help="Permit a tool classified 'unknown' to be called live (never a write/destructive tool)")
        sub.add_argument("--timeout", type=float, default=120.0, help="Seconds for the whole live session")
    fixture_sub.choices["capture"].add_argument("--output", type=Path, required=True, help="Response fixture YAML to write")
    fixture_sub.choices["capture"].add_argument("--force", action="store_true", help="Overwrite an existing --output")
    fixture_sub.choices["check"].add_argument("--responses", type=Path, required=True, help="Response fixture YAML to verify")

    auth_parser = subparsers.add_parser(
        "auth", help="Log in to an OAuth-protected `url` server, show login state, or forget a login (F-43)"
    )
    auth_sub = auth_parser.add_subparsers(dest="auth_command", required=True)
    login_parser = auth_sub.add_parser("login", help="Interactive browser login for one server (run this before `observe`)")
    login_parser.add_argument("server", help="Server name from drifter.yaml")
    login_parser.add_argument("--no-browser", action="store_true", help="Only print the URL; do not try to open a browser")
    login_parser.add_argument(
        "--dynamic-registration", action="store_true",
        help="Use dynamic client registration instead of Drifter's client ID metadata document",
    )
    login_parser.add_argument("--timeout", type=float, default=None, help="Seconds to wait for the browser to finish (default 300)")
    status_parser = auth_sub.add_parser("status", help="Show login state per server: never a token")
    status_parser.add_argument("server", nargs="?", default=None, help="Limit to one server")
    logout_parser = auth_sub.add_parser("logout", help="Delete the stored login for one server (does not revoke it at the server)")
    logout_parser.add_argument("server", help="Server name from drifter.yaml")
    for sub in (login_parser, status_parser, logout_parser):
        sub.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")

    tasks_parser = subparsers.add_parser(
        "tasks", help="Mine recurring workflows from your recordings into task candidates, and approve them (F-28-F-30)"
    )
    tasks_sub = tasks_parser.add_subparsers(dest="tasks_command")
    mine_parser = tasks_sub.add_parser(
        "mine", help="Group trajectories, mine recurring workflows, and write editable task candidates"
    )
    mine_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    mine_parser.add_argument("--server", default=None, help="Server name from drifter.yaml (required if more than one)")
    mine_parser.add_argument("--runs-dir", type=Path, default=None, help="Recorded sessions to mine, bypassing drifter.yaml")
    mine_parser.add_argument(
        "--output", type=Path, default=None,
        help="Candidates file to write or append to (default: drifter.yaml's tasks_file, task_candidates.yaml)",
    )
    approve_parser = tasks_sub.add_parser(
        "approve", help="Promote an edited candidate to an approved task (needs a prompt you wrote)"
    )
    approve_parser.add_argument("task_id", help="The candidate's id, as written in the candidates file")
    approve_parser.add_argument("--config", type=Path, default=Path("drifter.yaml"), help="Path to drifter.yaml")
    approve_parser.add_argument("--file", type=Path, default=None, help="Candidates file (default: drifter.yaml's tasks_file)")

    diff_parser = subparsers.add_parser("diff", help="Report which recorded workflows a tools/list change breaks (offline unless --live)")
    diff_parser.add_argument("old", type=Path, help="The current manifest: a tools/list result JSON, a list of tools, or a session JSONL")
    diff_parser.add_argument(
        "new", type=Path, nargs="?", default=None, help="The changed manifest, in any of the same forms (omit with --live)",
    )
    diff_parser.add_argument(
        "--fixture", type=Path, required=True, nargs="+",
        help="Recorded session JSONL(s) and/or directories of them: the workflows to check (DEC-027)",
    )
    diff_parser.add_argument("--server", required=True, help="Server name the corpus was recorded against")
    diff_parser.add_argument(
        "--live", action="store_true",
        help="NEW is --server's live tools/list (drifter.yaml); the only request made, never a tool call",
    )
    diff_parser.add_argument(
        "--config", type=Path, default=None, help="Path to drifter.yaml (with --live; default drifter.yaml)",
    )
    diff_parser.set_defaults(diff_parser=diff_parser)

    replay_serve_parser = subparsers.add_parser("replay-serve", help="Serve a replayed manifest over real stdio, for a real agent to connect to")
    replay_serve_parser.add_argument(
        "--fixture", type=Path, required=True, nargs="+",
        help="Already-recorded session JSONL(s) to replay from, and/or directories of them (DEC-027)",
    )
    replay_serve_parser.add_argument("--server", required=True, help="Server name the fixture session was recorded against")
    replay_serve_parser.add_argument("--runs-dir", type=Path, default=Path(".drifter/runs"), help="Where to write the new recorded session JSONL")
    replay_serve_parser.add_argument("--raw-dir", type=Path, default=None, help="Defaults to <runs-dir>/../raw")
    replay_serve_parser.add_argument(
        "--mutate",
        choices=[
            "description_update", "tool_addition", "parameter_rename", "tool_removal", "tool_rename", "param_now_required",
            "type_or_enum_change",
        ],
        default=None,
        help="Apply a mutation operator before serving (omit for baseline)",
    )
    replay_serve_parser.add_argument("--seed", type=int, default=42, help="Mutation seed (reproducible)")

    return parser


def _warn_deprecated_flag(command: str, flag: str, migration: str) -> None:
    print(f"drifter {command}: warning: {flag} is deprecated. {migration}", file=sys.stderr)


def main() -> None:
    _ensure_utf8_console_streams()
    parser = _build_parser()
    args = parser.parse_args()

    if args.command == "init":
        from mcp_drifter.cli.init import run_init

        try:
            run_init(output_path=args.output, search_root=args.search_root, force=args.force, classify=args.classify)
        except ConfigError as e:
            print(f"drifter init: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    elif args.command == "observe":
        from mcp_drifter.cli.observe import run_observe

        try:
            run_observe(config_path=args.config, server_name=args.server)
        except ConfigError as e:
            print(f"drifter observe: {e}", file=sys.stderr)
            raise SystemExit(4) from None  # docs/SPEC.md §12: exit code 4 = config/connectivity error
    elif args.command == "auth":
        from mcp_drifter.cli.auth_cmd import main_auth

        main_auth(args)
    elif args.command == "stats":
        from mcp_drifter.cli.stats import run_stats

        try:
            run_stats(config_path=args.config, runs_dir=args.runs_dir, server_name=args.server)
        except ConfigError as e:
            print(f"drifter stats: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    elif args.command == "doctor":
        from mcp_drifter.cli.doctor import run_doctor

        ok = run_doctor(config_path=args.config)
        raise SystemExit(0 if ok else 4)  # docs/SPEC.md §12: exit code 4 = config/connectivity error
    elif args.command == "score":
        from mcp_drifter.cli.score import run_score

        try:
            run_score(config_path=args.config, runs_dir=args.runs_dir)
        except ConfigError as e:
            print(f"drifter score: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    elif args.command == "coverage":
        from mcp_drifter.cli.coverage_cmd import run_coverage

        try:
            run_coverage(
                config_path=args.config,
                runs_dir=args.runs_dir,
                server=args.server,
                curve=args.curve,
                samples_per_size=args.samples_per_size,
                seed=args.seed,
            )
        except ConfigError as e:
            print(f"drifter coverage: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    elif args.command == "report":
        from mcp_drifter.cli.report import run_report
        from mcp_drifter.cli.report_format import compute_exit_code

        try:
            result = run_report(
                config_path=args.config, runs_dir=args.runs_dir, task_id=args.task_id, experiment=args.experiment
            )
        except ConfigError as e:
            print(f"drifter report: {e}", file=sys.stderr)
            raise SystemExit(4) from None
        raise SystemExit(compute_exit_code(result))  # docs/SPEC.md §12: 0/1/3/5
    elif args.command == "run":
        from mcp_drifter.cli.run import run_run
        from mcp_drifter.cli.report_format import compute_exit_code

        if args.force:
            _warn_deprecated_flag("run", "--force", "Remove this flag. Each run uses a new experiment directory.")
        try:
            result = run_run(
                config_path=args.config,
                fixture=args.fixture,
                server_name=args.server,
                task_id=args.task_id,
                prompt=args.prompt,
                operator=args.operator,
                runs_dir=args.runs_dir,
                seed=args.seed,
                repeats=args.repeats,
                timeout_s=args.timeout,
                assume_yes=args.assume_yes,
                dry_run=args.dry_run,
                budget=args.budget,
                max_wall_time_s=args.max_wall_time_s,
                adaptive=args.adaptive,
                force=args.force,
                replay_discovered_values=args.replay_discovered_values,
                response_fixture=args.response_fixture,
                replay_recorded_payloads=args.replay_recorded_payloads,
                param=args.param,
                tool=args.tool,
            )
        except ConfigError as e:
            print(f"drifter run: {e}", file=sys.stderr)
            raise SystemExit(4) from None
        # `result` is None for --dry-run or a declined confirmation — no
        # comparison ran, so there's no verdict to report; exit clean (0).
        raise SystemExit(  # docs/SPEC.md §12: 0/1/2/3/5, and 6 with --fail-on-unknown
            compute_exit_code(result, fail_on_unknown=args.fail_on_unknown) if result is not None else 0
        )
    elif args.command == "diff":
        from mcp_drifter.cli.diff import run_diff

        # The subcommand's own parser, so a usage error reads as argparse's own for `diff` (found by audit).
        if args.live and args.new is not None:
            args.diff_parser.error("give NEW or --live, not both")
        if not args.live and args.new is None:
            args.diff_parser.error("the following arguments are required: new")
        if not args.live and args.config is not None:
            args.diff_parser.error("--config is used only with --live")
        try:
            raise SystemExit(run_diff(
                args.old, args.new, args.fixture, args.server,
                live_config=(args.config or Path("drifter.yaml")) if args.live else None,
            ))
        except ConfigError as e:
            print(f"drifter diff: {e}", file=sys.stderr)
            raise SystemExit(4) from None
        except KeyboardInterrupt:
            print("drifter diff: cancelled", file=sys.stderr)
            raise SystemExit(130) from None  # 128 + SIGINT, as `drifter auth` exits
    elif args.command == "replay-serve":
        from mcp_drifter.cli.replay_serve import run_replay_serve

        raw_dir = args.raw_dir if args.raw_dir is not None else args.runs_dir.parent / "raw"
        try:
            run_replay_serve(
                fixture=args.fixture,
                server_name=args.server,
                session_dir=args.runs_dir,
                raw_dir=raw_dir,
                operator=args.mutate,
                seed=args.seed,
            )
        except ConfigError as e:
            print(f"drifter replay-serve: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    elif args.command == "fixture":
        from mcp_drifter.cli.fixture import capture_failed, check_failed, run_fixture_capture, run_fixture_check

        try:
            if args.fixture_command == "capture":
                statuses = run_fixture_capture(
                    fixture=args.fixture, output=args.output, config_path=args.config, server_name=args.server,
                    allow_tools=args.allow_tools, force=args.force, timeout_s=args.timeout,
                )
                raise SystemExit(1 if capture_failed(statuses) else 0)
            if args.fixture_command == "check":
                statuses = run_fixture_check(
                    fixture=args.fixture, responses=args.responses, config_path=args.config, server_name=args.server,
                    allow_tools=args.allow_tools, timeout_s=args.timeout,
                )
                raise SystemExit(1 if check_failed(statuses) else 0)
        except ConfigError as e:
            print(f"drifter fixture {args.fixture_command}: {e}", file=sys.stderr)
            raise SystemExit(4) from None
        parser.parse_args(["fixture", "--help"])
    elif args.command == "tasks":
        from mcp_drifter.cli.tasks import run_tasks_approve, run_tasks_mine

        try:
            if args.tasks_command == "mine":
                run_tasks_mine(
                    config_path=args.config, runs_dir=args.runs_dir, server=args.server, output=args.output
                )
            elif args.tasks_command == "approve":
                run_tasks_approve(args.task_id, config_path=args.config, file=args.file)
            else:
                parser.parse_args(["tasks", "--help"])
        except ConfigError as e:
            print(f"drifter tasks {args.tasks_command}: {e}", file=sys.stderr)
            raise SystemExit(4) from None
    else:
        parser.print_help(sys.stderr)
        raise SystemExit(1 if args.command else 0)


if __name__ == "__main__":
    main()
