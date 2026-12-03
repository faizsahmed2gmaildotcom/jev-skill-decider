# A hard probability threshold with `none` as the first option

A ~77-way choice puts most probability mass in one place but leaves a tail no caller should
have to judge. The decider sends `none` as the first option, keeps every candidate at or above
`0.10` (overridable with `--threshold`), sorts what survives by probability and prints names
only. `none` competes for the same slots: when it clears the threshold it is returned, telling
the caller that no skill applies.

Considered: requiring each candidate to also beat `none`'s probability, and printing
probabilities for the calling LLM to weigh. The first adds a second gate that suppresses a real
match whenever `none` collects more mass; the second moves the judgement out of the script.

Consequence: an unrelated request measured `none=0.879, docx=0.100` in a three-skill probe, so
a candidate sitting exactly on the floor is still returned while `none` dominates. A single
threshold cannot separate that tail from a genuine 0.10 candidate; `--threshold` is the lever,
to be recalibrated once the full 82-skill corpus is summarized.

## Persistence (added when results capture landed)

Probabilities are still never printed, but every call that receives a distribution writes it
to `scripts/results/<timestamp>/`: `results.csv` (raw per-option numbers),
`distribution.png` (bar chart), `prompt.md` (the exact request body and response metadata).
Stdout and exit codes are unchanged; the artifacts are a side channel for the calibration
work, not caller output. Writes are best-effort and never fail a decision.
