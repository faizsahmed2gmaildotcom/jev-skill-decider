"""Shared helpers for skill-summarizer.py and skill-decider.py.

Everything here is profile-local: HERMES_HOME resolves the active profile, so the corpus and
the summaries describe the same profile. Stdlib plus PyYAML (shipped with the Hermes python).
"""

import ast
import hashlib
import json
import os
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - packaging guard
    raise SystemExit("PyYAML is required: pip install pyyaml")

SKILL_ROOT = Path(__file__).resolve().parent.parent

# Settings come from Hermes' own plugin storage: non-secret values under
# plugins.entries.skill-decider.settings, secrets in the profile's .env as the SKILL_DECIDER_*
# names `hermes plugins config` writes (read back through hermes_cli.config.get_env_value).
# No .env of this plugin's own is read.
_SETTINGS: dict = {}
_DATA_DIR: Path | None = None

# Two inference backends, selected explicitly by the protocol setting. No URL sniffing:
# new APIs appear constantly and a host heuristic fails silently when one moves.
PROTOCOLS = {
    "decide": "http://192.168.1.42:8000/v1/decide",
    "systemone": "https://api.typesafe.ai/v1/systemone",
}
DEFAULT_TIMEOUT_S = 120.0
MIN_WORDS = 30
MAX_WORDS = 500


def hermes_home() -> Path:
    """Active profile home. In Hermes, ``get_hermes_home()`` is ContextVar-aware; the CLI
    fallback reads HERMES_HOME so the wrapper keeps working outside the host process."""
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home()).expanduser()
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")).expanduser()


def configure(**settings) -> None:
    """Hermes-supplied settings (from plugins.entries plus the .env secrets); empty falls through."""
    for key, value in settings.items():
        if value is not None:
            _SETTINGS[key] = value


def hermes_python() -> Path | None:
    """Interpreter of the newest Hermes install beside this profile or under ~/.hermes, or None."""
    roots = [hermes_home() / "installs", Path.home() / ".hermes" / "installs"]
    candidates = [path for root in roots for path in
                  (*root.glob("*/environments/*/venv/bin/python3"), *root.glob("*/venv/bin/python3"))]
    try:
        return max(candidates, key=lambda path: path.stat().st_mtime)
    except (OSError, ValueError):
        return None


def ensure_hermes() -> None:
    """Re-exec under Hermes' interpreter when this one cannot import Hermes; exit with the reason."""
    try:
        import hermes_cli.config  # noqa: F401
        return
    except ImportError:
        pass
    interpreter = hermes_python()
    if interpreter is not None and interpreter.resolve() != Path(sys.executable).resolve():
        os.execv(str(interpreter), [str(interpreter), *sys.argv])
    raise SystemExit(
        "skill-decider needs Hermes: this interpreter cannot import hermes_cli"
        + (f" ({interpreter})" if interpreter else "")
        + ". Run it with Hermes' python, or install Hermes (`hermes setup`)."
    )


def plugin_settings() -> dict:
    """plugins.entries.skill-decider.settings plus the profile's SKILL_DECIDER_* .env secrets."""
    from hermes_cli.config import get_env_value, load_config
    config = load_config() or {}
    entries = ((config.get("plugins") or {}).get("entries") or {}) if isinstance(config, dict) else {}
    entry = (entries or {}).get("skill-decider") or (entries or {}).get("skill_decider") or {}
    settings = entry.get("settings") if isinstance(entry, dict) else None
    values = dict(settings) if isinstance(settings, dict) else {}
    values["api_key"] = get_env_value("SKILL_DECIDER_API_KEY") or ""
    values["autotrust_api_key"] = get_env_value("SKILL_DECIDER_AUTOTRUST_API_KEY") or ""
    return values


def set_data_dir(path) -> None:
    """Profile-scoped state directory (``plugin_data_dir``); ``None`` restores HERMES_HOME."""
    global _DATA_DIR
    _DATA_DIR = Path(path).expanduser() if path is not None else None


def data_dir() -> Path:
    return _DATA_DIR if _DATA_DIR is not None else hermes_home()


def skills_root() -> Path:
    return hermes_home() / "skills"


def summaries_path() -> Path:
    return data_dir() / "skill-summaries.json"


def hashes_path() -> Path:
    return data_dir() / "skill-summaries.hashes.json"


def results_root() -> Path:
    override = os.environ.get("SKILL_DECIDER_RESULTS_DIR")
    if override:
        return Path(override).expanduser()
    return data_dir() / "results"


def _value(name: str) -> str:
    """Configured setting, then Hermes' stored value for it (the plugin entry or its .env secret)."""
    value = _SETTINGS.get(name)
    if not (value is not None and str(value).strip()):
        value = plugin_settings().get(name)
    return str(value).strip() if value is not None else ""


def protocol() -> str:
    """The protocol setting, defaulting to the TypeSafe cloud backend."""
    value = (_value("protocol") or "systemone").lower()
    if value not in PROTOCOLS:
        raise SystemExit(f"unknown protocol {value!r}; expected one of: {', '.join(sorted(PROTOCOLS))}")
    return value


def endpoint() -> str:
    return _value("endpoint") or PROTOCOLS[protocol()]


def systemone_api_key() -> str:
    return _value("api_key")


def autotrust_api_key() -> str:
    """Optional: the LAN endpoint may be keyless, so this stays blank unless set."""
    return _value("autotrust_api_key")


def model() -> str:
    return _value("model") or "jev-latest"


def timeout_s() -> float:
    raw = _value("timeout_s")
    try:
        return float(raw) if raw else DEFAULT_TIMEOUT_S
    except ValueError:
        return DEFAULT_TIMEOUT_S


def _as_list(value) -> list:
    """Mirror agent.skill_utils.parse_config_string_list: a scalar, a list, or a JSON list string."""
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                parsed = None
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
        return [text]
    if isinstance(value, (list, tuple, set, frozenset)):
        return [str(item) for item in value]
    return []


def disabled_names() -> set:
    """skills.disabled + skills.platform_disabled[platform] from the profile's config.yaml."""
    path = hermes_home() / "config.yaml"
    if not path.is_file():
        return set()
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SystemExit(f"cannot parse {path}: {exc}")
    skills = config.get("skills")
    skills = skills if isinstance(skills, dict) else {}
    names = {name.strip() for name in _as_list(skills.get("disabled")) if name.strip()}
    platform = os.environ.get("HERMES_SESSION_PLATFORM") or os.environ.get("HERMES_PLATFORM")
    per_platform = skills.get("platform_disabled")
    if platform and isinstance(per_platform, dict):
        names |= {name.strip() for name in _as_list(per_platform.get(platform)) if name.strip()}
    return names


def _frontmatter_name(skill_file: Path):
    meta = frontmatter(skill_file)
    name = meta.get("name") if meta else None
    return str(name).strip() or None


def frontmatter(skill_file: Path) -> dict:
    """Parsed YAML frontmatter, or {} when absent/unreadable."""
    try:
        text = skill_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    try:
        meta = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        return {}
    return meta if isinstance(meta, dict) else {}


def frontmatter_description(skill_file: Path) -> str:
    """The skill's own ``description`` field, whitespace-normalised."""
    value = frontmatter(skill_file).get("description")
    return " ".join(str(value).split()) if value else ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_corpus() -> list:
    """(name, SKILL.md path) for every skill in this profile, alphabetical, self excluded."""
    root = skills_root()
    if not root.is_dir():
        raise SystemExit(f"no skills directory at {root}")
    own = SKILL_ROOT
    found = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if "SKILL.md" not in filenames:
            continue
        skill_file = Path(dirpath) / "SKILL.md"
        resolved = skill_file.resolve()
        if own == resolved.parent or own in resolved.parents:
            continue
        name = _frontmatter_name(skill_file) or Path(dirpath).name
        if name in found:
            print(f"warning: duplicate skill name {name!r} ({found[name]} and {skill_file})", file=sys.stderr)
            continue
        found[name] = skill_file
    return sorted(found.items())


def load_state() -> list:
    path = summaries_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON: {exc}")
    if not isinstance(data, list):
        raise SystemExit(f"{path} must hold a JSON array")
    return [entry for entry in data if isinstance(entry, dict) and entry.get("skill-name")]


def save_state(entries: list) -> None:
    path = summaries_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_hashes() -> dict:
    path = hashes_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_hashes(hashes: dict) -> None:
    path = hashes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(sorted(hashes.items())), indent=2) + "\n", encoding="utf-8")


def sync_state(corpus: list):
    """Keep the summaries file aligned with the corpus: add new skills empty, drop vanished ones."""
    entries = load_state()
    hashes = load_hashes()
    by_name = {entry["skill-name"]: entry for entry in entries}
    names = [name for name, _ in corpus]
    synced = [
        {"skill-name": name, "summary": str((by_name.get(name) or {}).get("summary") or "")}
        for name in names
    ]
    pruned = {name: hashes[name] for name in names if name in hashes}
    if synced != entries:
        save_state(synced)
    if pruned != hashes:
        save_hashes(pruned)
    return synced, pruned


def pending_skills(corpus: list, entries: list, hashes: dict) -> list:
    """(name, path, stale) for every skill needing a summary: empty first, then edited ones."""
    by_name = {entry["skill-name"]: entry for entry in entries}
    out = []
    for name, path in corpus:
        summary = str((by_name.get(name) or {}).get("summary") or "").strip()
        if not summary:
            out.append((name, path, False))
        elif hashes.get(name) != sha256_file(path):
            out.append((name, path, True))
    return out
