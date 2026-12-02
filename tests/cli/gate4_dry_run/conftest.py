"""Shared setup for the Gate 4 persona dry runs.

F-58 made `drifter init` read `~/.claude.json`, so a persona's scenario must not depend on the machine's real home
directory (found when one persona's "nothing configured anywhere" run counted the test machine's own file).
"""

import pytest


@pytest.fixture(autouse=True)
def _hermetic_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home
