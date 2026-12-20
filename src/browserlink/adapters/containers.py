"""Apps run with ``apptainer run|exec ... IMAGE [COMMAND]`` (or singularity).

The container sees only part of the computer's files, and ``-e`` hides the
environment. So the helper binds the folders of each run, at the same paths, and
passes PYTHONPATH (for the logger plugin) the way apptainer wants it.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

RUNTIMES = ("apptainer", "singularity")
# folders of the container's own system: never replaced by the computer's
SYSTEM = {
    "app", "bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "opt",
    "proc", "root", "run", "sbin", "src", "sys", "usr", "var",
}  # fmt: skip


def normalize(app: list[str]) -> list[str]:
    """``IMAGE.sif ...`` as ``apptainer run IMAGE.sif ...``."""
    if app[0].endswith((".sif", ".simg")):
        runtime = next((r for r in RUNTIMES if shutil.which(r)), None)
        if runtime is None:
            raise ValueError(f"{app[0]} needs apptainer, which was not found")
        return [runtime, "run", "-e", *app]
    return app


def _subcommand(app: list[str]) -> int | None:
    """Where ``run`` or ``exec`` is, None when the app isn't a container."""
    if Path(app[0]).name not in RUNTIMES:
        return None
    return next((i for i, a in enumerate(app) if i and a in ("run", "exec")), None)


def is_container(app: list[str]) -> bool:
    return _subcommand(app) is not None


def app_name(app: list[str]) -> str:
    return re.sub(r"\.(sif|simg)$", "", Path(app[-1]).name)


def _existing(path: str) -> str:
    """The path, or its closest parent that exists (an output not made yet)."""
    while not os.path.exists(path):
        path = os.path.dirname(path)
    return path


def _bindable(path: str) -> bool:
    parts = Path(path).parts
    return len(parts) > 1 and parts[1] not in SYSTEM


def arg_paths(args: list[str]) -> list[str]:
    """Absolute paths given as arguments (``/x``, ``--opt=/x``, ``name=/x``), up
    to the first ``{wildcard}``."""
    out = []
    for a in args:
        v = a if a.startswith("/") else a.partition("=")[2]
        if v.startswith("/"):
            if "{" in v:
                v = os.path.dirname(v.split("{", 1)[0] + "x")
            out.append(v)
    return out


def bind(app: list[str], folders: list, args: list[str] | None = None) -> list[str]:
    """The app's command with ``--bind`` for ``folders`` and the paths in
    ``args``. Not changed when the app isn't a container."""
    i = _subcommand(app)
    if i is None:
        return list(app)
    given = [str(f) for f in folders]
    binds: list[str] = []
    for path in [*given, *map(_existing, arg_paths(args or []))]:
        if not os.path.exists(path) or path not in given:
            path = _existing(path)
            if not _bindable(path):
                continue
        real = os.path.realpath(path)
        # through a symlink: the real folder, and the path as it was given
        for spec in [real] if real == path else [real, f"{real}:{path}"]:
            if spec not in binds:
                binds.append(spec)
    return [*app[: i + 1], *(x for b in binds for x in ("--bind", b)), *app[i + 1 :]]


def bad_path(app: list[str], paths: list[str]) -> str | None:
    """A path that ``--bind`` can't take (it splits on ``:`` and ``,``)."""
    if not is_container(app):
        return None
    return next((p for p in paths if ":" in p or "," in p), None)


def set_env(app: list[str], env: dict, values: dict) -> None:
    """Set variables inside the container, with ``-e`` too."""
    prefix = Path(app[0]).name.upper() + "ENV_"
    for k, v in values.items():
        env[prefix + k] = v
