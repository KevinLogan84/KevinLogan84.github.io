#!/usr/bin/env python3
"""A failed X fetch must still leave a page, without touching the checkout being deployed.

Fix: run this in a temp copy. Do not call build.main() from pages.yml after
the real build; that step rewrites the index.html Assemble site publishes.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

WATCHED = ("index.html", "snapshot/post.json", "meme.jpg", "bot.png", "template.html")


def digest(path: Path):
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_build(path: Path):
    spec = importlib.util.spec_from_file_location("linkpage_build_failed_fetch", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    before = {name: digest(root / name) for name in WATCHED}
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        shutil.copy(root / "build.py", tmp / "build.py")
        shutil.copy(root / "template.html", tmp / "template.html")
        shutil.copytree(root / "snapshot", tmp / "snapshot")
        for name in ("latest-bot.json", "bot.png", "meme.jpg", "meme.mp4", "avatar.jpg"):
            src = root / name
            if src.is_file():
                shutil.copy(src, tmp / name)
        module = load_build(tmp / "build.py")

        def boom(*_args, **_kwargs):
            raise OSError("simulated fetch failure")

        module.fetch = boom
        module.urllib.request.urlopen = boom
        os.environ.pop("X_BEARER_TOKEN", None)
        previous = os.getcwd()
        try:
            os.chdir(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                code = module.main()
        finally:
            os.chdir(previous)
        page = (tmp / "index.html").read_text(encoding="utf-8")
        snap = json.loads((tmp / "snapshot" / "post.json").read_text(encoding="utf-8"))
    after = {name: digest(root / name) for name in WATCHED}
    problems = []
    if code != 0 or not page.strip() or "{{" in page:
        problems.append(
            f"failed_fetch_keeps_page: failed fetch did not leave a page (exit {code})."
        )
    elif snap.get("url") and snap["url"] not in page:
        problems.append(
            "failed_fetch_keeps_page: rebuilt page is missing the snapshot post "
            f"{snap.get('url')!r}."
        )
    changed = [name for name in WATCHED if before[name] != after[name]]
    if changed:
        problems.append(
            "failed_fetch_keeps_page: the check wrote the deploy checkout ("
            + ", ".join(changed)
            + "). Run it in a temp copy so Assemble site still publishes the real build."
        )
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(
            "Fix: run this in a temp copy. Do not call build.main() from pages.yml after "
            "the real build; that step rewrites the index.html Assemble site publishes.",
            file=sys.stderr,
        )
        return 1
    print("failed_fetch_keeps_page: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
