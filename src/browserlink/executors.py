"""Where a run's process runs.

An executor starts the command of a run, tells whether a recorded run still
runs (after a restart of the helper too), and stops it. The run manager keeps
everything else (queue, records, events, states).

- :class:`LocalExecutor`: a subprocess of the helper, in its own process group
  (see procs.py).
- :class:`SlurmExecutor`: a batch job per run (sbatch / squeue / sacct / scancel).

A run's record holds what the executor needs to find its process again
(``pid`` and ``pid_token`` for the local executor, ``slurm_job`` for slurm).
``Started.wait()`` returns an exit code, or ``(exit code, error)``.
"""

from __future__ import annotations

import subprocess
import threading
import time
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
    detached = False  # runs stop with the helper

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


# ---- slurm ---------------------------------------------------------------------------

#: squeue states of a job that hasn't ended yet
SLURM_ACTIVE = {
    "PENDING",
    "CONFIGURING",
    "RUNNING",
    "COMPLETING",
    "SUSPENDED",
    "REQUEUED",
    "RESIZING",
    "SIGNALING",
    "STAGE_OUT",
    "STOPPED",
    "REQUEUE_HOLD",
    "REQUEUE_FED",
}


class SlurmError(OSError):
    pass


class SlurmExecutor:
    """Each run is a batch job (``sbatch``); its record holds ``slurm_job``.

    The run folder (events, log, job script) must be on a filesystem the compute
    nodes share with the helper (see the ``state_dir`` setting). Jobs keep
    running when the helper stops; the next helper follows them again.

    ``options``: the ``slurm`` setting (partition, time, mem, cpus_per_task,
    gres, account, extra). ``poll``: seconds between ``squeue`` checks."""

    name = "slurm"
    detached = True  # runs outlive the helper

    def __init__(self, options: dict | None = None, poll: float = 15.0, run=None):
        self.options = dict(options or {})
        self.poll = poll
        self._run = run or self._subprocess_run
        self._wake: dict[str, threading.Event] = {}  # job -> poll again now

    @staticmethod
    def _subprocess_run(argv, env=None):
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            stdin=subprocess.DEVNULL,
        )
        return p.returncode, p.stdout, p.stderr

    def sbatch_args(self) -> list[str]:
        o = self.options
        args = []
        for key, flag in (
            ("partition", "--partition"),
            ("time", "--time"),
            ("mem", "--mem"),
            ("cpus_per_task", "--cpus-per-task"),
            ("gres", "--gres"),
            ("account", "--account"),
        ):
            if o.get(key) not in (None, ""):
                args.append(f"{flag}={o[key]}")
        return args + list(o.get("extra") or [])

    def start(self, argv: list[str], cwd: Path, env: dict, log_path: Path) -> Started:
        import shlex

        script = Path(cwd) / "job.sh"
        script.write_text(
            "#!/bin/bash\n"
            "# written by browserlink; the run's command:\n"
            f"cd {shlex.quote(str(cwd))}\n"
            f"exec {shlex.join(argv)}\n"
        )
        cmd = [
            "sbatch",
            "--parsable",
            f"--job-name=browserlink-{Path(cwd).name}",
            f"--output={log_path}",
            f"--chdir={cwd}",
            "--export=ALL",
            *self.sbatch_args(),
            str(script),
        ]
        try:
            rc, out, err = self._run(cmd, env)
        except (OSError, subprocess.SubprocessError) as e:
            raise SlurmError(f"sbatch: {e}") from e
        if rc != 0:
            raise SlurmError(f"sbatch failed: {(err or out).strip()}")
        job = out.strip().split(";")[0]  # "<id>" or "<id>;<cluster>"
        if not job.isdigit():
            raise SlurmError(f"sbatch said {out.strip()!r}, not a job id")
        rec = {"slurm_job": job, "sbatch": cmd}
        self._wake[job] = wake = threading.Event()

        def wait():
            try:
                while self.alive(rec):
                    wake.wait(self.poll)
                    wake.clear()
                return self.exit_status(rec)
            finally:
                self._wake.pop(job, None)

        return Started(rec, wait)

    def state(self, rec: dict) -> str | None:
        """The job's state (squeue, else sacct), None when slurm doesn't know it."""
        job = rec.get("slurm_job")
        if not job:
            return None
        rc, out, _ = self._run(["squeue", "-h", "-j", job, "-o", "%T"])
        if rc == 0 and out.strip():
            return out.split()[0]
        rc, out, _ = self._run(["sacct", "-X", "-n", "-P", "-j", job, "-o", "State"])
        if rc == 0 and out.strip():
            return out.split()[0]  # e.g. "CANCELLED by 123" -> CANCELLED
        if rc != 0:
            # slurm is unreachable: treat the job as still there, check again later
            return "UNKNOWN"
        return None

    def alive(self, rec: dict) -> bool:
        st = self.state(rec)
        return st in SLURM_ACTIVE or st == "UNKNOWN"

    def exit_status(self, rec: dict):
        """(exit code or None, error or None) of an ended job, from sacct."""
        job = rec["slurm_job"]
        rc, out, _ = self._run(
            ["sacct", "-X", "-n", "-P", "-j", job, "-o", "State,ExitCode"]
        )
        if rc != 0 or not out.strip():
            return None, None
        state, _, code = out.strip().splitlines()[0].partition("|")
        state = state.split()[0]
        try:
            exit_code = int(code.split(":")[0])
        except ValueError:
            exit_code = None
        if state == "COMPLETED":
            return 0, None
        if state in ("FAILED",) and exit_code:
            return exit_code, None
        return (exit_code or 1), f"slurm job {job} ended {state}"

    def terminate(self, rec: dict) -> None:
        if rec.get("slurm_job"):
            # SIGTERM to the batch script and its steps, so the workflow can
            # cancel the jobs it submitted itself
            self._run(["scancel", "--full", "--signal=TERM", rec["slurm_job"]])
            self._poke(rec["slurm_job"])

    def _poke(self, job: str) -> None:
        """Check the job again soon (it was just signalled)."""
        ev = self._wake.get(job)
        if ev is not None:

            def later():
                for _ in range(10):
                    time.sleep(1.0)
                    ev.set()

            threading.Thread(target=later, daemon=True).start()

    def kill(self, rec: dict) -> None:
        if rec.get("slurm_job"):
            self._run(["scancel", rec["slurm_job"]])
            self._poke(rec["slurm_job"])


def from_config(cfg: dict):
    """The executor the ``executor`` setting names."""
    if cfg.get("executor", "local") == "slurm":
        return SlurmExecutor(cfg.get("slurm") or {})
    return LocalExecutor()
