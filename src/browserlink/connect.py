"""Reach a helper on another machine (a login node, a workstation) over ssh.

The remote helper serves on a Unix socket only its user can open
(``browserlink serve ... --socket``) and writes a connection file next to it:
``<state>/browserlink/helpers/<name>.json`` with the socket path and the
session's token (0600). ``browserlink connect HOST`` reads that file over ssh,
forwards a local port to the socket (``ssh -L PORT:SOCKET``) and prints the
site link for the local port. Nothing listens on a TCP port on the remote
machine, so other users of a shared login node can't reach the helper.
"""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

#: where connection files are, as a shell expression on the remote side
REMOTE_HELPERS = '"${XDG_STATE_HOME:-$HOME/.local/state}"/browserlink/helpers'


def helpers_dir() -> Path:
    """``${XDG_STATE_HOME:-~/.local/state}/browserlink/helpers`` on every
    system (also macOS), so `connect` finds it without knowing the remote OS."""
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "browserlink" / "helpers"


def default_socket(name: str) -> str:
    """``$XDG_RUNTIME_DIR/browserlink/<name>.sock`` (a short, per-user, local
    path: socket paths are limited to ~100 characters), else the helpers folder."""
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run and os.path.isdir(run) and os.access(run, os.W_OK):
        base = Path(run) / "browserlink"
    else:
        base = helpers_dir()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return str(base / f"{name}.sock")


def write_connection(name: str, info: dict) -> Path:
    d = helpers_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = d / f"{name}.json"
    tmp = path.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f, indent=1)
    os.replace(tmp, path)
    return path


def remove_connection(path: Path, token: str) -> None:
    """Remove the file if it is still ours (another helper may have replaced it)."""
    try:
        if json.loads(path.read_text()).get("token") == token:
            path.unlink()
    except (OSError, ValueError):
        pass


# ---- the local side ---------------------------------------------------------------


def _ssh(host: str, opts: list[str]) -> list[str]:
    return ["ssh", *opts, host]


def remote_helpers(host: str, ssh_opts: list[str]) -> list[dict]:
    """The connection files on ``host`` (those whose helper still runs)."""
    script = (
        f"for f in {REMOTE_HELPERS}/*.json; do "
        '[ -f "$f" ] || continue; '
        'pid=$(sed -n \'s/.*"pid": *\\([0-9]*\\).*/\\1/p\' "$f"); '
        'if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then cat "$f"; echo; '
        "echo ---browserlink---; fi; done"
    )
    p = subprocess.run(
        [*_ssh(host, ["-o", "BatchMode=yes", *ssh_opts]), script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if p.returncode != 0:
        raise SystemExit(f"browserlink connect: ssh {host}: {p.stderr.strip()}")
    out = []
    for chunk in p.stdout.split("---browserlink---"):
        chunk = chunk.strip()
        if chunk:
            try:
                out.append(json.loads(chunk))
            except ValueError:
                pass
    return out


def free_port(first: int, tries: int = 20) -> int:
    for port in range(first, first + tries):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    last = first + tries - 1
    raise SystemExit(f"browserlink connect: no free local port in {first}-{last}")


def wait_port(port: int, proc: subprocess.Popen, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        with socket.socket() as s:
            s.settimeout(1.0)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.2)
    return False


def main(args) -> int:
    from . import helper_link

    ssh_opts = list(args.ssh_opt or [])
    helpers = remote_helpers(args.host, ssh_opts)
    if args.name:
        helpers = [h for h in helpers if h.get("name") == args.name]
    if not helpers:
        sys.stderr.write(
            f"browserlink connect: no running helper with a socket on {args.host}"
            + (f" named {args.name!r}" if args.name else "")
            + ".\nStart one there, e.g.\n"
            f"  ssh {args.host}\n"
            "  browserlink serve --adapter snakemake --app spimquant --socket\n"
        )
        return 1
    if len(helpers) > 1:
        names = ", ".join(h.get("name", "?") for h in helpers)
        sys.stderr.write(
            f"browserlink connect: several helpers on {args.host} ({names}); "
            "pick one with --name\n"
        )
        return 1
    h = helpers[0]
    port = free_port(args.port)
    cmd = _ssh(
        args.host,
        [
            "-N",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "ServerAliveInterval=30",
            "-L",
            f"127.0.0.1:{port}:{h['socket']}",
            *ssh_opts,
        ],
    )
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
    if not wait_port(port, proc):
        proc.terminate()
        sys.stderr.write(
            f"browserlink connect: the tunnel didn't open ({shlex.join(cmd)})\n"
        )
        return 1
    link = helper_link(args.site_url or h["site_url"], port, h["token"])
    sys.stdout.write(
        f"Connected to {h.get('name')} on {args.host} "
        f"(helper pid {h.get('pid')}, {h.get('executor', 'local')} runs)\n"
        f"  tunnel: 127.0.0.1:{port} -> {args.host}:{h['socket']}\n\n"
        f"Open this link (it holds the helper's token; don't share it):\n  {link}\n\n"
        "Stop the tunnel with Ctrl+C (the helper keeps running).\n"
    )
    sys.stdout.flush()
    if args.open_browser:
        import webbrowser

        webbrowser.open(link)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0
