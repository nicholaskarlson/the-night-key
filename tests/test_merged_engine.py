"""Behaviour that has to hold now that both books share one engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from btg.cli import main
from btg.engine import load_story, load_story_text, read_story_text
from btg.lint import lint_story
from btg.pack import _glob_match, build_pack, read_pack_story_text
from btg.replay import parse_script_file, replay_from_text


def _multi_file_story(root: Path) -> Path:
    (root / "scenes" / "extra").mkdir(parents=True)
    (root / "scenes.yaml").write_text(
        'schema_version: 1\ntitle: "Two Files"\nstart: a\nincludes:\n  - scenes/*.yaml\n',
        encoding="utf-8",
    )
    (root / "scenes" / "act1.yaml").write_text(
        'scenes:\n  - id: a\n    text: "One."\n    choices:\n      - { label: "Go", goto: b }\n',
        encoding="utf-8",
    )
    (root / "scenes" / "act2.yaml").write_text(
        '- { id: b, text: "Two.", terminal: true }\n', encoding="utf-8"
    )
    # Not matched by scenes/*.yaml on disk, so it must not be matched inside a pack either.
    (root / "scenes" / "extra" / "draft.yaml").write_text(
        '- { id: a, text: "Draft.", terminal: true }\n', encoding="utf-8"
    )
    return root


def test_multi_file_story_is_the_same_from_folder_and_pack(tmp_path: Path) -> None:
    folder = _multi_file_story(tmp_path / "two")
    pack = tmp_path / "two.pack.zip"
    build_pack(folder, pack)
    assert read_story_text(folder / "scenes.yaml") == read_pack_story_text(pack)


def test_replay_works_on_a_multi_file_story(tmp_path: Path) -> None:
    folder = _multi_file_story(tmp_path / "two")
    script = tmp_path / "go.script"
    script.write_text("0\n", encoding="utf-8")
    assert main(["replay", "--script", str(script), "--scenes", str(folder / "scenes.yaml")]) == 0


@pytest.mark.parametrize(
    ("name", "sha"),
    [
        ("day1_connected", "6c368a63c2a15d9e1dc7ff4826996ae87486d45cf591f655916f3de142bf41d9"),
        ("day1_humor", "cd13654fbaa4da31105a2d2ad0ee87c6db5fccefd658c259522c3a51062b6307"),
    ],
)
def test_book_replays_match_the_frozen_tag(name: str, sha: str) -> None:
    text = read_story_text(Path("stories/bereavement_day1/scenes.yaml"))
    script = parse_script_file(Path(f"replays/{name}.script"))
    assert replay_from_text(text, script=script)[2] == sha


@pytest.mark.parametrize(
    ("name", "pattern", "expected"),
    [
        ("scenes/act1.yaml", "scenes/*.yaml", True),
        ("scenes/extra/act1.yaml", "scenes/*.yaml", False),
        ("scenes/extra/act1.yaml", "scenes/**/*.yaml", True),
        ("scenes/act1.yaml", "scenes/**/*.yaml", True),
        ("scenes/act1.yaml", "scenes/act[12].yaml", True),
        ("other.yaml", "scenes/*.yaml", False),
    ],
)
def test_pack_globs_match_like_folders_do(name: str, pattern: str, expected: bool) -> None:
    assert _glob_match(name, pattern) is expected


def test_init_story_succeeds_under_stories_and_quotes_its_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["init-story", "stories/my_story", "--title", 'The "Big" Day']) == 0
    assert load_story(Path("stories/my_story/scenes.yaml")).title == 'The "Big" Day'


def test_lint_catches_a_start_scene_locked_by_a_stat() -> None:
    story = load_story_text(
        """schema_version: 1
start: s
scenes:
  - id: s
    text: "Locked."
    choices:
      - label: "go"
        goto: end
        requires_state: { energy: ">= 9" }
  - id: end
    text: "bye"
    terminal: true
"""
    )
    assert "START_STUCK" in {i.code for i in lint_story(story)}
