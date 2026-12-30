"""Offline, seeded starter-story generator (`btg generate`).

A story *kit* (`data/generator/<genre>.yaml`) holds the prose: places, twists, complications.
This module holds the shape: which scenes exist, what each choice costs, and what it opens later.

The same genre and seed always give byte-identical output, on every platform and Python version.
"""

from __future__ import annotations

import hashlib
import json
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from pathlib import Path
from string import Template
from typing import Any, TypeVar

import yaml

from .engine import load_story_text
from .lint import lint_story

T = TypeVar("T")

CAREFUL_COST = 2  # energy spent on a careful search
CORNER_GUILT = 2  # guilt gained by cutting a corner
BARGAIN_GUILT = 4  # guilt at which a shady bargain becomes possible
REFUSE_GUILT = 6  # guilt at which your ally will no longer stand with you

STOP_LABEL = "Stop searching, and act on what you have."


@dataclass(frozen=True)
class GeneratedStory:
    genre: str
    seed: int
    title: str
    scenes_text: str
    readme_text: str


@dataclass(frozen=True)
class _Choice:
    label: str
    goto: str
    requires: tuple[str, ...] = ()
    forbids: tuple[str, ...] = ()
    needs: dict[str, str] = field(default_factory=dict)
    delta: dict[str, int] = field(default_factory=dict)
    sets: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Scene:
    scene_id: str
    text: str
    choices: tuple[_Choice, ...] = ()


@dataclass(frozen=True)
class _Act:
    heading: str
    note: str
    scenes: tuple[_Scene, ...]


def list_genres() -> list[str]:
    """Every packaged story kit is a genre."""
    kits = resources.files("btg").joinpath("data/generator")
    return sorted(p.name[: -len(".yaml")] for p in kits.iterdir() if p.name.endswith(".yaml"))


@cache
def _load_kit(genre: str) -> dict[str, Any]:
    """Load a kit. The result is shared, so treat it as read-only."""
    path = resources.files("btg").joinpath(f"data/generator/{genre}.yaml")
    kit = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(kit, dict):
        raise ValueError(f"story kit '{genre}' must be a mapping")
    return kit


class _Dice:
    """Named, seeded picks.

    Python only promises stable output across versions for `random.random()`, not for `choice()`
    or `shuffle()`, so picks come from sha256 instead. Naming each pick keeps them independent.
    """

    def __init__(self, genre: str, seed: int) -> None:
        self._key = f"{genre}:{seed}"

    def _roll(self, name: str) -> int:
        return int(hashlib.sha256(f"{self._key}:{name}".encode()).hexdigest(), 16)

    def pick(self, name: str, options: Sequence[T]) -> T:
        return options[self._roll(name) % len(options)]

    def shuffled(self, name: str, options: Sequence[T]) -> list[T]:
        order = sorted(range(len(options)), key=lambda i: self._roll(f"{name}:{i}"))
        return [options[i] for i in order]


def _slots(kit: dict[str, Any], setting: dict[str, Any], dice: _Dice) -> dict[str, str]:
    """Build the ${...} values. Every slot also exists with a leading capital, as ${Ally}."""
    slots = {
        "setting": setting["name"],
        "at_setting": setting["at"],
        "final_place": setting["final_place"],
        "ally_role": setting["ally_role"],
        "rival_role": setting["rival_role"],
    }
    if "prize" in setting:
        slots["prize"] = setting["prize"]
    cast = dice.shuffled("cast", kit["cast"])
    for role, person in zip(("ally", "rival", "third"), cast, strict=False):
        slots[role] = person["name"]
        for form in ("sub", "obj", "pos"):
            slots[f"{role}_{form}"] = person[form]
    return slots | {k[0].upper() + k[1:]: v[0].upper() + v[1:] for k, v in slots.items()}


def _fill(value: Any, slots: dict[str, str], where: str) -> Any:
    """Fill ${slots} in every string of a nested kit value."""
    if isinstance(value, str):
        try:
            return Template(value).substitute(slots)
        except (KeyError, ValueError) as e:
            raise ValueError(f"story kit '{where}': bad ${{slot}} {e} in: {value[:60]}") from e
    if isinstance(value, list):
        return [_fill(v, slots, where) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, slots, where) for k, v in value.items()}
    return value


def _build_acts(
    kit: dict[str, Any],
    setting: dict[str, Any],
    twist: dict[str, Any],
    trouble: dict[str, Any],
    detour: dict[str, Any],
    places: list[dict[str, Any]],
    clues: list[dict[str, Any]],
    roams: bool,
) -> tuple[_Act, ...]:
    who, why, how = (twist[k]["flag"] for k in ("who", "why", "how"))
    pause_id = f"pause_{detour['id']}"
    meet = _Choice(kit["meet_label"], "meet_ally")

    act1 = (
        _Scene(
            "opening",
            setting["opening"],
            (
                _Choice(
                    kit["look_label"],
                    "first_look",
                    delta={"energy": -1},
                    sets=("read_the_room",),
                ),
                meet,
            ),
        ),
        _Scene("first_look", twist["omen"], (meet,)),
        _Scene(
            "meet_ally",
            kit["meet_text"],
            (
                _Choice(kit["confide_label"], "base", sets=("trusted_ally",)),
                _Choice(kit["distance_label"], "base", delta={"energy": 1}),
            ),
        ),
    )

    # Where each stop leads next. A roaming story always returns to base; a trail moves on.
    stops = [f"search_{p['id']}" for p in places]
    after: list[tuple[str, str]]
    if roams:
        after = [(setting["back_label"], "base")] * 3
        pause_exit = "base"
        base_choices = [
            _Choice(p["go"], stop, forbids=(clue["flag"],))
            for p, stop, clue in zip(places, stops, clues, strict=True)
        ]
        base_choices.append(_Choice(detour["go"], pause_id, forbids=("took_detour",)))
    else:
        after = [
            (places[1]["go"], stops[1]),
            (detour["go"], pause_id),
            (STOP_LABEL, "trouble"),
        ]
        pause_exit = stops[2]
        base_choices = [_Choice(places[0]["go"], stops[0])]
    base_choices.append(_Choice(STOP_LABEL, "trouble"))

    act2 = [_Scene("base", setting["hub"], tuple(base_choices))]
    meter = "Energy left: {energy}."
    if not roams:
        meter += " There will be no coming back this way."
    for place, stop, clue, (next_label, next_id) in zip(places, stops, clues, after, strict=True):
        found_id = f"found_{place['id']}"
        leave_label = "Leave it alone for now." if roams else "Leave it alone, and move on."
        act2.append(
            _Scene(
                stop,
                f"{place['text']}\n{meter}",
                (
                    _Choice(
                        f"{place['careful']} ({CAREFUL_COST} energy)",
                        found_id,
                        needs={"energy": f">= {CAREFUL_COST}"},
                        delta={"energy": -CAREFUL_COST},
                        sets=(clue["flag"],),
                    ),
                    _Choice(
                        place["corner"],
                        found_id,
                        delta={"guilt": CORNER_GUILT},
                        sets=(clue["flag"],),
                    ),
                    _Choice(leave_label, next_id),
                ),
            )
        )
        act2.append(
            _Scene(found_id, f"{place['found']}\n{clue['text']}", (_Choice(next_label, next_id),))
        )
    effect = {"energy": 1} if detour["effect"] == "rest" else {"guilt": -2}
    act2.append(
        _Scene(
            pause_id,
            detour["text"],
            (
                _Choice(
                    detour["take"],
                    pause_exit,
                    delta=effect,
                    sets=("took_detour",) if roams else (),
                ),
                _Choice(detour["skip"], pause_exit),
            ),
        )
    )

    finish = (_Choice(kit["finish_label"], "showdown"),)
    act3 = (
        _Scene(
            "trouble",
            trouble["text"],
            (
                _Choice(twist["how"]["label"], "way_hidden", requires=(how,), sets=("got_ahead",)),
                _Choice(trouble["foresee_label"], "way_foreseen", requires=("read_the_room",)),
                _Choice(
                    trouble["ally_label"],
                    "way_ally",
                    requires=("trusted_ally",),
                    sets=("ally_took_risk",),
                ),
                _Choice(trouble["push_label"], "way_forced", delta={"guilt": CORNER_GUILT}),
            ),
        ),
        _Scene("way_hidden", twist["how"]["result"], finish),
        _Scene("way_foreseen", trouble["foresee_text"], finish),
        _Scene("way_ally", trouble["ally_text"], finish),
        _Scene("way_forced", trouble["push_text"], finish),
    )

    alone = _Choice(twist["alone"]["label"], "ending_alone", requires=(who,))
    walk = _Choice(kit["walk_label"], "ending_walk_away")
    together = twist["together"]["label"]
    act4 = (
        _Scene(
            "showdown",
            twist["finale"],
            (
                _Choice(twist["quiet"]["label"], "ending_quiet", requires=("got_ahead",)),
                _Choice(
                    together,
                    "ending_together",
                    requires=(who, "ally_took_risk"),
                    needs={"guilt": f"< {REFUSE_GUILT}"},
                ),
                _Choice(
                    together,
                    "ally_refuses",
                    requires=(who, "ally_took_risk"),
                    needs={"guilt": f">= {REFUSE_GUILT}"},
                ),
                alone,
                _Choice(
                    twist["bargain"]["label"],
                    "ending_bargain",
                    requires=(why,),
                    needs={"guilt": f">= {BARGAIN_GUILT}"},
                ),
                _Choice(twist["wrong"]["label"], "ending_wrong", forbids=(who, "got_ahead")),
                walk,
            ),
        ),
        _Scene("ally_refuses", kit["refuse_text"], (alone, walk)),
    )

    endings = tuple(
        _Scene(f"ending_{name}", twist[name]["text"])
        for name in ("quiet", "together", "alone", "bargain", "wrong")
    ) + (_Scene("ending_walk_away", kit["walk_text"]),)

    search_note = (
        "Three places to search, in any order. A careful search costs energy. "
        if roams
        else "Three places to search, one after another. A careful search costs energy. "
    ) + "Cutting a corner costs nothing now, but it raises guilt, and guilt is remembered."
    return (
        _Act(
            "ACT 1: Arrival", "Looking around first, or trusting your ally, pays off later.", act1
        ),
        _Act("ACT 2: The search", search_note, tuple(act2)),
        _Act(
            "ACT 3: Trouble", "Up to four ways through. What you did earlier decides which.", act3
        ),
        _Act(
            "ACT 4: The showdown",
            "The choices on offer depend on clues, trust and guilt. "
            "Your ally's choice is here twice: guilt decides which one the player gets.",
            act4,
        ),
        _Act(
            "ENDINGS", "Six of them. Rewrite these first: they are what players remember.", endings
        ),
    )


def _quoted(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # a JSON string is also a valid YAML string


def _comment(text: str, indent: str = "") -> list[str]:
    return [f"{indent}# {line}" for line in textwrap.wrap(text, 86)]


def _emit_scene(scene: _Scene) -> list[str]:
    out = [f"  - id: {scene.scene_id}"]
    if not scene.choices:
        out.append("    terminal: true")
    out.append("    text: >")
    for i, para in enumerate(filter(None, scene.text.split("\n"))):
        if i:
            out.append("")
        out.extend(
            f"      {line}"
            for line in textwrap.wrap(para, 86, break_long_words=False, break_on_hyphens=False)
        )
    if scene.choices:
        out.append("    choices:")
    for ch in scene.choices:
        out.append(f"      - label: {_quoted(ch.label)}")
        out.append(f"        goto: {ch.goto}")
        if ch.requires:
            out.append(f"        requires_flags: [{', '.join(ch.requires)}]")
        if ch.forbids:
            out.append(f"        forbids_flags: [{', '.join(ch.forbids)}]")
        if ch.needs:
            gates = ", ".join(f"{k}: {_quoted(v)}" for k, v in ch.needs.items())
            out.append(f"        requires_state: {{ {gates} }}")
        if ch.delta:
            changes = ", ".join(f"{k}: {v:+d}" for k, v in ch.delta.items())
            out.append(f"        delta: {{ {changes} }}")
        if ch.sets:
            out.append(f"        sets_flags: [{', '.join(ch.sets)}]")
    return out


def generate_story(genre: str, seed: int, *, title: str = "") -> GeneratedStory:
    """Generate one complete, lint-clean story. Same genre + seed + title => same text."""
    genres = list_genres()
    if genre not in genres:
        raise ValueError(f"Unknown genre '{genre}'. Choose one of: {', '.join(genres)}")
    if seed < 0:
        raise ValueError("--seed must be 0 or higher")

    raw = _load_kit(genre)
    dice = _Dice(genre, seed)
    raw_setting = dice.pick("setting", raw["settings"])
    slots = _slots(raw, raw_setting, dice)

    kit = _fill({k: v for k, v in raw.items() if k not in ("cast", "settings")}, slots, genre)
    setting = _fill(raw_setting, slots, genre)
    twist = dice.pick("twist", kit["twists"])
    trouble = dice.pick("trouble", kit["complications"])
    detour = dice.pick("detour", kit["detours"])
    places = dice.shuffled("places", setting["places"])[:3]
    clues = dice.shuffled("clues", [twist["who"], twist["why"], twist["how"]])
    roams = dice.pick("shape", (True, False))
    title = " ".join(title.split())
    final_title = title or dice.pick("title", setting["titles"])

    acts = _build_acts(kit, setting, twist, trouble, detour, places, clues, roams)

    flags = [
        ("read_the_room", "opens an easy way through in Act 3"),
        ("trusted_ally", "lets your ally help in Act 3"),
        (twist["who"]["flag"], "clue: who is behind it. Opens two endings, closes one"),
        (twist["why"]["flag"], "clue: why it happened. Opens the bargain"),
        (twist["how"]["flag"], "clue: how it was done. Opens the hidden way in Act 3"),
        ("got_ahead", "you took the hidden way. Opens the quiet ending"),
        ("ally_took_risk", "your ally paid a price for you. Opens the ending together"),
    ]
    if roams:
        flags.append(("took_detour", "the quiet moment in Act 2 only happens once"))

    command = f"btg generate --genre {genre} --seed {seed}"
    if title:
        command += f" --title {_quoted(title)}"
    cast = [
        (slots["ally"], slots["ally_role"]),
        (slots["rival"], slots["rival_role"]),
        (slots["third"], "the one it is all about"),
    ]

    width = max(len(name) for name, _ in flags)
    lines = [
        f"# Starter story made with: {command}",
        "# It is yours now. Change anything, then run: btg lint --strict",
        "#",
        "# Cast (find and replace a name to recast it):",
        *(f"#   {name}: {role}" for name, role in cast),
        "",
        "schema_version: 1",
        f"title: {_quoted(final_title)}",
        "start: opening",
        "",
        "# What the story remembers. Each of these changes something later on.",
        "flags:",
        *(f"  - {name:<{width}}  # {note}" for name, note in flags),
        "",
        "scenes:",
    ]
    for act in acts:
        lines += [f"  # {'-' * 84}", f"  # {act.heading}", *_comment(act.note, "  "), ""]
        for scene in act.scenes:
            lines += [*_emit_scene(scene), ""]
    scenes_text = "\n".join(lines).rstrip("\n") + "\n"

    issues = lint_story(load_story_text(scenes_text, source=f"{genre}-{seed}"))
    if issues:
        raise ValueError(f"story kit '{genre}' made a story that fails lint: {issues[0].message}")

    readme_text = _readme(final_title, kit["about"], command, cast, twist["summary"], kit["remix"])
    return GeneratedStory(genre, seed, final_title, scenes_text, readme_text)


_README = """# {title}

{about} A starter story made with:

```bash
{command}
```

## Play it, change it, check it

From this folder:

```bash
btg play scenes.yaml
btg lint --strict scenes.yaml
```

Open `scenes.yaml` in any text editor. Every scene in it is yours to rewrite.

## Make it yours

- Rename the cast with find and replace: {names}.
- Rewrite the six endings first, then the opening. The middle will follow.
{remix}
- Then change this README, so that it describes your story and not the starter.

## Spoilers: how it works

**The secret:** {summary}

| Ending | How a player gets there |
| --- | --- |
| `ending_quiet` | Finds *how* it was done, and takes the hidden way in Act 3 |
| `ending_together` | Finds *who*, lets {ally} take the risk, keeps guilt under {refuse} |
| `ending_alone` | Finds *who* is behind it, and speaks up without help |
| `ending_bargain` | Finds *why*, and has guilt of {bargain} or more |
| `ending_wrong` | Never finds *who*, and guesses |
| `ending_walk_away` | Always possible |

With guilt of {refuse} or more, {ally} refuses to stand with the player (`ally_refuses`).

## Share it

Pack this folder with `btg pack-story`. The steps are in `docs/sharing.md`.
"""


def _readme(
    title: str,
    about: str,
    command: str,
    cast: list[tuple[str, str]],
    summary: str,
    remix: list[str],
) -> str:
    return _README.format(
        title=title,
        about=about,
        command=command,
        names=", ".join(name for name, _ in cast),
        ally=cast[0][0],
        summary=summary,
        remix="\n".join(f"- {idea}" for idea in remix),
        refuse=REFUSE_GUILT,
        bargain=BARGAIN_GUILT,
    )


def write_generated_story(directory: Path, story: GeneratedStory, *, force: bool = False) -> Path:
    """Write scenes.yaml and README.md into `directory`. Returns the scenes.yaml path."""
    directory = directory.expanduser()
    files = {
        directory / "scenes.yaml": story.scenes_text,
        directory / "README.md": story.readme_text,
    }
    for path in files:
        if path.exists() and not force:
            raise ValueError(f"Refusing to overwrite existing file: {path} (use --force)")
    directory.mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    return directory / "scenes.yaml"
