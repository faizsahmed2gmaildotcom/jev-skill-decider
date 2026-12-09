# System One API (cloud TypeSafe backend)

Verified against the TypeSafe docs (API reference, Models, errors, Confidence) and live probes
with the account's key. Use when adding or changing a decision backend for this skill.

## Two protocols — select explicitly, never sniff

| | AutoTrust LAN | TypeSafe cloud |
|---|---|---|
| URL | `POST http://192.168.1.42:8000/v1/decide` | `POST https://api.typesafe.ai/v1/systemone` |
| Auth | none (keyless) | `Authorization: Bearer <SKILL_DECIDER_API_KEY>` |
| Body | `{kind:"choice", state, question, options, strategy:"single", thinking:"off"}` | `{model, state, questions:{skill:{type:"choice", instructions, criteria:{name: description|null}}}}` |
| Response | `{options, probabilities}` index-aligned | `{model, answers:{skill:{type, choice, confidence, probabilities:{name: p}}}, usage}` |

Pick the backend with an explicit protocol setting (`protocol: decide|systemone` under
`plugins.entries.skill-decider.settings`),
not by inspecting the URL, host, or response shape: new providers appear continuously and a
sniffing heuristic that guesses wrong does so silently. Each backend gets its own default
endpoint and its own credential (`SKILL_DECIDER_API_KEY`, `SKILL_DECIDER_AUTOTRUST_API_KEY` in
the profile's `.env`); the LAN header is sent only when its key is set, so the current keyless
behaviour is preserved.

## Request details

- `model` is required. `jev-latest` is an alias for the current stable release; `GET /v1/models`
  lists what the account can use. Log the `model` field returned by the response — an alias moves
  and calibration depends on the version that actually answered.
- `criteria` maps choice name to a description (string, object, array, or `null`). `null` is
  accepted; the name alone becomes the description. TypeSafe's own skill-suggestion cookbook puts
  the skill descriptions here and the user turn in `state`.
- Choice cap: `criteria` has `maxProperties: 255`, so a corpus of more than 254 options cannot be
  one Choice question.
- `state` accepts a string, object, or array, and is required even when empty.

## Payload shape (measured, n=1)

Both shapes are legal and cost essentially the same tokens (±122):

- **A**: `state` = the `--- name ---` summary manifest, `criteria` = names only (`null` values).
- **B**: `state` = the user request, `criteria` = full summaries (TypeSafe's cookbook shape).

On one invoice-routing query A put 0.58 on the top skill; B split 0.34/0.28/0.28 across three
rivals. Treat that as a smoke test, not evidence — one query proves nothing. The decider uses A
so both backends see the same information layout, which keeps their decisions comparable.

## Context limits

- 64k tokens per request and 32k tokens per question (`state` + one question).
- `TypeSafe-Danger-Zone-Long-Context: true` raises both to 262k; same per-token price but slower
  and less accurate, so use it only when the request needs it.
- `400 max_tokens_exceeded` means the request exceeds the model context. Map it to a clear message
  instead of letting it surface as a generic HTTP failure.

## No caching to exploit

- The docs define no prompt caching and the response carries no cached-token field. `state` and
  `criteria` are both billed as input tokens on every call.
- The only "compression" documented is gzip/zstd `Content-Encoding` on the request body —
  transport, not prompt reuse.
- Place the candidate descriptions in exactly one of `state` or `criteria`; sending them in both
  roughly doubles input tokens and can cross the 32k per-question limit.

## Measured corpus cost

- 82 skill summaries of 120–192 words, a 83,477-character manifest: **18,733 input tokens**
  (~4.45 chars/token), comfortably inside the 32k per-question limit. Output tokens are free and
  are not a usable size proxy.
- Never extrapolate token counts from a small probe: a 3-option probe implied ~1.7 chars/token
  because fixed request overhead dominated it, overestimating the corpus by roughly 2.5x. Send
  the real payload once and read `usage.input_tokens`.
- At this summary length the 32k cap supports roughly 140 skills before `max_tokens_exceeded`.

## Response semantics

- Rank on `answers.<question>.probabilities`, not on `choice` (the argmax) or `confidence`.
- `confidence` is derived from the same distribution: `(p_max - 1/n) / (1 - 1/n)`. With n=83 it is
  about `p_max * 1.012`, so it adds no information beyond the probabilities and can be recomputed
  from the CSV.

## Errors

- 401: missing or invalid key.
- 400: request-rule violation or `max_tokens_exceeded`; 413: body over 32 MiB; 415: bad
  `Content-Encoding`; 422: schema validation (the body names the offending field).
- 429/529: rate limited or overloaded — back off exponentially. The official SDKs retry; a stdlib
  `urllib` client must implement its own backoff.
