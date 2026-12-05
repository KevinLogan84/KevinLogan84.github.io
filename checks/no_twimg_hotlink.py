#!/usr/bin/env python3
"""The page must not hotlink twimg, and a failed download must not wipe the local meme.

Fix: read the full response in save(), write a temp file, and os.replace it
into place. Do not open the destination before that read finishes. Pass
mm["url"] only to save(). If save() returns None, call chosen_meme() so the
previous local meme in snapshot/post.json stays. Do not set remote_html.
twimg blocks hotlinking.
"""
import contextlib
import importlib.util
import io
import re
import sys
import tempfile
from pathlib import Path

FIX = (
    'Fix: read the full response in save(), write a temp file, and os.replace it '
    'into place. Do not open the destination before that read finishes. Pass mm["url"] '
    "only to save(). If save() returns None, call chosen_meme() so the previous local "
    "meme in snapshot/post.json stays. Do not set remote_html. twimg blocks hotlinking."
)
MEDIA_URL = re.compile(r"""mm\[["']url["']\]""")
HOTLINK_HOST = re.compile(r"(?:video|pbs)\.twimg\.com", re.I)


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        if isinstance(self.payload, BaseException):
            raise self.payload
        return self.payload


def load_build(root: Path):
    path = root / "build.py"
    spec = importlib.util.spec_from_file_location("linkpage_build_hotlink", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def save_body(text):
    match = re.search(r"^def save\(.*?(?=^def |\Z)", text, re.M | re.S)
    return match.group(0) if match else ""


def hotlink_lines(text):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in MEDIA_URL.finditer(line):
            before = line[: match.start()]
            if re.search(r"save\(\s*$", before):
                continue
            found.append(f"  L{number}: {line.strip()}")
    return found


def tracked_pages(root: Path):
    pages = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if ".git" in path.parts or "checks" in path.parts:
            continue
        if path.suffix.lower() in {".html", ".py", ".json", ".yml", ".yaml", ".md"}:
            pages.append(path)
    return pages


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    build_py = root / "build.py"
    if not build_py.is_file():
        print(f"no_twimg_hotlink: {build_py} is missing", file=sys.stderr)
        return 1
    text = build_py.read_text(encoding="utf-8")
    problems = []

    body = save_body(text)
    if 'open(name, "wb")' in body or "os.replace" not in body:
        problems.append(
            'no_twimg_hotlink: save() still writes the destination directly '
            '(open(name, "wb") before the download has finished, or no os.replace).'
        )
    embedded = hotlink_lines(text)
    if embedded:
        problems.append(
            "no_twimg_hotlink: build.py puts the remote media URL in the page:\n"
            + "\n".join(embedded)
        )
    if re.search(r"""remote_html["']\]\s*=""", text) or re.search(
        r"""\.get\(["']remote_html["']\)""", text
    ):
        problems.append(
            "no_twimg_hotlink: build.py still assigns or renders remote_html. "
            'Dropping a stale key (k != "remote_html") is fine; embedding it is not.'
        )
    if len(re.findall(r"\bchosen_meme\s*\(", text)) < 2:
        problems.append("no_twimg_hotlink: main() does not call chosen_meme().")
    for path in tracked_pages(root):
        if path.name == "build.py":
            continue
        page = path.read_text(encoding="utf-8", errors="replace")
        if HOTLINK_HOST.search(page):
            problems.append(f"no_twimg_hotlink: {path.relative_to(root)} hotlinks twimg.")

    try:
        module = load_build(root)
    except Exception as exc:
        problems.append(f"no_twimg_hotlink: could not load build.py: {exc}")
        module = None

    if module is not None and hasattr(module, "save"):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "meme.jpg"
            dest.write_bytes(b"good-image")

            def drop(*_args, **_kwargs):
                return _Resp(OSError("connection dropped"))

            module.urllib.request.urlopen = drop
            with contextlib.redirect_stdout(io.StringIO()):
                saved = module.save("https://video.twimg.com/tweet_video/x.mp4", str(dest))
            if saved is not None or dest.read_bytes() != b"good-image":
                problems.append(
                    "no_twimg_hotlink: save() wiped the local meme when the download "
                    f"dropped (left {dest.read_bytes()!r}; the file was b'good-image')."
                )

            fresh = Path(tmp) / "meme-new.jpg"
            fresh.write_bytes(b"old")

            def ok(*_args, **_kwargs):
                return _Resp(b"new-bytes")

            module.urllib.request.urlopen = ok
            with contextlib.redirect_stdout(io.StringIO()):
                wrote = module.save("https://video.twimg.com/tweet_video/ok.mp4", str(fresh))
            if wrote != str(fresh) or fresh.read_bytes() != b"new-bytes":
                problems.append(
                    "no_twimg_hotlink: save() did not replace the file after a full download "
                    f"(returned {wrote!r}, bytes {fresh.read_bytes()!r})."
                )

            if hasattr(module, "chosen_meme") and hasattr(module, "meme_html"):
                kept = Path(tmp) / "kept.jpg"
                kept.write_bytes(b"photo")
                previous = {
                    "type": "photo",
                    "image": str(kept),
                    "page_url": "https://x.com/Kevin_Logan/status/1",
                    "caption": "kept",
                }
                downloaded = {
                    "type": "photo",
                    "image": str(Path(tmp) / "missing.jpg"),
                    "remote_html": '<img src="https://pbs.twimg.com/media/x.jpg" alt="Latest meme">',
                    "page_url": "https://x.com/Kevin_Logan/status/2",
                    "caption": "missing",
                }
                chosen = module.chosen_meme(downloaded, previous)
                rendered = module.meme_html(downloaded)
                if not chosen or chosen.get("image") != str(kept) or "remote_html" in chosen:
                    problems.append(
                        "no_twimg_hotlink: chosen_meme() did not keep the previous local file "
                        f"(got {chosen!r})."
                    )
                if "twimg" in rendered or "http" in rendered:
                    problems.append(
                        "no_twimg_hotlink: meme_html() emitted a remote src:\n" + rendered
                    )

    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(FIX, file=sys.stderr)
        return 1
    print("no_twimg_hotlink: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
