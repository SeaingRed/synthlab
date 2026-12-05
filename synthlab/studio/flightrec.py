"""The flight recorder's store: what the page saw when something went wrong.

The page (static/flightrec.js) keeps the last two minutes of what happened
in it — errors, slow frames and the scripts behind them, its requests, the
live voice's load, memory, what was played and changed — and posts them to
`POST /debug/incident` on an error, a run of slow frames, or the "Save
diagnostics" command. Each report is one JSON file in
`<data dir>/diagnostics/`, with the server's own request / render timings
and cache counters beside it, so the two sides of one moment sit together.
`tools/incidents.py` lists and summarises them.

Nothing here reads the session: the route is lock-free and the files are
the recorder's alone. A report is the page's own account; it is checked for
shape and size only, never trusted for anything but being written down.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import limits

DIR = "diagnostics"
_REASON = re.compile(r"[^a-z0-9-]+")


class BadReport(ValueError):
    """The posted report is not a JSON object within the size cap."""


def incident_dir(data_dir: Path) -> Path:
    return Path(data_dir) / DIR


def save(data_dir: Path, text: str, server: dict, now: datetime | None = None) -> Path:
    """Write one incident: the page's report and the server's snapshot.
    Returns the file written; keeps only the newest `MAX_INCIDENTS`."""
    if len(text.encode("utf-8")) > limits.MAX_INCIDENT_BYTES:
        raise BadReport("report too large")
    try:
        client = json.loads(text)
    except ValueError as e:
        raise BadReport("report is not JSON") from e
    if not isinstance(client, dict):
        raise BadReport("report is not a JSON object")
    now = now or datetime.now()
    reason = _REASON.sub("-", str(client.get("reason", "")).lower()).strip("-")[:24]
    folder = incident_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y%m%d-%H%M%S}-{now.microsecond // 1000:03d}-{reason or 'incident'}"
    path = folder / f"{stem}.json"
    n = 1
    while path.exists():  # two in the same millisecond (two tabs)
        n += 1
        path = folder / f"{stem}-{n}.json"
    body = {
        "saved": now.isoformat(timespec="milliseconds"),
        "client": client,
        "server": server,
    }
    path.write_text(json.dumps(body, indent=1), encoding="utf-8")
    _prune(folder)
    return path


def _prune(folder: Path) -> None:
    files = sorted(folder.glob("*.json"))  # the names sort by time
    for old in files[: max(0, len(files) - limits.MAX_INCIDENTS)]:
        old.unlink(missing_ok=True)
