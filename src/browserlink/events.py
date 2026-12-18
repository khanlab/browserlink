"""Run events: NDJSON lines, one JSON object per line (docs/helper-api.md).

Every event has ``t`` (ISO time with UTC offset) and ``type``. The run's own
process writes ``step``, ``progress``, ``log``, ``qc`` and its final ``state``;
the helper writes ``state`` and ``note`` events while that process isn't running.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path


def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def line(type: str, **fields) -> str:
    return json.dumps({"t": now(), "type": type, **fields}, default=str)


def append(path: Path, type: str, **fields) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(line(type, **fields) + "\n")


class EventsReader:
    """Reads an events file incrementally (whole lines only). A line's number
    (from 1) is its ``seq``."""

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0
        self.seq = 0

    def read_new(self) -> list[tuple[int, dict]]:
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n")
        if end < 0:
            return []
        out = []
        for raw in data[: end + 1].splitlines():
            self.seq += 1
            raw = raw.strip()
            if not raw:
                out.append((self.seq, {"type": "blank"}))
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                ev = {"type": "unreadable", "text": raw.decode("utf-8", "replace")}
            out.append((self.seq, ev))
        self.offset += end + 1
        return out
