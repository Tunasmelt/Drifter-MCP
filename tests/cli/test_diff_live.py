"""F-66 `drifter diff OLD --live`: NEW is the live server's own `tools/list`, and that is the only request made.

Done when (docs/FEATURES.md F-66): the only live request is `tools/list`, proven by a request log. The log is the
server's own, written as each frame arrives (tests/fixtures/manifest_logging_server.py); the MCP handshake
(`initialize`, `notifications/initialized`) is the connection itself, not a request about the server's tools.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from test_diff_cli import OLD_SCHEMA, SERVER, _corpus, _main, _manifest

LOGGING_SERVER = str(Path(__file__).parent.parent / "fixtures" / "manifest_logging_server.py")


def _config(tmp_path: Path, log: Path, *extra: str, timeout: float | None = None) -> Path:
    command = ", ".join(f"'{Path(p).as_posix()}'" for p in (sys.executable, LOGGING_SERVER, log, *extra))
    config = tmp_path / "drifter.yaml"
    config.write_text(f"version: 1\nservers:\n  - name: {SERVER}\n    command: [{command}]\n", encoding="utf-8")
    if timeout is not None:
        (tmp_path / "calibration.yaml").write_text(f"doctor:\n  connectivity_timeout_seconds: {timeout}\n", encoding="utf-8")
    return config


def test_live_new_is_fetched_with_tools_list_only(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path)
    log = tmp_path / "requests.log"
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    code = _main(monkeypatch, ["diff", str(old), "--live", "--config", str(_config(tmp_path, log)),
                               "--fixture", str(corpus), "--server", SERVER])

    out = capsys.readouterr().out
    assert code == 1
    # Both pages of the paginated tools/list were read: write_file is only on the second.
    assert "tool added: write_file\n" in out
    assert f"DRIFTER DIFF  {old} -> live tools/list of {SERVER!r}  (server {SERVER!r})\n" in out
    assert f"  {corpus / 'a.jsonl'}\n    BREAKS   #2 read_file: 'file_path' is a required property\n" in out
    assert log.read_text(encoding="utf-8").splitlines() == [
        "initialize", "notifications/initialized", "tools/list", "tools/list",
    ]


def test_live_and_a_new_file_together_or_neither_is_a_usage_error(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    config = _config(tmp_path, tmp_path / "requests.log")

    assert _main(monkeypatch, ["diff", str(old), str(old), "--live", "--config", str(config),
                               "--fixture", str(corpus), "--server", SERVER]) == 2
    err = capsys.readouterr().err
    assert err.startswith("usage: drifter diff ")  # the subcommand's own usage, as argparse gives it (audit)
    assert err.endswith("drifter diff: error: give NEW or --live, not both\n")
    assert _main(monkeypatch, ["diff", str(old), "--fixture", str(corpus), "--server", SERVER]) == 2
    assert capsys.readouterr().err.endswith("drifter diff: error: the following arguments are required: new\n")
    assert _main(monkeypatch, ["diff", str(old), str(old), "--config", str(config),
                               "--fixture", str(corpus), "--server", SERVER]) == 2
    assert capsys.readouterr().err.endswith("drifter diff: error: --config is used only with --live\n")
    assert not (tmp_path / "requests.log").exists()


def test_a_server_missing_from_the_config_exits_4_before_connecting(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path)
    log = tmp_path / "requests.log"
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    config = _config(tmp_path, log)
    config.write_text(config.read_text(encoding="utf-8").replace(f"name: {SERVER}", "name: other"), encoding="utf-8")

    assert _main(monkeypatch, ["diff", str(old), "--live", "--config", str(config),
                               "--fixture", str(corpus), "--server", SERVER]) == 4
    assert f"drifter diff: no server named {SERVER!r} in drifter.yaml (have: ['other'])" in capsys.readouterr().err
    assert not log.exists()


def test_a_server_that_cannot_start_exits_4(tmp_path, monkeypatch, capsys):
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    config = tmp_path / "drifter.yaml"
    config.write_text(f"version: 1\nservers:\n  - name: {SERVER}\n    command: ['{(tmp_path / 'missing-binary').as_posix()}']\n",
                      encoding="utf-8")

    assert _main(monkeypatch, ["diff", str(old), "--live", "--config", str(config),
                               "--fixture", str(corpus), "--server", SERVER]) == 4
    missing = (tmp_path / "missing-binary").as_posix()
    err = capsys.readouterr().err
    assert err.startswith(f"drifter diff: could not fetch tools/list from server {SERVER!r}: FileNotFoundError: ")
    assert err.count("\n") == 1  # one readable line, no traceback
    # The OS's own wording: POSIX names the path, Windows says "[WinError 2] The system cannot find the file specified".
    assert (missing in err) if sys.platform != "win32" else ("[WinError 2]" in err)


def test_a_server_that_never_answers_tools_list_exits_4_promptly(tmp_path, monkeypatch, capsys):
    """Timed (CLAUDE.md: shutdown paths in this codebase are proven by timing, not by passing)."""
    corpus = _corpus(tmp_path)
    log = tmp_path / "requests.log"
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    config = _config(tmp_path, log, "hang", timeout=1.5)

    started = time.monotonic()
    code = _main(monkeypatch, ["diff", str(old), "--live", "--config", str(config),
                               "--fixture", str(corpus), "--server", SERVER])
    elapsed = time.monotonic() - started

    assert code == 4
    assert capsys.readouterr().err == f"drifter diff: server {SERVER!r} did not answer tools/list within 1.5s\n"
    assert elapsed < 8, f"took {elapsed:.1f}s: the hung server was not torn down promptly"
    assert log.read_text(encoding="utf-8").splitlines() == ["initialize", "notifications/initialized", "tools/list"]


def test_an_empty_corpus_exits_4_without_a_live_connection(tmp_path, monkeypatch, capsys):
    """The corpus is read before the server is contacted: an empty corpus never costs a live connection."""
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    log = tmp_path / "requests.log"
    config = _config(tmp_path, log)
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty" / "x.jsonl").write_text("", encoding="utf-8")

    assert _main(monkeypatch, ["diff", str(old), "--live", "--config", str(config),
                               "--fixture", str(tmp_path / "empty"), "--server", SERVER]) == 4
    assert not log.exists()


def test_a_repeated_cursor_stops_at_once_instead_of_flooding_the_server(tmp_path, monkeypatch, capsys):
    """Found by audit: a server repeating `nextCursor` got ~9,000 tools/list requests in 3s, then a false timeout."""
    corpus = _corpus(tmp_path)
    log = tmp_path / "requests.log"
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    assert _main(monkeypatch, ["diff", str(old), "--live", "--config", str(_config(tmp_path, log, "samecursor")),
                               "--fixture", str(corpus), "--server", SERVER]) == 4
    assert capsys.readouterr().err == (
        f"drifter diff: server {SERVER!r} repeated tools/list cursor 'page-2'; its pagination never ends\n"
    )
    assert log.read_text(encoding="utf-8").splitlines() == [
        "initialize", "notifications/initialized", "tools/list", "tools/list",
    ]


def test_a_json_rpc_error_is_reported_readably(tmp_path, monkeypatch, capsys):
    """Found by audit: errors inside the SDK's task group printed as 'ExceptionGroup: unhandled errors ...'."""
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    assert _main(monkeypatch, ["diff", str(old), "--live", "--config",
                               str(_config(tmp_path, tmp_path / "requests.log", "errorresp")),
                               "--fixture", str(corpus), "--server", SERVER]) == 4
    assert capsys.readouterr().err == (
        f"drifter diff: could not fetch tools/list from server {SERVER!r}: MCPError: manifest store offline\n"
    )


def test_a_tool_without_an_input_schema_is_reported_readably(tmp_path, monkeypatch, capsys):
    """Found by audit: the SDK's schema check rejected the page and the user saw 'ExceptionGroup: ...'. The server
    breaks the protocol (`inputSchema` is required), and an SDK-based agent rejects the manifest too, so it is not
    guessed at: it is reported, naming the field."""
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    assert _main(monkeypatch, ["diff", str(old), "--live", "--config",
                               str(_config(tmp_path, tmp_path / "requests.log", "noschema")),
                               "--fixture", str(corpus), "--server", SERVER]) == 4
    assert capsys.readouterr().err == (
        f"drifter diff: server {SERVER!r} answered tools/list with a result the MCP schema rejects "
        "(tools.0.inputSchema: Field required); an MCP client rejects it too\n"
    )


def test_a_server_that_never_finishes_initialize_names_initialize(tmp_path, monkeypatch, capsys):
    """Timed. Found by audit: the message said tools/list when the handshake never finished."""
    corpus = _corpus(tmp_path)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    started = time.monotonic()
    code = _main(monkeypatch, ["diff", str(old), "--live", "--config",
                               str(_config(tmp_path, tmp_path / "requests.log", "hanginit", timeout=1.5)),
                               "--fixture", str(corpus), "--server", SERVER])
    elapsed = time.monotonic() - started
    assert code == 4
    assert capsys.readouterr().err == f"drifter diff: server {SERVER!r} did not answer initialize within 1.5s\n"
    assert elapsed < 8, f"took {elapsed:.1f}s"


def test_ctrl_c_exits_130_without_a_traceback(tmp_path, monkeypatch, capsys):
    import mcp_drifter.cli.diff as diff_cli

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(diff_cli, "run_diff", interrupted)
    old = _manifest(tmp_path, "old.json", OLD_SCHEMA)
    assert _main(monkeypatch, ["diff", str(old), "--live", "--fixture", str(tmp_path), "--server", SERVER]) == 130
    assert capsys.readouterr().err == "drifter diff: cancelled\n"
