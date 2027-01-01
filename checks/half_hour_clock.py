#!/usr/bin/env python3
"""Mocked proof of the half-hour clock and the sturdier feed fallbacks. No network."""
import contextlib
import html
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

NOW = 1_800_000_000
problems = []


def expect(ok, msg):
    if not ok:
        problems.append(msg)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args)
    return result, out.getvalue()


def err(code):
    return urllib.error.HTTPError("https://example.invalid", code, "error", hdrs=None, fp=None)


def run(rid, age, status="completed", conclusion="success", event="workflow_dispatch"):
    at = datetime.fromtimestamp(NOW - age, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": rid, "created_at": at, "run_started_at": at, "status": status,
            "conclusion": conclusion if status == "completed" else None, "event": event}


class FakeGitHub:
    def __init__(self, timer=30, clock=(), pages=(), fail=None):
        self.timer, self.clock, self.pages = timer, list(clock), list(pages)
        self.fail = dict(fail or {})
        self.started = []

    def call(self, path, body=None):
        for key, codes in self.fail.items():
            if key in path and codes:
                raise err(codes.pop(0))
        if path.startswith("/environments/"):
            if self.timer is None:
                raise err(404)
            return {"protection_rules": [{"type": "wait_timer", "wait_timer": self.timer}] if self.timer else []}
        m = re.match(r"/actions/workflows/([^/]+)/(runs|dispatches)", path)
        if m:
            if m.group(2) == "dispatches":
                assert body == {"ref": "main"}
                self.started.append(m.group(1))
                return {}
            return {"workflow_runs": self.clock if m.group(1) == "clock.yml" else self.pages}
        m = re.match(r"/actions/runs/(\d+)", path)
        return next(r for r in self.clock if str(r["id"]) == m.group(1))


def check_clock(root):
    c = load(root / ".github/clock.py", "linkpage_clock")

    def go(cmd, **kw):
        gh = FakeGitHub(**kw)
        code, _ = quiet(cmd, gh, "1", NOW)
        return code, gh.started

    for timer in (None, 0, 5):
        expect(go(c.arm, timer=timer) == (0, []), f"arm must stay idle with timer {timer}")
    expect(go(c.arm) == (0, ["clock.yml"]), "arm must start a stopped clock")
    expect(go(c.arm, clock=[run(2, 600, "waiting")]) == (0, []), "arm must not start a second chain")
    expect(go(c.arm, clock=[run(2, 9000, "queued")]) == (0, ["clock.yml"]), "a stuck run must not block arm")

    own = run(1, 1810, "in_progress")
    both = ["clock.yml", "pages.yml"]
    expect(go(c.tick, clock=[own], pages=[run(9, 1800)]) == (0, both), "tick must re-arm and rebuild")
    expect(go(c.tick, clock=[run(1, 20, "in_progress")]) == (0, []), "tick without a wait must stop")
    expect(go(c.tick, clock=[own, run(2, 5, "waiting")]) == (0, ["pages.yml"]), "tick must not double-arm")
    expect(go(c.tick, clock=[own], pages=[run(9, 120, event="schedule")]) == (0, ["clock.yml"]),
           "tick must skip right after another rebuild")
    expect(go(c.tick, clock=[own], pages=[run(9, 120, conclusion="failure")]) == (0, both),
           "a failed rebuild must not suppress the next")
    expect(go(c.tick, clock=[own], fail={"clock.yml/dispatches": [502, 500]}) == (0, both), "retry dispatch")
    expect(go(c.tick, clock=[own], fail={"pages.yml/dispatches": [422]}) == (1, ["clock.yml"]),
           "a failed rebuild start must keep the chain")
    expect(go(c.tick, clock=[own], fail={"clock.yml/runs": [500] * 3, "pages.yml/runs": [500] * 3}) == (0, both),
           "failed listings must not stop the clock")

    # A simulated day: one rebuild per tick, one chain.
    gh, t, ticks = FakeGitHub(), NOW, 0
    quiet(c.arm, gh, "0", t)
    while t < NOW + 86400 - 1800:
        t += 1815
        ticks += 1
        r = run(ticks, NOW - (t - 1815), "in_progress")
        gh.clock = [r] + [dict(x, status="completed") for x in gh.clock]
        quiet(c.tick, gh, str(ticks), t)
        gh.pages = [run(1000 + ticks, NOW - t)]
        quiet(c.arm, gh, str(1000 + ticks), t + 5)
    expect(gh.started.count("pages.yml") == ticks and gh.started.count("clock.yml") == ticks + 1,
           "simulated day drifted from one chain")

    clock = (root / ".github/workflows/clock.yml").read_text()
    pages = (root / ".github/workflows/pages.yml").read_text()
    expect(f"name: {c.ENVIRONMENT}" in clock and "clock.py tick" in clock, "clock.yml must wait on the timer")
    expect("clock.py arm" in pages and "workflow_dispatch:" in pages, "pages.yml must restart the clock")
    expect("refs/heads/main" in clock and "cancel-in-progress: false" in pages, "keep main-only and queueing")
    for text in (clock, pages):
        expect("secrets." not in text and not re.search(r"sleep\s+\d{3,}", text), "no secrets or long sleeps")


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def post(pid, text, **kw):
    return {"id": str(pid), "text": text, "url": f"https://x.com/Kevin_Logan/status/{pid}",
            "created_timestamp": 1_798_800_000 + pid, "likes": 7, "replies": 2,
            "author": {"screen_name": "Kevin_Logan"}, "media": {"all": []}, **kw}


def feed(*items, host="nitter.netbub.com"):
    body = "".join(
        f'<item><title>{html.escape(t)}</title><dc:creator>@Kevin_Logan</dc:creator>'
        f'<description><![CDATA[<p>{t}</p><img src="https://example.invalid/a.jpg" />]]></description>'
        f'<pubDate>Fri, 01 Jan 2027 19:17:02 GMT</pubDate><guid>{i}</guid>'
        f'<link>https://{host}/Kevin_Logan/status/{i}#m</link></item>' for i, t in items)
    return ('<?xml version="1.0"?><rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
            + body + "</channel></rss>").encode()


def check_feeds(root):
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        for f in ("build.py", "template.html", "meme.jpg", "meme.mp4"):
            if (root / f).is_file():
                shutil.copy(root / f, tmp / f)
        snap = json.loads((root / "snapshot/post.json").read_text())
        b = load(tmp / "build.py", "linkpage_build_clock")
        b._BOT = {}
        real = b.urllib.request.urlopen
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            feed_cases(b, snap)
        finally:
            os.chdir(cwd)
            b.urllib.request.urlopen = real
            os.environ.pop("LINKPAGE_RETRY_WAIT", None)


def feed_cases(b, snap):
    base = {**snap, "id": "500", "url": "https://x.com/Kevin_Logan/status/500", "created_timestamp": 1_798_800_500}
    hosts = [u.split("/")[2] for u in b.NITTER_RSS]
    calls = []

    def go(table, cache=None):
        b.save_snapshot(base)
        if os.path.exists(b.TIMELINE_CACHE):
            os.remove(b.TIMELINE_CACHE)
        if cache:
            b.save_timeline_cache(cache)
        calls.clear()

        def opener(req, timeout=None):
            url = req.full_url
            calls.append(url)
            for key, val in table.items():
                if url.endswith(key) or (key.endswith("*") and key[:-1] in url):
                    val = val(url) if callable(val) else val
                    if isinstance(val, Exception):
                        raise val
                    return Resp(val if isinstance(val, bytes) else json.dumps(val).encode())
            raise err(404)
        b.urllib.request.urlopen = opener
        code, out = quiet(b.main)
        expect(code == 0, "build must exit 0")
        return b.load_snapshot(), out

    live = {"screen_name": "Kevin_Logan", "statuses": 100, "followers": 50, "following": 20}
    os.environ.pop("LINKPAGE_RETRY_WAIT", None)

    # First host refuses, the second answers; a flaky v1 lookup falls back to v2.
    got, _ = go({f"{hosts[0]}/Kevin_Logan/rss": err(403),
                 f"{hosts[1]}/Kevin_Logan/rss": feed((400, "old"), (600, "new")),
                 "/2/status/600": {"status": post(600, "new", author=live)},
                 "/status/400": {"tweet": post(400, "old")}})
    expect(got["id"] == "600" and got["followers"] == "50", "second host and v2 lookup")
    expect(sum(hosts[0] in u for u in calls) == 1, "a 403 must not be retried")
    expect(b.load_timeline_cache().get("rss_host") == hosts[1], "remember the working host")

    # A brief server error is retried; saved older posts are not fetched again.
    tries = [err(503), feed((600, "new"), (400, "old"))]
    got, _ = go({f"{hosts[1]}/Kevin_Logan/rss": lambda u: tries.pop(0),
                 "/status/600": {"tweet": post(600, "new")}},
                {"rss_host": hosts[1], "posts": [post(400, "old")]})
    expect(got["id"] == "600", "retry a transient RSS error")
    expect(not any(hosts[0] in u for u in calls), "preferred host first")
    expect(not any(u.endswith("/status/400") for u in calls), "reuse saved older posts")

    # Status lookup down: show the RSS text, invent no counts, keep the meme.
    got, _ = go({"/rss": feed((600, 'Hi <a href="https://nitter.netbub.com/bob">@bob</a><br>\n<br>\n'
                                    '<a href="https://nitter.netbub.com/bob/status/9#m">x</a> &amp; more'))})
    expect(got["id"] == "600" and got["text"] == "Hi @bob\n\nhttps://x.com/bob/status/9 & more",
           f"RSS text fallback: {got.get('text')!r}")
    expect(got["meta"] == "View on X" and got["meme"] == base["meme"], "RSS fallback keeps meme, invents nothing")
    expect(got["followers"] == base["followers"], "RSS fallback keeps counts")

    # A timeline full of reposts falls through to the backups.
    got, _ = go({"/statuses?*": {"results": [post(700, "rt", reposted_by={"screen_name": "Kevin_Logan"})]},
                 f"id:{b.ME_ID}/media?*": {"results": [post(650, "media")]}})
    expect(got["id"] == "650", "fall through to the media backup by id")

    # Second round after a total failure.
    os.environ["LINKPAGE_RETRY_WAIT"] = "90"
    seen = []

    def later(u):
        seen.append(u)
        return {"results": [post(800, "later")]} if len(seen) > 6 else err(404)
    got, out = go({"/statuses?*": later})
    expect(got["id"] == "800" and "trying once more" in out, "second round did not recover")
    got, out = go({})
    expect(got == base and out.count("trying once more") == 1 and "keeping last good post" in out,
           "total failure must keep the last good post after one retry")
    expect(base["url"] in open("index.html", encoding="utf-8").read(), "page lost the last good post")


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    sleep = time.sleep
    time.sleep = lambda _s: None
    try:
        check_clock(root)
        check_feeds(root)
    except Exception as exc:
        problems.append(f"raised {exc!r}")
    finally:
        time.sleep = sleep
    for line in problems:
        print("half_hour_clock:", line, file=sys.stderr)
    if problems:
        return 1
    print("half_hour_clock: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
