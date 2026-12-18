"""Settings of a helper: built-in defaults, ``serve.yaml`` files, flags.

Read in this order, later ones winning (see docs/helper-api.md). ``APP`` is the
adapter's ``app_dir`` (``browserlink`` unless the adapter names its own):

1. system-wide: ``/etc/APP/serve.yaml`` (Linux),
   ``/Library/Application Support/APP/serve.yaml`` (macOS),
   ``%PROGRAMDATA%\\APP\\serve.yaml`` (Windows);
2. per user: ``$XDG_CONFIG_HOME/APP/serve.yaml`` (default
   ``~/.config/APP/serve.yaml``),
   ``~/Library/Application Support/APP/serve.yaml``,
   ``%APPDATA%\\APP\\serve.yaml``;
3. ``--config FILE``;
4. flags.

``allow_origins`` from every source are *added* to the built-in list; the other
keys are replaced by later sources. An adapter can add its own keys
(``Adapter.config_defaults`` and ``Adapter.validate_config``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

CONFIG_NAME = "serve.yaml"
DEFAULT_PORT = 8765
PORT_TRIES = 11  # 8765 .. 8775

DEFAULTS = {
    "port": DEFAULT_PORT,
    "allow_origins": [],
    "roots": None,
    "max_runs": 1,
    "open_browser": False,
    "site_url": None,  # the adapter's default_site_url
    # runs: their work folders go to <work_root>/<output name>_work (null: the
    # adapter's default); clean_work asks the run to delete intermediate files
    "work_root": None,
    "clean_work": True,
    # manual: the queue starts paused and pauses again when it has run out;
    # runs start when the site (or POST /api/queue) starts it. auto: runs start
    # as soon as they are queued.
    "queue": "manual",
    # serve on this Unix socket (0600) instead of a port: for a helper on
    # another machine, reached with ssh -L PORT:SOCKET (see `browserlink connect`)
    "socket": None,
    # the state folder (run records, recent folders); null: the default. Runs
    # on slurm need it on a filesystem the compute nodes share.
    "state_dir": None,
    # where runs run: local (a process here) or slurm (a batch job each)
    "executor": "local",
    "slurm": {},
}
EXECUTORS = ("local", "slurm")
SLURM_KEYS = {"partition", "time", "mem", "cpus_per_task", "gres", "account", "extra"}
QUEUE_MODES = ("manual", "auto")


def _platform() -> str:
    if os.name == "nt":
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def system_config_files(app: str = "browserlink") -> list[Path]:
    plat = _platform()
    if plat == "windows":
        base = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
        return [Path(base) / app / CONFIG_NAME]
    if plat == "macos":
        return [Path("/Library/Application Support") / app / CONFIG_NAME]
    return [Path("/etc") / app / CONFIG_NAME]


def user_config_files(app: str = "browserlink") -> list[Path]:
    plat = _platform()
    if plat == "windows":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return [Path(base) / app / CONFIG_NAME]
    if plat == "macos":
        return [Path.home() / "Library" / "Application Support" / app / CONFIG_NAME]
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return [Path(base) / app / CONFIG_NAME]


def state_dir(app: str = "browserlink") -> Path:
    """The user's state folder (recent folders, run records)."""
    plat = _platform()
    if plat == "windows":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(base) / app
    if plat == "macos":
        return Path.home() / "Library" / "Application Support" / app
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / app


def defaults_for(adapter=None) -> dict:
    d = dict(DEFAULTS)
    if adapter is not None:
        d["site_url"] = adapter.default_site_url
        d.update(adapter.config_defaults)
    return d


def _validate(d, source: str, adapter=None) -> dict:
    if d is None:
        return {}
    if not isinstance(d, dict):
        raise ValueError(f"{source}: expected a mapping of settings")
    known = defaults_for(adapter)
    unknown = set(d) - set(known)
    if unknown:
        raise ValueError(
            f"{source}: unknown setting(s) {sorted(unknown)}; known: {sorted(known)}"
        )
    out = dict(d)
    if "port" in out and not (
        isinstance(out["port"], int) and 0 <= out["port"] <= 65535
    ):
        raise ValueError(f"{source}: port must be an integer 0-65535")
    if "max_runs" in out and not (
        isinstance(out["max_runs"], int) and out["max_runs"] >= 1
    ):
        raise ValueError(f"{source}: max_runs must be an integer >= 1")
    for key in ("allow_origins", "roots"):
        v = out.get(key)
        if isinstance(v, str):
            out[key] = [v]
        elif v is not None and not (
            isinstance(v, list) and all(isinstance(s, str) for s in v)
        ):
            raise ValueError(f"{source}: {key} must be a list of strings")
    for o in out.get("allow_origins") or []:
        if o == "*" or not o.startswith(("http://", "https://")) or o.endswith("/"):
            raise ValueError(
                f"{source}: allow_origins entries are origins like "
                f"https://example.org (no '*', no path or trailing /), got {o!r}"
            )
    if "site_url" in out and not (
        isinstance(out["site_url"], str)
        and out["site_url"].startswith(("http://", "https://"))
    ):
        raise ValueError(f"{source}: site_url must be an http(s) URL")
    if "work_root" in out and not (
        out["work_root"] is None
        or (isinstance(out["work_root"], str) and out["work_root"].strip())
    ):
        raise ValueError(f"{source}: work_root must be a folder (or null)")
    if "clean_work" in out and not isinstance(out["clean_work"], bool):
        raise ValueError(f"{source}: clean_work must be true or false")
    if "queue" in out and out["queue"] not in QUEUE_MODES:
        raise ValueError(f"{source}: queue must be one of {list(QUEUE_MODES)}")
    for key in ("socket", "state_dir"):
        if key in out and not (
            out[key] is None or (isinstance(out[key], str) and out[key].strip())
        ):
            raise ValueError(f"{source}: {key} must be a path (or null)")
    if "executor" in out and out["executor"] not in EXECUTORS:
        raise ValueError(f"{source}: executor must be one of {list(EXECUTORS)}")
    if "slurm" in out:
        sl = out["slurm"] or {}
        if not isinstance(sl, dict) or set(sl) - SLURM_KEYS:
            raise ValueError(
                f"{source}: slurm must be a mapping with keys {sorted(SLURM_KEYS)}"
            )
        if "extra" in sl and not (
            isinstance(sl["extra"], list)
            and all(isinstance(x, str) for x in sl["extra"])
        ):
            raise ValueError(f"{source}: slurm.extra must be a list of sbatch options")
        out["slurm"] = sl
    if out.get("roots") == []:
        out["roots"] = None
    if adapter is not None:
        out = adapter.validate_config(out, source)
    return out


def load(
    config_file: str | os.PathLike | None = None,
    overrides: dict | None = None,
    adapter=None,
    system_files: list[Path] | None = None,
    user_files: list[Path] | None = None,
) -> tuple[dict, list[str]]:
    """Resolved settings and the sources they came from (files, 'flags').

    ``system_files``/``user_files`` default to the standard places for the
    adapter's ``app_dir``."""
    app = adapter.app_dir if adapter is not None else "browserlink"
    if system_files is None:
        system_files = system_config_files(app)
    if user_files is None:
        user_files = user_config_files(app)
    cfg = defaults_for(adapter)
    origins = list(adapter.default_origins) if adapter is not None else []
    sources = []
    files = [p for p in list(system_files) + list(user_files) if p.is_file()]
    if config_file is not None:
        p = Path(config_file)
        if not p.is_file():
            raise FileNotFoundError(f"config file not found: {p}")
        files.append(p)
    layers = [
        (
            str(p),
            _validate(yaml.safe_load(p.read_text(encoding="utf-8")), str(p), adapter),
        )
        for p in files
    ]
    if overrides:
        layers.append(("flags", _validate(dict(overrides), "flags", adapter)))
    for source, d in layers:
        if not d:
            continue
        sources.append(source)
        for k, v in d.items():
            if k == "allow_origins":
                origins += [o for o in v or [] if o not in origins]
            else:
                cfg[k] = v
    cfg["allow_origins"] = origins
    if cfg["roots"]:
        cfg["roots"] = [os.path.realpath(os.path.expanduser(r)) for r in cfg["roots"]]
    for key in ("work_root", "socket", "state_dir"):
        if cfg.get(key) and cfg[key] != "auto":
            cfg[key] = os.path.abspath(os.path.expanduser(cfg[key]))
    return cfg, sources


def dump(
    cfg: dict, sources: list[str], looked_for: list[Path], name: str = "browserlink"
) -> str:
    head = f"# {name} serve settings, from: " + (
        ", ".join(sources) if sources else "built-in defaults"
    )
    head += "\n# looked for: " + ", ".join(str(p) for p in looked_for)
    return head + "\n" + yaml.safe_dump(cfg, sort_keys=False)
