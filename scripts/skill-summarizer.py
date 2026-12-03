#!/usr/bin/env python3
"""Maintain the per-profile skill summaries the decider sends to Jev.

--fetch-next [--limit N]   print up to N skills needing a summary (exit 3: none left)
--save-next [SRC]          save a summary (stdin or SRC) to the next pending skill
--save NAME [SRC]          save a summary (stdin or SRC) to NAME, overwriting
--status                   progress for humans
--reset NAME | --reset-all drop summaries so they are regenerated
"""

import argparse
import difflib
import sys
from pathlib import Path

import _skill_common as common


class _Parser(argparse.ArgumentParser):
    """argparse exits 2 on bad arguments; this tool reserves 2 for a rejected summary."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: {message}", file=sys.stderr)
        raise SystemExit(1)


def _read_summary(src: str) -> str:
    if src == "-":
        return sys.stdin.read()
    path = Path(src).expanduser()
    if not path.is_file():
        raise SystemExit(f"no such file: {path}")
    return path.read_text(encoding="utf-8")


def _save(entries, hashes, paths, name, text) -> None:
    words = len(text.split())
    if words < common.MIN_WORDS:
        print(f"summary is {words} words, minimum {common.MIN_WORDS}", file=sys.stderr)
        raise SystemExit(2)
    if words > common.MAX_WORDS:
        print(f"summary is {words} words, limit {common.MAX_WORDS}", file=sys.stderr)
        raise SystemExit(2)
    next(entry for entry in entries if entry["skill-name"] == name)["summary"] = text
    hashes[name] = common.sha256_file(paths[name])
    common.save_state(entries)
    common.save_hashes(hashes)
    print(f"saved {name} ({words} words)", file=sys.stderr)


def _unknown(name, paths) -> int:
    guess = difflib.get_close_matches(name, list(paths), n=3)
    print(f"unknown skill {name!r}" + (f"; did you mean {', '.join(guess)}?" if guess else ""), file=sys.stderr)
    return 1


def main() -> int:
    parser = _Parser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--fetch-next", action="store_true", help="print skills needing a summary")
    parser.add_argument("--limit", type=int, default=1, metavar="N", help="--fetch-next: how many names (default 1)")
    parser.add_argument("--save-next", nargs="?", const="-", metavar="SRC", help="save stdin or SRC to the next pending skill")
    parser.add_argument("--save", nargs="+", metavar="NAME [SRC]", help="save stdin or SRC to NAME")
    parser.add_argument("--status", action="store_true", help="summarized / unsummarized / stale counts")
    parser.add_argument("--reset", metavar="NAME", help="drop one summary")
    parser.add_argument("--reset-all", action="store_true", help="drop every summary")
    args = parser.parse_args()

    chosen = [args.fetch_next, args.save_next is not None, args.save is not None,
              args.status, args.reset is not None, args.reset_all]
    if sum(chosen) != 1:
        parser.error("pick exactly one of --fetch-next, --save-next, --save, --status, --reset, --reset-all")
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.save is not None and len(args.save) > 2:
        parser.error("--save takes NAME and an optional SRC")

    corpus = common.scan_corpus()
    entries, hashes = common.sync_state(corpus)
    paths = dict(corpus)
    waiting = common.pending_skills(corpus, entries, hashes)

    if args.fetch_next:
        if not waiting:
            print("all summaries are current", file=sys.stderr)
            return 3
        for name, _path, _stale in waiting[: args.limit]:
            print(name)
        return 0

    if args.save is not None:
        name = args.save[0]
        src = args.save[1] if len(args.save) == 2 else "-"
        if name not in paths:
            return _unknown(name, paths)
        _save(entries, hashes, paths, name, _read_summary(src).strip())
        return 0

    if args.save_next is not None:
        if not waiting:
            print("nothing to save: every summary is current", file=sys.stderr)
            return 3
        name = waiting[0][0]
        _save(entries, hashes, paths, name, _read_summary(args.save_next).strip())
        return 0

    if args.status:
        stale = sum(1 for _name, _path, is_stale in waiting if is_stale)
        print(f"{len(corpus) - len(waiting)}/{len(corpus)} summarized, "
              f"{len(waiting) - stale} unsummarized, {stale} stale")
        return 0

    if args.reset is not None:
        if args.reset not in paths:
            return _unknown(args.reset, paths)
        next(entry for entry in entries if entry["skill-name"] == args.reset)["summary"] = ""
        hashes.pop(args.reset, None)
        common.save_state(entries)
        common.save_hashes(hashes)
        print(f"reset {args.reset}", file=sys.stderr)
        return 0

    for entry in entries:
        entry["summary"] = ""
    common.save_state(entries)
    common.save_hashes({})
    print(f"reset {len(entries)} summaries", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
