"""A snakebids app's own command-line options, read from the app as it is.

The helper runs ``APP --help`` with a small hook on PYTHONPATH (argparse_hook.py)
that also writes the parser's options as JSON. This gives types, choices,
defaults and groups, for any argparse app, in any environment (pixi, conda, a
container), without changing the app.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

HOOK = Path(__file__).with_name("argparse_hook.py")
TIMEOUT_S = 300
# the first Snakemake with logger plugins
LOGGER_SNAKEMAKE = 9

_LISTS = ("+", "*")


def _flag(flags: list[str]) -> str:
    """The flag to use and show: a long one, with dashes rather than underscores."""
    long = [f for f in flags if f.startswith("--")] or flags
    return min(long, key=lambda f: ("_" in f, flags.index(f)))


def _option(o: dict) -> dict | None:
    """One option for the form; None for those that aren't settings of a run."""
    if not o["flags"] or o["hidden"]:
        return None
    if o["class"] in ("_HelpAction", "_VersionAction") or o["dest"].startswith("help"):
        return None
    nargs, choices = o["nargs"], o["choices"]
    multiple = nargs in _LISTS or (isinstance(nargs, int) and nargs > 1)
    repeat = o["class"] in ("_AppendAction", "_ExtendAction") and not multiple
    if nargs == 0:
        # --x / --no-x pairs (argparse.BooleanOptionalAction) are a choice of flags
        pair = [f for f in o["flags"] if f.startswith("--no-")]
        if o["class"] == "BooleanOptionalAction" and pair:
            kind, choices = "switch", [_flag(o["flags"]), pair[0]]
        else:
            kind = "flag"
    elif choices:
        kind = "choice"
    elif o["type"] in ("int", "float"):
        kind = o["type"]
    else:
        kind = "text"
    return {
        "flag": _flag(o["flags"]),
        "flags": o["flags"],
        "name": o["dest"],
        "group": o["group"],
        "help": o["help"],
        "kind": kind,
        "choices": choices,
        "multiple": multiple or repeat,
        "repeat": repeat,
        "count": nargs if isinstance(nargs, int) and nargs > 1 else None,
        "default": o["default"],
        "required": o["required"],
    }


def parse(data: dict) -> dict:
    """The hook's JSON as ``{options, analysis_levels, snakemake, python}``."""
    levels = None
    for o in data["options"]:
        if not o["flags"] and o["dest"] == "analysis_level" and o["choices"]:
            levels = o["choices"]
    return {
        "options": [x for x in map(_option, data["options"]) if x],
        "analysis_levels": levels,
        "snakemake": data.get("snakemake"),
        "python": data.get("python"),
    }


def missing_required(options: list[dict], args: list[str]) -> list[str]:
    """Flags of required options that ``args`` doesn't give (argparse also
    accepts unambiguous prefixes of long flags)."""
    given = [a.split("=", 1)[0] for a in args if a.startswith("-")]

    def has(o):
        return any(
            f == g or (len(g) > 2 and g.startswith("--") and f.startswith(g))
            for f in o["flags"]
            for g in given
        )

    return [o["flag"] for o in options if o["required"] and not has(o)]


class AppOptions:
    """Reads the options once, in the background (starting a large app's
    environment can take a minute).

    ``launch(pythonpath, env, folder)`` gives the app's command and environment
    with ``pythonpath`` on the app's PYTHONPATH, the variables ``env`` set and
    ``folder`` readable and writable in the app (for containers)."""

    def __init__(self, launch: Callable[[Path, dict, Path], tuple[list[str], dict]]):
        self._launch = launch
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.state = "loading"  # loading, ready, failed
        self.error: str | None = None
        self.data: dict = {}

    def start(self) -> None:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._load, daemon=True)
                self._thread.start()

    def wait(self, timeout: float | None = None) -> None:
        self.start()
        self._thread.join(timeout)

    def get(self, key: str):
        return self.data.get(key) if self.state == "ready" else None

    def has_logger(self) -> bool:
        """Whether the app's Snakemake takes logger plugins (assumed until known)."""
        v = self.get("snakemake")
        try:
            return v is None or int(v.split(".")[0]) >= LOGGER_SNAKEMAKE
        except ValueError:
            return True

    def _load(self) -> None:
        try:
            self.data = parse(self._read())
            self.state = "ready"
        except Exception as e:  # shown on the page; runs still work
            self.error = str(e)
            self.state = "failed"

    def _read(self) -> dict:
        with tempfile.TemporaryDirectory(prefix="browserlink-options-") as tmp:
            folder = Path(os.path.realpath(tmp))
            (folder / "sitecustomize.py").write_text(HOOK.read_text(encoding="utf-8"))
            out = folder / "options.json"
            argv, env = self._launch(
                folder, {"BROWSERLINK_OPTIONS_FILE": str(out)}, folder
            )
            try:
                p = subprocess.run(
                    [*argv, "--help"],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=TIMEOUT_S,
                    env=env,
                    stdin=subprocess.DEVNULL,
                )
            except subprocess.TimeoutExpired:
                raise RuntimeError(
                    f"the app's --help took more than {TIMEOUT_S} s"
                ) from None
            if out.is_file():
                return json.loads(out.read_text(encoding="utf-8"))
            tail = [t for t in (p.stderr or p.stdout).strip().splitlines() if t][-3:]
            why = f"exit code {p.returncode}: " + " / ".join(tail)
            if p.returncode == 0:
                why = "its --help isn't printed by Python's argparse"
            raise RuntimeError(f"could not read the app's options ({why})")
