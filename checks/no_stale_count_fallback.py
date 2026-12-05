#!/usr/bin/env python3
"""Stop hardcoded X counts from replacing the snapshot when the profile request fails.

Fix: delete quoted fallbacks such as "4,100+", "870+", and "1,300+".
counts() must return None when the profile request fails. main() must call
resolve_counts() so the posts, followers, and following already stored in
snapshot/post.json stay on the page. Do not persist invented counts.
"""
import contextlib
import importlib.util
import io
import re
import sys
from pathlib import Path

# Quoted approximate counts. Live counts are formatted with commas and no plus.
FALLBACK = re.compile(r"""['"]\d[\d,]*\+['"]""")


def load_build(root: Path):
    path = root / "build.py"
    spec = importlib.util.spec_from_file_location("linkpage_build_counts", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    build_py = root / "build.py"
    if not build_py.is_file():
        print(f"no_stale_count_fallback: {build_py} is missing", file=sys.stderr)
        return 1
    text = build_py.read_text(encoding="utf-8")
    problems = []
    literals = FALLBACK.findall(text)
    if literals:
        problems.append(
            "no_stale_count_fallback: build.py hardcodes approximate X counts "
            f"{literals}."
        )
    if len(re.findall(r"\bresolve_counts\s*\(", text)) < 2:
        problems.append(
            "no_stale_count_fallback: main() does not call resolve_counts()."
        )

    try:
        module = load_build(root)
    except Exception as exc:
        problems.append(f"no_stale_count_fallback: could not load build.py: {exc}")
        module = None
    if module is not None and hasattr(module, "counts"):
        def boom(*_args, **_kwargs):
            raise OSError("simulated profile failure")

        module.urllib.request.urlopen = boom
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                got = module.counts()
        except Exception as exc:
            problems.append(f"no_stale_count_fallback: counts() raised {exc!r} instead of returning None.")
            got = None
        invented = []
        if isinstance(got, (list, tuple)):
            invented = [item for item in got if isinstance(item, str) and item.endswith("+")]
        if invented or (got not in (None,) and not invented and got):
            # Any successful-looking return is wrong here: urlopen was patched to fail.
            if got is not None:
                problems.append(
                    "no_stale_count_fallback: counts() returned "
                    f"{got!r} when the profile request failed."
                )
        if module is not None and got is None and hasattr(module, "resolve_counts"):
            kept = module.resolve_counts(None, ["5,146", "1,258", "1,649"])
            live = module.resolve_counts(["9,000", "2,000", "1,000"], ["1", "2", "3"])
            blank = module.resolve_counts(None, None)
            if kept != ["5,146", "1,258", "1,649"] or live != ["9,000", "2,000", "1,000"]:
                problems.append(
                    "no_stale_count_fallback: resolve_counts() did not prefer live counts "
                    f"and otherwise keep the snapshot (kept={kept!r}, live={live!r})."
                )
            if blank != ["—", "—", "—"]:
                problems.append(
                    "no_stale_count_fallback: resolve_counts(None, None) must be em dashes, "
                    f"not invented counts (got {blank!r})."
                )

    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(
            "Fix: delete quoted fallbacks such as \"4,100+\", \"870+\", and \"1,300+\". "
            "counts() must return None when the profile request fails. main() must call "
            "resolve_counts() so the posts, followers, and following already stored in "
            "snapshot/post.json stay on the page. Do not persist invented counts.",
            file=sys.stderr,
        )
        return 1
    print("no_stale_count_fallback: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
