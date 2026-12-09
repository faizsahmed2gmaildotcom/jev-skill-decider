# 0003 — Settings come from Hermes' native plugin storage

**Status**: accepted (2026-12-09)

## Context

The plugin originally carried its own `.env` reader (`scripts/_skill_common.py`) so the
standalone CLI wrappers worked outside Hermes, and `hermes plugins config skill-decider` looked
like it did nothing: the secret it wrote to the profile's `.env` (`SKILL_DECIDER_API_KEY`) was
never read, because the plugin only read `plugins.entries.skill-decider.settings`.

## Decision

Use the storage Hermes already provides for native plugins, and drop the plugin's own:

- non-secret settings (`protocol`, `endpoint`, `model`, `timeout_s`) live under
  `plugins.entries.skill-decider.settings` in the profile's `config.yaml`;
- secrets live in the profile's `.env` as `SKILL_DECIDER_API_KEY` and
  `SKILL_DECIDER_AUTOTRUST_API_KEY`, declared with explicit `env:` in `plugin.yaml` so the names
  cannot drift;
- the scripts read the same two places through `hermes_cli.config` (`load_config`,
  `get_env_value`), so nothing parses `config.yaml` or `.env` itself; the CLI wrappers re-exec
  under Hermes' interpreter when the caller's python cannot import it.

## Alternatives rejected

- *Keep the plugin-local `.env`* — a second settings system that `hermes plugins config` never
  writes; it is how the "configured but still hidden" failure happened.
- *Parse `config.yaml` and `.env` in the scripts* — a third copy of Hermes' resolution rules
  (profiles, `.env` precedence, secret scoping) that drifts the moment Hermes changes them.
- *Store secrets in `config.yaml`* — Hermes marks `type: secret` fields as living in `.env`; a
  plain-string copy in `config.yaml` would duplicate the key in a file the schema only warns about.
- *Let `hermes plugins config` write a JSON of everything* — no such surface exists; Hermes owns
  the layout.

## Consequences

- One storage system, shared by tools, CLI wrappers and the settings editor.
- Running the CLI wrappers no longer needs a local settings file and no longer depends on the
  caller's interpreter: the wrappers re-exec under Hermes' python and stop with an explanation
  when Hermes is not installed. Settings are read through `hermes_cli` in both modes.
- The legacy `SYSTEM_ONE_*` / `AUTOTRUST_API_KEY` names are deleted rather than kept as aliases:
  aliases are what let the two storage systems disagree silently.
