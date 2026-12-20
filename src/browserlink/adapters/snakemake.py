"""Run a Snakemake / snakebids app from the browser.

``browserlink serve --adapter snakemake --app spimquant`` (or ``app:`` in
serve.yaml) lets the page run ``<app> INPUT OUTPUT LEVEL [args]`` (the snakebids
app command line) and follow it rule by rule: every run gets
``--logger browserlink --logger-browserlink-file <events>``, so the Snakemake
logger plugin (snakemake-logger-plugin-browserlink) writes the run's events.

The plugin doesn't have to be installed in the app's environment: the helper
copies it to its state folder and puts that folder (holding nothing else) on
the run's PYTHONPATH, where Snakemake finds it. Snakemake 9 or newer.

Requests (``POST /api/runs``)::

    {"input": "/data/bids", "output": "/data/derivatives/app",
     "analysis_level": "participant", "args": ["--participant-label", "01"]}

``POST /api/check`` with the same fields reports problems (not a folder, not a
BIDS dataset, the output in use) and, with ``"dry_run": true``, the jobs per
rule of a dry run (``plan``).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .. import paths as paths_mod
from ..adapter import Adapter, RequestError
from ..config import state_dir
from . import containers
from .app_options import AppOptions, missing_required

PLUGIN_MODULE = "snakemake_logger_plugin_browserlink"
LOGGER = "browserlink"
REQUEST_KEYS = {"input", "output", "analysis_level", "args"}
CHECK_KEYS = REQUEST_KEYS | {"dry_run"}
DRY_RUN_TIMEOUT_S = 300
_LEVEL_RE = re.compile(r"^\w[\w-]*$")


def _as_argv(v, what: str, source: str) -> list[str]:
    if isinstance(v, str):
        return shlex.split(v)
    if isinstance(v, list) and all(isinstance(s, str) for s in v):
        return list(v)
    raise ValueError(f"{source}: {what} must be a command line or a list of strings")


def plugin_dir(state: Path) -> Path | None:
    """A folder holding only the logger plugin, for the runs' PYTHONPATH; None
    when the plugin isn't installed with the helper.

    The folder is named by a hash of the plugin's files, so helpers that start
    at the same time, and runs that use an older copy, don't disturb each other.
    """
    spec = importlib.util.find_spec(PLUGIN_MODULE)
    if spec is None or not spec.submodule_search_locations:
        return None
    src = Path(next(iter(spec.submodule_search_locations)))
    files = sorted(f for f in src.rglob("*.py") if "__pycache__" not in f.parts)
    h = hashlib.sha256()
    for f in files:
        h.update(str(f.relative_to(src)).encode() + b"\0" + f.read_bytes())
    root = state / "snakemake-plugin" / h.hexdigest()[:16]
    if (root / PLUGIN_MODULE / "__init__.py").is_file():
        return root
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".{PLUGIN_MODULE}.{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("__pycache__"))
    try:
        os.replace(tmp, root / PLUGIN_MODULE)
    except OSError:  # another helper got there first: same files
        shutil.rmtree(tmp, ignore_errors=True)
    return root


def printed_plan(text: str) -> dict | None:
    """The plan from the job table a dry run prints, for a Snakemake without
    logger plugins."""
    lines = iter(text.splitlines())
    if not any(line.strip() == "Job stats:" for line in lines):
        done = "Nothing to be done" in text
        return {"jobs": {}, "total": 0} if done else None
    jobs = {}
    for line in lines:
        m = re.match(r"(\w+)\s+(\d+)(\s|$)", line)
        if m and m[1] == "total":
            return {"jobs": jobs, "total": int(m[2])}
        if m:
            jobs[m[1]] = int(m[2])
    return None


class SnakemakeAdapter(Adapter):
    name = "snakemake"
    serve_command = "browserlink serve --adapter snakemake"
    app_dir = "browserlink"
    default_origins = [  # noqa: RUF012
        "https://www.khanlab.ca",
        "http://localhost:5173",  # vite dev server
        "http://localhost:4173",  # vite preview
    ]
    # the demo page (demo/runs.html), deployed from main by .github/workflows/
    # pages.yml; locally: python -m http.server -d demo 5173 and
    # --site-url http://localhost:5173/runs.html
    default_site_url = "https://www.khanlab.ca/browserlink/runs.html"
    config_defaults = {  # noqa: RUF012
        # the app: a command (string or list), e.g. spimquant or
        # [pixi, run, --manifest-path, /apps/SPIMquant/pixi.toml, spimquant]
        "app": None,
        # arguments every run gets after INPUT OUTPUT LEVEL
        "app_args": ["--cores", "all"],
        # the levels runs may ask for; null: those the app has
        "analysis_levels": None,
    }

    @staticmethod
    def add_arguments(p) -> None:
        p.add_argument("--app", help="the snakebids app to run (a command line)")
        p.add_argument(
            "--app-arg",
            dest="app_args",
            action="append",
            help="an argument every run gets (repeatable; default --cores all)",
        )

    @staticmethod
    def overrides_from_args(args: dict) -> dict:
        out = {}
        if args.get("app"):
            out["app"] = args["app"]
        if args.get("app_args"):
            out["app_args"] = args["app_args"]
        return out

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self._version = None
        self._plugin_dir = None
        self._options = AppOptions(self._launch)
        self._lock = threading.Lock()

    # ---- settings ------------------------------------------------------------------

    def validate_config(self, d: dict, source: str) -> dict:
        if d.get("app") is not None:
            d["app"] = _as_argv(d["app"], "app", source)
            if not d["app"]:
                raise ValueError(f"{source}: app is empty")
        if "app_args" in d:
            d["app_args"] = _as_argv(d["app_args"] or [], "app_args", source)
        if "analysis_levels" in d:
            lv = d["analysis_levels"]
            if lv is not None and not (
                isinstance(lv, list) and lv and all(isinstance(x, str) for x in lv)
            ):
                raise ValueError(f"{source}: analysis_levels must be a list of names")
        return d

    def configure(self, cfg: dict) -> None:
        super().configure(cfg)
        app = cfg.get("app")
        if not app:
            raise ValueError(
                "no app to run: give --app (e.g. --app spimquant) or app: in serve.yaml"
            )
        app = containers.normalize(app)
        exe = shutil.which(app[0])
        if exe is None:
            raise ValueError(f"app {app[0]!r} not found (is its environment active?)")
        self.app = [exe, *app[1:]]
        self.name = containers.app_name(app)
        self.serve_command = f"browserlink serve --adapter snakemake --app {app[-1]}"
        self.app_dir = "browserlink"
        self._plugin_dir = plugin_dir(
            Path(cfg["state_dir"]) if cfg.get("state_dir") else state_dir(self.app_dir)
        )

    def banner_lines(self, cfg: dict) -> list[str]:
        plugin = (
            f"logger plugin from {self._plugin_dir}"
            if self._plugin_dir
            else "logger plugin NOT installed: runs show no progress "
            "(pip install snakemake-logger-plugin-browserlink)"
        )
        return [
            f"app: {' '.join(cfg['app'])} INPUT OUTPUT LEVEL "
            f"{' '.join(cfg.get('app_args') or [])} [args]",
            plugin,
        ]

    # ---- the app's own options ----------------------------------------------------

    def _launch(self, pythonpath: Path, env: dict, folder: Path):
        """For AppOptions: the app's command and environment."""
        e = self._python_env(dict(os.environ), pythonpath)
        if containers.is_container(self.app):
            containers.set_env(self.app, e, env)
        return containers.bind(self.app, [folder]), {**e, **env}

    def warm_up(self) -> None:
        self._options.start()

    def options(self) -> dict:
        o = self._options
        o.start()
        return {
            "state": o.state,
            "error": o.error,
            "options": o.get("options") or [],
            "analysis_levels": self.cfg.get("analysis_levels")
            or o.get("analysis_levels")
            or ["participant", "group"],
            "snakemake": o.get("snakemake"),
            "progress": self._plugin_dir is not None and o.has_logger(),
        }

    # ---- versions -------------------------------------------------------------------

    def version(self) -> str:
        if self._version is None:
            try:
                out = subprocess.run(
                    [*self.app, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    stdin=subprocess.DEVNULL,
                )
                text = (out.stdout or out.stderr).strip().splitlines()
                self._version = text[-1] if out.returncode == 0 and text else "unknown"
            except (OSError, subprocess.SubprocessError, AttributeError):
                self._version = "unknown"
        return self._version

    def version_fields(self) -> dict:
        return {
            "app": self.name,
            "app_command": getattr(self, "app", None),
            "logger_plugin": self._plugin_dir is not None,
        }

    def features(self, gpus: list) -> list[str]:
        return ["check", "files", "runs", "queue", "snakemake", "options"]

    # ---- folders ---------------------------------------------------------------

    def dir_entry_fields(self, path: str) -> dict:
        return {"bids": os.path.isfile(os.path.join(path, "dataset_description.json"))}

    def listing_fields(self, path: str, file_names: list[str]) -> dict:
        return {"bids": "dataset_description.json" in file_names}

    # ---- requests --------------------------------------------------------------

    def _fields(self, req: dict, roots, keys: set) -> dict:
        unknown = set(req) - keys
        if unknown:
            raise RequestError(
                422,
                "bad_field",
                f"unknown field(s) {sorted(unknown)}; known: {sorted(keys)}",
                sorted(unknown)[0],
            )
        input_dir = paths_mod.resolve(req.get("input"), roots, "input")
        if not os.path.isdir(input_dir):
            raise RequestError(
                404, "not_found", f"no such folder: {input_dir}", "input"
            )
        if not req.get("output"):
            raise RequestError(422, "missing", "output is required", "output")
        output = paths_mod.resolve(req["output"], roots, "output")
        levels = self.cfg.get("analysis_levels") or self._options.get("analysis_levels")
        level = req.get("analysis_level") or (levels or ["participant"])[0]
        # until the app's levels are known, any name: the app checks it itself
        if level not in levels if levels else not _LEVEL_RE.match(str(level)):
            raise RequestError(
                422,
                "bad_value",
                f"analysis_level must be one of {levels}"
                if levels
                else "analysis_level must be a name",
                "analysis_level",
            )
        args = req.get("args") or []
        if not (isinstance(args, list) and all(isinstance(a, str) for a in args)):
            raise RequestError(
                422, "bad_value", "args must be a list of strings", "args"
            )
        if any(a == "--logger" or a.startswith("--logger-") for a in args):
            raise RequestError(
                422, "bad_value", "the helper sets --logger itself", "args"
            )
        return {
            "input": input_dir,
            "output": output,
            "analysis_level": level,
            "args": args,
        }

    def _problems(self, f: dict) -> list[dict]:
        problems = []
        if not os.path.isfile(os.path.join(f["input"], "dataset_description.json")):
            problems.append(
                {
                    "level": "warning",
                    "text": "no dataset_description.json: not a BIDS dataset?",
                }
            )
        if os.path.isfile(f["output"]):
            problems.append({"level": "error", "text": "the output is a file"})
        missing = missing_required(
            self._options.get("options") or [],
            [*(self.cfg.get("app_args") or []), *f["args"]],
        )
        if missing:
            problems.append(
                {
                    "level": "error",
                    "text": f"the app needs {', '.join(missing)}",
                    "field": "args",
                }
            )
        bad = containers.bad_path(self.app, [f["input"], f["output"]])
        if bad:
            problems.append(
                {
                    "level": "error",
                    "text": f"apptainer can't bind {bad} (it has : or ,)",
                }
            )
        if not self._options.has_logger():
            problems.append(
                {
                    "level": "warning",
                    "text": f"the app has Snakemake {self._options.get('snakemake')}: "
                    "runs show no progress (that needs Snakemake 9)",
                }
            )
        return problems

    def _argv(self, f: dict, events_file, extra: list[str] | None = None):
        """``(app, arguments)`` of a run; a container's app gets its folders bound."""
        folders = [f["input"], f["output"], Path(events_file).parent]
        if self._plugin_dir is not None:
            folders.append(self._plugin_dir)
        app_args = self.cfg.get("app_args") or []
        app = containers.bind(self.app, folders, [*app_args, *f["args"]])
        return app, [
            f["input"],
            f["output"],
            f["analysis_level"],
            *app_args,
            *f["args"],
            *(extra or []),
            *self._logger_args(events_file),
        ]

    def check(self, req: dict, roots) -> tuple[dict, list[str]]:
        f = self._fields(req, roots, CHECK_KEYS)
        problems = self._problems(f)
        result = {"ok": not any(p["level"] == "error" for p in problems)}
        if req.get("dry_run") and result["ok"]:
            plan, dry_problems = self._dry_run(f)
            problems += dry_problems
            result["plan"] = plan
            result["ok"] = not any(p["level"] == "error" for p in problems)
        result["problems"] = problems
        return result, [f["input"]]

    def _dry_run(self, f: dict) -> tuple[dict | None, list[dict]]:
        with tempfile.TemporaryDirectory(prefix="browserlink-dry-") as tmp:
            events = Path(tmp) / "events.ndjson"
            app, args = self._argv(f, events, ["-n"])
            try:
                p = subprocess.run(
                    [*app, *args],
                    capture_output=True,
                    text=True,
                    timeout=DRY_RUN_TIMEOUT_S,
                    env=self.run_env(dict(os.environ)),
                    stdin=subprocess.DEVNULL,
                )
            except subprocess.TimeoutExpired:
                return None, [{"level": "warning", "text": "the dry run took too long"}]
            except OSError as e:
                return None, [{"level": "error", "text": f"could not run the app: {e}"}]
            plan = None
            if events.is_file():
                for line in events.read_text(encoding="utf-8").splitlines():
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "plan":
                        plan = {"jobs": ev.get("jobs"), "total": ev.get("total")}
            if p.returncode != 0:
                tail = [t for t in (p.stderr or p.stdout).strip().splitlines() if t][
                    -5:
                ]
                return plan, [
                    {
                        "level": "error",
                        "text": "the dry run failed: " + " / ".join(tail),
                    }
                ]
            if plan is None and self._logger_args(events):
                plan = {"jobs": {}, "total": 0}
            elif plan is None:
                plan = printed_plan(p.stdout + "\n" + p.stderr)
            return plan, []

    def prepare(self, req: dict, roots, defaults: dict) -> dict:
        f = self._fields(req, roots, REQUEST_KEYS)
        problems = self._problems(f)
        errors = [p for p in problems if p["level"] == "error"]
        if errors:
            raise RequestError(
                422,
                "check_failed",
                "; ".join(p["text"] for p in errors),
                errors[0].get("field", "output"),
                problems=problems,
            )
        return {
            "request": dict(req),
            "fields": f,
            "claims": [f["output"]],
            "recent": [f["input"]],
            "problems": problems,
        }

    def _logger_args(self, events_file) -> list[str]:
        if self._plugin_dir is None or not self._options.has_logger():
            return []  # no progress, but the run works
        return ["--logger", LOGGER, "--logger-browserlink-file", str(events_file)]

    def command(self, prepared: dict, events_file: Path):
        app, args = self._argv(prepared["fields"], events_file)
        return [*app, *args], [self.name, *args]

    def _python_env(self, env: dict, folder: Path) -> dict:
        """``folder`` first on the app's PYTHONPATH."""
        if containers.is_container(self.app):
            containers.set_env(self.app, env, {"PYTHONPATH": str(folder)})
            return env
        old = env.get("PYTHONPATH")
        env["PYTHONPATH"] = f"{folder}{os.pathsep}{old}" if old else str(folder)
        return env

    def run_env(self, env: dict) -> dict:
        env = super().run_env(env)
        if self._plugin_dir is not None:
            env = self._python_env(env, self._plugin_dir)
        return env
