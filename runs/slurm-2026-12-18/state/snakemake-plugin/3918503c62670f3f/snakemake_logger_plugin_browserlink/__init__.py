"""Snakemake logger plugin: a workflow's progress as browserlink run events.

``snakemake --logger browserlink --logger-browserlink-file FILE`` appends one
JSON object per line to FILE (see README.md for the events). The browserlink
helper tails that file to show a run's rules, jobs, progress and errors.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field

from snakemake_interface_logger_plugins.base import LogHandlerBase
from snakemake_interface_logger_plugins.settings import LogHandlerSettingsBase

MAX_MESSAGE = 4000  # characters of a log message kept in an event


@dataclass
class LogHandlerSettings(LogHandlerSettingsBase):
    file: str | None = field(
        default=None,
        metadata={
            "help": "append the events (NDJSON) to this file",
            "type": str,
            "metavar": "FILE",
            "env_var": True,
            "required": False,
        },
    )


def _now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def _event_name(record: logging.LogRecord) -> str | None:
    ev = getattr(record, "event", None)
    return None if ev is None else str(ev)


class EventsWriter:
    """The events of one workflow run (independent of logging, for tests)."""

    def __init__(self, path: str | None, dryrun: bool = False):
        self.path = path
        # a dry run logs every job as if it ran: only the plan is worth writing
        self.dryrun = dryrun
        self._f = open(path, "a", encoding="utf-8") if path else None  # noqa: SIM115
        self._lock = threading.Lock()
        self.rule_of: dict[int, str] = {}
        self.rule_total: dict[str, int] = {}
        self.rule_done: dict[str, int] = {}
        self.rule_started: dict[str, float] = {}
        self.done = 0
        self.total: int | None = None
        self.plan_total: int | None = None
        self.errors: list[str] = []  # other errors (workflow, exceptions)
        self.job_errors: list[str] = []  # errors of jobs (rules): more useful
        self.failed_jobs: set = set()
        self.finished = False

    def write(self, type: str, **fields) -> None:
        if self._f is None:
            return
        line = json.dumps({"t": _now(), "type": type, **fields}, default=str)
        with self._lock:
            self._f.write(line + "\n")
            self._f.flush()

    # ---- Snakemake events -----------------------------------------------------------

    def run_info(self, stats: dict) -> None:
        stats = dict(stats or {})
        total = stats.pop("total", None)
        self.rule_total = {str(k): int(v) for k, v in stats.items()}
        if total is not None:
            self.total = self.plan_total = int(total)
        self.write("plan", jobs=self.rule_total, total=self.total)

    def job_info(self, jobid, rule: str, wildcards=None) -> None:
        if self.dryrun or jobid in self.rule_of:  # dry run; logged again (retry)
            return
        self.rule_of[jobid] = rule
        if rule not in self.rule_started:
            self.rule_started[rule] = time.monotonic()
            self.write("step", step=rule, status="start")
        fields = {"jobid": jobid, "rule": rule, "status": "start"}
        if wildcards:
            fields["wildcards"] = {str(k): str(v) for k, v in dict(wildcards).items()}
        self.write("job", **fields)

    def job_finished(self, jobid) -> None:
        rule = self.rule_of.get(jobid)
        self.write("job", jobid=jobid, rule=rule, status="end")
        if rule is None:
            return
        n = self.rule_done[rule] = self.rule_done.get(rule, 0) + 1
        total = self.rule_total.get(rule)
        if total:
            self.write("progress", step=rule, done=n, total=total, unit="jobs")
        if total is None or n >= total:
            seconds = time.monotonic() - self.rule_started.get(rule, time.monotonic())
            self.write("step", step=rule, status="end", seconds=round(seconds, 1))

    def job_error(self, jobid, rule: str | None, message: str, logs=None) -> None:
        if jobid is not None and jobid in self.failed_jobs:
            return  # Snakemake logs a job's error again in its final summary
        self.failed_jobs.add(jobid)
        rule = rule or self.rule_of.get(jobid)
        text = f"error in rule {rule} (job {jobid})"
        if logs:
            text += f"; log: {', '.join(map(str, logs))}"
        self.job_errors.append(text)
        self.write("job", jobid=jobid, rule=rule, status="failed")
        if rule is not None:
            seconds = time.monotonic() - self.rule_started.get(rule, time.monotonic())
            self.write(
                "step",
                step=rule,
                status="failed",
                seconds=round(seconds, 1),
                error=text,
            )
        self.write("log", level="ERROR", message=(message or text)[:MAX_MESSAGE])

    def progress(self, done: int, total: int) -> None:
        # Snakemake's total counts the whole DAG (also jobs --until/--omit-from
        # leave out); the plan's total counts the jobs that run
        self.done = int(done)
        if self.plan_total is None:
            self.total = int(total)
        self.write("progress", done=self.done, total=self.total, unit="jobs")

    def error(self, message: str) -> None:
        lines = [x.strip() for x in (message or "").strip().splitlines() if x.strip()]
        # "RuleException:" / "WorkflowError:" head a message: prefer a real line
        useful = [x for x in lines if not x.endswith(":")]
        self.errors.append((useful or lines or ["error"])[0])
        self.write("log", level="ERROR", message=(message or "")[:MAX_MESSAGE])

    def log(self, level: str, message: str) -> None:
        if message:
            self.write("log", level=level, message=message[:MAX_MESSAGE])

    def finish(self) -> None:
        """The last event: failed when errors were logged, done when every job
        finished (or there was nothing to do); nothing otherwise (e.g. stopped:
        the helper tells from the exit code)."""
        if self.finished:
            return
        self.finished = True
        errors = self.job_errors + self.errors
        if errors:
            self.write("state", state="failed", error=errors[0])
        elif not self.dryrun and (self.total in (None, 0) or self.done >= self.total):
            self.write("state", state="done")

    def close(self) -> None:
        if self._f is not None:
            with self._lock:
                self._f.close()
            self._f = None


class LogHandler(LogHandlerBase):
    def __post_init__(self) -> None:
        path = getattr(self.settings, "file", None) or os.environ.get(
            "SNAKEMAKE_LOGGER_BROWSERLINK_FILE"
        )
        dryrun = bool(getattr(self.common_settings, "dryrun", False))
        self.writer = EventsWriter(path, dryrun)
        # Snakemake lists the files of file-writing handlers ("Complete log(s)")
        self.baseFilename = os.path.abspath(path) if path else ""
        self.setLevel(logging.INFO)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._emit(record)
        except Exception:  # noqa: BLE001 - never break the workflow
            self.handleError(record)

    def _emit(self, record: logging.LogRecord) -> None:
        w = self.writer
        ev = _event_name(record)
        if ev == "run_info":
            w.run_info(getattr(record, "stats", {}))
        elif ev == "job_info":
            w.job_info(
                getattr(record, "jobid", None),
                getattr(record, "rule_name", None),
                getattr(record, "wildcards", None),
            )
        elif ev == "job_finished":
            w.job_finished(getattr(record, "job_id", None))
        elif ev == "job_error":
            w.job_error(
                getattr(record, "jobid", None),
                getattr(record, "rule_name", None),
                record.getMessage(),
                getattr(record, "log", None),
            )
        elif ev == "progress":
            w.progress(getattr(record, "done", 0), getattr(record, "total", 0))
        elif ev in ("error", "group_error"):
            w.error(record.getMessage())
        elif ev is None and record.msg is not None:
            if record.levelno >= logging.ERROR:
                w.error(record.getMessage())
            elif record.levelno >= logging.INFO:
                w.log(record.levelname, record.getMessage())

    def close(self) -> None:
        try:
            self.writer.finish()
            self.writer.close()
        finally:
            super().close()

    @property
    def writes_to_stream(self) -> bool:
        return False

    @property
    def writes_to_file(self) -> bool:
        return bool(self.baseFilename)

    @property
    def has_filter(self) -> bool:
        return True

    @property
    def has_formatter(self) -> bool:
        return True

    @property
    def needs_rulegraph(self) -> bool:
        return False
