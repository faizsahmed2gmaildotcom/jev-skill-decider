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
ENV_PATH = SKILL_ROOT / ".env"

# Two inference backends, selected explicitly by SYSTEM_ONE_PROTOCOL. No URL sniffing:
# new APIs appear constantly and a host heuristic fails silently when one moves.
PROTOCOLS = {
    "decide": "http://192.168.1.42:8000/v1/decide",
    "systemone": "https://api.typesafe.ai/v1/systemone",
}
DEFAULT_TIMEOUT_S = 120.0
MIN_WORDS = 30
MAX_WORDS = 500


def hermes_home() -> Path:
    """Active profile home: HERMES_HOME when set, else the default profile."""
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")).expanduser()


def skills_root() -> Path:
    return hermes_home() / "skills"


def summaries_path() -> Path:
    return hermes_home() / "skill-summaries.json"


def hashes_path() -> Path:
    return hermes_home() / "skill-summaries.hashes.json"


def _env_file() -> dict:
    values = {}
    if ENV_PATH.is_file():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


def _value(name: str) -> str:
    """Process environment wins, including an explicit empty value that clears `.env`."""
    if name in os.environ:
        return os.environ[name]
    return _env_file().get(name, "")


def protocol() -> str:
    """SYSTEM_ONE_PROTOCOL, defaulting to the LAN decide endpoint."""
    value = (_value("SYSTEM_ONE_PROTOCOL") or "decide").strip().lower()
    if value not in PROTOCOLS:
        raise SystemExit(f"unknown SYSTEM_ONE_PROTOCOL {value!r}; expected one of: {', '.join(sorted(PROTOCOLS))}")
    return value


def endpoint() -> str:
    return _value("SYSTEM_ONE_ENDPOINT").strip() or PROTOCOLS[protocol()]


def systemone_api_key() -> str:
    return _value("SYSTEM_ONE_API_KEY").strip()


def autotrust_api_key() -> str:
    """Optional: the LAN endpoint may be keyless, so this stays blank unless set."""
    return _value("AUTOTRUST_API_KEY").strip()


def model() -> str:
    return _value("SYSTEM_ONE_MODEL").strip() or "jev-latest"


def timeout_s() -> float:
    raw = _value("SYSTEM_ONE_TIMEOUT_S").strip()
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
    try:
        text = skill_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    try:
        meta = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        return None
    name = meta.get("name") if isinstance(meta, dict) else None
    return str(name).strip() or None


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
