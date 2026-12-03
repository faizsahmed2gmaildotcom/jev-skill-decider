#!/usr/bin/env python3
"""End-to-end smoke test: temp HERMES_HOME, two fake skills, stub Jev server.

Run: python3 scripts/selftest.py
"""

import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOOD = " ".join(f"word{i}" for i in range(60))
SHORT = "too short to be useful"
LONG = " ".join(f"word{i}" for i in range(501))


class Stub(BaseHTTPRequestHandler):
    seen_auth = None
    criteria_count = None

    def _reply(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _probabilities(marker, options):
        if "nomatch" in marker:
            return [0.04] * len(options)      # every candidate strictly below the floor
        if "nonewins" in marker:
            values = [0.02] * len(options)
            values[0] = 0.90                  # "none", always first
            return values
        if "edge" in marker:
            return [0.10] * len(options)      # exactly on the floor
        values = [0.004] * len(options)       # "none" and the tail stay below the floor
        if len(options) > 1:
            values[1] = 0.85                  # first enabled skill in the manifest
        return values

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen_auth = self.headers.get("Authorization")
        if self.path.endswith("/v1/systemone"):
            self._systemone(payload)
        else:
            self._decide(payload)

    def _decide(self, payload):
        options = payload["options"]
        self._reply(200, {
            "options": options,
            "probabilities": self._probabilities(payload.get("question", ""), options),
        })

    def _systemone(self, payload):
        if self.headers.get("Authorization") != "Bearer test-key":
            self._reply(401, {"detail": "bad key"})
            return
        question = payload["questions"]["skill"]
        options = list(question["criteria"])
        Stub.criteria_count = len(options)
        scores = dict(zip(options, self._probabilities(question["instructions"], options)))
        self._reply(200, {
            "model": "jev-test-1",
            "answers": {"skill": {"type": "choice", "choice": max(scores, key=lambda k: scores[k]),
                                  "confidence": 0.5, "probabilities": scores}},
            "usage": {"input_tokens": 10, "output_tokens": 2},
        })

    def log_message(self, format, *args):
        pass


def run(script, *args, home, stdin=None, env=None):
    # Process environment wins over the skill's .env, so the test pins every setting the
    # real .env could otherwise leak in (including the live API key).
    base = {
        "SYSTEM_ONE_PROTOCOL": "decide",
        "SYSTEM_ONE_API_KEY": "",
        "AUTOTRUST_API_KEY": "",
        "SKILL_DECIDER_RESULTS_DIR": str(home / "results"),
    }
    full_env = dict(os.environ)
    full_env.update(base)
    full_env.update(env or {})
    full_env["HERMES_HOME"] = str(home)
    return subprocess.run([sys.executable, str(HERE / script), *args],
                          env=full_env, input=stdin, capture_output=True, text=True)


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        raise SystemExit(1)


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def write_skill(home, relative, name):
    path = home / "skills" / relative / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: fake skill\n---\n\nBody of {name}.\n", encoding="utf-8")
    return path


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    endpoint = f"http://127.0.0.1:{server.server_port}/v1/decide"

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        write_skill(home, "alpha", "alpha")
        write_skill(home, "category/beta", "beta")
        (home / "config.yaml").write_text("skills:\n  disabled:\n    - beta\n", encoding="utf-8")

        result = run("skill-decider.py", "convert files", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("decider refuses on an unseeded corpus (exit 5)", result.returncode == 5, f"rc={result.returncode}")
        check("exit 5 writes no run directory", not (home / "results").exists())

        result = run("skill-summarizer.py", "--fetch-next", home=home)
        check("fetch-next seeds and returns the first skill", result.returncode == 0 and result.stdout.strip() == "alpha",
              f"rc={result.returncode} out={result.stdout!r} err={result.stderr!r}")
        check("summaries file is created alphabetically", [entry["skill-name"] for entry in
              json.loads((home / "skill-summaries.json").read_text())] == ["alpha", "beta"])

        result = run("skill-summarizer.py", "--save", "alpha", home=home, stdin=SHORT)
        check("short summary rejected with exit 2", result.returncode == 2, f"rc={result.returncode} err={result.stderr!r}")

        result = run("skill-summarizer.py", "--save", "alpha", home=home, stdin=LONG)
        check("501-word summary rejected with exit 2", result.returncode == 2, f"rc={result.returncode}")

        manifest = home / "alpha.txt"
        manifest.write_text(GOOD, encoding="utf-8")
        result = run("skill-summarizer.py", "--save", "alpha", str(manifest), home=home)
        check("summary accepted from a file path", result.returncode == 0, f"rc={result.returncode} err={result.stderr!r}")

        result = run("skill-summarizer.py", "--save", "alpah", home=home, stdin=GOOD)
        check("unknown name fails with a suggestion", result.returncode == 1 and "alpha" in result.stderr,
              f"rc={result.returncode} err={result.stderr!r}")

        result = run("skill-summarizer.py", "--fetch-next", home=home)
        check("fetch-next skips the summarized skill", result.returncode == 0 and result.stdout.strip() == "beta")

        result = run("skill-summarizer.py", "--save-next", home=home, stdin=GOOD)
        check("save-next fills the next pending skill", result.returncode == 0, f"rc={result.returncode} err={result.stderr!r}")

        result = run("skill-summarizer.py", "--status", home=home)
        check("status reports 2/2 summarized", result.stdout.strip() == "2/2 summarized, 0 unsummarized, 0 stale",
              result.stdout)

        result = run("skill-decider.py", "convert files", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("decider returns the enabled skill only",
              result.returncode == 0 and result.stdout.split() == ["alpha"],
              f"rc={result.returncode} out={result.stdout!r} err={result.stderr!r}")

        # Every call that got a distribution leaves one run directory with the evidence.
        results_root = home / "results"
        runs = sorted(p for p in results_root.iterdir() if p.is_dir())
        check("a successful decision writes one run directory", len(runs) == 1, f"{[p.name for p in runs]}")
        run_dir = runs[0]
        check("run directory holds the three artifacts",
              all((run_dir / name).is_file() for name in ("distribution.png", "results.csv", "prompt.md")),
              f"{sorted(p.name for p in run_dir.iterdir())}")
        check("chart is non-empty", (run_dir / "distribution.png").stat().st_size > 1000)
        rows = read_rows(run_dir / "results.csv")
        check("csv header", rows[0] == ["skill", "path", "probability", "confidence_pct"], f"{rows[0]}")
        check("csv is sorted and carries the path glob",
              [r[0] for r in rows[1:]] == ["alpha", "none"] and rows[1][1] == "alpha" and rows[2][1] == "",
              f"{rows[1:]}")
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        check("prompt.md records the query, protocol and request body",
              "convert files" in prompt and "protocol: decide" in prompt and '"kind": "choice"' in prompt,
              prompt[:300])
        check("decide sends no bearer header when AUTOTRUST_API_KEY is blank", Stub.seen_auth is None,
              str(Stub.seen_auth))

        # Editing SKILL.md invalidates its summary.
        write_skill(home, "alpha", "alpha")
        (home / "skills/alpha/SKILL.md").write_text("---\nname: alpha\ndescription: edited\n---\n\nChanged.\n", encoding="utf-8")
        result = run("skill-decider.py", "convert files", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("decider refuses after a skill edit (exit 5)", result.returncode == 5, f"rc={result.returncode}")
        result = run("skill-summarizer.py", "--fetch-next", home=home)
        check("fetch-next re-queues the stale skill", result.stdout.strip() == "alpha", result.stdout)

        run("skill-summarizer.py", "--save", "alpha", home=home, stdin=GOOD)
        result = run("skill-summarizer.py", "--reset", "alpha", home=home)
        check("reset drops the summary", result.returncode == 0)
        result = run("skill-summarizer.py", "--status", home=home)
        check("status counts the unsummarized skill",
              result.stdout.strip() == "1/2 summarized, 1 unsummarized, 0 stale", result.stdout)

        result = run("skill-decider.py", "convert files", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("decider refuses on an incomplete corpus (exit 5)", result.returncode == 5)

        run("skill-summarizer.py", "--save", "alpha", home=home, stdin=GOOD)
        result = run("skill-decider.py", "nomatch query", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("candidates below the floor exit 4", result.returncode == 4,
              f"rc={result.returncode} out={result.stdout!r}")

        runs = sorted(p for p in results_root.iterdir() if p.is_dir())
        check("exit 4 still writes the distribution", len(runs) == 2, f"{[p.name for p in runs]}")
        rows = read_rows(runs[-1] / "results.csv")
        check("exit-4 csv keeps every option at its raw probability",
              len(rows) == 3 and {r[2] for r in rows[1:]} == {"0.04"}, f"{rows}")

        result = run("skill-decider.py", "edge query", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("a candidate exactly on the threshold is returned", result.returncode == 0
              and "alpha" in result.stdout.split(),
              f"rc={result.returncode} out={result.stdout!r}")

        result = run("skill-decider.py", "nonewins query", home=home, env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("none reaches the caller when it clears the filters",
              result.returncode == 0 and result.stdout.split()[0] == "none",
              f"rc={result.returncode} out={result.stdout!r}")

        result = run("skill-decider.py", "convert files", "-n", "3", "--threshold", "0.9", home=home,
                     env={"SYSTEM_ONE_ENDPOINT": endpoint})
        check("threshold above every probability exits 4", result.returncode == 4, f"rc={result.returncode}")

        # System One protocol: different URL, Bearer auth, named questions, answers shape.
        systemone_endpoint = f"http://127.0.0.1:{server.server_port}/v1/systemone"
        result = run("skill-decider.py", "convert files", home=home, env={
            "SYSTEM_ONE_PROTOCOL": "systemone",
            "SYSTEM_ONE_ENDPOINT": systemone_endpoint,
            "SYSTEM_ONE_API_KEY": "test-key",
        })
        check("systemone returns the enabled skill",
              result.returncode == 0 and result.stdout.split() == ["alpha"],
              f"rc={result.returncode} out={result.stdout!r} err={result.stderr!r}")
        check("systemone sends the bearer key", Stub.seen_auth == "Bearer test-key", str(Stub.seen_auth))
        check("systemone sends every option as a criterion", Stub.criteria_count == 2, str(Stub.criteria_count))
        runs = sorted(p for p in results_root.iterdir() if p.is_dir())
        run_dir = runs[-1]
        check("systemone run directory holds the three artifacts",
              all((run_dir / name).is_file() for name in ("distribution.png", "results.csv", "prompt.md")))
        prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
        check("systemone prompt.md records protocol, model and the question shape",
              "protocol: systemone" in prompt and "model_requested: jev-latest" in prompt
              and "model_answered: jev-test-1" in prompt and '"questions"' in prompt
              and '"criteria"' in prompt,
              prompt[:300])
        check("systemone csv is sorted and carries the path",
              [r[0] for r in read_rows(run_dir / "results.csv")[1:]] == ["alpha", "none"])

        before = len(sorted(results_root.iterdir()))
        result = run("skill-decider.py", "convert files", home=home, env={
            "SYSTEM_ONE_PROTOCOL": "systemone",
            "SYSTEM_ONE_ENDPOINT": systemone_endpoint,
            "SYSTEM_ONE_API_KEY": "",
        })
        check("systemone without a key exits 1 and writes nothing",
              result.returncode == 1 and "SYSTEM_ONE_API_KEY" in result.stderr
              and len(sorted(results_root.iterdir())) == before,
              f"rc={result.returncode} err={result.stderr!r}")

        result = run("skill-decider.py", "convert files", home=home, env={"SYSTEM_ONE_PROTOCOL": "nope"})
        check("unknown protocol exits 1", result.returncode == 1 and "SYSTEM_ONE_PROTOCOL" in result.stderr,
              f"rc={result.returncode} err={result.stderr!r}")

    server.shutdown()
    print("all checks passed")


if __name__ == "__main__":
    main()
