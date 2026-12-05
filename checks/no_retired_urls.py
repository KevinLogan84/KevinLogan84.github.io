#!/usr/bin/env python3
"""Reject links to project URLs that 404.

Fix: point X Follow Overlay at https://github.com/KevinLogan84/XFollowOverlay
(X-Follow-Overlay 404s). Point Brassy Monkey at https://brassymonkey.com
(https://kevinrlogan.com/brassy-monkey/ 404s).
"""
import re
import sys
from pathlib import Path

FIX = (
    "Fix: point X Follow Overlay at https://github.com/KevinLogan84/XFollowOverlay "
    "(X-Follow-Overlay 404s). Point Brassy Monkey at https://brassymonkey.com "
    "(https://kevinrlogan.com/brassy-monkey/ 404s)."
)
RETIRED = (
    (re.compile(r"x-follow-overlay", re.I), "X-Follow-Overlay"),
    (re.compile(r"brassy-monkey", re.I), "brassy-monkey"),
)
SCAN_SUFFIXES = {".html", ".py", ".json", ".yml", ".yaml", ".md", ".txt"}


def pages(root: Path):
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if ".git" in path.parts or "checks" in path.parts:
            continue
        if path.suffix.lower() in SCAN_SUFFIXES:
            yield path


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    problems = []
    for path in pages(root):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for number, line in enumerate(lines, 1):
            for pattern, name in RETIRED:
                if pattern.search(line):
                    rel = path.relative_to(root)
                    problems.append(f"no_retired_urls: retired {name} link in {rel}:{number}: {line.strip()}")
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(FIX, file=sys.stderr)
        return 1
    print("no_retired_urls: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
