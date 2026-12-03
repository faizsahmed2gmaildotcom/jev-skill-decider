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

Settings live under the profile's `config.yaml`; no `.env` is read by the plugin.

```yaml
plugins:
  entries:
    skill-decider:
      settings:
        protocol: systemone          # or "decide" for the LAN AutoTrust endpoint
        endpoint: https://api.typesafe.ai/v1/systemone
        model: jev-latest
        api_key: "..."               # systemone; omitted -> top_skills is not exposed
        autotrust_api_key: ""        # optional for decide
        timeout_s: 120
```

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
python3 -m unittest discover -s tests -v
```

The CLI wrappers `scripts/skill-decider.py` and `scripts/skill-summarizer.py` remain for
maintenance and the ported 38-check `scripts/selftest.py`.

## Design record

- `docs/adr/` — per-profile summaries; hard probability threshold.
- `references/system-one-api.md` — the two backends and their wire shapes.
- `references/eval-batches.md` — how the real-query batches were collected.
- Planning record: `JEV-DISTRIBUTION-FINDINGS.md` in the working tree.
- Ranking design is adapted from TypeSafe's skill-suggestion cookbook:
  <https://docs.typesafe.ai/cookbooks/skill_suggestion>.
