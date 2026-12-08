#!/usr/bin/env python3
"""Show what a restic backup consists of, folder by folder.

Reads the JSON output of `restic backup --json -vv` (also with --dry-run),
from a saved file or from stdin, and prints a tree of the biggest folders and files.

  added  = data restic adds for that folder (content it already has counts once)
  stored = the same after compression: what ends up in the repository

Example:
  sudo restic ... backup ... --dry-run --json -vv > /tmp/restic-dryrun.json
  python3 restic-size-report.py /tmp/restic-dryrun.json
  python3 restic-size-report.py /tmp/restic-dryrun.json --depth 8 --min 50
"""
import argparse
import json
import os
import sys
from collections import defaultdict


def fmt(n):
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024:
            return f"{n:7.1f} {unit:<3}"
        n /= 1024
    return f"{n:7.1f} TiB"


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("file", nargs="?", help="saved JSON output (default: read stdin)")
    parser.add_argument("--depth", type=int, default=6,
                        help="deepest path level to show, counted from / (default 6)")
    parser.add_argument("--min", type=float, default=200,
                        help="hide entries smaller than this many MiB (default 200)")
    args = parser.parse_args()

    src = open(args.file, encoding="utf-8", errors="replace") if args.file else sys.stdin
    items = []
    summary = None
    for line in src:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = msg.get("message_type")
        if kind == "verbose_status" and msg.get("action") in ("new", "modified"):
            items.append((msg.get("item", ""), msg.get("data_size", 0), msg.get("data_size_in_repo", 0)))
        elif kind == "summary":
            summary = msg

    if not items:
        sys.exit("No per-file entries found. Run restic backup with --json -vv.")

    # Every ancestor of an item is a directory; directory entries are skipped
    # so their contents aren't counted twice.
    parents = set()
    for path, _, _ in items:
        d = os.path.dirname(path.rstrip("/"))
        while d not in ("/", "") and d not in parents:
            parents.add(d)
            d = os.path.dirname(d)

    added = defaultdict(int)
    stored = defaultdict(int)
    files = set()
    total_added = total_stored = 0
    for path, a, s in items:
        p = path.rstrip("/")
        if path.endswith("/") or p in parents:
            continue
        total_added += a
        total_stored += s
        parts = p.split("/")[1:]
        for depth in range(1, min(len(parts), args.depth) + 1):
            key = "/" + "/".join(parts[:depth])
            added[key] += a
            stored[key] += s
        if len(parts) <= args.depth:
            files.add(p)

    children = defaultdict(list)
    for key in added:
        children[os.path.dirname(key)].append(key)

    min_bytes = args.min * 1024 ** 2
    print(f"{'added':>11}  {'stored':>11}  path")

    def walk(node, indent):
        shown = 0
        for key in sorted(children.get(node, []), key=lambda k: added[k], reverse=True):
            if added[key] < min_bytes:
                continue
            shown += added[key]
            name = key if indent == 0 else os.path.basename(key)
            suffix = "" if key in files else "/"
            print(f"{fmt(added[key])}  {fmt(stored[key])}  {'  ' * indent}{name}{suffix}")
            walk(key, indent + 1)
        if node != "/" and children.get(node):
            rest = added[node] - shown
            if rest >= min_bytes:
                print(f"{fmt(rest)}  {'':>11}  {'  ' * indent}(smaller items)")

    walk("/", 0)

    print(f"\nFile data: {fmt(total_added).strip()} added, {fmt(total_stored).strip()} stored")
    if summary:
        dry = " (dry run)" if summary.get("dry_run") else ""
        print(f"restic summary{dry}: {fmt(summary.get('total_bytes_processed', 0)).strip()} processed, "
              f"{fmt(summary.get('data_added', 0)).strip()} added, "
              f"{fmt(summary.get('data_added_packed', 0)).strip()} stored")


if __name__ == "__main__":
    main()
