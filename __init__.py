"""skill-decider plugin: rank this profile's skills and maintain the summaries it ranks."""

from . import schemas, tools


def register(ctx) -> None:
    """Register the two tools; no hooks, commands, or capabilities."""
    ctx.register_tool(name="top_skills", toolset="skill_decider",
                      schema=schemas.TOP_SKILLS, handler=tools.handle_top_skills,
                      check_fn=tools.check_available, emoji="🎯")
    ctx.register_tool(name="set_skills", toolset="skill_decider",
                      schema=schemas.SET_SKILLS, handler=tools.handle_set_skills,
                      check_fn=tools.check_skills_dir, emoji="📝")
