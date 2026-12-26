#!/usr/bin/env python3
"""Check a vendored snapshot offline. Compare with an optional local checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import textwrap

root = Path(__file__).resolve().parents[1]
lock = root / "shared.json"


def digest(path, render=False):
    if path.is_symlink() or not path.exists():
        raise ValueError(f"missing or symlink: {path}")
    h = hashlib.sha256()
    for f in sorted(path.rglob("*")) if path.is_dir() else [path]:
        if f.is_symlink():
            raise ValueError(f"symlink: {f}")
        if f.is_dir():
            continue
        if not f.is_file():
            raise ValueError(f"not a regular file: {f}")
        h.update(f.relative_to(path).as_posix().encode() + b"\0")
        h.update(b"x" if f.stat().st_mode & 0o111 else b"-")
        content = f.read_bytes()
        if render:
            if f.name != "release.yml" or content.count(b"@TAG@") != 2:
                raise ValueError("expected the standard release template")
            tag = textwrap.indent((path.parent / "tag.sh").read_text().rstrip(), " " * 10)
            content = content.replace(b"@TAG@", tag.encode())
        h.update(hashlib.sha256(content).digest())
    return h.hexdigest()


def check():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--against", type=Path, help="clean local checkout of one home")
    parser.add_argument("--record", action="store_true", help="pin only if all local copies match the home")
    args = parser.parse_args()
    data = json.loads(lock.read_text())
    if not data or args.record and not args.against:
        parser.error("record needs --against and a nonempty lock")
    if args.against:
        name = args.against.resolve().name
        if name not in data:
            parser.error("expected a checkout named " + " or ".join(data))
        def git(*words):
            return subprocess.check_output(["git", "-C", args.against, *words], text=True).strip()
        if git("status", "--porcelain"):
            parser.error("use a clean reference checkout")
        head = git("rev-parse", "HEAD")
    errors = []
    for repo, pin in data.items():
        compare = args.against and name == repo
        update = compare and args.record
        if not pin["files"] or not (update or re.fullmatch("[a-f0-9]{40}", pin["commit"])):
            raise ValueError(f"missing pins for {repo}")
        for local, entry in pin["files"].items():
            actual = digest(root / local)
            if compare and actual != digest(args.against / entry["source"], entry.get("render", False)):
                errors.append(f"{local}: stale or different from {repo} {head} (pin {pin['commit']})")
            if update:
                entry["sha256"] = actual
            elif entry["sha256"] != actual:
                errors.append(f"{local}: changed since {repo} {pin['commit']}")
        if update:
            pin["commit"] = head
    if args.against and (git("rev-parse", "HEAD") != head or git("status", "--porcelain")):
        parser.error("reference checkout changed during comparison")
    if errors:
        sys.exit("\n".join(errors))
    if args.record:
        lock.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print("Shared copies match " + ", ".join(k + " " + v["commit"][:12] for k, v in data.items()))


if __name__ == "__main__":
    try:
        check()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
