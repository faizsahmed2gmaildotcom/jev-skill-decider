# skill-decider plugin

Ranks this profile's installed skills against a request and maintains the summaries the
ranking uses. Native Hermes plugin with two tools.

## Tools

- **`top_skills`** — one call per substantive request; returns `{name, description}` rows,
  best first, and `none: true` when nothing clears the floor. Descriptions come from each
  skill's `SKILL.md` frontmatter. Probabilities are never returned; the noise floor is the
  hardcoded `THRESHOLD = 0.05` in `scripts/skill_decider.py`.
- **`set_skills`** — `status | next | save | reset`. `save` without `name` fills the next
  pending skill; with `name` it writes that exact skill. Summaries are 30–500 words in four
  parts: What it does; When to use; Covers; Not for.

## Configuration

Settings live in Hermes' native plugin storage; the plugin keeps no settings file of its own.

Non-secret values go under `plugins.entries.skill-decider.settings` in the profile's `config.yaml`:

```yaml
plugins:
  entries:
    skill-decider:
      settings:
        protocol: systemone          # or "decide" for the LAN AutoTrust endpoint
        endpoint: https://api.typesafe.ai/v1/systemone
        model: jev-latest
        timeout_s: 120
```

Secrets go to the profile's `.env` as `SKILL_DECIDER_API_KEY` (required for `systemone`) and
`SKILL_DECIDER_AUTOTRUST_API_KEY` (optional for `decide`). `hermes plugins config skill-decider`
writes both surfaces, so the plugin needs no environment file of its own. The CLI wrappers read
the same places: they re-exec under Hermes' interpreter (newest install under `~/.hermes/installs`)
and exit with an explanation when Hermes is not installed.

`top_skills` is only exposed when the skills directory exists and the selected backend is
configured; otherwise the system prompt falls back to the normal skills index.

## State

`plugin_data_dir("skill-decider")` (profile-scoped) holds `skill-summaries.json`,
`skill-summaries.hashes.json` and `results/<timestamp>/{distribution.png,results.csv,prompt.md}`.
There is no migration from the old skill's files.

## Development

```bash
hermes plugins doctor . --ci
hermes plugins validate .
python3 -m unittest discover -s tests -v   # with Hermes' python: the tests import hermes_cli
```

The CLI wrappers `scripts/skill-decider.py` and `scripts/skill-summarizer.py` remain for
maintenance and the ported 38-check `scripts/selftest.py`; they re-exec under Hermes' interpreter,
so any python can start them.

## Design record

- `docs/adr/` — per-profile summaries; hard probability threshold; Hermes-native plugin settings.
- `references/system-one-api.md` — the two backends and their wire shapes.
- `references/eval-batches.md` — how the real-query batches were collected.
- Planning record: `JEV-DISTRIBUTION-FINDINGS.md` in the working tree.
- Ranking design is adapted from TypeSafe's skill-suggestion cookbook:
  <https://docs.typesafe.ai/cookbooks/skill_suggestion>.
