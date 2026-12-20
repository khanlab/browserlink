"""What a helper runs: the adapter interface.

The helper core (server, security, files, queue, events, cancel, update) is the
same for every tool. An adapter says what is specific to one tool:

- names: ``name`` (messages, the ``<name> exited with code`` error),
  ``serve_command`` (what the user typed, for hints), ``app_dir`` (folder name of
  the config and state folders);
- which sites may connect (``default_origins``) and the page the printed link
  opens (``default_site_url``);
- ``prepare``: validate a ``POST /api/runs`` body into a prepared request, and
  ``command``: the subprocess for it (which must append its events to
  ``events_file``, see docs/helper-api.md, "Events");
- optional: ``check`` (``POST /api/check``), QC summary and report, folder
  listing hints, extra ``/api/version`` fields, extra serve.yaml keys, an
  updater (``GET``/``POST /api/update``).

Subclass :class:`Adapter` and override what you need.
"""

from __future__ import annotations

import os
from pathlib import Path


class RequestError(Exception):
    """A request the adapter refuses (-> an HTTP error with a JSON body)."""

    def __init__(self, status: int, code: str, message: str, field=None, problems=None):
        super().__init__(message)
        self.status, self.code, self.field, self.problems = (
            status,
            code,
            field,
            problems,
        )


class Adapter:
    name = "browserlink"
    serve_command = "browserlink serve"
    app_dir = "browserlink"
    default_origins: list[str] = []
    default_site_url = "http://localhost:5173/"
    # extra serve.yaml keys and their defaults
    config_defaults: dict = {}
    # share of the whole run per step (for the run's `fraction`); None: equal
    step_weights: dict[str, float] | None = None
    # environment for runs: these are set unless already set
    run_env_defaults: dict[str, str] = {}
    # the updater: an object with status(), resolve(command), run_after_exit(cmd)
    # and cached_latest() (see selfupdate.py); None: no /api/update
    updater = None

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}

    def configure(self, cfg: dict) -> None:
        """Called with the resolved settings before the server starts."""
        self.cfg = cfg

    # ---- names and versions -----------------------------------------------------

    def version(self) -> str:
        return "0"

    def version_fields(self) -> dict:
        """Extra fields of ``GET /api/version`` (e.g. ``{"spimprep_version": ...}``)."""
        return {}

    def features(self, gpus: list) -> list[str]:
        """Optional abilities (the site hides what isn't listed)."""
        f = ["files", "runs", "queue", "work_root"]
        if type(self).check is not Adapter.check:
            f.insert(0, "check")
        if self.updater is not None:
            f.append("update")
        return f

    def cpus(self) -> int:
        if hasattr(os, "process_cpu_count"):  # Python 3.13+
            return os.process_cpu_count() or 1
        if hasattr(os, "sched_getaffinity"):  # Linux
            return len(os.sched_getaffinity(0)) or 1
        return os.cpu_count() or 1

    def banner_lines(self, cfg: dict) -> list[str]:
        """Lines about runs in the start-up message."""
        clean = " (intermediate files deleted at the end)" if cfg["clean_work"] else ""
        return [f"work folders: {cfg['work_root'] or 'next to the output'}{clean}"]

    # ---- serve.yaml ---------------------------------------------------------------

    def validate_config(self, d: dict, source: str) -> dict:
        """Check (and normalize) this adapter's own keys in one settings layer."""
        return d

    # ---- folders -------------------------------------------------------------------

    def dir_entry_fields(self, path: str) -> dict:
        """Extra fields of a sub-folder in ``GET /api/fs`` (e.g. a data hint)."""
        return {}

    def listing_fields(self, path: str, file_names: list[str]) -> dict:
        """Extra fields of the listing itself in ``GET /api/fs``."""
        return {}

    # ---- the tool's options --------------------------------------------------------

    def warm_up(self) -> None:
        """Called once the helper listens: start slow preparations (in a thread)."""

    def options(self) -> dict:
        """``GET /api/options``: the tool's own options, for a form. Without an
        override the helper has none (404, and no ``options`` feature)."""
        raise RequestError(404, "not_found", "this helper has no /api/options")

    # ---- requests ------------------------------------------------------------------

    def check(self, req: dict, roots) -> tuple[dict, list[str]]:
        """``POST /api/check``: ``(answer, folders to remember)``. Without an
        override the helper has no check (404, and no ``check`` feature)."""
        raise RequestError(404, "not_found", "this helper has no /api/check")

    def prepare(self, req: dict, roots, defaults: dict) -> dict:
        """Validate a ``POST /api/runs`` body; the prepared request.

        ``defaults`` holds the helper's ``work_root`` and ``clean_work``. The
        result must have ``claims`` (paths no other active run may write to) and
        may have ``problems`` (``[{level, text}]``, logged as notes) and
        ``recent`` (folders to remember for the folder browser)."""
        raise NotImplementedError

    def command(self, prepared: dict, events_file: Path) -> tuple[list[str], list[str]]:
        """``(argv, display)``: the subprocess to start and the command to show."""
        raise NotImplementedError

    def record_fields(self, prepared: dict) -> dict:
        """Fields stored in the run record (``run.json``), besides the core ones."""
        return {
            "request": prepared.get("request"),
            "fields": prepared.get("fields", {}),
            "claims": list(prepared["claims"]),
            "app_version": self.version(),
        }

    def view_fields(self, rec: dict) -> dict:
        """Fields of a run in ``GET /api/runs`` besides the core ones."""
        return {**rec.get("fields", {}), "app_version": rec.get("app_version")}

    def prepared_claims(self, prepared: dict) -> set[str]:
        """Paths a prepared request will write to (no two active runs may share)."""
        return set(prepared["claims"])

    def claims(self, rec: dict) -> set[str]:
        """The same, for a run record."""
        return set(rec.get("claims") or [])

    def run_env(self, env: dict) -> dict:
        for k, v in self.run_env_defaults.items():
            env.setdefault(k, v)
        return env

    # ---- results --------------------------------------------------------------------

    def qc_summary(self, rec: dict) -> dict | None:
        """The run's QC summary (``GET /api/runs/{id}/qc``), None when none yet."""
        return None

    def qc_report(self, rec: dict) -> Path | None:
        """An HTML report of the run (``GET /api/runs/{id}/report``)."""
        return None
