#!/usr/bin/env python3
"""The committed page matches the template, keeps its links, and ships its assets.

Also proves the newer fallbacks offline: newest-first ordering, counts from a
post author, the media timeline, and refreshing the last good post.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

LINKS = (
    "https://x.com/Kevin_Logan",
    "https://www.facebook.com/kevin.logan.75",
    "https://github.com/KevinLogan84",
    "https://github.com/KevinLogan84/Window-Minder",
    "https://github.com/KevinLogan84/XFollowOverlay#readme",
    "mailto:kevinlogan@mail.grokbot.com",
    "/gork-v/",
    "https://x.ai/bot/opM4RljMN_9IfQAIdybZv",
    "https://x.ai/bot/0zdwc6Tybp9Y87KQEny3W",
)
MAIN_BOT = ("https://x.ai/bot/opM4RljMN_9IfQAIdybZv", "Script This Routine")
SMALL_BOT = ("https://x.ai/bot/0zdwc6Tybp9Y87KQEny3W", "Junk Mail Stopper")
BOT_IMAGE = "script-this-routine.png"
ASSETS = ("favicon.ico", "favicon.png", "favicon.svg", "apple-touch-icon.png", "share.png",
          "404.html", "robots.txt", "sitemap.xml", "gork-v-preview.webp", BOT_IMAGE, "avatar.jpg")
MEME_LABEL = "LATEST PHOTO / MEME"


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.ids, self.dupes, self.depth, self.nested = [], set(), [], 0, 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        if "id" in a:
            if a["id"] in self.ids:
                self.dupes.append(a["id"])
            self.ids.add(a["id"])
        if tag in ("a", "button"):
            self.nested += self.depth > 0
        if tag == "a":
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == "a":
            self.depth -= 1


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def load_build(path):
    spec = importlib.util.spec_from_file_location("linkpage_build_contract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def post(pid, text, ts, media=(), **author):
    return {"id": str(pid), "text": text, "url": f"https://x.com/Kevin_Logan/status/{pid}",
            "created_timestamp": ts, "likes": 1, "replies": 1,
            "author": {"screen_name": "Kevin_Logan", **author}, "media": {"all": list(media)}}


def check_page(root, name, text, problems):
    page = Page(text)
    hrefs = [a.get("href", "") for t, a in page.tags if t == "a"]
    problems += [f"{name}: missing link {l}" for l in LINKS if l not in hrefs]
    if sum(t == "h1" for t, _ in page.tags) != 1 or not any(t == "h2" for t, _ in page.tags):
        problems.append(f"{name}: needs one h1 and section h2s")
    if page.dupes or page.nested:
        problems.append(f"{name}: duplicate ids {page.dupes} or controls nested in links")
    if "prefers-reduced-motion" not in text:
        problems.append(f"{name}: no prefers-reduced-motion rule")
    for t, a in page.tags:
        if t in ("script", "iframe") and a.get("src"):
            problems.append(f"{name}: external script or frame {a['src']}")
        ref = a.get("src") or a.get("href") or ""
        if ref.startswith("#") and ref[1:] not in page.ids:
            problems.append(f"{name}: dangling reference {ref}")
        if t in ("img", "video") and ref:
            if re.match(r"(https?:)?//", ref):
                problems.append(f"{name}: remote media {ref}")
            elif not (root / ref.lstrip("/")).is_file():
                problems.append(f"{name}: missing media {ref}")
            if t == "img" and not (a.get("width") and a.get("height") and "alt" in a):
                problems.append(f"{name}: img {ref} needs width, height and alt")
    for ref in re.findall(r"url\((fonts/[^)]+)\)", text):
        if not (root / ref).is_file():
            problems.append(f"{name}: missing font {ref}")


def check_bots(text, problems):
    apps = text.partition('id="apps"')[2].partition("</section>")[0]
    for cls, (url, name) in (("botcard", MAIN_BOT), ("card ext", SMALL_BOT)):
        card = re.search(rf'<a class="{cls}" href="{re.escape(url)}">(.*?)</a>', apps)
        if not card or f">{name}<" not in card.group(1):
            problems.append(f"index.html: the apps section needs {name} in an a.{cls.split()[-1]} card")
        elif cls == "botcard" and f'src="{BOT_IMAGE}"' not in card.group(1):
            problems.append(f"index.html: the {name} card is missing {BOT_IMAGE}")


def norm(text):
    return re.sub(r'(<time class="ago"[^>]*>)[^<]*', r"\1", text)


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    problems = []
    tpl = (root / "template.html").read_text(encoding="utf-8")
    index = (root / "index.html").read_text(encoding="utf-8")
    workflow = (root / ".github/workflows/pages.yml").read_text(encoding="utf-8")
    check_page(root, "index.html", index, problems)
    check_bots(index, problems)
    if not (root / "gork-v" / "index.html").is_file():
        problems.append("gork-v/index.html is missing, so the Gork V card links nowhere")
    if "https://kevinrlogan.com/gork-v/" not in (root / "sitemap.xml").read_text(encoding="utf-8"):
        problems.append("sitemap.xml does not list /gork-v/")
    for asset in ASSETS:
        if not (root / asset).is_file():
            problems.append(f"missing {asset}")
        if asset not in workflow:
            problems.append(f"pages.yml does not assemble {asset}")
    if "fonts" not in workflow:
        problems.append("pages.yml does not assemble fonts/")
    notfound = (root / "404.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:src|href)="([^"#]+)"|url\(([^)]+)\)', notfound):
        ref = ref[0] or ref[1]
        if not ref.startswith("/") or (ref != "/" and not (root / ref[1:]).is_file()):
            problems.append(f"404.html: {ref} must be a root-absolute path to a real file")

    cwd, sleep = os.getcwd(), time.sleep
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        shutil.copytree(root, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "site", ".linkpage-cache", "timeline.json", "gork-v"))
        b = load_build(tmp / "build.py")
        real_open = b.urllib.request.urlopen
        time.sleep = lambda _s: None
        os.chdir(tmp)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                run_cases(b, tpl, index, problems)
        except Exception as exc:
            problems.append(f"raised {exc!r}")
        finally:
            os.chdir(cwd)
            time.sleep = sleep
            b.urllib.request.urlopen = real_open
    for line in problems:
        print("page_contract:", line, file=sys.stderr)
    if problems:
        return 1
    print("page_contract: ok")
    return 0


def run_cases(b, tpl, index, problems):
    def expect(ok, msg):
        if not ok:
            problems.append(msg)

    def route(table):
        def opener(req, timeout=None):
            for key, body in table.items():
                if key in req.full_url:
                    return Resp(body if isinstance(body, bytes) else json.dumps(body).encode())
            raise OSError("offline")
        b.urllib.request.urlopen = opener

    b._BOT = json.load(open("latest-bot.json", encoding="utf-8"))
    expect(b.BOT_IMAGE == BOT_IMAGE == b._BOT.get("image"), f"build.py and latest-bot.json must use {BOT_IMAGE}")
    blurb = b._BOT["description"]
    cut = blurb[:150] + "..."
    head = (f'<meta property="og:title" content="{MAIN_BOT[1]} by Kevin"/>'
            f'<meta property="og:description" content="{cut}"/>')
    for body in (f'<p title="{blurb}" class="x">{blurb}</p>', ""):
        route({MAIN_BOT[0]: (head + body).encode()})
        expect(b.latest_bot() == b._BOT, "a live refresh must keep the committed bot card")
    route({MAIN_BOT[0]: b'<meta property="og:description" content="New one. New two. New three."/>'})
    expect(b.latest_bot()["description"] == "New one. New two.", "bot blurb must follow latest-bot.json sentences")
    expect(b.bot_blurb("", "One. Two.", {}) == "One.", "bot blurb defaults to one sentence")
    snap = b.load_snapshot()
    b.render(tpl, snap)
    expect(norm(open("index.html", encoding="utf-8").read()) == norm(index),
           "committed index.html is out of date; rebuild it from template.html and snapshot/post.json")

    b.publish_site_files()
    os.makedirs("gork-v", exist_ok=True)
    open("gork-v/index.html", "w").close()
    b.publish_games()
    expect(os.path.isfile("site/gork-v/index.html"), "build.py does not copy gork-v/ into site/")
    for asset in ASSETS[:-1] + tuple("fonts/" + f for f in os.listdir("fonts")):
        expect(os.path.isfile("site/" + asset), f"build.py does not copy {asset} into site/")

    photo = {"type": "photo", "url": "https://example.invalid/p.jpg", "width": 800, "height": 600}
    older, newer = post(100, "older root", 1000, [photo]), post(200, "newer", 2000)
    expect(b.latest_post([older, newer]) is newer, "latest_post must pick the newest post")
    expect(b.latest_meme([newer, older], "200")[0] is older, "single-photo posts must still qualify")
    expect(b.post_meta(1, 1).startswith("1 like · 1 reply"), "singular like/reply")

    b.render(tpl, {**snap, "text": '<b>x</b> {{URL}} https://example.com/a?b="c"\n\nnext', "meme": None})
    out = open("index.html", encoding="utf-8").read()
    expect("<b>x</b>" not in out and "{{URL}}" in out and 'class="card meme"' not in out, "post text escaping")
    gif = b.meme_html({"type": "gif", "video": "avatar.jpg", "caption": 'say "hi"', "width": 4, "height": 3})
    expect(MEME_LABEL in gif and 'width="4"' in gif and not Page(gif).nested and "<button" in gif,
           "GIF markup needs the label, a size, and a pause button outside the link")

    live = {"statuses": 12000, "followers": 3000, "following": 2000}
    b.save_snapshot({**snap, "id": "150", "created_timestamp": 1500})
    route({"/media?": {"results": [older]},
           "/2/status/150": {"status": {**post(150, "t", 1500, **live), "likes": 48, "replies": 6}}})
    expect(b.main() == 0, "fallback exit code")
    got = b.load_snapshot()
    expect(got["id"] == "150", "an older media post must not replace the last good post")
    expect(got["meta"].startswith("48 likes · 6 replies") and got["followers"] == "3,000",
           "last good post was not refreshed")

    route({"/media?": {"results": [post(300, "from media", 3000, [photo], **live)]}})
    expect(b.main() == 0 and b.load_snapshot()["id"] == "300", "media backup did not advance the page")
    expect(b.load_snapshot()["posts"] == "12,000", "counts from the post author were not used")

    route({"id:" + b.ME_ID: {"user": {"screen_name": "Kevin_Logan", **live}}})
    expect(b.counts() == ["12,000", "3,000", "2,000"], "profile lookup by id")
    expect(b.author_counts({"screen_name": "someone", **live}) is None, "counts from another author")


if __name__ == "__main__":
    sys.exit(main())
