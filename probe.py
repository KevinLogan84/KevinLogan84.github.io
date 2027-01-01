import build, json, tempfile, os
def probe(name, f):
    try: print("PROBE", name, "OK", f())
    except Exception as e: print("PROBE", name, "FAIL", repr(e))
for u in build.NITTER_RSS:
    probe(u, lambda u=u: build.parse_nitter_rss(build.http_get(u))[:3])
build.NITTER_RSS = build.NITTER_RSS[2:]
probe("rss_backup via netbub", lambda: build.latest_post(build.rss_backup())["id"])
if os.path.exists(build.TIMELINE_CACHE): os.remove(build.TIMELINE_CACHE)
s = build.load_snapshot(); s["id"] = "1"; build.save_snapshot(s)
def media():
    posts, c = build.media_backup(); return build.latest_post(posts)["id"], c
probe("media_backup", media)
