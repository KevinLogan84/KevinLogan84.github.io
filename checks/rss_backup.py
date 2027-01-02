#!/usr/bin/env python3
"""Mocked proof of the free RSS backup. No live network calls.

fxtwitter stays first. The nitter RSS feed and fxtwitter status lookup run
only after the timeline fails. A failed backup keeps the last good page
and exits 0, with a log line that names the source that failed.
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import urllib.error
from pathlib import Path

FIX = (
    "Fix: keep fxtwitter as the normal source. After the timeline fails, read "
    "nitter RSS, skip the pinned item and replies, and load each original post "
    "with fxtwitter's status lookup. Keep last good counts when the profile is "
    "down. If every source fails, keep the last good page and exit 0."
)


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        if isinstance(self.payload, (bytes, bytearray)):
            return bytes(self.payload)
        if isinstance(self.payload, str):
            return self.payload.encode("utf-8")
        return json.dumps(self.payload).encode("utf-8")


def load_build(path: Path):
    spec = importlib.util.spec_from_file_location("linkpage_build_rss_backup", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def http_error(url, code):
    return urllib.error.HTTPError(url, code, "error", hdrs=None, fp=None)


def fx_post(pid, text, likes=5, replies=1, media=None, ts=1798033359):
    return {
        "id": str(pid),
        "text": text,
        "url": f"https://x.com/Kevin_Logan/status/{pid}",
        "created_timestamp": ts,
        "likes": likes,
        "replies": replies,
        "author": {"screen_name": "Kevin_Logan"},
        "replying_to": None,
        "reposted_by": None,
        "media": {"all": list(media or [])},
    }


def rss_feed(items):
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0"><channel><title>Kevin Logan</title>',
    ]
    for title, pid in items:
        parts.append(
            "<item>"
            f"<title>{title}</title>"
            f"<guid isPermaLink=\"false\">{pid}</guid>"
            f"<link>https://nitter.cf/Kevin_Logan/status/{pid}</link>"
            "</item>"
        )
    parts.append("</channel></rss>")
    return "".join(parts)


PHOTO = {
    "type": "photo",
    "url": "https://pbs.twimg.com/media/photo.jpg",
    "width": 800,
    "height": 600,
}
GIF = {
    "type": "gif",
    "url": "https://video.twimg.com/tweet_video/gif.mp4",
    "thumbnail_url": "https://pbs.twimg.com/tweet_video_thumb/gif.jpg",
    "width": 460,
    "height": 196,
}


class Router:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        result = self.handler(url)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, FakeResponse):
            return result
        if isinstance(result, (bytes, bytearray, str)):
            return FakeResponse(result)
        return FakeResponse(result)


def prepare_tree(root: Path, tmp: Path):
    shutil.copy(root / "build.py", tmp / "build.py")
    shutil.copy(root / "template.html", tmp / "template.html")
    shutil.copytree(root / "snapshot", tmp / "snapshot")
    for name in ("latest-bot.json", "script-this-routine.png", "meme.jpg", "meme.mp4", "avatar.jpg"):
        src = root / name
        if src.is_file():
            shutil.copy(src, tmp / name)
    (tmp / "index.html").write_text("OLD PAGE", encoding="utf-8")


def run_main(module, tmp: Path):
    previous = os.getcwd()
    buf = io.StringIO()
    try:
        os.chdir(tmp)
        with contextlib.redirect_stdout(buf):
            code = module.main()
    finally:
        os.chdir(previous)
    return code, buf.getvalue()


def backup_called(calls):
    return any(
        "nitter." in url or "/status/" in url or "vxtwitter" in url
        for url in calls
    )


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    problems = []
    build_text = (root / "build.py").read_text(encoding="utf-8")
    workflow = (root / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    if "vxtwitter" in build_text:
        problems.append("rss_backup: build.py uses vxtwitter counts.")
    if "X_BEARER_TOKEN" in build_text or "api.x.com" in build_text:
        problems.append("rss_backup: build.py still talks to the paid X API.")
    if "snapshot/timeline.json" not in gitignore:
        problems.append("rss_backup: snapshot/timeline.json is not gitignored.")
    if "snapshot/timeline.json" not in workflow:
        problems.append("rss_backup: pages.yml does not keep the timeline cache.")
    if "meme.jpg" in gitignore and "meme.mp4" in gitignore:
        pass
    tracked_hint = workflow
    if "git add" in tracked_hint and "meme" in tracked_hint:
        problems.append("rss_backup: pages.yml commits meme files.")

    def scenario(handler, setup=None):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            prepare_tree(root, tmp)
            if setup:
                setup(tmp)
            module = load_build(tmp / "build.py")
            router = Router(handler)
            module.urllib.request.urlopen = router
            import time as time_mod
            real_sleep = time_mod.sleep
            time_mod.sleep = lambda _s: None
            try:
                code, output = run_main(module, tmp)
            finally:
                time_mod.sleep = real_sleep
            page = (tmp / "index.html").read_text(encoding="utf-8") if (tmp / "index.html").is_file() else ""
            snap = {}
            snap_path = tmp / "snapshot" / "post.json"
            if snap_path.is_file():
                snap = json.loads(snap_path.read_text(encoding="utf-8"))
            cache = {}
            cache_path = tmp / "snapshot" / "timeline.json"
            if cache_path.is_file():
                cache = json.loads(cache_path.read_text(encoding="utf-8"))
            meme_jpg = (tmp / "meme.jpg").read_bytes() if (tmp / "meme.jpg").is_file() else b""
            meme_mp4 = (tmp / "meme.mp4").read_bytes() if (tmp / "meme.mp4").is_file() else b""
            return {
                "code": code,
                "output": output,
                "page": page,
                "snap": snap,
                "cache": cache,
                "calls": list(router.calls),
                "meme_jpg": meme_jpg,
                "meme_mp4": meme_mp4,
            }

    def fx_ok(url):
        if "statuses" in url:
            return {"results": [fx_post("2001", "From fxtwitter")]}
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            return {"user": {"tweets": 10, "followers": 20, "following": 30}}
        if "nitter." in url or "/status/" in url:
            raise AssertionError("backup called while fxtwitter succeeded")
        if "vxtwitter" in url:
            raise AssertionError("vxtwitter called")
        return b"<html></html>"

    got = scenario(fx_ok)
    if got["code"] != 0 or "From fxtwitter" not in got["page"]:
        problems.append("rss_backup: fxtwitter success did not publish the fxtwitter post.")
    if backup_called(got["calls"]):
        problems.append("rss_backup: backup ran even though the fxtwitter timeline succeeded.")
    if "10" not in got["page"] or got["snap"].get("posts") != "10":
        problems.append("rss_backup: fxtwitter success did not use live profile counts.")

    statuses = {
        "4002": fx_post("4002", "Latest original from backup", likes=12, replies=3, ts=1798034400),
        "4001": fx_post("4001", "Photo day", likes=4, replies=1, media=[PHOTO], ts=1798034000),
        "4000": fx_post("4000", "A short gif", likes=2, replies=0, media=[GIF], ts=1798033000),
        "3999": fx_post("3999", "Older cached meme caption", media=[PHOTO], ts=1798032000),
        "9999": fx_post("9999", "Pinned roadmap video"),
        "9998": fx_post("9998", "R to @someone: reply text"),
    }

    def lookup(url):
        for pid, post in statuses.items():
            if url.rstrip("/").endswith("/status/" + pid) or f"/status/{pid}" in url:
                return {"code": 200, "tweet": post}
        return None

    def media_or_bot(url):
        if "pbs.twimg.com/media/photo.jpg" in url:
            return b"photo-bytes"
        if "video.twimg.com/tweet_video/gif.mp4" in url:
            return b"gif-bytes"
        if "tweet_video_thumb/gif.jpg" in url:
            return b"poster-bytes"
        if "vxtwitter" in url:
            raise AssertionError("vxtwitter called")
        return b"<html></html>"

    feed = rss_feed([
        ("Pinned: Grok roadmap", "9999"),
        ("Latest original from backup", "4002"),
        ("R to @Kevin_Logan: https://t.co/reply", "9998"),
        ("Photo day", "4001"),
        ("A short gif", "4000"),
    ])

    def timeline_fail_backup_ok(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/Kevin_Logan/rss" in url:
            return feed
        if "nitter.gq/" in url:
            raise AssertionError("second nitter host called while nitter.cf returned RSS")
        found = lookup(url)
        if found:
            return found
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            return {"user": {"tweets": 11480, "followers": 2832, "following": 2402}}
        return media_or_bot(url)

    got = scenario(timeline_fail_backup_ok)
    if got["code"] != 0:
        problems.append(f"rss_backup: backup success exited {got['code']}.")
    if "Latest original from backup" not in got["page"]:
        problems.append("rss_backup: timeline failure did not publish the RSS original.")
    if got["snap"].get("id") != "4002":
        problems.append(f"rss_backup: latest original was not 4002 (got {got['snap'].get('id')!r}).")
    if "12 likes" not in got["page"] or "3 replies" not in got["page"]:
        problems.append("rss_backup: hydrated likes or replies missing from the page.")
    if "11,480" not in got["page"]:
        problems.append("rss_backup: live profile counts were not used when the profile was up.")
    if any("/status/9999" in url or "/status/9998" in url for url in got["calls"]):
        problems.append("rss_backup: pinned item or reply was loaded from the status lookup.")
    if "Pinned roadmap" in got["page"] or "reply text" in got["page"]:
        problems.append("rss_backup: pinned item or reply was published as the latest post.")
    if got["meme_jpg"] != b"photo-bytes":
        problems.append("rss_backup: photo meme was not downloaded.")
    if (got["snap"].get("meme") or {}).get("type") != "photo":
        problems.append("rss_backup: snapshot meme type was not photo.")
    if "fxtwitter timeline failed" not in got["output"]:
        problems.append("rss_backup: timeline failure did not name fxtwitter.")

    gif_feed = rss_feed([
        ("Pinned: Grok roadmap", "9999"),
        ("Just text", "4010"),
        ("R to @other: nope", "9998"),
        ("A short gif", "4000"),
    ])
    statuses["4010"] = fx_post("4010", "Just text", ts=1798035000)

    def timeline_fail_gif(url):
        if "statuses" in url:
            raise http_error(url, 500)
        if "nitter.cf/Kevin_Logan/rss" in url:
            return gif_feed
        found = lookup(url)
        if found:
            return found
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            raise http_error(url, 404)
        return media_or_bot(url)

    got = scenario(timeline_fail_gif)
    if got["meme_mp4"] != b"gif-bytes" or got["meme_jpg"] != b"poster-bytes":
        problems.append("rss_backup: GIF meme or poster was not downloaded.")
    if (got["snap"].get("meme") or {}).get("type") != "gif":
        problems.append("rss_backup: snapshot meme type was not gif.")
    committed = json.loads((root / "snapshot" / "post.json").read_text(encoding="utf-8"))
    if got["snap"].get("posts") != committed.get("posts"):
        problems.append(
            "rss_backup: profile miss did not keep last good counts "
            f"(got {got['snap'].get('posts')!r})."
        )

    def rss_fail(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/" in url:
            raise http_error(url, 502)
        if "nitter.gq/" in url:
            return b"<html>challenge</html>"
        if "/status/" in url:
            raise AssertionError("status lookup ran after RSS failed")
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            raise http_error(url, 404)
        return media_or_bot(url)

    got = scenario(rss_fail)
    if got["code"] != 0:
        problems.append(f"rss_backup: RSS failure exited {got['code']}.")
    if "nitter RSS failed" not in got["output"]:
        problems.append("rss_backup: RSS failure did not name the RSS source.")
    if not got["page"].strip():
        problems.append("rss_backup: RSS failure did not leave a page.")
    if got["snap"].get("url") and got["snap"]["url"] not in got["page"] and "OLD PAGE" not in got["page"]:
        problems.append("rss_backup: RSS failure did not keep the last good post.")

    def status_fail(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/Kevin_Logan/rss" in url:
            return rss_feed([("Latest original from backup", "4002")])
        if "/status/" in url:
            raise http_error(url, 404)
        return media_or_bot(url)

    got = scenario(status_fail)
    if got["code"] != 0:
        problems.append(f"rss_backup: status lookup failure exited {got['code']}.")
    if "fxtwitter status lookup failed" not in got["output"]:
        problems.append("rss_backup: status lookup failure did not name that source.")
    if "Latest original from backup" in got["page"]:
        problems.append("rss_backup: status lookup failure still published the RSS title.")
    if got["snap"].get("url") and got["snap"]["url"] not in got["page"]:
        problems.append("rss_backup: status lookup failure did not keep the last good post.")

    def every_fail(url):
        if "statuses" in url or "/status/" in url or "nitter." in url:
            raise http_error(url, 404)
        if url.rstrip("/").endswith("/Kevin_Logan"):
            raise http_error(url, 404)
        if "vxtwitter" in url:
            raise AssertionError("vxtwitter called")
        return media_or_bot(url)

    got = scenario(every_fail)
    if got["code"] != 0:
        problems.append(f"rss_backup: every source failing exited {got['code']}.")
    if "fxtwitter timeline failed" not in got["output"]:
        problems.append("rss_backup: total failure did not name the fxtwitter timeline.")
    if "nitter RSS failed" not in got["output"]:
        problems.append("rss_backup: total failure did not name nitter RSS.")
    if "keeping last good post" not in got["output"]:
        problems.append("rss_backup: total failure did not log that the last good post was kept.")
    if got["snap"].get("url") and got["snap"]["url"] not in got["page"]:
        problems.append("rss_backup: total failure did not keep the last good post.")

    def malformed(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/" in url:
            return b"<rss><channel><item><title>broken"
        if "nitter.gq/" in url:
            return b"not xml at all"
        if "/status/" in url:
            raise AssertionError("status lookup ran after malformed RSS")
        return media_or_bot(url)

    got = scenario(malformed)
    if got["code"] != 0:
        problems.append(f"rss_backup: malformed RSS exited {got['code']}.")
    if "malformed RSS" not in got["output"] and "nitter RSS failed" not in got["output"]:
        problems.append("rss_backup: malformed RSS did not log the RSS failure.")
    if got["snap"].get("url") and got["snap"]["url"] not in got["page"]:
        problems.append("rss_backup: malformed RSS did not keep the last good post.")

    def second_host(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/" in url:
            return b"<html>not rss</html>"
        if "nitter.gq/Kevin_Logan/rss" in url:
            return feed
        found = lookup(url)
        if found:
            return found
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            return {"user": {"tweets": 11, "followers": 22, "following": 33}}
        return media_or_bot(url)

    got = scenario(second_host)
    if got["snap"].get("id") != "4002":
        problems.append("rss_backup: second nitter host with real RSS did not publish the original.")
    if not any("nitter.gq/" in url for url in got["calls"]):
        problems.append("rss_backup: second nitter host was not tried after the first host failed.")

    def seed_cache(tmp: Path):
        cache = {
            "newest_id": "3999",
            "posts": [statuses["3999"]],
        }
        (tmp / "snapshot" / "timeline.json").write_text(json.dumps(cache), encoding="utf-8")

    short_feed = rss_feed([("Just text", "4010")])

    def short_rss(url):
        if "statuses" in url:
            raise http_error(url, 404)
        if "nitter.cf/Kevin_Logan/rss" in url:
            return short_feed
        found = lookup(url)
        if found:
            return found
        if url.rstrip("/").endswith("/Kevin_Logan") and "nitter." not in url:
            return {"user": {"tweets": 11, "followers": 22, "following": 33}}
        return media_or_bot(url)

    got = scenario(short_rss, setup=seed_cache)
    if got["snap"].get("id") != "4010":
        problems.append("rss_backup: short RSS did not publish the newest original.")
    if (got["snap"].get("meme") or {}).get("page_url") != statuses["3999"]["url"]:
        problems.append("rss_backup: short RSS did not choose the cached meme.")
    if got["meme_jpg"] != b"photo-bytes":
        problems.append("rss_backup: cached photo meme was not downloaded.")

    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(FIX, file=sys.stderr)
        return 1
    print("rss_backup: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
