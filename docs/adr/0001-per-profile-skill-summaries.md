# Skill summaries are stored per profile

Profiles have separately populated skills directories — `profiles/ecc-dev/skills` is its own
tree, not a link to `~/.hermes/skills` — so one shared summaries file would either describe a
corpus a profile does not have or go stale for a name whose `SKILL.md` differs between
profiles. State therefore lives at `$HERMES_HOME/skill-summaries.json`, a real file per
profile, never symlinked, and each profile runs its own seeding pass.

Consequence: the decider refuses to answer until that profile's whole corpus is summarized, so
a new profile starts blocked until its 76-odd skills are summarized once.
