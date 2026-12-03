#!/usr/bin/env python3
"""Maintain the per-profile skill summaries the decider sends to Jev.

Importable core (``status``, ``next_pending``, ``save``, ``reset``, ``reset_all``) plus the
original CLI (``main``). ``save`` without a name fills the next pending skill, mirroring
``--save-next``; with a name it writes that exact skill, mirroring ``--save NAME``.
"""

import argparse
import difflib
import sys
from pathlib import Path

try:  # package import (plugin); falling back keeps the CLI wrapper working
    from . import _skill_common as common
except ImportError:
    import _skill_common as common


class SummaryError(Exception):
    """A summarizer failure with a process exit code for the CLI and a code for tools."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class _Parser(argparse.ArgumentParser):
    """argparse exits 2 on bad arguments; this tool reserves 2 for a rejected summary."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: {message}", file=sys.stderr)
        raise SystemExit(1)


def _snapshot():
    try:
        corpus = common.scan_corpus()
        entries, hashes = common.sync_state(corpus)
    except SystemExit as exc:
        raise SummaryError(str(exc), 1)
    paths = dict(corpus)
    waiting = common.pending_skills(corpus, entries, hashes)
    return corpus, entries, hashes, paths, waiting


def status() -> dict:
    corpus, _entries, _hashes, _paths, waiting = _snapshot()
    stale = sum(1 for _name, _path, is_stale in waiting if is_stale)
    return {"total": len(corpus), "summarized": len(corpus) - len(waiting),
            "unsummarized": len(waiting) - stale, "stale": stale}


def next_pending(limit: int = 1) -> list:
    _corpus, _entries, _hashes, _paths, waiting = _snapshot()
    return [{"name": name, "path": str(path), "stale": is_stale}
            for name, path, is_stale in waiting[: max(1, limit)]]


def _unknown(name, paths) -> SummaryError:
    guess = difflib.get_close_matches(name, list(paths), n=3)
    return SummaryError(
        f"unknown skill {name!r}" + (f"; did you mean {', '.join(guess)}?" if guess else ""), 1)


def _validate(text: str) -> int:
    words = len(text.split())
    if words < common.MIN_WORDS:
        raise SummaryError(f"summary is {words} words, minimum {common.MIN_WORDS}", 2)
    if words > common.MAX_WORDS:
        raise SummaryError(f"summary is {words} words, limit {common.MAX_WORDS}", 2)
    return words


def _store(entries, hashes, paths, name: str, text: str) -> int:
    words = _validate(text)
    next(entry for entry in entries if entry["skill-name"] == name)["summary"] = text
    hashes[name] = common.sha256_file(paths[name])
    common.save_state(entries)
    common.save_hashes(hashes)
    return words


def save(summary: str, name: str | None = None) -> dict:
    """Store a summary. Without ``name`` use the next pending skill (``--save-next``)."""
    text = str(summary or "").strip()
    _corpus, entries, hashes, paths, waiting = _snapshot()
    if name is None:
        if not waiting:
            raise SummaryError("nothing to save: every summary is current", 3)
        name = waiting[0][0]
    if name not in paths:
        raise _unknown(name, paths)
    name = str(name)
    words = _store(entries, hashes, paths, name, text)
    return {"saved": name, "words": words}


def reset(name: str) -> dict:
    _corpus, entries, hashes, paths, _waiting = _snapshot()
    if name not in paths:
        raise _unknown(name, paths)
    next(entry for entry in entries if entry["skill-name"] == name)["summary"] = ""
    hashes.pop(name, None)
    common.save_state(entries)
    common.save_hashes(hashes)
    return {"reset": name}


def reset_all() -> dict:
    _corpus, entries, _hashes, _paths, _waiting = _snapshot()
    for entry in entries:
        entry["summary"] = ""
    common.save_state(entries)
    common.save_hashes({})
    return {"reset_all": len(entries)}


def _read_summary(src: str) -> str:
    if src == "-":
        return sys.stdin.read()
    path = Path(src).expanduser()
    if not path.is_file():
        raise SummaryError(f"no such file: {path}", 1)
    return path.read_text(encoding="utf-8")


def main(argv=None) -> int:
    parser = _Parser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--fetch-next", action="store_true", help="print skills needing a summary")
    parser.add_argument("--limit", type=int, default=1, metavar="N", help="--fetch-next: how many names (default 1)")
    parser.add_argument("--save-next", nargs="?", const="-", metavar="SRC", help="save stdin or SRC to the next pending skill")
    parser.add_argument("--save", nargs="+", metavar="NAME [SRC]", help="save stdin or SRC to NAME")
    parser.add_argument("--status", action="store_true", help="summarized / unsummarized / stale counts")
    parser.add_argument("--reset", metavar="NAME", help="drop one summary")
    parser.add_argument("--reset-all", action="store_true", help="drop every summary")
    args = parser.parse_args(argv)

    chosen = [args.fetch_next, args.save_next is not None, args.save is not None,
              args.status, args.reset is not None, args.reset_all]
    if sum(chosen) != 1:
        parser.error("pick exactly one of --fetch-next, --save-next, --save, --status, --reset, --reset-all")
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.save is not None and len(args.save) > 2:
        parser.error("--save takes NAME and an optional SRC")

    try:
        if args.fetch_next:
            pending = next_pending(args.limit)
            if not pending:
                print("all summaries are current", file=sys.stderr)
                return 3
            for item in pending:
                print(item["name"])
            return 0
        if args.save is not None:
            name = args.save[0]
            src = args.save[1] if len(args.save) == 2 else "-"
            result = save(_read_summary(src), name)
            print(f"saved {result['saved']} ({result['words']} words)", file=sys.stderr)
            return 0
        if args.save_next is not None:
            result = save(_read_summary(args.save_next), None)
            print(f"saved {result['saved']} ({result['words']} words)", file=sys.stderr)
            return 0
        if args.status:
            counts = status()
            print(f"{counts['summarized']}/{counts['total']} summarized, "
                  f"{counts['unsummarized']} unsummarized, {counts['stale']} stale")
            return 0
        if args.reset is not None:
            reset(args.reset)
            print(f"reset {args.reset}", file=sys.stderr)
            return 0
        result = reset_all()
        print(f"reset {result['reset_all']} summaries", file=sys.stderr)
        return 0
    except SummaryError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
