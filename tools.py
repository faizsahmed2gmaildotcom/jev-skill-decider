"""Handlers for the skill-decider plugin's two tools.

Handlers return JSON strings (the plugin contract), never raise, and keep the state directory
profile-scoped through ``plugin_data_dir``. The importable scripts carry the real work.
"""

import json

try:  # plugin package import
    from .scripts import _skill_common as common
    from .scripts import skill_decider, skill_summarizer
except ImportError:  # direct import from a test harness
    from scripts import _skill_common as common
    from scripts import skill_decider, skill_summarizer

_FORCE_SETTINGS = None  # test seam
_FORCE_DATA_DIR = None  # test seam
_PROTOCOLS = {"decide", "systemone"}


def _settings() -> dict:
    if _FORCE_SETTINGS is not None:
        return dict(_FORCE_SETTINGS)
    values = {}
    try:
        from hermes_cli.config import load_config
        config = load_config() or {}
        plugins = config.get("plugins") if isinstance(config, dict) else None
        entries = (plugins or {}).get("entries") if isinstance(plugins, dict) else None
        entry = (entries or {}).get("skill-decider") or (entries or {}).get("skill_decider") or {}
        settings = entry.get("settings") if isinstance(entry, dict) else None
        values = settings if isinstance(settings, dict) else {}
    except Exception:
        values = {}
    protocol = str(values.get("protocol") or "systemone").strip().lower()
    if protocol not in _PROTOCOLS:
        protocol = "systemone"
    return {
        "protocol": protocol,
        "endpoint": str(values.get("endpoint") or "").strip(),
        "model": str(values.get("model") or "jev-latest").strip(),
        "api_key": str(values.get("api_key") or "").strip(),
        "autotrust_api_key": str(values.get("autotrust_api_key") or "").strip(),
        "timeout_s": values.get("timeout_s") or 120,
    }


def _prepare() -> dict:
    """Bind the active profile's data dir and backend settings before a handler runs."""
    try:
        if _FORCE_DATA_DIR is not None:
            common.set_data_dir(_FORCE_DATA_DIR)
        else:
            from plugins.plugin_storage import plugin_data_dir
            common.set_data_dir(plugin_data_dir("skill-decider"))
    except Exception:
        pass  # CLI/test path keeps whatever data dir was set explicitly
    settings = _settings()
    common.set_env_file(None)  # plugin config comes from config.yaml, never the old .env
    common.configure(**settings)
    return settings


def check_skills_dir() -> bool:
    try:
        return common.skills_root().is_dir()
    except Exception:
        return False


def check_available() -> bool:
    """Expose top_skills only when the corpus exists and the backend can authenticate."""
    if not check_skills_dir():
        return False
    settings = _settings()
    if settings["protocol"] == "systemone" and not settings["api_key"]:
        return False
    return True


def _error(message: str, code: int = 1) -> str:
    return json.dumps({"error": str(message), "code": code})


def handle_top_skills(args: dict, **_kw) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return _error("query is required", 1)
    try:
        limit = int(args.get("limit", 5))
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, 10))
    _prepare()
    try:
        result = skill_decider.decide(query, limit=limit, threshold=skill_decider.THRESHOLD)
    except skill_decider.DeciderError as exc:
        return _error(str(exc), exc.code)
    except SystemExit as exc:
        return _error(str(exc), 1)
    except Exception as exc:  # a plugin bug must not crash the agent loop
        return _error(f"{type(exc).__name__}: {exc}", 1)

    chosen = result.get("chosen") or []
    none = bool(chosen) and chosen[0] == "none"
    skills = [
        {"name": name, "description": result.get("descriptions", {}).get(name, "")}
        for name in chosen if name != "none"
    ]
    if not skills:
        return json.dumps({
            "ok": True, "skills": [], "none": True,
            "message": "No skill applies; answer directly.",
        })
    return json.dumps({"ok": True, "skills": skills, "none": none, "count": len(skills)})


def handle_set_skills(args: dict, **_kw) -> str:
    action = str(args.get("action") or "").strip().lower()
    if action not in {"status", "next", "save", "reset"}:
        return _error("action must be one of status, next, save, reset", 1)
    _prepare()
    try:
        if action == "status":
            return json.dumps({"ok": True, **skill_summarizer.status()})
        if action == "next":
            pending = skill_summarizer.next_pending(1)
            if not pending:
                return json.dumps({"ok": True, "pending": [],
                                   "message": "Every summary is current."})
            return json.dumps({"ok": True, "pending": pending})
        if action == "save":
            summary = str(args.get("summary") or "").strip()
            if not summary:
                return _error("summary is required for save", 1)
            name = str(args.get("name") or "").strip() or None
            result = skill_summarizer.save(summary, name)
            return json.dumps({"ok": True, **result})
        name = str(args.get("name") or "").strip()
        if not name:
            return _error("name is required for reset", 1)
        return json.dumps({"ok": True, **skill_summarizer.reset(name)})
    except skill_summarizer.SummaryError as exc:
        return _error(str(exc), exc.code)
    except SystemExit as exc:
        return _error(str(exc), 1)
    except Exception as exc:
        return _error(f"{type(exc).__name__}: {exc}", 1)
