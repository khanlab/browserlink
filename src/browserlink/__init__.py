"""browserlink: a local helper that lets a web page run a tool on your computer.

The page (a static site) talks to ``<tool> serve`` on 127.0.0.1: folder browsing,
file reads, runs with a queue, progress events, cancel, QC, and updates. What a
run is comes from an adapter (adapter.py). See docs/helper-api.md for the API
and its security model.
"""

from __future__ import annotations

try:  # written by hatch-vcs from the git tags at install or build time
    from ._version import __version__
except ImportError:  # pragma: no cover - a source tree that was never installed
    from importlib.metadata import PackageNotFoundError, version

    try:
        __version__ = version("browserlink")
    except PackageNotFoundError:
        __version__ = "0.0.0"

import signal
import sys
import threading
import urllib.parse

from . import config
from .config import state_dir as default_state_dir


def helper_link(site_url: str, port: int, token: str) -> str:
    """The site URL with ``#helper=127.0.0.1:PORT&token=...`` (fragment: never sent)."""
    base = site_url.split("#", 1)[0]
    frag = urllib.parse.urlencode(
        {"helper": f"127.0.0.1:{port}", "token": token}, safe=":"
    )
    return f"{base}#{frag}"


def _queue_text(mode: str) -> str:
    if mode == "manual":
        return "runs wait until you start the queue on the site"
    return "runs start as soon as they are queued"


def run(
    adapter,
    config_file=None,
    overrides: dict | None = None,
    print_config: bool = False,
    token: str | None = None,
    load=None,
    dump=None,
    make_server=None,
) -> int:
    """Start the helper for ``adapter`` and serve until Ctrl+C / SIGTERM.

    ``load(config_file, overrides)``, ``dump(cfg, sources)`` and
    ``make_server(cfg, token)`` default to the core ones for this adapter (a tool
    can pass its own, e.g. to keep its own config and state folders)."""
    name = adapter.serve_command
    if load is None:

        def load(f, o):
            return config.load(f, o, adapter=adapter)

    if dump is None:
        app = adapter.app_dir

        def dump(c, s):
            files = config.system_config_files(app) + config.user_config_files(app)
            return config.dump(c, s, files, adapter.name)

    if make_server is None:
        from .server import make_server as core_make_server

        def make_server(c, t):
            state = c.get("state_dir") or default_state_dir(adapter.app_dir)
            return core_make_server(c, adapter, state, t)

    try:
        cfg, sources = load(config_file, overrides)
    except (OSError, ValueError) as e:
        sys.stderr.write(f"{name}: {e}\n")
        return 2
    if print_config:
        sys.stdout.write(dump(cfg, sources))
        return 0
    try:
        adapter.configure(cfg)
    except ValueError as e:
        sys.stderr.write(f"{name}: {e}\n")
        return 2
    if cfg.get("socket") == "auto":
        from .connect import default_socket

        cfg["socket"] = default_socket(adapter.name)

    try:
        srv = make_server(cfg, token)
    except OSError as e:
        sys.stderr.write(f"{name}: {e}\n")
        return 1
    adapter.warm_up()
    roots = cfg["roots"]
    counts = srv.runs.load()
    conn_file = None
    if srv.socket_path:
        import os
        import socket as socket_mod

        from . import connect

        conn_file = connect.write_connection(
            adapter.name,
            {
                "name": adapter.name,
                "socket": srv.socket_path,
                "token": srv.token,
                "site_url": cfg["site_url"],
                "pid": os.getpid(),
                "host": socket_mod.gethostname(),
                "executor": srv.runs.executor.name,
                "helper_version": __version__,
            },
        )
        where = (
            f"listening on {srv.socket_path} (a Unix socket only you can open)\n"
            f"Connection details in {conn_file}\n"
        )
        link_text = (
            "From your computer, run\n"
            f"  browserlink connect {socket_mod.gethostname()}\n"
            "to open a tunnel and get the link. Or tunnel by hand:\n"
            f"  ssh -N -L 8765:{srv.socket_path} {socket_mod.gethostname()}\n"
            "and open (it holds this session's token; don't share it):\n"
            f"  {helper_link(cfg['site_url'], 8765, srv.token)}\n"
        )
    else:
        link = helper_link(cfg["site_url"], srv.port, srv.token)
        where = f"listening on http://127.0.0.1:{srv.port} (only this computer)\n"
        link_text = (
            "Open this link to connect (it holds this session's token; "
            f"don't share it):\n  {link}\n"
        )
    sys.stdout.write(
        f"{name}: {where}"
        f"Files: {'only under ' + ', '.join(roots) if roots else 'all you can read'}\n"
        f"Allowed sites: {', '.join(cfg['allow_origins'])}\n"
        f"Runs: {cfg['max_runs']} at a time ({srv.runs.executor.name}); "
        f"records in {srv.runs.dir}\n"
        f"  queue: {_queue_text(cfg['queue'])}\n"
        + "".join(f"  {line}\n" for line in adapter.banner_lines(cfg))
    )
    if any(counts.values()):
        sys.stdout.write(
            f"  from before: {counts['queued']} queued again, "
            f"{counts['followed']} still running, "
            f"{counts['interrupted']} interrupted\n"
        )
    sys.stdout.write(f"\n{link_text}\nStop with Ctrl+C.\n")
    sys.stdout.flush()
    if cfg["open_browser"] and not srv.socket_path:
        import webbrowser

        webbrowser.open(link)
    try:
        return serve_until_stopped(srv)
    finally:
        if conn_file is not None:
            from .connect import remove_connection

            remove_connection(conn_file, srv.token)


def _ask_stop(n: int) -> bool:
    """Ctrl+C with active runs: ask in a terminal (a second Ctrl+C = yes)."""
    if not (sys.stdin and sys.stdin.isatty()):
        return True
    try:
        answer = input(
            f"\n{n} run{'s are' if n > 1 else ' is'} active. Stop "
            f"{'them' if n > 1 else 'it'} and quit? [y/N] "
        )
    except (KeyboardInterrupt, EOFError):
        sys.stdout.write("\n")
        return True
    return answer.strip().lower() in ("y", "yes")


def serve_until_stopped(srv) -> int:
    """Serve in a thread; the main thread waits for Ctrl+C or SIGTERM."""
    thread = threading.Thread(
        target=srv.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True
    )
    thread.start()
    terminated = srv.quit  # SIGTERM, or the helper updated itself

    def on_term(signum, frame):
        terminated.set()

    try:
        signal.signal(signal.SIGTERM, on_term)
    except (ValueError, OSError):  # not the main thread
        pass
    try:
        while True:
            try:
                while not terminated.wait(0.5):
                    pass
                break  # SIGTERM: stop without asking
            except KeyboardInterrupt:
                n = len(srv.runs.active())
                if n == 0 or _ask_stop(n):
                    break
                sys.stdout.write(f"{srv.adapter.serve_command}: still running\n")
                sys.stdout.flush()
        n = len(srv.runs.active())
        if n:
            sys.stdout.write(f"{srv.adapter.serve_command}: stopping {n} run(s)...\n")
            sys.stdout.flush()
        srv.runs.shutdown()
        msg = srv.selfupdate.exit_message
        sys.stdout.write((msg or f"{srv.adapter.serve_command}: stopped") + "\n")
    finally:
        srv.stopping.set()
        srv.shutdown()
        srv.server_close()
    return 0
