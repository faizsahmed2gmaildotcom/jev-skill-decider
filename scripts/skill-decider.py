#!/usr/bin/env python3
"""Ask a Jev decision endpoint which enabled skills best handle a request.

Prints skill names, most likely first, filtered by a probability threshold and never
showing probabilities on stdout: the caller should act on a decision, not rank noise.

Every call that receives a usable distribution also writes one run directory under
`scripts/results/<timestamp>/` holding the evidence for that call:

    distribution.png  bar chart, one bar per option, sorted by confidence
    results.csv       the raw per-option probabilities, same order
    prompt.md         the exact request body sent to the model, plus response metadata

Artifacts are best-effort: a write failure warns on stderr and never changes the exit
code, because the decision is the contract and the files are a side channel.

Design sources (planning record: JEV-DISTRIBUTION-FINDINGS.md):
- TypeSafe's skill-suggestion cookbook,
  https://docs.typesafe.ai/cookbooks/skill_suggestion
  (source: https://github.com/typesafe-ai/typesafe-public-examples/blob/pub-20261126-cfe720/cookbooks/skill_suggestion/skill_suggestion.py)
  shaped three decisions: whether each skill's summary rides in `state` or in Choice
  `criteria`, the rank-then-recheck two-stage idea kept as a measured hypothesis, and
  the wrong-load / needless-load error definitions recorded in the findings file.
- Deterministic confidence, https://docs.typesafe.ai/confidence.md
  explains why confidence adds nothing to the top probability at a fixed option count,
  which is why results.csv keeps raw per-option probabilities instead of a rescaled column.
- Choice criteria semantics, https://docs.typesafe.ai/primitives/choice.md
  confirmed that criteria values may be null, so names alone are a legal request.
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

import matplotlib

matplotlib.use("Agg")  # headless: the script may run over SSH with no display
import matplotlib.pyplot as plt

import _skill_common as common

DEFAULT_RESULTS = 5
DEFAULT_THRESHOLD = 0.05
QUESTION_NAME = "skill"
MAX_CRITERIA = 255  # System One's cap on criteria entries per Choice question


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
            raise SystemExit("SYSTEM_ONE_API_KEY is not set (required when SYSTEM_ONE_PROTOCOL=systemone)")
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
            raise SystemExit(
                f"Jev returned HTTP 401 for protocol {protocol!r}; check the API key "
                f"(SYSTEM_ONE_API_KEY or AUTOTRUST_API_KEY): {detail}"
            )
        if "max_tokens_exceeded" in detail:
            raise SystemExit(
                "the request exceeds the model's per-question context limit; shorten "
                f"summaries or add the long-context header: {detail}"
            )
        raise SystemExit(f"Jev returned HTTP {exc.code}: {detail}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SystemExit(f"cannot reach Jev at {url}: {exc}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Jev returned invalid JSON: {exc}")


def _build_request(protocol: str, names: list, manifest: str, query: str) -> dict:
    instructions = "Which skill best handles this user request: " + query
    if protocol == "systemone":
        if len(names) + 1 > MAX_CRITERIA:
            raise SystemExit(
                f"System One accepts at most {MAX_CRITERIA} Choice criteria; "
                f"this corpus has {len(names) + 1} options (skills plus none)"
            )
        # Names only: the summaries already ride in `state`, and duplicating them in
        # criteria would double the prompt and cross Jev's 32k per-question limit.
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
            raise SystemExit("System One response had no answers.skill.probabilities")
        pairs = list(probabilities.items())
    else:
        probabilities = response.get("probabilities")
        options = response.get("options")
        if isinstance(options, list) and isinstance(probabilities, list) and len(options) == len(probabilities):
            pairs = list(zip(options, probabilities))  # index-aligned to the options we sent
        elif isinstance(response.get("probs"), dict):
            pairs = list(response["probs"].items())
        else:
            raise SystemExit("Jev response had no usable probability distribution")
    scored = {}
    for name, probability in pairs:
        try:
            scored[str(name)] = float(probability)
        except (TypeError, ValueError):
            raise SystemExit(f"Jev returned a non-numeric probability for {name!r}")
    return sorted(scored.items(), key=lambda item: (-item[1], item[0]))


def _results_root() -> Path:
    override = os.environ.get("SKILL_DECIDER_RESULTS_DIR")
    if override:
        return Path(override).expanduser()
    return common.SKILL_ROOT / "scripts" / "results"


def _clip(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _write_run(protocol: str, request_body: dict, response: dict, ranked: list,
               paths: dict, query: str, threshold: float, limit: int) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir = _results_root() / stamp
    suffix = 1
    while run_dir.exists():  # microseconds should not collide, but never overwrite evidence
        suffix += 1
        run_dir = _results_root() / f"{stamp}-{suffix}"
    run_dir.mkdir(parents=True)

    with open(run_dir / "results.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["skill", "path", "probability", "confidence_pct"])
        for name, probability in ranked:
            writer.writerow([name, paths.get(name, ""), repr(probability), f"{probability * 100:.1f}"])

    count = len(ranked)
    fig, ax = plt.subplots(figsize=(max(7.5, min(18.0, count * 0.12)), 4.2), dpi=150)
    ax.bar(range(count), [probability * 100 for _, probability in ranked], width=1.0, linewidth=0)
    ax.set_xlim(-0.5, count - 0.5)
    ax.set_ylim(0, 100)
    ax.set_xticks([])  # names are unreadable at 80+ bars; the label carries the count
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


def main() -> int:
    parser = _Parser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("query", nargs="+", metavar="query", help="the user request")
    parser.add_argument("-n", "--limit", type=int, default=DEFAULT_RESULTS, help=f"results to print (default {DEFAULT_RESULTS})")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD, help=f"noise floor (default {DEFAULT_THRESHOLD})")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("-n must be at least 1")
    if not 0 <= args.threshold <= 1:
        parser.error("--threshold must be between 0 and 1")

    corpus = common.scan_corpus()
    entries, hashes = common.sync_state(corpus)
    waiting = common.pending_skills(corpus, entries, hashes)
    if waiting:
        stale = sum(1 for _name, _path, is_stale in waiting if is_stale)
        print(f"{len(waiting)} skills unsummarized ({stale} stale)", file=sys.stderr)
        return 5

    disabled = common.disabled_names()
    enabled = [(name, path) for name, path in corpus if name not in disabled]
    if not enabled:
        print("every skill is disabled; nothing to decide between", file=sys.stderr)
        return 1

    protocol = common.protocol()
    summaries = {entry["skill-name"]: entry["summary"] for entry in entries}
    names = [name for name, _path in enabled]
    manifest = "\n\n".join(f"--- {name} ---\n{summaries[name].strip()}" for name in names)
    query = " ".join(args.query)
    body = _build_request(protocol, names, manifest, query)

    response = _post(body, protocol)
    ranked = _rank(response, protocol)

    skills_root = common.skills_root()
    paths = {}
    for name, path in enabled:
        try:
            paths[name] = path.parent.relative_to(skills_root).as_posix()
        except ValueError:  # symlink escaped the skills tree; keep an absolute fallback
            paths[name] = str(path.parent)

    try:
        _write_run(protocol, body, response, ranked, paths, query, args.threshold, args.limit)
    except Exception as exc:  # artifacts never change the decision or the exit code
        print(f"warning: could not save results: {exc}", file=sys.stderr)

    chosen = [name for name, probability in ranked if probability >= args.threshold][: args.limit]
    if not chosen:
        print("no skill above threshold", file=sys.stderr)
        return 4
    for name in chosen:
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
