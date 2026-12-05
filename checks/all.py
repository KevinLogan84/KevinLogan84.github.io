#!/usr/bin/env python3
"""Run every link-page check. Exit 1 if any check fails."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def main():
    scripts = sorted(p for p in HERE.glob("*.py") if p.name != "all.py")
    if not scripts:
        print("checks/all.py: no checks found", file=sys.stderr)
        return 1
    failed = False
    for script in scripts:
        print(f"== {script.name} ==", flush=True)
        result = subprocess.run([sys.executable, str(script), str(ROOT)])
        if result.returncode != 0:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
