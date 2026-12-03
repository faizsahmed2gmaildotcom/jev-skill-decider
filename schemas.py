"""Tool schemas — the LLM-facing contract for top_skills and set_skills."""

_STR = {"type": "string"}

TOP_SKILLS = {
    "name": "top_skills",
    "description": (
        "Rank this profile's installed skills against a request and return the most likely "
        "ones, best first. Call it once before starting any substantive task — files, code, "
        "data, research, media, or tool work — unless a skill is already loaded for the "
        "request. Pass the user's request verbatim; paraphrasing biases the ranking. It "
        "returns skill names and one-line descriptions, never probabilities. If the list "
        "starts with `none`, no skill applies: answer directly. If it reports missing or "
        "stale summaries, call set_skills to repair them, then retry once. Do not call it "
        "for greetings, acknowledgements, clarifications, or plain factual questions "
        "answerable without tools, and do not call it again for the same request."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The user's request, verbatim. Do not add context the user did not write.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10,
                "description": "Maximum names to return (default 5). Raise only when the first results are ambiguous.",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}

SET_SKILLS = {
    "name": "set_skills",
    "description": (
        "Maintain the per-skill summaries that top_skills ranks. Use it only when top_skills "
        "reports missing or stale summaries, or when the user asks to refresh them. Actions: "
        "status — counts of summarized, pending and stale skills; next — the name of the next "
        "skill needing a summary, plus the path to its SKILL.md; save — store the summary you "
        "wrote for `name`; reset — drop one summary so it will be regenerated. To write a "
        "summary: call next, read that SKILL.md with skill_view (or read_file at the returned "
        "path when skill_view refuses a disabled or platform-gated skill), then call save with "
        "30–500 words in four parts: What it does; When to use; Covers; Not for. Never write a "
        "summary without reading the skill first. Omitting `name` on save fills the next "
        "pending skill, so exact names are not required. No commands, flags, file paths, or "
        "code blocks in the summary."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "next", "save", "reset"],
                "description": "Which maintenance operation to run.",
            },
            "name": {
                "type": "string",
                "description": "Skill name for save/reset. Omit on save to fill the next pending skill.",
            },
            "summary": {
                "type": "string",
                "description": "Summary text for save: 30–500 words in four parts (What it does; When to use; Covers; Not for), with no commands or paths.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}
