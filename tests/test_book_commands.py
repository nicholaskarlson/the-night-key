"""Run the commands printed in the book's appendix, as a reader would type them."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from btg.cli import main

SEED_SHA = "1496afa73c2fb7bb2bd56c7af82f2daf7ceded0be55053ac1bef956b63e79691"
SEED_REPLAY = "btg replay --script replays/night_key_seed.script --story the-night-key"


def _run(command: str, *extra: str) -> int:
    return main([*shlex.split(command)[1:], *extra])


def test_lint_command() -> None:
    assert _run("btg lint --strict --story the-night-key") == 0


def test_seed_replay_command_matches_the_expected_transcript(tmp_path: Path) -> None:
    assert _run(SEED_REPLAY) == 0

    out = tmp_path / "transcript.txt"
    assert _run(SEED_REPLAY, "--expect-sha", SEED_SHA, "--out", str(out)) == 0
    expected = Path("expected_transcripts/night_key_seed.txt").read_text(encoding="utf-8")
    assert out.read_text(encoding="utf-8") == expected


def test_pack_commands_and_replay_from_the_pack(tmp_path: Path) -> None:
    pack = str(tmp_path / "the-night-key.pack.zip")
    assert main(["pack-story", "stories/the-night-key", "--out", pack]) == 0
    assert main(["verify-pack", pack]) == 0
    script = "replays/night_key_seed.script"
    assert main(["replay", "--script", script, "--pack", pack, "--expect-sha", SEED_SHA]) == 0


def test_init_story_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert _run('btg init-story stories/my_story --title "My Story"') == 0
    assert _run("btg lint --strict --story my_story") == 0


def test_replay_scripts_named_in_the_readme_exist() -> None:
    named = re.findall(r"replays/[\w.-]+", Path("README.md").read_text(encoding="utf-8"))
    assert named
    assert [name for name in named if not Path(name).exists()] == []
