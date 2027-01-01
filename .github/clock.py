#!/usr/bin/env python3
"""Start the link-page rebuild about every 30 minutes without relying on cron.

GitHub drops most scheduled runs. Instead, one run of clock.yml waits behind
the wait timer of the `half-hour-clock` environment, which holds no runner.
When the timer ends, that run arms the next one and starts pages.yml.

  clock.py arm    watchdog, run by pages.yml: start the chain if it stopped
  clock.py tick   run by clock.yml after the wait: re-arm, then rebuild

The environment and its 30-minute wait timer are a one-time repository
setting. Until it exists, `arm` does nothing and cron keeps working as before.
To stop the clock, disable the "Half-hour clock" workflow.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

ENVIRONMENT = "half-hour-clock"
CLOCK = "clock.yml"
PAGES = "pages.yml"
BRANCH = "main"
# A shorter wait means the timer is missing or misconfigured. Never loop on it.
MIN_WAIT = 20 * 60
# An unfinished run older than this is treated as stuck and ignored.
STUCK_AFTER = 2 * 3600
# Skip the rebuild when another one (push, cron, manual) just started.
RECENT_BUILD = 10 * 60
RETRY_PAUSES = (0, 10, 30)


class GitHub:
    def __init__(self, repo, token, api="https://api.github.com"):
        self.base = f"{api.rstrip('/')}/repos/{repo}"
        self.token = token

    def call(self, path, body=None):
        req = urllib.request.Request(
            self.base + path,
            data=None if body is None else json.dumps(body).encode(),
            method="GET" if body is None else "POST",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "kevin-linkpage-clock",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}


def retry(fn, *args):
    last = None
    for pause in RETRY_PAUSES:
        if pause:
            time.sleep(pause)
        try:
            return fn(*args)
        except urllib.error.HTTPError as e:
            # 4xx other than rate limits will not improve on a retry.
            if 400 <= e.code < 500 and e.code not in (403, 408, 429):
                raise
            last = e
        except (OSError, ValueError) as e:
            last = e
    raise last


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def started(run):
    return stamp(run.get("run_started_at") or run["created_at"])


def runs(gh, workflow):
    data = retry(gh.call, f"/actions/workflows/{workflow}/runs?branch={BRANCH}&per_page=30")
    return data.get("workflow_runs") or []


def start(gh, workflow):
    retry(gh.call, f"/actions/workflows/{workflow}/dispatches", {"ref": BRANCH})
    print(f"started {workflow}")


def wait_minutes(gh):
    """Configured wait timer in minutes, 0 when absent."""
    try:
        env = retry(gh.call, f"/environments/{ENVIRONMENT}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 0
        raise
    for rule in env.get("protection_rules") or []:
        if rule.get("type") == "wait_timer":
            return int(rule.get("wait_timer") or 0)
    return 0


def other_active(gh, own_id, now):
    return [
        r for r in runs(gh, CLOCK)
        if str(r.get("id")) != str(own_id)
        and r.get("status") != "completed"
        and now - started(r) < STUCK_AFTER
    ]


def arm(gh, own_id, now):
    if wait_minutes(gh) * 60 < MIN_WAIT:
        print(f"::notice::Half-hour clock is off. Create the '{ENVIRONMENT}' environment "
              "with a 30-minute wait timer in Settings > Environments.")
        return 0
    active = other_active(gh, own_id, now)
    if active:
        print(f"clock already armed (run {active[0].get('id')})")
    else:
        start(gh, CLOCK)
    return 0


def recent_build(gh, now):
    for r in runs(gh, PAGES):
        if r.get("event") == "pull_request" or r.get("conclusion") not in (None, "success"):
            continue
        if now - started(r) < RECENT_BUILD:
            return True
    return False


def tick(gh, own_id, now):
    own = retry(gh.call, f"/actions/runs/{own_id}")
    waited = now - started(own)
    if waited < MIN_WAIT:
        print(f"::warning::This run waited {int(waited)}s. The '{ENVIRONMENT}' environment needs a "
              "30-minute wait timer. The clock stops here and cron carries on.")
        return 0
    failed = False
    # Re-arm first, so a problem starting the rebuild cannot end the chain.
    try:
        try:
            active = other_active(gh, own_id, now)
        except Exception as e:
            print(f"could not list clock runs ({e}); arming anyway")
            active = []
        if active:
            print(f"clock already armed (run {active[0].get('id')})")
        else:
            start(gh, CLOCK)
    except Exception as e:
        print(f"::error::Could not arm the next tick ({e}). The next cron run restarts the clock.")
        failed = True
    try:
        try:
            skip = recent_build(gh, now)
        except Exception as e:
            print(f"could not list recent rebuilds ({e}); rebuilding anyway")
            skip = False
        if skip:
            print("a rebuild started in the last 10 minutes; skipping this one")
        else:
            start(gh, PAGES)
    except Exception as e:
        print(f"::error::Could not start the rebuild ({e}).")
        failed = True
    return 1 if failed else 0


def main(argv):
    commands = {"arm": arm, "tick": tick}
    if len(argv) != 2 or argv[1] not in commands:
        print("usage: clock.py arm|tick", file=sys.stderr)
        return 2
    gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"],
                os.environ.get("GITHUB_API_URL", "https://api.github.com"))
    return commands[argv[1]](gh, os.environ["GITHUB_RUN_ID"], time.time())


if __name__ == "__main__":
    sys.exit(main(sys.argv))
