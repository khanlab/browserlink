"""Where a run's process runs.

An executor starts the command of a run, tells whether a recorded run still
runs (after a restart of the helper too), and stops it. The run manager keeps
everything else (queue, records, events, states).

- :class:`LocalExecutor`: a subprocess of the helper, in its own process group
  (see procs.py).

A run's record holds what the executor needs to find its process again
(``pid`` and ``pid_token`` for the local executor).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import procs


class Started:
    """A started run: ``record`` fields to save, and ``wait()`` -> exit code
    (None when the executor can't tell)."""

    def __init__(self, record: dict, wait):
        self.record = record
        self.wait = wait


class LocalExecutor:
    name = "local"

    def start(self, argv: list[str], cwd: Path, env: dict, log_path: Path) -> Started:
        """Raises OSError when the program can't be started."""
        with open(log_path, "ab") as out:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                cwd=str(cwd),
                env=env,
                **procs.popen_kwargs(),
            )
        return Started(
            {"pid": proc.pid, "pid_token": procs.start_token(proc.pid)}, proc.wait
        )

    def alive(self, rec: dict) -> bool:
        """Whether the run recorded in ``rec`` still runs."""
        return procs.same_process(rec.get("pid"), rec.get("pid_token"))

    def terminate(self, rec: dict) -> None:
        """The polite stop of the run and everything it started."""
        if rec.get("pid"):
            procs.terminate_group(rec["pid"])

    def kill(self, rec: dict) -> None:
        """The forced stop."""
        if rec.get("pid"):
            procs.kill_group(rec["pid"])
