#!/usr/bin/env python3
"""Rank this profile's enabled skills against a request.

Importable core (``decide``) plus the original CLI (``main``). Every decision that receives
a usable distribution writes one run directory under the plugin data dir: distribution.png
(when matplotlib is importable), results.csv and prompt.md. Artifacts are best-effort side
effects; they never change the decision.

Design sources (planning record: JEV-DISTRIBUTION-FINDINGS.md):
- TypeSafe's skill-suggestion cookbook,
  https://docs.typesafe.ai/cookbooks/skill_suggestion
  shaped the state-vs-criteria choice, the rank-then-recheck hypothesis and the
  wrong-load / needless-load error definitions.
- Deterministic confidence, https://docs.typesafe.ai/confidence.md
  explains why confidence adds nothing to the top probability at a fixed option count.
- Choice criteria semantics, https://docs.typesafe.ai/primitives/choice.md
  confirmed that criteria values may be null.
"""

import argparse
import csv
import datetime
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

try:  # package import (plugin); falling back keeps the CLI wrapper working
    from . import _skill_common as common
except ImportError:
    import _skill_common as common

DEFAULT_RESULTS = 5
THRESHOLD = 0.05  # hardcoded noise floor; the model cannot lower it
QUESTION_NAME = "skill"
MAX_CRITERIA = 255


class DeciderError(Exception):
    """A decision failure with a process exit code for the CLI and a code for tools."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class _Parser(argparse.ArgumentParser):
    """argparse would exit 2, which SKILL.md reserves for a rejected summary elsewhere."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: {message}", file=sys.stderr)
        raise SystemExit(1)


def _post(payload: dict, protocol: str) -> dict:
    url = common.endpoint()
    headers = {"Content-Type": "application/json"}
    if protocol == "systemone":
        key = common.systemone_api_key()
        if not key:
            raise DeciderError("SKILL_DECIDER_API_KEY is not set (required when protocol=systemone)", 1)
        headers["Authorization"] = f"Bearer {key}"
    else:
        key = common.autotrust_api_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=common.timeout_s()) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        if exc.code == 401:
            raise DeciderError(
                f"Jev returned HTTP 401 for protocol {protocol!r}; check the API key "
                f"(SKILL_DECIDER_API_KEY or SKILL_DECIDER_AUTOTRUST_API_KEY): {detail}", 1)
        if "max_tokens_exceeded" in detail:
            raise DeciderError(
                "the request exceeds the model's per-question context limit; shorten "
                f"summaries or add the long-context header: {detail}", 1)
        raise DeciderError(f"Jev returned HTTP {exc.code}: {detail}", 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DeciderError(f"cannot reach Jev at {url}: {exc}", 1)
    except json.JSONDecodeError as exc:
        raise DeciderError(f"Jev returned invalid JSON: {exc}", 1)


def _build_request(protocol: str, names: list, manifest: str, query: str) -> dict:
    instructions = "Which skill best handles this user request: " + query
    if protocol == "systemone":
        if len(names) + 1 > MAX_CRITERIA:
            raise DeciderError(
                f"System One accepts at most {MAX_CRITERIA} Choice criteria; "
                f"this corpus has {len(names) + 1} options (skills plus none)", 1)
        criteria = {name: None for name in ["none"] + names}
        return {
            "model": common.model(),
            "state": manifest,
            "questions": {
                QUESTION_NAME: {"type": "choice", "instructions": instructions, "criteria": criteria}
            },
        }
    return {
        "kind": "choice",
        "state": manifest,
        "question": instructions,
        "options": ["none"] + names,
        "strategy": "single",
        "thinking": "off",
    }


def _rank(response: dict, protocol: str) -> list:
    """Every option as (name, probability), highest first; ties alphabetical."""
    if protocol == "systemone":
        answers = response.get("answers")
        answer = answers.get(QUESTION_NAME) if isinstance(answers, dict) else None
        probabilities = answer.get("probabilities") if isinstance(answer, dict) else None
        if not isinstance(probabilities, dict):
            raise DeciderError("System One response had no answers.skill.probabilities", 1)
        pairs = list(probabilities.items())
    else:
        probabilities = response.get("probabilities")
        options = response.get("options")
        if isinstance(options, list) and isinstance(probabilities, list) and len(options) == len(probabilities):
            pairs = list(zip(options, probabilities))
        elif isinstance(response.get("probs"), dict):
            pairs = list(response["probs"].items())
        else:
            raise DeciderError("Jev response had no usable probability distribution", 1)
    scored = {}
    for name, probability in pairs:
        try:
            scored[str(name)] = float(probability)
        except (TypeError, ValueError):
            raise DeciderError(f"Jev returned a non-numeric probability for {name!r}", 1)
    return sorted(scored.items(), key=lambda item: (-item[1], item[0]))


def _clip(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _write_run(protocol: str, request_body: dict, response: dict, ranked: list,
               paths: dict, query: str, threshold: float, limit: int) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir = common.results_root() / stamp
    suffix = 1
    while run_dir.exists():
        suffix += 1
        run_dir = common.results_root() / f"{stamp}-{suffix}"
    run_dir.mkdir(parents=True)

    with open(run_dir / "results.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["skill", "path", "probability", "confidence_pct"])
        for name, probability in ranked:
            writer.writerow([name, paths.get(name, ""), repr(probability), f"{probability * 100:.1f}"])

    try:  # guarded import: a missing chart dependency must not break tool registration
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as exc:  # pragma: no cover - exercised only without matplotlib
        plt = None
        print(f"warning: chart skipped: {exc}", file=sys.stderr)

    count = len(ranked)
    if plt is not None:
        fig, ax = plt.subplots(figsize=(max(7.5, min(18.0, count * 0.12)), 4.2), dpi=150)
        ax.bar(range(count), [probability * 100 for _, probability in ranked], width=1.0, linewidth=0)
        ax.set_xlim(-0.5, count - 0.5)
        ax.set_ylim(0, 100)
        ax.set_xticks([])
        ax.set_xlabel(f"{count} candidates ranked by confidence")
        ax.set_ylabel("confidence (%)")
        top = ranked[0][0] if ranked else "none"
        ax.set_title(
            _clip(query, 90) + "\n"
            + f"model {response.get('model') or 'n/a'} · top {top} · threshold {threshold:g} · -n {limit}",
            fontsize=9,
        )
        fig.tight_layout()
        fig.savefig(run_dir / "distribution.png")
        plt.close(fig)

    metadata = {
        "protocol": protocol,
        "endpoint": common.endpoint(),
        "model_requested": common.model() if protocol == "systemone" else "n/a",
        "model_answered": response.get("model") or "n/a",
        "options": count,
        "query": query,
        "threshold": threshold,
        "limit": limit,
        "usage": response.get("usage") or {},
    }
    lines = ["# Decision prompt", ""]
    lines += [f"- {key}: {json.dumps(value) if isinstance(value, (dict, list)) else value}"
              for key, value in metadata.items()]
    lines += ["", "## Request body", "", "```json",
              json.dumps(request_body, indent=2, ensure_ascii=False), "```", ""]
    (run_dir / "prompt.md").write_text("\n".join(lines), encoding="utf-8")
    return run_dir


def decide(query: str, limit: int = DEFAULT_RESULTS, threshold: float = THRESHOLD) -> dict:
    """Rank the corpus; returns the full distribution, the filtered names and descriptions.

    Raises ``DeciderError`` with code 5 when any summary is missing or stale, code 1 for
    transport/parse/corpus failures.
    """
    try:
        corpus = common.scan_corpus()
        entries, hashes = common.sync_state(corpus)
    except SystemExit as exc:
        raise DeciderError(str(exc), 1)
    waiting = common.pending_skills(corpus, entries, hashes)
    if waiting:
        stale = sum(1 for _name, _path, is_stale in waiting if is_stale)
        raise DeciderError(
            f"{len(waiting)} skill summaries are missing or stale ({stale} stale). "
            "Run set_skills(status) and summarize them, then retry.", 5)

    disabled = common.disabled_names()
    enabled = [(name, path) for name, path in corpus if name not in disabled]
    if not enabled:
        raise DeciderError("every skill is disabled; nothing to decide between", 1)

    try:
        protocol = common.protocol()
    except SystemExit as exc:
        raise DeciderError(str(exc), 1)

    summaries = {entry["skill-name"]: entry["summary"] for entry in entries}
    names = [name for name, _path in enabled]
    manifest = "\n\n".join(f"--- {name} ---\n{summaries[name].strip()}" for name in names)
    body = _build_request(protocol, names, manifest, query)

    response = _post(body, protocol)
    ranked = _rank(response, protocol)

    skills_root = common.skills_root()
    paths, descriptions = {}, {}
    for name, path in enabled:
        try:
            paths[name] = path.parent.relative_to(skills_root).as_posix()
        except ValueError:
            paths[name] = str(path.parent)
        descriptions[name] = common.frontmatter_description(path)

    try:
        _write_run(protocol, body, response, ranked, paths, query, threshold, limit)
    except Exception as exc:  # artifacts never change the decision
        print(f"warning: could not save results: {exc}", file=sys.stderr)

    chosen = [name for name, probability in ranked if probability >= threshold][:limit]
    return {"ranked": ranked, "chosen": chosen, "descriptions": descriptions,
            "model": response.get("model"), "protocol": protocol}


def main(argv=None) -> int:
    parser = _Parser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("query", nargs="+", metavar="query", help="the user request")
    parser.add_argument("-n", "--limit", type=int, default=DEFAULT_RESULTS, help=f"results to print (default {DEFAULT_RESULTS})")
    parser.add_argument("--threshold", type=float, default=THRESHOLD, help=f"noise floor (default {THRESHOLD})")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("-n must be at least 1")
    if not 0 <= args.threshold <= 1:
        parser.error("--threshold must be between 0 and 1")

    try:
        result = decide(" ".join(args.query), limit=args.limit, threshold=args.threshold)
    except DeciderError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    if not result["chosen"]:
        print("no skill above threshold", file=sys.stderr)
        return 4
    for name in result["chosen"]:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
