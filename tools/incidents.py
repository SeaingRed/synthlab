"""Read the flight recorder's incidents: what the page saw when something
went wrong (static/flightrec.js -> POST /debug/incident ->
studio_data/diagnostics/*.json, studio/flightrec.py).

    uv run python tools/incidents.py               # a line an incident, newest last
    uv run python tools/incidents.py --last 5      # only the last five
    uv run python tools/incidents.py --show latest # one in full: errors, worst
                                                   # frames, slowest requests, timeline
    uv run python tools/incidents.py --show 20261205-0930   # by a prefix of its name
    uv run python tools/incidents.py --dir <data dir>/diagnostics

The timeline's times are seconds before the save (t = 0 is the report).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

DEFAULT_DIR = Path("studio_data") / "diagnostics"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _ticks(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("k") == "tick"]


def _peak(ticks: list[dict], key: str):
    vals = [t[key] for t in ticks if isinstance(t.get(key), (int, float))]
    return max(vals) if vals else None


def summary(path: Path) -> str:
    inc = load(path)
    c = inc.get("client", {})
    events = c.get("events", [])
    ticks = _ticks(events)
    slow = [e for e in events if e.get("k") == "slow"]
    errs = c.get("errors", [])
    top = max(errs, key=lambda e: e.get("count", 1), default=None)
    parts = [
        path.stem,
        f"{c.get('reason', '?'):<7}",
        f"{c.get('page', '?'):<16}",
        f"err {len(errs)}"
        + (f" (x{sum(e.get('count', 1) for e in errs)})" if errs else ""),
        f"slow {len(slow)}" + (f" max {max(e['ms'] for e in slow)}ms" if slow else ""),
    ]
    for key, unit in (("cpu", "%"), ("lag", "ms"), ("heap", "MB")):
        v = _peak(ticks, key)
        if v is not None:
            parts.append(f"{key} {v}{unit}")
    if top:
        parts.append(f"| {top['msg'][:70]}")
    return "  ".join(parts)


def show(path: Path, timeline: int) -> None:
    inc = load(path)
    c, server = inc.get("client", {}), inc.get("server", {})
    events = c.get("events", [])
    end = max((e.get("t", 0) for e in events), default=0)

    def at(t) -> str:  # seconds before the save
        return f"{((t or 0) - end) / 1000:+7.1f}s"

    print(f"{path.name}   saved {inc.get('saved')}   reason {c.get('reason')}")
    print(
        f"page {c.get('page')}   up {c.get('up_s')} s   cores {c.get('cores')}   "
        f"memory {c.get('memory_gb')} GB   screen {c.get('screen')}   "
        f"LoAF {c.get('loaf')}"
    )
    print(f"audio {c.get('audio')}")
    print(f"agent {c.get('agent')}")

    print("\nErrors (each distinct one once, with how often it repeated):")
    for e in sorted(c.get("errors", []), key=lambda e: e.get("first", 0)):
        print(f"  x{e.get('count', 1):<4} [{e.get('kind')}] {e.get('msg')}")
        print(
            f"        at {e.get('at')}   first {at(e.get('first')).strip()}"
            f"   last {at(e.get('last')).strip()}"
        )
        for line in (e.get("stack") or "").splitlines()[1:6]:
            print(f"          {line.strip()}")

    slow = sorted((e for e in events if e.get("k") == "slow"), key=lambda e: -e["ms"])
    print(f"\nSlow frames: {len(slow)} (worst 10)")
    for e in slow[:10]:
        print(f"  {at(e['t'])}  {e['ms']:>5} ms  blocking {e.get('block', 0)} ms")
        for s in e.get("scripts", []):
            print(
                f"           {s['ms']:>5} ms (layout {s.get('layout', 0)})  "
                f"{s.get('fn') or '(anonymous)'}  {s.get('src')}  via {s.get('by')}"
            )
    by_script = Counter()
    for e in slow:
        for s in e.get("scripts", []):
            by_script[s.get("src", "").split(":")[0]] += s["ms"]
    if by_script:
        print(
            "  time in slow frames by script: "
            + ", ".join(f"{k or '?'} {v} ms" for k, v in by_script.most_common(6))
        )

    reqs = sorted((e for e in events if e.get("k") == "req"), key=lambda e: -e["ms"])
    print(f"\nRequests: {len(reqs)} (slowest 10)")
    for e in reqs[:10]:
        print(
            f"  {at(e['t'])}  {e['ms']:>5} ms  {e.get('status')}  "
            f"{e.get('m')} {e.get('url')}"
        )
    failed = [e for e in reqs if not e.get("status") or e.get("status", 0) >= 400]
    if failed:
        print(
            f"  failed: {len(failed)} — "
            + ", ".join(f"{e.get('status')} {e.get('url')}" for e in failed[:6])
        )

    srv = server.get("requests", {})
    if srv:
        print("\nServer, slowest routes since it started (avg / max ms, count):")
        rows = sorted(srv.items(), key=lambda kv: -kv[1].get("max_ms", 0))[:8]
        for route, row in rows:
            print(
                f"  {row.get('avg_ms'):>7} / {row.get('max_ms'):>7}  "
                f"x{row.get('count'):<6} {route}"
            )
        print(f"  renders {server.get('renders')}")

    if timeline:
        print(f"\nTimeline (last {timeline} events; ticks every second):")
        for e in events[-timeline:]:
            rest = {k: v for k, v in e.items() if k not in ("t", "k") and v is not None}
            print(f"  {at(e.get('t'))}  {e.get('k'):<8} {json.dumps(rest)[:150]}")


def find(folder: Path, which: str) -> Path:
    files = sorted(folder.glob("*.json"))
    if not files:
        sys.exit(f"no incidents in {folder}")
    if which == "latest":
        return files[-1]
    hits = [f for f in files if f.name.startswith(which)]
    if not hits:
        sys.exit(f"no incident starting {which!r} in {folder}")
    return hits[-1]


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--last", type=int, default=0, help="list only the last N")
    ap.add_argument("--show", help="'latest' or a prefix of an incident's name")
    ap.add_argument(
        "--timeline",
        type=int,
        default=80,
        help="events of the timeline to print with --show",
    )
    a = ap.parse_args()
    if a.show:
        show(find(a.dir, a.show), a.timeline)
        return
    files = sorted(a.dir.glob("*.json"))
    if not files:
        print(f"no incidents in {a.dir}")
        return
    for f in files[-a.last :] if a.last else files:
        try:
            print(summary(f))
        except (ValueError, KeyError, TypeError) as e:
            print(f"{f.stem}  (unreadable: {e})")


if __name__ == "__main__":
    main()
