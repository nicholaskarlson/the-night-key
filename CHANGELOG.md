# Changelog

## Unreleased

- Fix: `btg replay --script replays/night_key_seed.script --story the-night-key`, as printed in the book, works. Replay of a multi-file story used to work only with `--pack`.
- Fix: the README and BOOK.md replay examples name a script that exists.
- Fix: `btg init-story stories/NAME` returned an error code after succeeding, and a title containing quotes produced broken YAML.
- Packaging: `license` in `pyproject.toml` uses the current format. setuptools warns that it will stop supporting the old one in February 2027.
- Engine: `src/btg` is now identical to `storygame-engine`, which adds `btg generate`. The generator's own tests and guide live there.
- Saves: a save made from the multi-file story with an earlier version needs `btg resume --force` once, because saves now notice changes in the act files too.
- Engine: numeric choice gating via `requires_state` / `forbids_state` for the five state fields.
- Engine: deterministic scene-text templating (`{day}`, `{energy}`, `{support}`, `{guilt}`, `{warmth}`, `{flags}`) with lint guardrails.
- Engine: multi-file stories via `includes:` (with deterministic glob expansion).
- Engine: pack-aware `includes:` so `--pack` workflows match on-disk behavior.
- Docs: clarified this repo as the book companion (engine + anchor story).

## 0.1.0

- Initial public release of the `btg` engine plus *The Night Key* seed story and book scaffolding.
