"""Runs of a helper: queue, start, follow, cancel, and recover after a restart
of the helper (docs/helper-api.md, "Runs").

What a run *is* comes from the adapter (``prepare`` and ``command``); where its
process runs comes from the executor (executors.py). Every run has a folder in
the user's state folder (``<state>/runs/<id>/``):

- ``run.json``: the record (request, command, process, state, times);
- ``events.ndjson``: its events. The helper writes ``state`` and ``note``
  events there; the run's process appends its own (steps, progress, log, qc,
  and its final ``state``). The helper only writes while the process isn't
  running, so the two never write at once. A line's number (from 1) is its
  ``seq``;
- ``output.log``: the process's stdout and stderr.

The queue: in ``manual`` mode (the default of ``serve``) it starts paused;
queued runs wait until it is started (``POST /api/queue``), then run in order,
and it pauses again once nothing is queued or running. Pausing lets running
runs finish but starts no new ones. In ``auto`` mode runs start as soon as they
are queued.

States: ``queued`` -> ``running`` -> ``done`` | ``failed`` | ``cancelled``, and
``interrupted`` when the helper stopped while the run ran (on Ctrl+C the
helper stops its runs; after a crash a run whose process is gone is found on
the next start). A run that still runs after a crash of the helper is followed
again.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path

from . import events as events_mod
from .adapter import RequestError
from .events import EventsReader
from .executors import LocalExecutor

log = logging.getLogger("browserlink")

QUEUED, RUNNING = "queued", "running"
DONE, FAILED, CANCELLED, INTERRUPTED = "done", "failed", "cancelled", "interrupted"
FINISHED = (DONE, FAILED, CANCELLED, INTERRUPTED)
ACTIVE = (QUEUED, RUNNING)

RECORD = "run.json"
EVENTS = "events.ndjson"
OUTPUT_LOG = "output.log"
CANCEL_GRACE_S = 30.0
POLL_S = 0.25

RunError = RequestError  # a request that can't be queued (-> an HTTP error)


def utcnow() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def new_id() -> str:
    return datetime.datetime.now().strftime("r-%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def _write_json(path: Path, obj) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ---- events --------------------------------------------------------------------


class Progress:
    """What a run's events say: step, fraction, timings, QC, last state.

    ``fraction``: from progress events without a ``step`` (the whole run, e.g.
    Snakemake's jobs done of total) when there are any; else from the steps,
    weighted by ``weights`` (or equally, over the steps seen so far)."""

    def __init__(self, weights: dict[str, float] | None = None):
        self.weights = weights
        self.open_steps: list[str] = []
        self.steps: dict[str, dict] = {}
        self.step_fraction: dict[str, float] = {}
        self.overall: float | None = None
        self.qc = None
        self.state = None
        self.error = None
        self.notes: list[dict] = []

    def add(self, ev: dict) -> None:
        typ = ev.get("type")
        if typ == "step":
            name, status = ev.get("step"), ev.get("status")
            if status == "start":
                self.open_steps.append(name)
                self.step_fraction[name] = 0.0
            else:
                if name in self.open_steps:
                    self.open_steps.remove(name)
                if status == "end":
                    self.step_fraction[name] = 1.0
                info = {"seconds": ev.get("seconds")}
                if status == "failed":
                    info["error"] = ev.get("error")
                self.steps[name] = info
        elif typ == "progress":
            total = ev.get("total") or 0
            if total > 0:
                frac = min(1.0, ev["done"] / total)
                if ev.get("step") is None:
                    self.overall = frac
                else:
                    self.step_fraction[ev.get("step")] = frac
        elif typ == "qc":
            self.qc = {k: v for k, v in ev.items() if k not in ("t", "type", "seq")}
        elif typ == "state":
            self.state = ev.get("state")
            if ev.get("error"):
                self.error = ev["error"]
        elif typ == "note":
            self.notes.append({"t": ev.get("t"), "message": ev.get("message")})

    @property
    def step(self) -> str | None:
        return self.open_steps[-1] if self.open_steps else None

    def fraction(self) -> float:
        if self.overall is not None:
            return round(self.overall, 3)
        w = self.weights
        if w:
            done = sum(
                wt * min(1.0, self.step_fraction.get(s, 0.0)) for s, wt in w.items()
            )
            return round(done / sum(w.values()), 3)
        if not self.step_fraction:
            return 0.0
        return round(sum(self.step_fraction.values()) / len(self.step_fraction), 3)


# ---- runs ----------------------------------------------------------------------


class Run:
    def __init__(self, folder: Path, record: dict, weights=None):
        self.folder = folder
        self.rec = record
        self.reader = EventsReader(folder / EVENTS)
        self.progress = Progress(weights)
        self.started = None  # executors.Started while this helper runs it
        self.cancel_requested = False
        self.stop_reason = None  # set when the helper stops it (-> interrupted)
        self.finished = threading.Event()
        if record["state"] in FINISHED:
            self.finished.set()

    @property
    def id(self) -> str:
        return self.rec["id"]

    @property
    def state(self) -> str:
        return self.rec["state"]

    @property
    def events_file(self) -> Path:
        return self.folder / EVENTS

    def save(self) -> None:
        _write_json(self.folder / RECORD, self.rec)

    def catch_up(self) -> None:
        for _, ev in self.reader.read_new():
            self.progress.add(ev)

    def append_event(self, type: str, **fields) -> None:
        """A helper event (only while no process writes to the file)."""
        events_mod.append(self.events_file, type, **fields)


class RunManager:
    """The queue and the running processes. Thread-safe."""

    def __init__(
        self,
        state_root: Path,
        adapter,
        max_runs: int = 1,
        cancel_grace: float = CANCEL_GRACE_S,
        env: dict | None = None,
        queue_mode: str = "auto",
        executor=None,
    ):
        self.dir = Path(state_root) / "runs"
        self.adapter = adapter
        self.max_runs = max(1, int(max_runs))
        self.cancel_grace = cancel_grace
        self.env = env
        self.executor = executor or LocalExecutor()
        self.lock = threading.RLock()
        self.runs: dict[str, Run] = {}
        self.queue: list[str] = []
        self.closing = False
        self.queue_mode = queue_mode
        self.paused = queue_mode == "manual"

    def _new_run(self, folder: Path, rec: dict) -> Run:
        return Run(folder, rec, self.adapter.step_weights)

    # ---- start-up ---------------------------------------------------------------

    def load(self) -> dict:
        """Read the run records; re-queue queued runs, mark lost running runs
        interrupted, follow running runs whose process still runs. Returns
        counts for the start-up message."""
        counts = {"queued": 0, "interrupted": 0, "followed": 0}
        if not self.dir.is_dir():
            return counts
        records = []
        for folder in self.dir.iterdir():
            f = folder / RECORD
            if not f.is_file():
                continue
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
                records.append((rec.get("order", 0), rec["created"], folder, rec))
            except (OSError, ValueError, KeyError) as e:
                log.warning("skipping run record %s: %s", f, e)
        records.sort(key=lambda r: (r[0], r[1]))
        restarted = utcnow()
        with self.lock:
            for _, _, folder, rec in records:
                run = self._new_run(folder, rec)
                run.catch_up()
                self.runs[run.id] = run
                if rec["state"] == QUEUED:
                    run.append_event(
                        "note",
                        message="queued again after the helper restarted at "
                        f"{restarted}",
                    )
                    self.queue.append(run.id)
                    counts["queued"] += 1
                elif rec["state"] == RUNNING:
                    if self.executor.alive(rec):
                        threading.Thread(
                            target=self._watch_adopted, args=(run,), daemon=True
                        ).start()
                        counts["followed"] += 1
                    else:
                        self._finish(run, None, lost=True)
                        if run.state == INTERRUPTED:
                            counts["interrupted"] += 1
            self._schedule()
        return counts

    # ---- requests ---------------------------------------------------------------

    def next_order(self) -> int:
        return max((r.rec.get("order", 0) for r in self.runs.values()), default=0) + 1

    def submit(self, prepared: dict) -> dict:
        with self.lock:
            if self.closing:
                raise RunError(409, "stopping", "the helper is stopping")
            mine = self.adapter.prepared_claims(prepared)
            for other in self.runs.values():
                if other.state not in ACTIVE:
                    continue
                theirs = self.adapter.claims(other.rec)
                if mine & theirs:
                    raise RunError(
                        409,
                        "conflict",
                        f"run {other.id} ({other.state}) writes to the same "
                        f"output or work folder: {', '.join(sorted(mine & theirs))}",
                        "output",
                    )
            rid = new_id()
            while rid in self.runs:
                rid = new_id()
            folder = self.dir / rid
            folder.mkdir(parents=True)
            argv, display = self.adapter.command(prepared, folder / EVENTS)
            rec = {
                "id": rid,
                "order": self.next_order(),
                "state": QUEUED,
                **self.adapter.record_fields(prepared),
                "argv": list(argv),
                "command": list(display),
                "executor": self.executor.name,
                "created": utcnow(),
                "started": None,
                "finished": None,
                "pid": None,
                "pid_token": None,
                "exit_code": None,
                "error": None,
            }
            run = self._new_run(folder, rec)
            run.save()
            run.append_event("state", state=QUEUED)
            for p in prepared.get("problems") or []:
                run.append_event("note", message=f"{p['level']}: {p['text']}")
            self.runs[rid] = run
            self.queue.append(rid)
            self._schedule()
            return self.view(rid)

    def get(self, rid: str) -> Run:
        with self.lock:
            run = self.runs.get(rid)
        if run is None:
            raise RunError(404, "not_found", f"no such run: {rid}")
        return run

    def _view(self, run: Run, position: int | None = None) -> dict:
        run.catch_up()
        r = run.rec
        p = run.progress
        running = r["state"] == RUNNING
        out = {
            "id": r["id"],
            "state": r["state"],
            **self.adapter.view_fields(r),
            "created": r["created"],
            "started": r.get("started"),
            "finished": r.get("finished"),
            "step": p.step if running else None,
            "fraction": 1.0 if r["state"] == DONE else p.fraction(),
            "step_fraction": (
                p.step_fraction.get(p.step) if p.step and running else None
            ),
            "steps": p.steps,
            "qc": p.qc,
            "error": r.get("error"),
            "exit_code": r.get("exit_code"),
            "notes": p.notes,
            "last_seq": run.reader.seq,
            "command": r["command"],
            "executor": r.get("executor", "local"),
        }
        if position is not None:
            out["position"] = position
        return out

    def view(self, rid: str) -> dict:
        with self.lock:
            run = self.get(rid)
            pos = self.queue.index(rid) if rid in self.queue else None
            return self._view(run, pos)

    def list(self) -> list[dict]:
        with self.lock:
            ids = sorted(
                self.runs, key=lambda r: self.runs[r].rec.get("order", 0), reverse=True
            )
            return [self.view(r) for r in ids]

    def active(self) -> list[Run]:
        with self.lock:
            return [r for r in self.runs.values() if r.state == RUNNING]

    def cancel(self, rid: str) -> dict:
        with self.lock:
            run = self.get(rid)
            if run.state == QUEUED:
                self.queue.remove(rid)
                run.append_event("state", state=CANCELLED)
                run.rec.update(state=CANCELLED, finished=utcnow())
                run.save()
                run.finished.set()
                return self.view(rid)
            if run.state != RUNNING:
                raise RunError(409, "finished", f"run {rid} has already {run.state}")
            if not run.cancel_requested:
                run.cancel_requested = True
                self._stop(run)
            return self.view(rid)

    # ---- the queue -----------------------------------------------------------------

    def queue_view(self) -> dict:
        with self.lock:
            return {
                "mode": self.queue_mode,
                "paused": self.paused,
                "queued": len(self.queue),
                "running": len(self.active()),
            }

    def set_paused(self, paused: bool) -> dict:
        """Start (False) or pause (True) the queue. Pausing starts no new runs;
        running ones go on."""
        with self.lock:
            if self.closing and not paused:
                raise RunError(409, "stopping", "the helper is stopping")
            self.paused = bool(paused)
            log.info("queue %s", "paused" if paused else "started")
            self._schedule()
            return self.queue_view()

    # ---- scheduling ---------------------------------------------------------------

    def _schedule(self) -> None:
        with self.lock:
            if self.closing:
                return
            while not self.paused and self.queue and len(self.active()) < self.max_runs:
                self._start(self.runs[self.queue.pop(0)])
            # manual: the queue ran out, so the next runs wait for a new start
            if (
                self.queue_mode == "manual"
                and not self.paused
                and not self.queue
                and not self.active()
            ):
                self.paused = True
                log.info("queue finished; paused")

    def _start(self, run: Run) -> None:
        run.append_event("state", state=RUNNING)
        env = dict(os.environ if self.env is None else self.env)
        env = self.adapter.run_env(env)
        env["PYTHONUNBUFFERED"] = "1"
        try:
            started = self.executor.start(
                run.rec["argv"], run.folder, env, run.folder / OUTPUT_LOG
            )
        except OSError as e:
            run.rec.update(started=utcnow(), state=RUNNING)
            self._finish(run, None, error=f"could not start {self.adapter.name}: {e}")
            return
        run.started = started
        run.rec.update(state=RUNNING, started=utcnow(), **started.record)
        run.save()
        log.info("run %s started (%s)", run.id, started.record)
        threading.Thread(target=self._wait, args=(run,), daemon=True).start()

    def _wait(self, run: Run) -> None:
        rc, err = run.started.wait(), None
        if isinstance(rc, tuple):
            rc, err = rc
        with self.lock:
            self._finish(run, rc, error=err)
            self._schedule()

    def _watch_adopted(self, run: Run) -> None:
        """A run started by an earlier helper: watch it until it ends."""
        while self.executor.alive(run.rec):
            time.sleep(getattr(self.executor, "poll", 1.0))
        rc, err = None, None
        if hasattr(self.executor, "exit_status"):
            rc, err = self.executor.exit_status(run.rec)
        with self.lock:
            self._finish(run, rc, error=err)
            self._schedule()

    def _stop(self, run: Run) -> None:
        if run.started is None and not (run.rec.get("pid") or run.rec.get("slurm_job")):
            return
        self.executor.terminate(run.rec)

        def force():
            if not run.finished.wait(self.cancel_grace):
                log.warning(
                    "run %s didn't stop in %.0f s: killing it",
                    run.id,
                    self.cancel_grace,
                )
                self.executor.kill(run.rec)

        threading.Thread(target=force, daemon=True).start()

    def _finish(self, run: Run, rc, lost: bool = False, error: str | None = None):
        """The process ended (rc None: not our child, or never started)."""
        if run.state in FINISHED:
            return
        run.catch_up()
        p = run.progress
        if run.cancel_requested:
            state, err = CANCELLED, None
        elif run.stop_reason:
            state, err = INTERRUPTED, run.stop_reason
        elif error:
            state, err = FAILED, error
        elif rc == 0 or (rc is None and p.state == DONE):
            state, err = DONE, None
        elif rc is None and p.state == FAILED:
            state, err = FAILED, p.error
        elif rc is None:
            state = INTERRUPTED
            err = (
                "the helper stopped while this run ran"
                if lost
                else "the run's process ended without a result"
            )
        else:
            state = FAILED
            err = p.error if p.state == FAILED else self._exit_message(run, rc)
        if p.state != state:
            run.append_event("state", state=state, **({"error": err} if err else {}))
            run.catch_up()
        run.rec.update(
            state=state,
            finished=utcnow(),
            exit_code=rc,
            error=err,
        )
        run.save()
        run.finished.set()
        log.info("run %s %s%s", run.id, state, f": {err}" if err else "")

    def _exit_message(self, run: Run, rc: int) -> str:
        msg = f"{self.adapter.name} exited with code {rc}"
        try:
            tail = (
                (run.folder / OUTPUT_LOG)
                .read_text(encoding="utf-8", errors="replace")
                .splitlines()[-3:]
            )
        except OSError:
            tail = []
        tail = [t.strip() for t in tail if t.strip()]
        return msg + (": " + " / ".join(tail) if tail else "")

    # ---- events stream -------------------------------------------------------------

    def follow(self, rid: str, since: int = 0, stop: threading.Event | None = None):
        """Yield NDJSON lines (bytes, with seq) after seq `since`, until the run
        has finished and every event has been sent."""
        run = self.get(rid)
        reader = EventsReader(run.events_file)
        while True:
            finished = run.finished.is_set()
            batch = reader.read_new()
            out = [
                json.dumps({"seq": seq, **ev}).encode() + b"\n"
                for seq, ev in batch
                if seq > since
            ]
            if out:
                yield b"".join(out)
            if finished and not batch:
                return
            if stop is not None and stop.is_set():
                return
            if not batch:
                time.sleep(POLL_S)

    # ---- QC ---------------------------------------------------------------------

    def qc_summary(self, rid: str) -> dict:
        run = self.get(rid)
        summary = self.adapter.qc_summary(run.rec)
        if summary is None:
            raise RunError(404, "no_qc", f"no QC for run {rid} yet")
        return summary

    def qc_report(self, rid: str) -> Path:
        run = self.get(rid)
        report = self.adapter.qc_report(run.rec)
        if report is None or not os.path.isfile(report):
            raise RunError(404, "no_report", f"run {rid} has no QC report")
        return Path(report)

    # ---- shutting down ---------------------------------------------------------------

    def shutdown(self, reason: str = "the helper was stopped") -> int:
        """Stop running runs (they become interrupted); queued runs stay queued
        and are queued again on the next start. Returns the number stopped.
        Runs of a detached executor (slurm) keep running; the next helper
        follows them."""
        with self.lock:
            self.closing = True
            if getattr(self.executor, "detached", False):
                return 0
            running = self.active()
            for run in running:
                run.stop_reason = reason
                self._stop(run)
        deadline = time.monotonic() + self.cancel_grace + 5
        for run in running:
            run.finished.wait(max(0.0, deadline - time.monotonic()))
        return len(running)
