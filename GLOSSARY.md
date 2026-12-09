# Skill Decider

Chooses which of a profile's skills should handle a request, by asking a local Jev decision
model to rank short descriptions of those skills.

## Language

**Skill**:
A directory holding a `SKILL.md` that the agent can load on demand.
_Avoid_: tool, plugin

**Corpus**:
Every skill visible to one profile — the skills under that profile's home, symlinked entries
included, minus this skill itself.
_Avoid_: catalogue, index

**Skill summary**:
A description of *when* a skill applies and what it covers, deliberately excluding how to use
it.
_Avoid_: description, blurb

**Pending**:
A corpus skill whose summary is missing or stale; the summarizer's work queue.
_Avoid_: todo, backlog

**Stale**:
A summary recorded against an older version of its `SKILL.md`.
_Avoid_: outdated, dirty

**Manifest**:
The concatenation of `--- name ---` blocks sent to Jev as its `state`.
_Avoid_: prompt, context

**Choice**:
A Jev request that distributes probability over a fixed list of options; the only kind used
here.
_Avoid_: decision request, ranking

**none**:
The option standing for "no skill applies". Always first in the option list and returned as a
candidate like any other when it clears the threshold.
_Avoid_: fallback, null

**Threshold**:
The probability below which a candidate is discarded before results are truncated to `-n`.
_Avoid_: cutoff, minimum score

**Decision**:
The ranked list of skill names a request resolves to.
_Avoid_: prediction, suggestion

**Profile home**:
The directory `HERMES_HOME` names for the active profile, holding its skills, config and
summaries.
_Avoid_: root, data dir

**Plugin setting**:
A configuration value the profile stores for this plugin: which backend to ask, where it lives,
and the credential that unlocks it.
_Avoid_: config, options, env
