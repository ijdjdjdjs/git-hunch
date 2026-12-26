#!/usr/bin/env python3
"""Spot files that usually change alongside the ones in a Git diff."""

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations
import json
import os
import subprocess
import sys

WINDOW = 1500
HOLDOUT = 300
MAX_FILES = 30
TOP = 3


class GitError(Exception):
    pass


def git(directory, *args, allow_missing=False):
    command = ["git", "-C", directory, "--no-pager", *args]
    try:
        result = subprocess.run(command, capture_output=True)
    except FileNotFoundError as exc:
        raise GitError("Git is required. Is it on PATH?") from exc
    if allow_missing and result.returncode == 1:
        return b""
    if result.returncode:
        raise GitError(result.stderr.decode("utf-8", "replace").strip() or "Git failed")
    return result.stdout


def path_text(raw):
    return raw.decode("utf-8", "surrogateescape")


def paths(raw):
    return {path_text(item) for item in raw.split(b"\0") if item}


def history(directory, ref):
    # A NUL in place of a status starts a commit. A path can include newlines.
    raw = git(directory, "-c", "log.showRoot=false", "log", "--first-parent",
              "--diff-merges=first-parent", "--no-renames", "--no-color",
              "--no-ext-diff", "--no-textconv", "--no-notes", "--no-show-signature",
              "--name-status", "-z", "--format=%x00%H", f"-{WINDOW}", ref, "--")
    fields = iter(raw.split(b"\0")[:-1])
    commits = []
    for status in fields:
        if not status:
            changes = {}
            commits.append((next(fields).decode("ascii"), changes))
        else:
            changes[path_text(next(fields))] = status.strip()
    commits.reverse()
    return commits


@dataclass
class Hint:
    path: str
    source: str
    together: int
    total: int
    examples: list
    unstaged: bool = False


class History:
    def __init__(self, sources=None):
        self.sources = sources
        self.count = 0
        self.touches = Counter()
        self.pairs = defaultdict(Counter)
        self.recent = defaultdict(list)
        self.live = set()

    def learn(self, sha, changes):
        for path, status in changes.items():
            if status == b"D":
                self.live.discard(path)
            else:
                self.live.add(path)
        if not 1 <= len(changes) <= MAX_FILES:
            return
        self.count += 1
        self.touches.update(changes.keys())
        for a, b in combinations(changes, 2):
            if self.sources is not None and a not in self.sources and b not in self.sources:
                continue
            self.pairs[a][b] += 1
            self.pairs[b][a] += 1
            recent = self.recent[tuple(sorted((a, b)))]
            recent.insert(0, sha[:12])
            del recent[3:]

    def suggest(self, visible, live):
        # Use the best single witness per target so the explanation is auditable.
        best = {}
        for source in sorted(visible):
            total = self.touches[source]
            for path, joint in self.pairs.get(source, {}).items():
                if path in visible or path not in live or joint < 3:
                    continue
                rate = joint / total
                background = self.touches[path] / self.count
                if rate < 0.25 or rate < 1.4 * background:
                    continue
                # Discount small samples and files that change everywhere.
                score = (rate - background) * total / (total + 4)
                if path not in best or score > best[path][0]:
                    examples = self.recent[tuple(sorted((source, path)))]
                    best[path] = (score, Hint(path, source, joint, total, examples.copy()))
        ranked = sorted(best, key=lambda p: (-best[p][0], p))
        return [best[p][1] for p in ranked[:TOP]]


def backtest(commits):
    model = History()
    trials = answered = hits = baseline = 0
    # Reserve at least half of short histories for the initial training window.
    start = len(commits) - min(HOLDOUT, len(commits) // 2)
    for i, (sha, changes) in enumerate(commits):
        modified = sorted(p for p, status in changes.items() if status == b"M")
        if i >= start and 2 <= len(changes) <= MAX_FILES and modified:
            hidden = modified[int(sha[:8], 16) % len(modified)]
            visible = set(changes) - {hidden}
            hints = model.suggest(visible, model.live)
            common = [p for p, _ in model.touches.most_common()
                      if p in model.live and p not in visible][:TOP]
            trials += 1
            answered += bool(hints)
            hits += any(h.path == hidden for h in hints)
            baseline += hidden in common
        model.learn(sha, changes)
    return dict(commits=len(commits), trials=trials, answered=answered,
                hits=hits, baseline_hits=baseline)


def analyze(args):
    directory = args.directory
    ref = "HEAD"
    unstaged = set()
    diff = ["diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
            "--no-textconv", "--ignore-submodules=none"]
    if args.backtest:
        return backtest(history(directory, ref))
    if not args.file and not args.base:
        # ls-files otherwise restricts its output to the current subdirectory.
        directory = path_text(git(directory, "rev-parse", "--show-toplevel").rstrip(b"\n"))
    if args.base:
        target = git(directory, "rev-parse", "--verify", "--end-of-options",
                     args.base + "^{commit}").strip().decode("ascii")
        try:
            ref = git(directory, "merge-base", target, "HEAD").strip().decode("ascii")
        except GitError as exc:
            raise GitError("No common ancestor. Check the ref and clone depth.") from exc
        visible = paths(git(directory, *diff, ref, "HEAD", "--"))
    elif args.file:
        visible = set(args.file)
    else:
        visible = paths(git(directory, *diff, "--cached", "--"))
        if visible:
            unstaged = paths(git(directory, *diff, "--"))
    if not visible:
        return dict(changed=[], commits=0, hints=[])
    if args.base or args.file:
        live = paths(git(directory, "ls-tree", "-r", "--full-tree", "--name-only", "-z", "HEAD"))
        if args.file and not visible <= live:
            raise GitError("Unknown path in HEAD (use repo-relative paths): "
                           + ", ".join(sorted(visible - live)))
    else:
        live = paths(git(directory, "ls-files", "--cached", "--full-name", "-z"))
        if not git(directory, "rev-parse", "--verify", "--quiet", "HEAD", allow_missing=True):
            return dict(changed=sorted(visible), commits=0, hints=[])
    model = History(visible)
    for sha, changes in history(directory, ref):
        model.learn(sha, changes)
    hints = model.suggest(visible, live)
    for hint in hints:
        hint.unstaged = hint.path in unstaged
    return dict(changed=sorted(visible), commits=model.count, hints=list(map(asdict, hints)))


def safe(text):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


def display(result, args):
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ

    def paint(text, code):
        return f"\033[{code}m{text}\033[0m" if color else text

    if args.backtest:
        n = result["trials"]
        if not n:
            print("No eligible multi-file commits in the test window.")
            return
        print(f"Hide one modified file  /  {n} trials  /  top {TOP}")
        for name, key in [("git hunch", "hits"), ("Most frequent", "baseline_hits")]:
            value = result[key]
            print(f"  {name:16} {value:4}/{n}  ({value/n:.1%})")
        print(f"Suggested files in {result['answered']}/{n} trials.")
        return
    if not result["changed"]:
        print("No committed changes since the merge base." if args.base
              else "Nothing staged. Stage a change or try --file PATH.")
        return
    count = len(result["changed"])
    label = "on branch" if args.base else "selected" if args.file else "staged"
    print(f"{count} file{'s' if count != 1 else ''} {label}  /  "
          f"{result['commits']} commits analyzed")
    if not result["hints"]:
        print("No strong matches in this history.")
    for hint in result["hints"]:
        flag = paint("  [unstaged]", "1;33") if hint["unstaged"] else ""
        print("\n  " + paint(safe(hint["path"]), "1;36") + flag)
        print(f"  Changed in {hint['together']} of {hint['total']} commits "
              f"touching {safe(hint['source'])}")
        print(paint("  See  " + "  ".join(hint["examples"]), "90"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("-C", dest="directory", default=".", metavar="DIR",
                        help="repository directory (default: current directory)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--base", metavar="REF", help="check committed branch changes since the merge base")
    group.add_argument("--file", action="append", metavar="PATH",
                       help="simulate a change to a path in HEAD, relative to repo root (repeatable)")
    group.add_argument("--backtest", action="store_true", help="hide one file per historical change and score predictions")
    parser.add_argument("--json", action="store_true", help="emit machine-readable results")
    args = parser.parse_args(argv)
    try:
        result = analyze(args)
    except GitError as exc:
        print("git-hunch: " + safe(str(exc)), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
