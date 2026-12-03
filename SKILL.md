---
name: skill-decider
description: Use when picking which skill handles a user request.
version: 0.1.0
author: faizsahmed
license: MIT
platforms: [linux]
---

# Skill Decider

A Jev decision model ranks this profile's skills against a request and returns the most likely
ones by name. Two backends are supported, selected explicitly by `SYSTEM_ONE_PROTOCOL`: the
AutoTrust model on the LAN (`decide`) and TypeSafe's cloud System One API (`systemone`). It
decides *which* skill applies; it never runs the skill itself. Wire formats, auth and context
limits are in `references/system-one-api.md`.

`$SKILL_DIR` below is the `skill_dir` reported by `skill_view(name='skill-decider')`:

```bash
SUMMARIZER="$SKILL_DIR/scripts/skill-summarizer.py"
DECIDER="$SKILL_DIR/scripts/skill-decider.py"
```

The decider imports matplotlib, so run it with an interpreter that can import it. On this
machine the Hermes venv's `python3` cannot; `/usr/bin/python3` can.

## When to run it

Run `$DECIDER` when the request asks for work — files, code, data, research, media, tools — or
names a capability you are unsure maps to a skill.

Skip it for greetings, acknowledgements, thanks, clarifications, plain factual questions
answerable without tools, and turns that continue a flow where a skill is already loaded.

## Deciding

```bash
/usr/bin/python3 "$DECIDER" "convert these invoices to xlsx and email them"
```

Stdout holds candidate names, most likely first, with no probabilities. `none` is one of those
candidates: when it appears, the decision is that no skill applies — answer directly instead of
loading anything. Otherwise load the **top name only** with `skill_view(name)`. Switch to the
runner-up only if the first turns out wrong; never load all of them.

| exit | meaning | what to do |
|------|---------|------------|
| 0 | names printed | use the first; `none` means no skill fits |
| 4 | nothing clears the probability threshold | no skill fits; answer directly |
| 5 | summaries incomplete or stale | run *Keeping summaries current*, then retry |
| 1 | bad arguments, unreachable Jev, malformed response | report it; do not guess |

`-n N` prints up to N names (default 5). `--threshold 0.1` moves the noise floor.

## Keeping summaries current

Exit 5 means the corpus moved: a skill was added, removed, or edited. Regenerate before
querying again. Re-check `--status` before starting a long batch rather than trusting a check
from earlier in the session: the background curator rewrites `SKILL.md` files while you work,
which marks their summaries stale and blocks every call. Loop until `--fetch-next` exits 3:

```bash
python3 "$SUMMARIZER" --fetch-next --limit 5   # names, one per line; exit 3 = done
```

For each returned name:

1. `skill_view(name)` and read the whole `SKILL.md`. It refuses disabled skills and skills unsupported on this platform: read their `SKILL.md` straight from disk instead of skipping them, because an unsummarized skill keeps the decider at exit 5 for every request.
2. Write the summary (shape below) to a scratch file.
3. `python3 "$SUMMARIZER" --save NAME FILE` — `--save` takes the skill name, so it is safe when
   handling several skills at once. `--save-next FILE` saves to the next pending skill when you
   work strictly in fetch order.

Both save options accept a file path or `-` for stdin. A rejected summary exits 2, prints the
word count and writes nothing: shorten it and save again. Never write a summary without
reading the skill first.

### Summary shape

Four parts, 30–500 words, no commands, flags, file paths or code blocks — Jev needs *when*,
not *how*:

- **What it does** — one line.
- **When to use** — the phrasings a user would actually type.
- **Covers** — capabilities and domains it owns.
- **Not for** — the adjacent task it is usually confused with.

## Maintenance

```bash
python3 "$SUMMARIZER" --status        # "12/76 summarized, 64 unsummarized, 2 stale"
python3 "$SUMMARIZER" --reset NAME    # regenerate one summary
python3 "$SUMMARIZER" --reset-all     # regenerate everything
```

Replacing a current summary needs no reset: `--save NAME` overwrites it.

## Files

- `$HERMES_HOME/skill-summaries.json` — state for the active profile, one real file per profile.
- `$HERMES_HOME/skill-summaries.hashes.json` — `SKILL.md` hashes; a mismatch marks the summary stale.
- `.env` — `SYSTEM_ONE_PROTOCOL` (`decide` or `systemone`), `SYSTEM_ONE_ENDPOINT`,
  `SYSTEM_ONE_API_KEY`, `AUTOTRUST_API_KEY`, `SYSTEM_ONE_MODEL`, `SYSTEM_ONE_TIMEOUT_S`;
  process environment wins, including an explicit empty value.
- `scripts/results/<timestamp>/` — one directory per call that received a distribution:
  `distribution.png` (per-option bar chart), `results.csv`
  (`skill,path,probability,confidence_pct`, same descending order), `prompt.md` (the
  exact request body plus protocol/model/usage metadata). Every option, including
  `none`, is present regardless of `--threshold`/`-n`; those affect stdout and the exit
  code only. Written on exit 0 and 4 only; best-effort, so a write failure warns and
  never changes the exit code. `SKILL_DECIDER_RESULTS_DIR` overrides the location.
- Disabled skills come from `skills.disabled` and `skills.platform_disabled[platform]` in the
  profile's `config.yaml`. They are summarized like everything else but never offered.

## Populating results for calibration

Read `references/eval-batches.md` before collecting a batch over real prompts: where the
transcripts live, how to keep the sample honest, which interpreter to launch with, and
how to verify one run directory per prompt.

## Maintaining this skill

Run `/usr/bin/python3 "$SKILL_DIR/scripts/selftest.py"` after any change to the scripts. It drives both protocols and both exit-code paths against a stub server with no network access, and asserts the run-directory artifacts (chart, CSV order and columns, prompt capture), so a passing run means the parsing, protocol, state, ranking and capture paths are still intact.

Put a reject-path stub fixture strictly below the threshold: the filter is `>=`, so a probability equal to `--threshold` passes and the test asserts the wrong exit code. The same applies to an include-on-the-floor test — keep it explicitly equal, and keep the neighbouring reject fixture below.

To see Jev's real probability shape, point `HERMES_HOME` at a throwaway directory holding two or three seeded skills — never probe against profile state, and never treat a small-option probe as calibration. A three-option distribution puts almost all mass on one option; an 82-option corpus spreads it, so `DEFAULT_THRESHOLD` must be re-checked against the real corpus before exit 4 can be trusted.

Token accounting is the same trap. A two- or three-option probe understates per-skill cost because fixed request overhead dominates it (a 3-option probe implied 1.7 chars/token; the real 82-skill manifest measured 4.45 chars/token, 18,733 input tokens). Budget context by sending the real corpus once and reading `usage.input_tokens`, never by extrapolating from a probe.

Wire protocol, context limits and measured corpus cost for the cloud System One backend are in `references/system-one-api.md` — read it before adding or changing a backend. Before trusting a provider's prose docs, fetch its OpenAPI document and send one small live request: the schema settles the auth header, request fields and response shape, and the response confirms the account's credential works. A URL that "looks like" another provider's is not evidence either way.

## Notes

- The decider's precondition is a fully summarized corpus, so seeding is blocking, not optional.
- The threshold is the only filter. `none` competes for the same slots: it appears when it
  clears the threshold and `-n`, and then the answer is "no skill applies".
- Probabilities are never printed. Do not ask for them; a low top score yields exit 4.
- The `systemone` backend bills per call: a 68-option corpus measured ~15.6k input tokens, about
  $0.0007 at $42/Btok. Do not call it casually just to inspect the skill list.
