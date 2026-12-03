# Collecting skill-decision batches from real chats

Use when populating `scripts/results/` with real user requests for threshold or metric
calibration. One run directory per prompt is the evidence; the CSVs are not a ranking
test until gold labels exist.

## Where the prompts live

WebUI/TUI chat transcripts are `$HERMES_HOME/webui/sessions/*.json`. `_index.json` is
metadata only. Each session is a dict with `session_id`, `title`, `updated_at`, and
`messages`. A user turn is `messages[].role == "user"`; take its `content` — the raw
text the user typed. Do **not** use `api_content`, which carries the workspace prefix
and any injected mode block (Ponytail, etc.). Per-message epoch seconds live in
`messages[].timestamp`.

Per-profile chats are authoritative in `<hermes_home>/state.db` and
`<hermes_home>/profiles/<name>/state.db`: SQLite tables `sessions` and `messages`, with
`messages.role='user'`, `messages.content`, epoch `messages.timestamp`, and
`sessions.source` (`webui`, `tui`, `cron`, `subagent`). The shared webui store is not per
profile, so a multi-profile request means querying every profile's state.db and
deduplicating prompt text (and session ids) against the webui JSON — one conversation can be
mirrored in both stores. A profile's `sessions/` dir often holds request dumps, not message
lists.

## Selection rules that keep a batch honest

- Window by `messages[].timestamp` (fall back to `updated_at`), not by file mtime.
- Deduplicate exact text **across sessions** — the same prompt often appears in two
  chats, and a duplicate is not a distinct sample.
- Cap prompts per chat (two is a good default) so one long session cannot dominate the
  batch's topic distribution.
- Exclude, and state the exclusions in the write-up:
  - system-injected user messages (start with `[`, contain `BATCH COMPLETE`);
  - agreement-only planning replies (two or more `I agree`);
  - pure anaphoric continuations (`Try again`, `How many entries...`,
    `Have you considered...`) — unclassifiable without the prior turn.
- Seed the RNG and save the chosen list as JSON (`text`, `timestamp`, `session_id`,
  `title`) so the batch is reproducible and auditable.
- Skip `sessions.source='subagent'` children and the currently running session: a delegated
  child's context is not a user turn.
- Drop scheduler payloads: cron/gateway profiles store the job prompt as `role='user'`, often
  prefixed `[IMPORTANT:`. They are not human requests; count how many were dropped and say so.
- Report pool size, chat count and per-profile counts. A seven-day window can yield only a few
  dozen turns, so "take 10 random" often means sampling most of the filtered pool.
- Distribute a multi-profile batch by profile. Use equal quotas where the data allows; a profile
  with only cron payloads or already-selected text contributes zero — report that instead of
  padding from another profile, and keep `profile` on every saved row.

## Running the batch

- Launch the decider with the interpreter named in SKILL.md (`/usr/bin/python3` where
  matplotlib is present). Do **not** spawn it with `sys.executable` from a harness
  heredoc: the harness interpreter can differ from the documented one, and a missing
  matplotlib kills every call at import before any request is sent. Confirm the
  interpreter with a one-line import check before looping.
- Pass each prompt as a single argv element (`subprocess.run([python, script, prompt])`),
  never through a shell string; prompts contain quotes, backticks and newlines.
- Run calls sequentially. A full-corpus `systemone` call measured ~15.6k input tokens,
  so ten prompts cost roughly $0.007 and about a second each.
- Verify the batch: snapshot the results directory names before the loop, then assert
  one new directory per prompt, each with the three artifacts, the expected option
  count, and `prompt.md` containing the same query text.

## Reading the batch back

`results.csv` is always the full distribution — every option including `none`, sorted
by probability — regardless of the `--threshold` and `-n` used for that call; those
values affect stdout and the exit code only. `prompt.md` is the attributable record:
protocol, requested and answered model, option count, query, threshold, limit, usage.

Accuracy still needs a gold label. Keep context-bound continuations in a separate
**ambiguous** stratum instead of scoring their top-1 as wrong.
