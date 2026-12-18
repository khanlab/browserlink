"""``browserlink serve --adapter NAME``: start a helper for an installed adapter.

Adapters are found through the ``browserlink.adapters`` entry point group (a
tool's package registers ``name = "package.module:AdapterClass"``). Tools can
also offer their own ``<tool> serve`` command: :func:`add_serve_arguments` and
:func:`serve_overrides` give it the same flags.
"""

from __future__ import annotations

import argparse
import logging
import sys
from importlib import metadata

from . import __version__

ENTRY_POINTS = "browserlink.adapters"

OVERRIDE_KEYS = (
    "port",
    "allow_origins",
    "roots",
    "max_runs",
    "site_url",
    "open_browser",
    "work_root",
    "clean_work",
    "queue",
    "socket",
    "state_dir",
    "executor",
)


def add_serve_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--port",
        type=int,
        help="first port to try (default 8765; the next free one up to +10 is used)",
    )
    p.add_argument(
        "--allow-origin",
        dest="allow_origins",
        action="append",
        metavar="URL",
        help="also allow this site, e.g. https://example.org (repeatable)",
    )
    p.add_argument(
        "--root",
        dest="roots",
        action="append",
        metavar="DIR",
        help="only give access to these folders (repeatable; default: all files "
        "you can read)",
    )
    p.add_argument("--max-runs", type=int, help="runs at the same time (default 1)")
    p.add_argument(
        "--work-root",
        metavar="DIR",
        help="runs' work folders go here (<DIR>/<output name>_work), e.g. a fast "
        "local disk when the output is on a network drive",
    )
    p.add_argument(
        "--keep-work",
        dest="clean_work",
        action="store_const",
        const=False,
        help="keep the intermediate files of runs by default",
    )
    p.add_argument(
        "--queue",
        choices=["manual", "auto"],
        help="manual (default): queued runs wait until the queue is started from "
        "the site; auto: runs start as soon as they are queued",
    )
    p.add_argument(
        "--socket",
        nargs="?",
        const="auto",
        metavar="PATH",
        help="serve on a Unix socket only you can open instead of a port (default "
        "path: $XDG_RUNTIME_DIR/browserlink/<app>.sock); reach it from another "
        "computer with 'browserlink connect HOST'",
    )
    p.add_argument(
        "--executor",
        choices=["local", "slurm"],
        help="local (default): runs are processes here; slurm: each run is a "
        "batch job (sbatch options from slurm: in serve.yaml)",
    )
    p.add_argument(
        "--state-dir",
        metavar="DIR",
        help="run records and events go here; for --executor slurm it must be on "
        "a filesystem the compute nodes share",
    )
    p.add_argument("--site-url", help="page the printed link opens")
    p.add_argument("--config", metavar="FILE", help="settings file (serve.yaml)")
    p.add_argument(
        "--open",
        dest="open_browser",
        action="store_const",
        const=True,
        help="open the link in the default browser",
    )
    p.add_argument(
        "--print-config",
        action="store_true",
        help="print the resolved settings and where they came from, then exit",
    )
    p.add_argument("-v", "--verbose", action="store_true")


def serve_overrides(args: argparse.Namespace) -> dict:
    return {
        k: getattr(args, k) for k in OVERRIDE_KEYS if getattr(args, k, None) is not None
    }


def adapters() -> dict[str, metadata.EntryPoint]:
    return {ep.name: ep for ep in metadata.entry_points(group=ENTRY_POINTS)}


def load_adapter(name: str):
    """An installed adapter by name, or ``module:Class`` (e.g. for development)."""
    if ":" in name:
        import importlib

        mod, _, attr = name.partition(":")
        return getattr(importlib.import_module(mod), attr)
    eps = adapters()
    if name not in eps:
        known = ", ".join(sorted(eps)) or "none installed"
        raise SystemExit(f"browserlink: no adapter {name!r} (known: {known})")
    return eps[name].load()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="browserlink",
        description="A local helper that lets a web page run a tool on this computer.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser(
        "serve",
        help="start the helper on 127.0.0.1",
        description="Start a helper on 127.0.0.1 that a web page can use to browse "
        "folders, read files and run a tool on this computer. Prints a link with a "
        "new token; every request needs that token.",
    )
    p.add_argument("--adapter", required=True, help="the tool to run (see 'adapters')")
    add_serve_arguments(p)
    sub.add_parser("adapters", help="list the installed adapters")
    c = sub.add_parser(
        "connect",
        help="tunnel to a helper on another computer (served with --socket)",
        description="Find the helper serving on a Unix socket on HOST (over ssh), "
        "forward a local port to it and print the site link for that port.",
    )
    c.add_argument("host", help="ssh host (as in your ~/.ssh/config)")
    c.add_argument("--name", help="the helper to connect to, when HOST runs several")
    c.add_argument("--port", type=int, default=8765, help="first local port to try")
    c.add_argument("--site-url", help="page the link opens (default: the helper's)")
    c.add_argument(
        "--ssh-opt",
        action="append",
        metavar="OPT",
        help="extra ssh option (repeatable)",
    )
    c.add_argument("--open", dest="open_browser", action="store_true")
    args, rest = parser.parse_known_args(argv)

    if args.command == "connect":
        if rest:
            parser.error(f"unrecognized arguments: {' '.join(rest)}")
        from . import connect

        return connect.main(args)

    if args.command == "adapters":
        for name, ep in sorted(adapters().items()):
            print(f"{name}\t{ep.value}")
        return 0

    cls = load_adapter(args.adapter)
    adapter_args = {}
    if rest:
        ap = argparse.ArgumentParser(prog=f"browserlink serve --adapter {args.adapter}")
        if hasattr(cls, "add_arguments"):
            cls.add_arguments(ap)
        adapter_args = vars(ap.parse_args(rest))
    adapter = cls()
    overrides = serve_overrides(args)
    if hasattr(adapter, "overrides_from_args"):
        overrides.update(adapter.overrides_from_args(adapter_args))
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    from . import run

    return run(adapter, args.config, overrides, print_config=args.print_config)


if __name__ == "__main__":
    sys.exit(main())
