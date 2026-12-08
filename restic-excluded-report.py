#!/usr/bin/env python3
"""List what a restic backup leaves out.

Walks the folders you back up and prints every file and folder that is missing
from a backup's file list, with its size. That's everything your excludes,
--exclude-caches and --one-file-system skipped, plus anything restic couldn't read.
Excluded folders are listed once, not file by file.

The file list comes from the JSON output of `restic backup --json -vv` (also with --dry-run).
Run this as root, so it can see the same files restic sees:

  sudo python3 restic-excluded-report.py /tmp/restic-dryrun.json
  sudo python3 restic-excluded-report.py /tmp/restic-dryrun.json --by-path | less

Files created after that restic run also show up as missing.
"""
import argparse
import json
import os
import stat
import sys


def fmt(n):
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024:
            return f"{n:7.1f} {unit:<3}"
        n /= 1024
    return f"{n:7.1f} TiB"


def load_items(path):
    items = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("message_type") == "verbose_status" and msg.get("item"):
                items.add(msg["item"].rstrip("/") or "/")
    return items


def read_roots(include_file):
    roots = []
    with open(include_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                roots.append(line.rstrip("/") or "/")
    return roots


def tree_size(path, dev):
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return st.st_size
    total = 0
    for cur, dirs, files in os.walk(path):
        keep = []
        for d in dirs:
            try:
                s = os.lstat(os.path.join(cur, d))
            except OSError:
                continue
            if stat.S_ISDIR(s.st_mode) and s.st_dev == dev:
                keep.append(d)
        dirs[:] = keep
        for name in files:
            try:
                total += os.lstat(os.path.join(cur, name)).st_size
            except OSError:
                pass
    return total


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("json_file", help="saved output of restic backup --json -vv")
    parser.add_argument("--includes", default="/etc/restic/discovery-includes.txt",
                        help="restic --files-from list (default: %(default)s)")
    parser.add_argument("--min", type=float, default=0,
                        help="hide entries smaller than this many MiB (default 0)")
    parser.add_argument("--by-path", action="store_true",
                        help="sort by path instead of size")
    args = parser.parse_args()

    items = load_items(args.json_file)
    if not items:
        sys.exit("No per-file entries found. Run restic backup with --json -vv.")
    roots = read_roots(args.includes)

    missing = []  # (path, note)
    for root in roots:
        if not os.path.lexists(root):
            print(f"note: {root} is in the include list but doesn't exist", file=sys.stderr)
            continue
        if root not in items:
            missing.append((root, "whole include path"))
            continue
        dev = os.lstat(root).st_dev
        for cur, dirs, files in os.walk(root):
            children = len(dirs) + len(files)
            here = []
            keep = []
            for d in dirs:
                p = os.path.join(cur, d)
                try:
                    s = os.lstat(p)
                except OSError:
                    continue
                if not stat.S_ISDIR(s.st_mode):  # symlink to a folder
                    if p not in items:
                        here.append((p, "symlink"))
                    continue
                if s.st_dev != dev:
                    if p not in items:
                        here.append((p, "other filesystem"))
                    continue
                if p in items:
                    keep.append(d)
                else:
                    here.append((p, ""))
            dirs[:] = keep
            for name in files:
                p = os.path.join(cur, name)
                if p not in items:
                    here.append((p, ""))
            # --exclude-caches keeps CACHEDIR.TAG and drops the rest: report the folder once
            tag = os.path.join(cur, "CACHEDIR.TAG")
            if "CACHEDIR.TAG" in files and tag in items and len(here) == children - 1 and here:
                dirs[:] = []
                missing.append((cur, "cache folder (CACHEDIR.TAG)"))
            else:
                missing.extend(here)

    rows = []
    for path, note in missing:
        try:
            dev = os.lstat(path).st_dev
        except OSError:
            continue
        rows.append((tree_size(path, dev), path, note))

    min_bytes = args.min * 1024 ** 2
    rows = [r for r in rows if r[0] >= min_bytes]
    rows.sort(key=(lambda r: r[1]) if args.by_path else (lambda r: -r[0]))
    for size, path, note in rows:
        suffix = "/" if os.path.isdir(path) and not os.path.islink(path) else ""
        extra = f"   [{note}]" if note else ""
        print(f"{fmt(size)}  {path}{suffix}{extra}")
    total = sum(r[0] for r in rows)
    print(f"\n{len(rows)} entries, {fmt(total).strip()} left out", file=sys.stderr)


if __name__ == "__main__":
    main()
