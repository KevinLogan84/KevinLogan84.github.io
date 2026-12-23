#!/usr/bin/env python3
"""Build index.html from template.html: Kevin's latest original post + latest meme.

fxtwitter is the normal source. When the timeline fails, nitter RSS supplies
recent original post ids and fxtwitter's single-status lookup loads each post.
A failed fetch must not fail the deploy: rebuild from snapshot/post.json
(the last good post) or keep the committed index.html.
"""
import html, json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

URL = "https://api.fxtwitter.com/2/profile/Kevin_Logan/statuses?count=100"
STATUS_URL = "https://api.fxtwitter.com/status/"
NITTER_RSS = (
    "https://nitter.cf/Kevin_Logan/rss",
    "https://nitter.gq/Kevin_Logan/rss",
)
ME = "kevin_logan"
SNAPSHOT = "snapshot/post.json"
TIMELINE_CACHE = "snapshot/timeline.json"
CACHE_POST_LIMIT = 40
RSS_ID_LIMIT = 20
UNKNOWN_COUNT = "—"
USER_AGENTS = ("kevin-linkpage/1.0", "Mozilla/5.0 (compatible; linkpage)")
_STATUS_ID = re.compile(r"/status/(\d+)")

def fetch():
    # Short retries: enough for a brief blip, not the old ~4 minute wait.
    # The RSS backup is the fallback after these attempts fail.
    import time
    last = None
    for i in range(3):
        for ua in USER_AGENTS:
            try:
                req = urllib.request.Request(URL, headers={"User-Agent": ua})
                with urllib.request.urlopen(req, timeout=15) as r:
                    return json.load(r)["results"]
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

def latest_post(posts):
    for p in posts:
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

def counts():
    # The profile endpoint intermittently returns 404. One miss used to keep
    # whatever snapshot was cached, including the old 4,100+ fallback.
    import time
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

def meme_html(meme):
    if not meme:
        return ""
    url = html.escape(meme.get("page_url") or "https://x.com/Kevin_Logan")
    cap = (meme.get("caption") or "").strip()
    cap_html = f'<div class="cap">{html.escape(cap)}</div>' if cap else ""
    label = html.escape(meme_label(meme), quote=True)
    if meme.get("type") == "gif" and meme.get("video") and os.path.exists(meme["video"]):
        poster = meme.get("poster") or ""
        poster_attr = f' poster="{html.escape(poster)}"' if poster and os.path.exists(poster) else ""
        el = (f'<video src="{html.escape(meme["video"])}"{poster_attr} loop muted playsinline '
              f'preload="metadata" aria-label="{label}"></video>')
    elif meme.get("type") == "photo" and meme.get("image") and os.path.exists(meme["image"]):
        el = f'<img src="{html.escape(meme["image"])}" alt="{label}" loading="lazy">'
    else:
        return ""
    return (f'<div class="meme"><div class="lh"><span class="dot"></span> LATEST PHOTO / MEME</div>'
            f'<a class="box" href="{url}" aria-label="{label}">{el}</a>{cap_html}</div>')

LATEST_BOT = "latest-bot.json"

def _meta(page, prop):
    m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % re.escape(prop), page)
    return html.unescape(m.group(1)).strip() if m else ""

def latest_bot():
    """Kevin's newest marketplace bot. latest-bot.json holds the link (edit it when a new bot ships);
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
            first = re.split(r"(?<=[.!?])\s", desc, maxsplit=1)[0].rstrip(".,")
            if not first.endswith((".", "!", "?")):
                first += "."
            bot["description"] = first
        if title:
            bot["name"] = title
        img = _meta(page, "og:image")
        if img and save(img, "bot.png.tmp"):
            os.replace("bot.png.tmp", "bot.png")
            bot["image"] = "bot.png"
    except Exception as e:
        print("bot page refresh failed, using latest-bot.json:", e)
    return bot

def bot_html(bot):
    if not bot or not bot.get("name"):
        return ""
    url = html.escape(bot["url"])
    img = bot.get("image") or ""
    img_html = (f'<img src="{html.escape(img)}" alt="{html.escape(bot["name"])} preview" loading="lazy" width="1200" height="630">'
                if img and os.path.exists(img) else "")
    desc = html.escape(bot.get("description") or "")
    return (f'<div class="bot"><div class="lh"><span class="dot"></span> Latest Grok Bot</div>'
            f'<a class="botcard" href="{url}">{img_html}<span class="bb"><span class="bn">{html.escape(bot["name"])}</span>'
            + (f'<span class="bd">{desc}</span>' if desc else "")
            + '<span class="try">Try it <span aria-hidden="true">&rarr;</span></span></span></a></div>')

_BOT = None

def _bot():
    global _BOT
    if _BOT is None:
        _BOT = latest_bot() or {}
    return _BOT

def render(tpl, data):
    ts = data.get("created_timestamp") or 0
    when = ago(ts) if ts else ""
    posts, followers, following = (data.get("posts"), data.get("followers"), data.get("following"))
    out = (tpl.replace("{{POSTS}}", posts or UNKNOWN_COUNT)
              .replace("{{FOLLOWERS}}", followers or UNKNOWN_COUNT)
              .replace("{{FOLLOWING}}", following or UNKNOWN_COUNT)
              .replace("{{TEXT}}", html.escape(data["text"]))
              .replace("{{URL}}", html.escape(data["url"]))
              .replace("{{WHEN}}", html.escape(when))
              .replace("{{ISO}}", html.escape(iso_utc(ts), quote=True))
              .replace("{{META}}", html.escape(data.get("meta") or "View on X"))
              .replace("{{MEME}}", meme_html(data.get("meme")))
              .replace("{{LATEST_BOT}}", bot_html(_bot())))
    write_index(out)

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

def parse_nitter_rss(body):
    """Return newest original status ids. Skip the pinned item and replies."""
    if not looks_like_rss(body):
        raise ValueError("response was not RSS")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ValueError(f"malformed RSS: {e}") from e
    ids = []
    seen = set()
    for item in root.findall("./channel/item"):
        title = item.findtext("title") or ""
        if skip_rss_item(title):
            continue
        pid = rss_item_id(item)
        if not pid or pid in seen:
            continue
        seen.add(pid)
        ids.append(pid)
        if len(ids) >= RSS_ID_LIMIT:
            break
    if not ids:
        raise ValueError("RSS had no original posts")
    return ids

def fetch_nitter_rss():
    last = None
    for url in NITTER_RSS:
        host = url.split("/")[2]
        try:
            body = http_get(url, timeout=15)
        except Exception as e:
            last = e
            print(f"nitter RSS failed ({host}):", e)
            continue
        if not looks_like_rss(body):
            last = ValueError(f"{host} did not return real RSS")
            print(f"nitter RSS failed ({host}): did not return real RSS")
            continue
        try:
            ids = parse_nitter_rss(body)
        except Exception as e:
            last = e
            print(f"nitter RSS failed ({host}):", e)
            continue
        print(f"nitter RSS: {len(ids)} original posts from {host}")
        return ids
    raise last or RuntimeError("nitter RSS failed")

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
    body = http_get(STATUS_URL + str(pid), timeout=15)
    payload = json.loads(body.decode("utf-8"))
    tweet = payload.get("tweet") if isinstance(payload, dict) else None
    if not isinstance(tweet, dict) and isinstance(payload, dict):
        tweet = payload.get("status")
    post = convert_status_tweet(tweet)
    if not post:
        raise ValueError(f"status {pid} had no post")
    return post

def rss_backup():
    """Discover ids from nitter RSS, then load each post from fxtwitter."""
    ids = fetch_nitter_rss()
    cache = load_timeline_cache()
    cached = cache.get("posts") if isinstance(cache.get("posts"), list) else []
    cached_by_id = {str(post.get("id")): post for post in cached if isinstance(post, dict)}
    hydrated = []
    newest_id = ids[0]
    newest_ok = False
    for pid in ids:
        try:
            hydrated.append(fetch_status(pid))
            if pid == newest_id:
                newest_ok = True
        except Exception as e:
            print(f"fxtwitter status lookup failed for {pid}:", e)
            cached_post = cached_by_id.get(pid)
            if cached_post:
                hydrated.append(cached_post)
                if pid == newest_id:
                    newest_ok = True
    if not newest_ok:
        raise RuntimeError(f"fxtwitter status lookup failed for newest post {newest_id}")
    posts = merge_posts(hydrated, cached)
    if not latest_post(posts):
        raise RuntimeError("rss backup found no suitable post")
    remember_posts(posts)
    print("rss backup: got", len(hydrated), "posts")
    return posts

def publish_posts(tpl, posts, fetched_counts):
    p = latest_post(posts)
    if not p:
        return publish_fallback(tpl, "no suitable post, keeping last good post")
    ts = p.get("created_timestamp") or 0
    meta = f"{p.get('likes', 0)} likes · {p.get('replies', 0)} replies · View on X"
    previous = load_snapshot() or {}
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

def main():
    tpl = open("template.html", encoding="utf-8").read()
    try:
        posts = fetch()
    except Exception as e:
        print("fxtwitter timeline failed:", e)
        try:
            posts = rss_backup()
        except Exception as backup_error:
            print("rss backup failed:", backup_error)
            return publish_fallback(
                tpl,
                f"fetch failed, keeping last good post: {backup_error}",
            )
        # Profile counts stay on fxtwitter. A miss keeps last good counts.
        return publish_posts(tpl, posts, counts())
    remember_posts(posts)
    return publish_posts(tpl, posts, counts())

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
    ):
        _copy_into_site(name, os.path.join("site", name))


if __name__ == "__main__":
    code = main()
    publish_redirect_stub()
    publish_site_files()
    sys.exit(code)
