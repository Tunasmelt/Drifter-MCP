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
    assert "give NEW or --live, not both" in capsys.readouterr().err
    assert _main(monkeypatch, ["diff", str(old), "--fixture", str(corpus), "--server", SERVER]) == 2
    assert "NEW is required unless --live" in capsys.readouterr().err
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
    assert f"drifter diff: could not fetch tools/list from server {SERVER!r}:" in capsys.readouterr().err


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
    assert f"drifter diff: server {SERVER!r} did not answer tools/list within 1.5s" in capsys.readouterr().err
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
