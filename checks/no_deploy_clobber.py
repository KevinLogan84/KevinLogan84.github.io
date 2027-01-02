#!/usr/bin/env python3
"""The Pages workflow must not call build.main() on the tree it is about to publish.

Fix: delete the inline "Failed fetch still builds" step. Prove a failed X
fetch in a temp copy with checks/failed_fetch_keeps_page.py. build.main()
rewrites index.html, so a step that calls it before Assemble site publishes
the fallback page instead of the build that just succeeded.
"""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

FIX = (
    "Fix: delete the inline \"Failed fetch still builds\" step. Prove a failed X "
    "fetch in a temp copy with checks/failed_fetch_keeps_page.py. build.main() "
    "rewrites index.html, so a step that calls it before Assemble site publishes "
    "the fallback page instead of the build that just succeeded."
)
SENTINEL = "SENTINEL-FRESH-BUILD"


def load_build(path: Path):
    spec = importlib.util.spec_from_file_location("linkpage_build_clobber", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def workflow_hits(text: str):
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        if "build.main" in line:
            hits.append(f"  L{number}: {line.strip()}")
    return hits


def fresh_build_was_overwritten(root: Path):
    """Run the workflow's failed-fetch snippet in a copy. True if it destroys a fresh index."""
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        shutil.copy(root / "build.py", tmp / "build.py")
        template = root / "template.html"
        if template.is_file():
            shutil.copy(template, tmp / "template.html")
        snapshot = root / "snapshot"
        if snapshot.is_dir():
            shutil.copytree(snapshot, tmp / "snapshot")
        for name in ("latest-bot.json", "script-this-routine.png", "meme.jpg", "meme.mp4", "avatar.jpg"):
            src = root / name
            if src.is_file():
                shutil.copy(src, tmp / name)
        index = tmp / "index.html"
        index.write_text(SENTINEL, encoding="utf-8")
        module = load_build(tmp / "build.py")

        def boom(*_args, **_kwargs):
            raise OSError("simulated fetch failure")

        module.fetch = boom
        if hasattr(module, "urllib"):
            module.urllib.request.urlopen = boom
        previous = os.getcwd()
        try:
            os.chdir(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                module.main()
        finally:
            os.chdir(previous)
        text = index.read_text(encoding="utf-8", errors="replace") if index.is_file() else ""
        return SENTINEL not in text


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    workflow = root / ".github" / "workflows" / "pages.yml"
    if not workflow.is_file():
        print(f"no_deploy_clobber: {workflow} is missing", file=sys.stderr)
        return 1
    problems = []
    hits = workflow_hits(workflow.read_text(encoding="utf-8"))
    if hits:
        problems.append(
            "no_deploy_clobber: pages.yml calls build.main() in the deploy job:\n"
            + "\n".join(hits)
        )
        try:
            if fresh_build_was_overwritten(root):
                problems.append(
                    "no_deploy_clobber: that call replaced a fresh index.html "
                    f"({SENTINEL!r} was gone after build.main() with the fetch forced to fail)."
                )
        except Exception as exc:
            problems.append(f"no_deploy_clobber: could not reproduce the overwrite ({exc}).")
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(FIX, file=sys.stderr)
        return 1
    print("no_deploy_clobber: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
