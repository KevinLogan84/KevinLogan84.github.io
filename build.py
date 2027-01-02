#!/usr/bin/env python3
"""Build index.html from template.html: Kevin's latest original post + latest meme.

fxtwitter is the normal source. When the timeline fails, nitter RSS supplies
recent original post ids and fxtwitter's single-status lookup loads each post.
When that fails too, fxtwitter's media timeline may move the page forward.
A failed fetch must not fail the deploy: rebuild from snapshot/post.json
(the last good post) or keep the committed index.html.
"""
import html, json, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

URL = "https://api.fxtwitter.com/2/profile/Kevin_Logan/statuses?count=100"
STATUS_URL = "https://api.fxtwitter.com/status/"
# The v2 status lookup also carries the author's post, follower and following counts.
STATUS_V2_URL = "https://api.fxtwitter.com/2/status/"
ME_ID = "1553888707"
PROFILE_ID_URL = f"https://api.fxtwitter.com/2/profile/id:{ME_ID}"
MEDIA_URL = "https://api.fxtwitter.com/2/profile/Kevin_Logan/media?count=20"
MEDIA_ID_URL = f"https://api.fxtwitter.com/2/profile/id:{ME_ID}/media?count=20"
# Hosts that answered most recently come first. The host that worked on the
# previous build is tried before the rest.
NITTER_RSS = (
    "https://nitter.netbub.com/Kevin_Logan/rss",
    "https://nitter.mizuki.st/Kevin_Logan/rss",
    "https://nitter.cf/Kevin_Logan/rss",
    "https://nitter.gq/Kevin_Logan/rss",
)
ME = "kevin_logan"
SNAPSHOT = "snapshot/post.json"
TIMELINE_CACHE = "snapshot/timeline.json"
CACHE_POST_LIMIT = 40
RSS_ID_LIMIT = 20
# Stop looking up older posts after this many seconds, so a slow source
# cannot hold up the rebuild.
LOOKUP_BUDGET = 120
UNKNOWN_COUNT = "—"
USER_AGENTS = ("kevin-linkpage/1.0", "Mozilla/5.0 (compatible; linkpage)")
_STATUS_ID = re.compile(r"/status/(\d+)")

def fetch():
    # Short retries: enough for a brief blip, not the old ~4 minute wait.
    # The RSS backup is the fallback after these attempts fail.
    last = None
    for i in range(3):
        for ua in USER_AGENTS:
            try:
                req = urllib.request.Request(URL, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=15) as r:
                    results = json.load(r)["results"]
                if not results:
                    raise ValueError("empty timeline")
                return results
            except Exception as e:
                last = e
        if i < 2:
            time.sleep(2 * (i + 1))
    raise last

def mine(p):
    return (p.get("author") or {}).get("screen_name", "").lower() == ME and not p.get("reposted_by")

def is_reply(p):
    txt = (p.get("text") or "").strip()
    return bool(p.get("replying_to")) or txt.startswith("@")

def media_items(p):
    return ((p.get("media") or {}).get("all")) or []

def newest_first(posts):
    """X lifts an older post to the top when its author replies to it later."""
    return sorted(posts, key=lambda p: (p.get("created_timestamp") or 0, post_id_number(p.get("id"))), reverse=True)

def latest_post(posts):
    for p in newest_first(posts):
        if mine(p) and not is_reply(p) and (p.get("text") or "").strip():
            return p

def latest_meme(posts, skip_id):
    # a meme = Kevin's own recent post with a GIF or photo, short caption, not a reply to someone
    for p in posts:
        if not mine(p) or p.get("id") == skip_id:
            continue
        m = [x for x in media_items(p) if x.get("type") in ("gif", "photo")]
        if len([x for x in media_items(p) if x.get("type") == "photo"]) > 1:
            continue
        if m and len((p.get("text") or "")) <= 140 and not is_reply(p):
            return p, m[0]
    return None, None

def ago(ts):
    s = int((datetime.now(timezone.utc) - datetime.fromtimestamp(ts, timezone.utc)).total_seconds())
    if s < 3600: return f"{max(1, s // 60)}m ago"
    if s < 86400: return f"{s // 3600}h ago"
    return f"{s // 86400}d ago"

def iso_utc(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

_GIF_SIZE = re.compile(r"/(\d+)x(\d+)/")

def gif_sources(media):
    """Collect unique GIF file URLs the source actually listed, with any size hints."""
    found = []
    seen = set()

    def add(url, bitrate=0, width=0, height=0):
        if not url or url in seen:
            if url and url in seen and (width or height or bitrate):
                for i, item in enumerate(found):
                    if item[0] == url:
                        found[i] = (
                            url,
                            max(item[1], int(bitrate or 0)),
                            max(item[2], int(width or 0)),
                            max(item[3], int(height or 0)),
                        )
                        break
            return
        seen.add(url)
        w, h = int(width or 0), int(height or 0)
        if (not w or not h) and url:
            match = _GIF_SIZE.search(url)
            if match:
                w, h = int(match.group(1)), int(match.group(2))
        found.append((url, int(bitrate or 0), w, h))

    add(media.get("url"), 0, media.get("width") or 0, media.get("height") or 0)
    for item in list(media.get("formats") or []) + list(media.get("variants") or []):
        if not isinstance(item, dict):
            continue
        container = (item.get("container") or item.get("content_type") or item.get("codec") or "")
        url = item.get("url") or ""
        if "mpegurl" in container or url.endswith(".m3u8"):
            continue
        add(url, item.get("bitrate") or 0, item.get("width") or 0, item.get("height") or 0)
    return found

def best_gif_url(media):
    """Highest-resolution GIF URL the source listed. Does not invent a larger file."""
    sources = gif_sources(media or {})
    if not sources:
        return None
    ranked = sorted(sources, key=lambda item: (item[2] * item[3], item[1], item[2], item[3]), reverse=True)
    best = ranked[0]
    if len(sources) == 1:
        size = f"{best[2]}x{best[3]}" if best[2] and best[3] else "unknown size"
        print(f"gif source offered one variant ({size}); nothing larger to download")
    else:
        print(
            "gif chose highest-resolution variant",
            best[0],
            f"{best[2]}x{best[3]}" if best[2] and best[3] else f"bitrate {best[1]}",
            "from",
            len(sources),
            "listed files",
        )
    return best[0]

def save(url, name):
    # Read the whole body first, then replace name. A dropped connection must
    # not truncate the meme file the page is already serving, and the page
    # must not fall back to hotlinking that URL.
    if not url:
        return None
    tmp = name + ".tmp"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "kevin-linkpage/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        if not data:
            raise OSError(f"empty response for {url}")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, name)
        return name
    except Exception as e:
        print("save failed:", url, e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None

def meme_ready(meme):
    if not isinstance(meme, dict):
        return False
    if meme.get("type") == "gif" and meme.get("video") and os.path.exists(meme["video"]):
        return True
    if meme.get("type") == "photo" and meme.get("image") and os.path.exists(meme["image"]):
        return True
    return False

def chosen_meme(downloaded, previous):
    """Use a meme whose file is on disk. A failed download keeps the previous file."""
    for candidate in (downloaded, previous):
        if meme_ready(candidate):
            return {k: v for k, v in candidate.items() if k != "remote_html"}
    return None

def author_counts(user):
    """Counts from a freshly fetched fxtwitter profile or post author, or None."""
    if not isinstance(user, dict) or (user.get("screen_name") or "").lower() != ME:
        return None
    try:
        vals = [int(user[k]) for k in ("statuses", "followers", "following")]
    except (KeyError, TypeError, ValueError):
        return None
    if vals[0] <= 0 or min(vals) < 0:
        return None
    return [f"{v:,}" for v in vals]

def counts_from_posts(posts):
    for p in posts or []:
        if mine(p):
            found = author_counts(p.get("author"))
            if found:
                return found
    return None

def counts():
    # The profile endpoint intermittently returns 404. One miss used to keep
    # whatever snapshot was cached, including the old 4,100+ fallback.
    last = None
    for i in range(4):
        for ua in ("kevin-linkpage/1.0", "Mozilla/5.0 (compatible; linkpage)"):
            try:
                req = urllib.request.Request(
                    "https://api.fxtwitter.com/Kevin_Logan",
                    headers={"User-Agent": ua},
                )
                with urllib.request.urlopen(req, timeout=30) as r:
                    u = json.load(r)["user"]
                return [f"{int(u[k]):,}" for k in ("tweets", "followers", "following")]
            except Exception as e:
                last = e
        # The lookup by numeric id sometimes answers while the handle lookup 404s.
        try:
            req = urllib.request.Request(PROFILE_ID_URL, headers={"User-Agent": USER_AGENTS[0]})
            with urllib.request.urlopen(req, timeout=15) as r:
                found = author_counts(json.load(r)["user"])
            if found:
                return found
        except Exception as e:
            last = e
        if i < 3:
            time.sleep(1 + i)
    print("counts failed:", last)
    return None

def previous_counts(snapshot):
    if not snapshot:
        return None
    vals = [snapshot.get(k) for k in ("posts", "followers", "following")]
    if all(isinstance(v, str) and v.strip() and not v.endswith("+") for v in vals):
        return vals
    return None

def resolve_counts(fetched, previous):
    """Live profile counts, otherwise the counts already stored in the snapshot.

    A failed profile request must not invent numbers. A hardcoded fallback
    goes stale, and the next successful post save would persist it.
    """
    if fetched:
        return list(fetched)
    if previous:
        return list(previous)
    return [UNKNOWN_COUNT, UNKNOWN_COUNT, UNKNOWN_COUNT]

def load_snapshot():
    try:
        with open(SNAPSHOT, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print("no snapshot:", e)
        return None
    if (data.get("text") or "").strip() and data.get("url"):
        return data
    print("snapshot missing text or url")
    return None

def save_snapshot(data):
    os.makedirs(os.path.dirname(SNAPSHOT), exist_ok=True)
    tmp = SNAPSHOT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, SNAPSHOT)

def write_index(text):
    tmp = "index.html.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, "index.html")

def meme_label(meme):
    cap = (meme.get("caption") or "").strip()
    return cap or "Latest photo or meme"

ARROW = '<svg class="ic" aria-hidden="true" focusable="false"><use href="#i-arrow"/></svg>'

def image_size(path):
    """(width, height) of a local JPEG, PNG, GIF or WebP, or None."""
    try:
        with open(path, "rb") as f:
            d = f.read(512 * 1024)
        if d[:8] == b"\x89PNG\r\n\x1a\n":
            return int.from_bytes(d[16:20], "big"), int.from_bytes(d[20:24], "big")
        if d[:4] == b"GIF8":
            return int.from_bytes(d[6:8], "little"), int.from_bytes(d[8:10], "little")
        if d[:4] == b"RIFF" and d[8:16] == b"WEBPVP8X":
            return int.from_bytes(d[24:27], "little") + 1, int.from_bytes(d[27:30], "little") + 1
        if d[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(d):
                if d[i] != 0xFF:
                    i += 1
                    continue
                marker = d[i + 1]
                if marker == 0xFF:
                    i += 1
                    continue
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(d[i + 7:i + 9], "big"), int.from_bytes(d[i + 5:i + 7], "big")
                i += 2 + int.from_bytes(d[i + 2:i + 4], "big")
    except (OSError, TypeError):
        pass
    return None

def size_attrs(path, meme=None):
    meme = meme or {}
    size = image_size(path) if path else None
    if not size and meme.get("width") and meme.get("height"):
        size = (meme["width"], meme["height"])
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        return ""
    return f' width="{w}" height="{h}"' if w > 0 and h > 0 else ""

def meme_html(meme):
    if not meme:
        return ""
    url = html.escape(meme.get("page_url") or "https://x.com/Kevin_Logan")
    cap = (meme.get("caption") or "").strip()
    cap_html = f'<figcaption class="cap">{html.escape(cap)}</figcaption>' if cap else ""
    label = html.escape(meme_label(meme), quote=True)
    toggle = ""
    if meme.get("type") == "gif" and meme.get("video") and os.path.exists(meme["video"]):
        poster = meme.get("poster") or ""
        if not (poster and os.path.exists(poster)):
            poster = ""
        poster_attr = f' poster="{html.escape(poster)}"' if poster else ""
        el = (f'<video src="{html.escape(meme["video"])}"{poster_attr}{size_attrs(poster, meme)} loop muted playsinline '
              f'preload="metadata" aria-hidden="true"></video>')
        toggle = ('<button class="toggle" type="button" hidden aria-label="Pause animation">'
                  '<svg class="ic i-pause" aria-hidden="true" focusable="false"><use href="#i-pause"/></svg>'
                  '<svg class="ic i-play" aria-hidden="true" focusable="false"><use href="#i-play"/></svg></button>')
    elif meme.get("type") == "photo" and meme.get("image") and os.path.exists(meme["image"]):
        el = f'<img src="{html.escape(meme["image"])}" alt="{label}"{size_attrs(meme["image"], meme)} decoding="async">'
    else:
        return ""
    return (f'<section class="card meme" aria-labelledby="h-meme"><div class="lh"><h2 id="h-meme">LATEST PHOTO / MEME</h2>{ARROW}</div>'
            f'<figure><div class="stage"><a class="box" href="{url}" aria-label="{label} (view on X)">{el}</a></div>{cap_html}</figure>{toggle}</section>')

LATEST_BOT = "latest-bot.json"
# Its own file name, so a cached preview of an earlier bot never shows here.
BOT_IMAGE = "script-this-routine.png"

def _meta(page, prop):
    m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % re.escape(prop), page)
    return html.unescape(m.group(1)).strip() if m else ""

def bot_blurb(page, desc, bot):
    """The opening sentences of the bot's description: one, or "sentences" from latest-bot.json."""
    count = max(1, int(bot.get("sentences") or 1))
    if count > 1:
        # og:description is cut short. The page carries the whole text in a title attribute.
        stem = re.sub(r"(\.\.\.|…)$", "", desc).strip()
        whole = [html.unescape(t).strip() for t in re.findall(r'<p title="([^"]*)"', page)]
        whole = next((t for t in whole if stem and t.startswith(stem)), None)
        if whole:
            desc = whole
        elif stem != desc:
            kept = bot.get("description") or ""
            if stem and kept.startswith(stem):
                return kept
            count = 1
    blurb = " ".join(re.split(r"(?<=[.!?])\s+", desc, maxsplit=count)[:count]).rstrip(".,")
    return blurb if blurb.endswith((".", "!", "?")) else blurb + "."

def latest_bot():
    """Kevin's featured marketplace bot. latest-bot.json holds the link (edit it to feature another bot);
    the name, blurb and preview image are refreshed from the live marketplace page when it is reachable."""
    try:
        with open(LATEST_BOT, encoding="utf-8") as f:
            bot = json.load(f)
    except Exception as e:
        print("no latest bot:", e)
        return None
    if not bot.get("url"):
        return None
    try:
        req = urllib.request.Request(bot["url"], headers={"User-Agent": "Mozilla/5.0 (compatible; linkpage)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            page = r.read().decode("utf-8", "replace")
        title = re.sub(r"\s+by\s+[^\n]+$", "", _meta(page, "og:title"))
        desc = _meta(page, "og:description")
        if desc:
            bot["description"] = bot_blurb(page, desc, bot)
        if title:
            bot["name"] = title
        img = _meta(page, "og:image")
        if img and save(img, BOT_IMAGE + ".tmp"):
            os.replace(BOT_IMAGE + ".tmp", BOT_IMAGE)
            bot["image"] = BOT_IMAGE
    except Exception as e:
        print("bot page refresh failed, using latest-bot.json:", e)
    return bot

def bot_html(bot):
    if not bot or not bot.get("name"):
        return ""
    url = html.escape(bot["url"])
    img = bot.get("image") or ""
    img_html = (f'<img src="{html.escape(img)}" alt="" loading="lazy" decoding="async" width="1200" height="630">'
                if img and os.path.exists(img) else "")
    desc = html.escape(bot.get("description") or "")
    return (f'<article class="card bot"><a class="botcard" href="{url}"><span class="lh">Featured Grok Bot</span>{img_html}'
            f'<span class="bb"><span class="bn" role="heading" aria-level="3">{html.escape(bot["name"])}</span>'
            + (f'<span class="bd">{desc}</span>' if desc else "")
            + f'<span class="try">Try it {ARROW}</span></span></a></article>')

_BOT = None

def _bot():
    global _BOT
    if _BOT is None:
        _BOT = latest_bot() or {}
    return _BOT

def post_meta(likes, replies):
    like_word = "like" if likes == 1 else "likes"
    reply_word = "reply" if replies == 1 else "replies"
    return f"{likes} {like_word} · {replies} {reply_word} · View on X"

def meta_html(meta):
    parts = [part.strip() for part in (meta or "View on X").split("·") if part.strip()]
    if not parts or parts[-1] != "View on X":
        parts.append("View on X")
    stats = "".join(f"<span>{html.escape(part)}</span>" for part in parts[:-1])
    return f'<span class="stats-inline">{stats}</span><span class="go">View on X {ARROW}</span>'

_URL_IN_TEXT = re.compile(r"https?://[^\s<]+")

def short_url(url):
    """Readable form of a URL in post text. The whole card links to the post."""
    bare = re.sub(r"^https?://(www\.)?", "", url)
    bare = re.sub(r"^((?:x|twitter)\.com/[^/?]+/status/\d+)[?#].*$", r"\1", bare).rstrip("/")
    return bare if len(bare) <= 38 else bare[:37] + "…"

def text_html(text):
    out, last = [], 0
    for m in _URL_IN_TEXT.finditer(text):
        url = m.group(0).rstrip(".,;:!?)\"'")
        out.append(html.escape(text[last:m.start()]))
        out.append(f'<span class="u">{html.escape(short_url(url))}</span>')
        last = m.start() + len(url)
    out.append(html.escape(text[last:]))
    return re.sub(r"[ \t]*\n(?:[ \t]*\n)+", '<span class="gap"> </span>', "".join(out).strip())

def post_size(text):
    """Shorter posts get larger type; very long ones can be collapsed in the browser."""
    weight = len(_URL_IN_TEXT.sub("x" * 24, text)) + 30 * text.count("\n\n")
    if weight <= 110:
        return "short"
    if weight <= 320:
        return "mid"
    return "long"

def render(tpl, data):
    ts = data.get("created_timestamp") or 0
    when = ago(ts) if ts else ""
    posts, followers, following = (data.get("posts"), data.get("followers"), data.get("following"))
    values = {
        "POSTS": html.escape(posts or UNKNOWN_COUNT),
        "FOLLOWERS": html.escape(followers or UNKNOWN_COUNT),
        "FOLLOWING": html.escape(following or UNKNOWN_COUNT),
        "TEXT": text_html(data["text"]),
        "SIZE": post_size(data["text"]),
        "URL": html.escape(data["url"]),
        "WHEN": html.escape(when),
        "ISO": html.escape(iso_utc(ts), quote=True),
        "META": meta_html(data.get("meta")),
        "MEME": meme_html(data.get("meme")),
        "LATEST_BOT": bot_html(_bot()),
    }
    # One pass, so a post that mentions a placeholder is left alone.
    write_index(re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: values.get(m.group(1), m.group(0)), tpl))

def publish_fallback(tpl, reason):
    print(reason)
    snap = load_snapshot()
    if snap:
        render(tpl, snap)
        print("rebuilt index.html from last good post:", snap.get("url"))
        return 0
    if os.path.isfile("index.html") and os.path.getsize("index.html") > 0:
        print("keeping existing index.html")
        return 0
    render(tpl, {
        "text": "Latest post will show up here once X is reachable again.",
        "url": "https://x.com/Kevin_Logan",
        "created_timestamp": 0,
        "meta": "View on X",
        "posts": UNKNOWN_COUNT,
        "followers": UNKNOWN_COUNT,
        "following": UNKNOWN_COUNT,
        "meme": None,
    })
    print("wrote static fallback index.html")
    return 0

def http_get(url, timeout=15):
    last = None
    for ua in USER_AGENTS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
    raise last

def transient(error):
    """True for timeouts, dropped connections, rate limits and server errors."""
    code = getattr(error, "code", None)
    if isinstance(code, int):
        return code in (408, 425, 429) or code >= 500
    return isinstance(error, OSError)

def load_timeline_cache():
    try:
        with open(TIMELINE_CACHE, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}

def save_timeline_cache(data):
    os.makedirs(os.path.dirname(TIMELINE_CACHE), exist_ok=True)
    tmp = TIMELINE_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, TIMELINE_CACHE)

def post_id_number(value):
    text = str(value or "")
    return int(text) if text.isdigit() else 0

def merge_posts(newer, older):
    seen = set()
    merged = []
    for post in list(newer or []) + list(older or []):
        pid = str((post or {}).get("id") or "")
        if not pid or pid in seen:
            continue
        seen.add(pid)
        merged.append(post)
    merged.sort(key=lambda post: post_id_number(post.get("id")), reverse=True)
    return merged

def remember_posts(posts):
    if not isinstance(posts, list) or not posts:
        return
    cache = load_timeline_cache()
    newest_num = max(
        [post_id_number(post.get("id")) for post in posts]
        + [post_id_number(cache.get("newest_id"))]
    )
    cache["posts"] = posts[:CACHE_POST_LIMIT]
    if newest_num:
        cache["newest_id"] = str(newest_num)
    save_timeline_cache(cache)

def looks_like_rss(body):
    if not body:
        return False
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
    head = text.lstrip()[:400].lower()
    return "<rss" in head or "<feed" in head

def rss_item_id(item):
    guid = (item.findtext("guid") or "").strip()
    if guid.isdigit():
        return guid
    link = (item.findtext("link") or "").strip()
    match = _STATUS_ID.search(link)
    return match.group(1) if match else ""

def skip_rss_item(title):
    text = (title or "").strip()
    lowered = text.lower()
    if lowered.startswith("pinned:"):
        return True
    if text.startswith("R to @"):
        return True
    if lowered.startswith("rt by @"):
        return True
    return False

def rss_author(item):
    creator = (item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "").strip().lstrip("@")
    if creator:
        return creator.lower()
    match = re.match(r"https?://[^/]+/([^/]+)/status/", (item.findtext("link") or "").strip())
    return match.group(1).lower() if match else ""

def rss_item_post(item, pid):
    """A post built from the RSS item alone, for when the status lookup is down.

    RSS carries no likes, replies or dependable media, so this post has none
    and can never become the photo/meme. Needs a real body and date.
    """
    if rss_author(item) != ME:
        return None
    body = re.match(r"\s*<p>(.*?)</p>", item.findtext("description") or "", re.S)
    if not body:
        return None
    try:
        ts = int(parsedate_to_datetime(item.findtext("pubDate") or "").timestamp())
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    text = body.group(1)
    feed_host = (item.findtext("link") or "").split("/")[2:3]

    def link(m):
        href, label = html.unescape(m.group(1)), m.group(2)
        if label.lstrip().startswith(("@", "#", "$")) or not href.startswith("http"):
            return label
        # Nitter points X links at its own host.
        moved = re.match(r"https?://([^/]+)(/[^#]*)?", href)
        if moved and [moved.group(1)] == feed_host:
            return "https://x.com" + (moved.group(2) or "")
        return href

    text = re.sub(r'<a\s[^>]*href="([^"]*)"[^>]*>(.*?)</a>', link, text, flags=re.S)
    text = re.sub(r"<br\s*/?>\n?", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
    if not text or ts <= 0:
        return None
    return {
        "id": pid,
        "text": text,
        "url": f"https://x.com/Kevin_Logan/status/{pid}",
        "created_timestamp": ts,
        "likes": None,
        "replies": None,
        "author": {"screen_name": "Kevin_Logan"},
        "replying_to": None,
        "reposted_by": None,
        "media": {"all": []},
        "from_rss": True,
    }

def rss_items(body):
    """Return {status id: RSS item} for original posts, newest first."""
    if not looks_like_rss(body):
        raise ValueError("response was not RSS")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ValueError(f"malformed RSS: {e}") from e
    found = {}
    for item in root.findall("./channel/item"):
        if skip_rss_item(item.findtext("title") or ""):
            continue
        if rss_author(item) not in ("", ME):
            continue
        pid = rss_item_id(item)
        if pid and pid not in found:
            found[pid] = item
    if not found:
        raise ValueError("RSS had no original posts")
    return {pid: found[pid] for pid in sorted(found, key=post_id_number, reverse=True)[:RSS_ID_LIMIT]}

def parse_nitter_rss(body):
    """Return newest original status ids. Skip the pinned item and replies."""
    return list(rss_items(body))

def get_feed(url):
    """One request per host, plus one retry after a brief failure.

    A refusal (403, 404) is final for this build: asking again only adds load.
    """
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENTS[0]})
            with urllib.request.urlopen(req, timeout=12) as r:
                return r.read()
        except Exception as e:
            if attempt or not transient(e):
                raise
            time.sleep(3)

def nitter_feeds(errors):
    """Yield (host, items) for each host that returns usable RSS."""
    preferred = load_timeline_cache().get("rss_host")
    urls = sorted(NITTER_RSS, key=lambda u: u.split("/")[2] != preferred)
    for url in urls:
        host = url.split("/")[2]
        try:
            body = get_feed(url)
            if not looks_like_rss(body):
                raise ValueError("did not return real RSS")
            items = rss_items(body)
        except Exception as e:
            errors.append(e)
            print(f"nitter RSS failed ({host}):", e)
            continue
        print(f"nitter RSS: {len(items)} original posts from {host}")
        yield host, items

def convert_status_tweet(tweet):
    if not isinstance(tweet, dict):
        return None
    pid = str(tweet.get("id") or "")
    if not pid:
        return None
    media = tweet.get("media") if isinstance(tweet.get("media"), dict) else {}
    items = media.get("all") if isinstance(media.get("all"), list) else []
    return {
        "id": pid,
        "text": tweet.get("text") or "",
        "url": tweet.get("url") or f"https://x.com/Kevin_Logan/status/{pid}",
        "created_timestamp": tweet.get("created_timestamp") or 0,
        "likes": tweet.get("likes") or 0,
        "replies": tweet.get("replies") or 0,
        "author": tweet.get("author") or {"screen_name": "Kevin_Logan"},
        "replying_to": tweet.get("replying_to"),
        "reposted_by": tweet.get("reposted_by"),
        "media": {"all": items},
    }

def fetch_status(pid):
    last = None
    for base in (STATUS_URL, STATUS_V2_URL):
        try:
            payload = json.loads(http_get(base + str(pid), timeout=15).decode("utf-8"))
            tweet = payload.get("tweet") if isinstance(payload, dict) else None
            if not isinstance(tweet, dict) and isinstance(payload, dict):
                tweet = payload.get("status")
            post = convert_status_tweet(tweet)
            if not post:
                raise ValueError(f"status {pid} had no post")
            return post
        except Exception as e:
            last = e
    raise last

def fetch_nitter_rss():
    errors = []
    found = next(nitter_feeds(errors), None)
    if found is None:
        raise errors[-1] if errors else RuntimeError("nitter RSS failed")
    return found

def rss_backup():
    """Discover ids from nitter RSS, then load each post from fxtwitter."""
    host, items = fetch_nitter_rss()
    shown_id = post_id_number((load_snapshot() or {}).get("id"))
    ids = list(items)
    cache = load_timeline_cache()
    cached = cache.get("posts") if isinstance(cache.get("posts"), list) else []
    cached_by_id = {str(post.get("id")): post for post in cached if isinstance(post, dict)}
    hydrated = []
    newest_id = ids[0]
    newest_ok = False
    deadline = time.monotonic() + LOOKUP_BUDGET
    misses = 0
    for pid in ids:
        cached_post = cached_by_id.get(pid)
        complete = bool(cached_post) and not cached_post.get("from_rss")
        # Older posts only matter for the photo/meme, so a saved copy is enough.
        if complete and latest_post(hydrated):
            hydrated.append(cached_post)
            continue
        if newest_ok and (misses >= 3 or time.monotonic() > deadline):
            if cached_post:
                hydrated.append(cached_post)
            continue
        try:
            hydrated.append(fetch_status(pid))
            misses = 0
            if pid == newest_id:
                newest_ok = True
        except Exception as e:
            misses += 1
            print(f"fxtwitter status lookup failed for {pid}:", e)
            if cached_post:
                hydrated.append(cached_post)
                if pid == newest_id:
                    newest_ok = True
            elif pid == newest_id and post_id_number(pid) > shown_id:
                fallback = rss_item_post(items[pid], pid)
                if fallback and latest_post([fallback]):
                    print(f"using the RSS text for {pid} until the status lookup recovers")
                    hydrated.append(fallback)
                    newest_ok = True
    if not newest_ok:
        raise RuntimeError(f"fxtwitter status lookup failed for newest post {newest_id}")
    posts = merge_posts(hydrated, cached)
    if not latest_post(posts):
        raise RuntimeError("rss backup found no suitable post")
    remember_posts(posts)
    cache = load_timeline_cache()
    cache["rss_host"] = host
    save_timeline_cache(cache)
    print("rss backup: got", len(hydrated), "posts")
    return posts

def media_results():
    last = None
    for i, url in enumerate((MEDIA_URL, MEDIA_ID_URL, MEDIA_URL)):
        if i == 2:
            time.sleep(4)
        try:
            payload = json.loads(http_get(url, timeout=15).decode("utf-8"))
            results = payload.get("results") if isinstance(payload, dict) else None
            if isinstance(results, list) and results:
                return results
            last = ValueError("media timeline was empty")
        except Exception as e:
            last = e
    raise last

def media_backup():
    """Last resort: fxtwitter's media timeline. It omits text-only posts, so it
    is used only when it holds a newer original than the page already shows."""
    results = media_results()
    snap = load_snapshot() or {}
    cache = load_timeline_cache()
    cached = cache.get("posts") if isinstance(cache.get("posts"), list) else []
    posts = merge_posts(results, cached)
    newest = latest_post(posts)
    if not newest or post_id_number(newest.get("id")) <= post_id_number(snap.get("id")):
        raise ValueError("media timeline had nothing newer")
    remember_posts(posts)
    print("media backup: got", len(results), "posts")
    return posts, counts_from_posts(results)

def refresh_snapshot():
    """While no timeline answers, update likes, replies and counts on the last good post."""
    snap = load_snapshot()
    if not snap or not post_id_number(snap.get("id")):
        return
    try:
        payload = json.loads(http_get(STATUS_V2_URL + str(snap["id"]), timeout=15).decode("utf-8"))
        post = payload.get("status") if isinstance(payload, dict) else None
        if not isinstance(post, dict) or str(post.get("id")) != str(snap["id"]) or not mine(post):
            raise ValueError("lookup returned a different post")
        snap["meta"] = post_meta(int(post["likes"]), int(post["replies"]))
        snap["posts"], snap["followers"], snap["following"] = resolve_counts(
            author_counts(post.get("author")), previous_counts(snap))
        save_snapshot(snap)
        print("refreshed likes, replies and counts on the last good post")
    except Exception as e:
        print("could not refresh the last good post:", e)

def meme_dims(media):
    try:
        w, h = int(media.get("width") or 0), int(media.get("height") or 0)
    except (TypeError, ValueError):
        return {}
    return {"width": w, "height": h} if w > 0 and h > 0 else {}

def publish_posts(tpl, posts, fetched_counts):
    p = latest_post(posts)
    if not p:
        return publish_fallback(tpl, "no suitable post, keeping last good post")
    ts = p.get("created_timestamp") or 0
    previous = load_snapshot() or {}
    if p.get("from_rss"):
        same = str(previous.get("id")) == str(p.get("id"))
        meta = (previous.get("meta") if same else None) or "View on X"
    else:
        meta = post_meta(p.get('likes', 0), p.get('replies', 0))
    meme = None
    mp, mm = latest_meme(posts, p.get("id"))
    if mp and mm:
        page_url = mp["url"]
        cap = (mp.get("text") or "").strip()
        if mm["type"] == "gif":
            video = save(best_gif_url(mm), "meme.mp4")
            if video:
                poster = save(mm.get("thumbnail_url", ""), "meme.jpg") if mm.get("thumbnail_url") else None
                meme = {
                    "page_url": page_url,
                    "type": "gif",
                    "caption": cap,
                    "video": video,
                    "poster": poster or "",
                    **meme_dims(mm),
                }
            else:
                print("meme download failed; not hotlinking", mm.get("url"))
        else:
            image = save(mm["url"], "meme.jpg")
            if image:
                meme = {
                    "page_url": page_url,
                    "type": "photo",
                    "caption": cap,
                    "image": image,
                    **meme_dims(mm),
                }
            else:
                print("meme download failed; not hotlinking", mm.get("url"))
    meme = chosen_meme(meme, previous.get("meme"))
    posts_n, fol_n, fing_n = resolve_counts(fetched_counts, previous_counts(previous))
    data = {
        "id": p.get("id"),
        "text": p["text"],
        "url": p["url"],
        "created_timestamp": ts,
        "meta": meta,
        "posts": posts_n,
        "followers": fol_n,
        "following": fing_n,
        "meme": meme,
    }
    save_snapshot(data)
    render(tpl, data)
    print("post:", p["url"], "| meme:", mp["url"] if mp else None)
    return 0

def counts_from_status(posts):
    p = latest_post(posts)
    if not p:
        return None
    try:
        payload = json.loads(http_get(STATUS_V2_URL + str(p.get("id")), timeout=15).decode("utf-8"))
        return author_counts(payload["status"]["author"])
    except Exception as e:
        print("counts from status lookup failed:", e)
        return None

def gather():
    """Return (posts, counts) from the first source that works, or raise."""
    try:
        posts = fetch()
        if latest_post(posts):
            remember_posts(posts)
            return posts, counts_from_posts(posts) or counts()
        print("fxtwitter timeline had no suitable post")
    except Exception as e:
        print("fxtwitter timeline failed:", e)
    try:
        posts = rss_backup()
    except Exception as backup_error:
        print("rss backup failed:", backup_error)
        try:
            posts, found = media_backup()
        except Exception as media_error:
            print("fxtwitter media backup failed:", media_error)
            raise backup_error
        return posts, found or counts()
    # Profile counts stay on fxtwitter. The status lookup answers far more
    # often than the profile lookup. A miss keeps last good counts.
    found = counts_from_status(posts)
    if not found and latest_post(posts).get("from_rss"):
        return posts, None
    return posts, found or counts()

def retry_wait():
    try:
        return max(0, min(300, int(os.environ.get("LINKPAGE_RETRY_WAIT") or 0)))
    except ValueError:
        return 0

def main():
    tpl = open("template.html", encoding="utf-8").read()
    began = time.monotonic()
    wait = retry_wait()
    try:
        try:
            posts, found = gather()
        except Exception:
            # Outages often clear within a couple of minutes. Skip the second
            # round when the first was already slow.
            if not wait or time.monotonic() - began > 180:
                raise
            print(f"every source failed; trying once more in {wait}s")
            time.sleep(wait)
            posts, found = gather()
    except Exception as e:
        refresh_snapshot()
        return publish_fallback(tpl, f"fetch failed, keeping last good post: {e}")
    return publish_posts(tpl, posts, found)

def _copy_into_site(src, dest):
    if not os.path.isfile(src):
        return
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    with open(src, "rb") as src_file:
        data = src_file.read()
    with open(dest, "wb") as dest_file:
        dest_file.write(data)

def publish_redirect_stub():
    """Copy redirect stubs into site/ so they ship with the Pages artifact.

    Assemble site copies a fixed list. mkdir -p site in that step leaves
    files already written under site/.
    """
    _copy_into_site(
        os.path.join("brassy-monkey", "index.html"),
        os.path.join("site", "brassy-monkey", "index.html"),
    )

def publish_site_files():
    """Copy icons, the share card, and 404.html into site/ before Assemble.

    Assemble also copies these names. Writing them here means a missed
    assemble entry still leaves the files in the artifact directory.
    """
    os.makedirs("site", exist_ok=True)
    for name in (
        "favicon.ico",
        "favicon.png",
        "apple-touch-icon.png",
        "share.png",
        "404.html",
        "favicon.svg",
        "robots.txt",
        "sitemap.xml",
        "gork-v-preview.webp",
        BOT_IMAGE,
    ):
        _copy_into_site(name, os.path.join("site", name))
    if os.path.isdir("fonts"):
        for name in sorted(os.listdir("fonts")):
            _copy_into_site(os.path.join("fonts", name), os.path.join("site", "fonts", name))


def publish_games():
    """Copy hosted browser games into site/ so they ship with the Pages artifact."""
    import shutil
    if os.path.isdir("gork-v"):
        shutil.copytree("gork-v", os.path.join("site", "gork-v"), dirs_exist_ok=True)
    if os.path.isdir("dustfall"):
        shutil.copytree("dustfall", os.path.join("site", "dustfall"), dirs_exist_ok=True)


if __name__ == "__main__":
    code = main()
    publish_redirect_stub()
    publish_site_files()
    publish_games()
    sys.exit(code)
