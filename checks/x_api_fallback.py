#!/usr/bin/env python3
"""Mocked proof of the X API fallback. No paid calls.

fxtwitter stays first. The official API runs only after the timeline fails.
A missing token, or an auth, billing, rate-limit, or other API error, keeps
the last good page and exits 0. The bearer token must not appear in output
or files.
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

TOKEN = "test-bearer-token-do-not-leak-9f3a"
FIX = (
    "Fix: call the X API only after the fxtwitter timeline fails. Keep the last "
    "good page and exit 0 when the token is missing or the API errors. Never log "
    "the bearer token or write it to a file."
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
        return json.dumps(self.payload).encode("utf-8")


def load_build(path: Path):
    spec = importlib.util.spec_from_file_location("linkpage_build_x_api", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def http_error(url, code):
    return urllib.error.HTTPError(url, code, "error", hdrs=None, fp=None)


def user_payload():
    return {
        "data": {
            "id": "1553888707",
            "username": "Kevin_Logan",
            "public_metrics": {
                "tweet_count": 11480,
                "followers_count": 2832,
                "following_count": 2402,
            },
        }
    }


def photo_post(pid="3001", text="Photo day &amp; a walk"):
    return {
        "id": pid,
        "text": text + " https://t.co/photo1",
        "created_at": "2026-12-23T13:42:39.000Z",
        "public_metrics": {"like_count": 12, "reply_count": 3},
        "attachments": {"media_keys": ["3_photo"]},
        "entities": {
            "urls": [{
                "url": "https://t.co/photo1",
                "expanded_url": "https://x.com/Kevin_Logan/status/3001/photo/1",
                "display_url": "pic.x.com/photo1",
                "media_key": "3_photo",
            }]
        },
    }


def gif_post(pid="3000"):
    return {
        "id": pid,
        "text": "A short gif https://t.co/gif1",
        "created_at": "2026-12-23T12:00:00.000Z",
        "public_metrics": {"like_count": 4, "reply_count": 1},
        "attachments": {"media_keys": ["16_gif"]},
        "entities": {
            "urls": [{
                "url": "https://t.co/gif1",
                "expanded_url": "https://x.com/Kevin_Logan/status/3000/video/1",
                "display_url": "pic.x.com/gif1",
                "media_key": "16_gif",
            }]
        },
    }


def long_post(pid="3002"):
    body = "Long post start. " + ("word " * 80) + "end."
    return {
        "id": pid,
        "text": body[:280],
        "created_at": "2026-12-23T14:00:00.000Z",
        "note_tweet": {"text": body + " https://t.co/link1"},
        "public_metrics": {"like_count": 8, "reply_count": 2},
        "entities": {
            "urls": [{
                "url": "https://t.co/link1",
                "expanded_url": "https://example.com/full-story",
                "display_url": "example.com/full-story",
            }]
        },
    }


def timeline_payload(posts, media):
    return {
        "data": posts,
        "includes": {"media": media},
        "meta": {"result_count": len(posts), "newest_id": posts[0]["id"] if posts else None},
    }


PHOTO_MEDIA = {
    "media_key": "3_photo",
    "type": "photo",
    "url": "https://pbs.twimg.com/media/photo.jpg",
    "width": 800,
    "height": 600,
}
GIF_MEDIA = {
    "media_key": "16_gif",
    "type": "animated_gif",
    "preview_image_url": "https://pbs.twimg.com/tweet_video_thumb/gif.jpg",
    "width": 460,
    "height": 196,
    "variants": [
        {"bit_rate": 0, "content_type": "video/mp4", "url": "https://video.twimg.com/tweet_video/gif.mp4"},
    ],
}


def fx_posts():
    return [{
        "id": "2001",
        "text": "From fxtwitter",
        "url": "https://x.com/Kevin_Logan/status/2001",
        "created_timestamp": 1798033359,
        "likes": 5,
        "replies": 1,
        "author": {"screen_name": "Kevin_Logan"},
        "media": {"all": []},
    }]


class Router:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        for prefix, handler in self.routes:
            if prefix in url:
                result = handler(url) if callable(handler) else handler
                if isinstance(result, Exception):
                    raise result
                if isinstance(result, FakeResponse):
                    return result
                if isinstance(result, (bytes, bytearray)):
                    return FakeResponse(result)
                return FakeResponse(result)
        raise OSError(f"unexpected url {url}")


def prepare_tree(root: Path, tmp: Path):
    shutil.copy(root / "build.py", tmp / "build.py")
    shutil.copy(root / "template.html", tmp / "template.html")
    shutil.copytree(root / "snapshot", tmp / "snapshot")
    for name in ("latest-bot.json", "bot.png", "meme.jpg", "meme.mp4", "avatar.jpg"):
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


def leaked(text, root: Path):
    if TOKEN in text:
        return True
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            body = path.read_bytes().decode("utf-8", "replace")
        if TOKEN in body:
            return True
    return False


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    problems = []
    workflow = (root / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    if "X_BEARER_TOKEN" not in workflow:
        problems.append("x_api_fallback: pages.yml does not pass X_BEARER_TOKEN to the build.")
    if "github.event_name != 'pull_request'" not in workflow or "secrets.X_BEARER_TOKEN" not in workflow:
        problems.append(
            "x_api_fallback: the bearer token must be passed only for non-pull_request events."
        )
    build_step = workflow.split("- name: Build page", 1)[-1].split("- name:", 1)[0]
    if "X_BEARER_TOKEN" not in build_step:
        problems.append("x_api_fallback: X_BEARER_TOKEN is not limited to the Build page step.")
    checks_step = workflow.split("- name: Run link page checks", 1)[-1].split("- name:", 1)[0]
    if "X_BEARER_TOKEN" in checks_step or "secrets.X_BEARER_TOKEN" in checks_step:
        problems.append("x_api_fallback: the checks step must not receive the bearer token.")

    def fast_scenario(name, routes, token, setup=None):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            prepare_tree(root, tmp)
            if setup:
                setup(tmp)
            module = load_build(tmp / "build.py")
            router = Router(routes)
            module.urllib.request.urlopen = router
            import time as time_mod
            real_sleep = time_mod.sleep
            time_mod.sleep = lambda _s: None
            old = os.environ.get("X_BEARER_TOKEN")
            if token is None:
                os.environ.pop("X_BEARER_TOKEN", None)
            else:
                os.environ["X_BEARER_TOKEN"] = token
            try:
                code, output = run_main(module, tmp)
            finally:
                time_mod.sleep = real_sleep
                if old is None:
                    os.environ.pop("X_BEARER_TOKEN", None)
                else:
                    os.environ["X_BEARER_TOKEN"] = old
            page = (tmp / "index.html").read_text(encoding="utf-8") if (tmp / "index.html").is_file() else ""
            snap = {}
            snap_path = tmp / "snapshot" / "post.json"
            if snap_path.is_file():
                snap = json.loads(snap_path.read_text(encoding="utf-8"))
            files_ok = not leaked(output, tmp)
            # Copy meme bytes out before the temp dir disappears.
            meme_jpg = (tmp / "meme.jpg").read_bytes() if (tmp / "meme.jpg").is_file() else b""
            meme_mp4 = (tmp / "meme.mp4").read_bytes() if (tmp / "meme.mp4").is_file() else b""
            return {
                "code": code,
                "output": output,
                "page": page,
                "snap": snap,
                "calls": list(router.calls),
                "token_clean": files_ok,
                "meme_jpg": meme_jpg,
                "meme_mp4": meme_mp4,
            }

    def fx_ok(url):
        if "statuses" in url:
            return {"results": fx_posts()}
        if "api.fxtwitter.com/Kevin_Logan" in url:
            return {"user": {"tweets": 10, "followers": 20, "following": 30}}
        if "api.x.com" in url:
            raise AssertionError("X API called while fxtwitter succeeded")
        if "example.com" in url or "twimg.com" in url:
            return b"media"
        return b"<html></html>"

    got = fast_scenario("fxtwitter success", [("http", fx_ok)], TOKEN)
    if got["code"] != 0 or "From fxtwitter" not in got["page"]:
        problems.append("x_api_fallback: fxtwitter success did not publish the fxtwitter post.")
    if any("api.x.com" in url for url in got["calls"]):
        problems.append("x_api_fallback: X API was called even though fxtwitter succeeded.")
    if not got["token_clean"]:
        problems.append("x_api_fallback: fxtwitter success leaked the bearer token.")

    def fx_fail_api_ok(url):
        if "api.fxtwitter.com" in url and "statuses" in url:
            raise http_error(url, 404)
        if "/2/users/by/username/Kevin_Logan" in url:
            return user_payload()
        if "/tweets" in url and "api.x.com" in url:
            return timeline_payload(
                [long_post(), photo_post(), gif_post()],
                [PHOTO_MEDIA, GIF_MEDIA],
            )
        if "pbs.twimg.com/media/photo.jpg" in url:
            return b"photo-bytes"
        if "video.twimg.com/tweet_video/gif.mp4" in url:
            return b"gif-bytes"
        if "tweet_video_thumb/gif.jpg" in url:
            return b"poster-bytes"
        if "api.fxtwitter.com/Kevin_Logan" in url:
            raise http_error(url, 404)
        return b"<html></html>"

    got = fast_scenario("api success", [("http", fx_fail_api_ok)], TOKEN)
    api_calls = [url for url in got["calls"] if "api.x.com" in url]
    if got["code"] != 0:
        problems.append(f"x_api_fallback: API success exited {got['code']}.")
    if "Long post start." not in got["page"] or "example.com/full-story" not in got["page"]:
        problems.append("x_api_fallback: long post text or expanded link missing from the page.")
    if "https://t.co/link1" in got["page"] or "&amp;amp;" in got["page"]:
        problems.append("x_api_fallback: long post kept a t.co link or double-escaped text.")
    if "Photo day &amp; a walk" not in got["page"]:
        problems.append("x_api_fallback: photo post text was not decoded once for the page.")
    if got["snap"].get("id") != "3002":
        problems.append(f"x_api_fallback: latest original was not the long post (got {got['snap'].get('id')!r}).")
    if got["meme_jpg"] != b"photo-bytes":
        problems.append("x_api_fallback: photo meme was not downloaded.")
    if len(api_calls) != 2:
        problems.append(f"x_api_fallback: expected one user lookup and one timeline call, got {len(api_calls)}.")
    if any("since_id=" in url for url in api_calls):
        problems.append("x_api_fallback: first fallback used since_id without a cached timeline.")
    if not got["token_clean"]:
        problems.append("x_api_fallback: API success leaked the bearer token.")

    # GIF as the latest meme: latest post is text-only, older post is the gif.
    def fx_fail_gif(url):
        if "api.fxtwitter.com" in url and "statuses" in url:
            raise http_error(url, 500)
        if "/2/users/by/username/Kevin_Logan" in url:
            return user_payload()
        if "/tweets" in url and "api.x.com" in url:
            text_only = {
                "id": "3010",
                "text": "Just text",
                "created_at": "2026-12-23T15:00:00.000Z",
                "public_metrics": {"like_count": 1, "reply_count": 0},
            }
            return timeline_payload([text_only, gif_post("3009")], [GIF_MEDIA])
        if "gif.mp4" in url:
            return b"gif-bytes"
        if "gif.jpg" in url:
            return b"poster-bytes"
        return b"<html></html>"

    got = fast_scenario("gif", [("http", fx_fail_gif)], TOKEN)
    if got["meme_mp4"] != b"gif-bytes" or got["meme_jpg"] != b"poster-bytes":
        problems.append("x_api_fallback: GIF meme or poster was not downloaded.")
    if (got["snap"].get("meme") or {}).get("type") != "gif":
        problems.append("x_api_fallback: snapshot meme type was not gif.")
    if not got["token_clean"]:
        problems.append("x_api_fallback: GIF scenario leaked the bearer token.")

    def seed_cache(tmp: Path):
        cache = {
            "user_id": "1553888707",
            "newest_id": "3002",
            "posts": [{
                "id": "3002",
                "text": "Long post start.",
                "url": "https://x.com/Kevin_Logan/status/3002",
                "created_timestamp": 1798034400,
                "likes": 8,
                "replies": 2,
                "author": {"screen_name": "Kevin_Logan"},
                "media": {"all": []},
            }],
        }
        snap = json.loads((tmp / "snapshot" / "post.json").read_text(encoding="utf-8"))
        snap["id"] = "3002"
        snap["text"] = "Long post start."
        snap["url"] = "https://x.com/Kevin_Logan/status/3002"
        (tmp / "snapshot" / "post.json").write_text(json.dumps(snap), encoding="utf-8")
        (tmp / "snapshot" / "timeline.json").write_text(json.dumps(cache), encoding="utf-8")
        (tmp / "index.html").write_text("CURRENT PAGE Long post start.", encoding="utf-8")

    def fx_fail_no_new(url):
        if "api.fxtwitter.com" in url and "statuses" in url:
            raise http_error(url, 404)
        if "/2/users/by/username/Kevin_Logan" in url:
            return user_payload()
        if "/tweets" in url and "api.x.com" in url:
            if "since_id=3002" not in url:
                raise AssertionError("since_id missing")
            return {"meta": {"result_count": 0}}
        return b"<html></html>"

    got = fast_scenario("no new posts", [("http", fx_fail_no_new)], TOKEN, setup=seed_cache)
    if got["code"] != 0 or "Long post start." not in got["page"]:
        problems.append("x_api_fallback: empty since_id response did not keep the current post.")
    if "no new posts" not in got["output"]:
        problems.append("x_api_fallback: empty since_id response did not log that there were no new posts.")
    if "keeping last good post" in got["output"] and "no new posts" not in got["output"]:
        problems.append("x_api_fallback: empty since_id response was treated as a failure.")
    if not got["token_clean"]:
        problems.append("x_api_fallback: no-new-posts scenario leaked the bearer token.")

    def fx_fail_only(url):
        if "api.fxtwitter.com" in url:
            raise http_error(url, 404)
        if "api.x.com" in url:
            raise AssertionError("X API called without a token")
        return b"<html></html>"

    got = fast_scenario("missing token", [("http", fx_fail_only)], None)
    if got["code"] != 0:
        problems.append(f"x_api_fallback: missing token exited {got['code']}.")
    if "X_BEARER_TOKEN is missing" not in got["output"]:
        problems.append("x_api_fallback: missing token did not log why the fallback stopped.")
    if "I have to imagine" not in got["page"] and "OLD PAGE" not in got["page"] and "Latest post" not in got["page"]:
        # snapshot text from the repo should be rebuilt
        if not got["page"].strip():
            problems.append("x_api_fallback: missing token did not leave a page.")

    for code in (401, 402, 403, 429, 500):
        def fx_fail_api_error(url, code=code):
            if "api.fxtwitter.com" in url and "statuses" in url:
                raise http_error(url, 404)
            if "api.x.com" in url:
                raise http_error(url, code)
            return b"<html></html>"

        got = fast_scenario(f"api {code}", [("http", fx_fail_api_error)], TOKEN)
        if got["code"] != 0:
            problems.append(f"x_api_fallback: HTTP {code} exited {got['code']}.")
        if f"HTTP {code}" not in got["output"]:
            problems.append(f"x_api_fallback: HTTP {code} did not log the status.")
        if not got["token_clean"]:
            problems.append(f"x_api_fallback: HTTP {code} leaked the bearer token.")
        api_calls = [url for url in got["calls"] if "api.x.com" in url]
        if len(api_calls) != 1:
            problems.append(
                f"x_api_fallback: HTTP {code} retried a billed call ({len(api_calls)} API requests)."
            )

    # Profile counts failing after a good timeline must not call the paid API.
    def fx_timeline_ok_counts_fail(url):
        if "statuses" in url:
            return {"results": fx_posts()}
        if "api.fxtwitter.com/Kevin_Logan" in url:
            raise http_error(url, 404)
        if "api.x.com" in url:
            raise AssertionError("paid counts call")
        return b"<html></html>"

    got = fast_scenario("counts fail", [("http", fx_timeline_ok_counts_fail)], TOKEN)
    if any("api.x.com" in url for url in got["calls"]):
        problems.append("x_api_fallback: a profile-count miss called the paid API.")
    if got["code"] != 0 or "From fxtwitter" not in got["page"]:
        problems.append("x_api_fallback: profile-count miss did not keep the fxtwitter post.")

    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(FIX, file=sys.stderr)
        return 1
    print("x_api_fallback: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
