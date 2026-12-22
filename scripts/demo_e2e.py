"""End to end: the demo page (demo/runs.html) + two helpers running the fake
snakebids app (tests/fake_snakebids_app.py), in headless Chromium. The second
helper serves on a Unix socket and is reached with `browserlink connect`
through a fake ssh (tests/fakebin/ssh), as a helper on a cluster would be.

    python scripts/demo_e2e.py [--work DIR]

The client must be built into the page first: `npm ci && npm run demo` in
packages/client. Needs Node with Playwright (NODE_PATH to a node_modules holding playwright, or
installed here) and Chromium (CHROMIUM_PATH, or Playwright's own).
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--work", type=Path)
    a = p.parse_args()
    if not (ROOT / "demo" / "browserlink" / "index.js").exists():
        sys.exit("demo/browserlink is missing: run `npm ci && npm run demo` in packages/client")
    work = a.work or Path(tempfile.mkdtemp(prefix="browserlink-demo-"))
    work.mkdir(parents=True, exist_ok=True)
    bids = work / "bids"
    for s in ("sub-01", "sub-02", "sub-03"):
        (bids / s / "anat").mkdir(parents=True, exist_ok=True)
    (bids / "dataset_description.json").write_text('{"Name": "demo"}')
    (work / "shots").mkdir(exist_ok=True)

    site_port = free_port()
    handler = functools.partial(Quiet, directory=str(ROOT / "demo"))
    site = http.server.ThreadingHTTPServer(("127.0.0.1", site_port), handler)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    origin = f"http://localhost:{site_port}"

    env = dict(os.environ, XDG_STATE_HOME=str(work / "state"))
    env.pop("SNAKEMAKE_PROFILE", None)
    app = f"{sys.executable} {ROOT / 'tests' / 'fake_snakebids_app.py'}"
    cmd = [
        sys.executable, "-m", "browserlink.cli", "serve", "--adapter", "snakemake",
        "--port", str(free_port()), "--queue", "manual", "--allow-origin", origin,
        "--site-url", f"{origin}/runs.html", "--app", app, "--app-arg=--cores",
        "--app-arg=1",
    ]  # fmt: skip
    procs = []
    try:
        helper, link = start(cmd, env, procs)
        # helper 2: a Unix socket, its connection file under home2 (the "remote" home)
        home2 = work / "home2"
        sock = Path(tempfile.mkdtemp(prefix="bl-", dir="/tmp")) / "h2.sock"
        env2 = dict(env, XDG_STATE_HOME=str(home2 / ".local" / "state"))
        i = cmd.index("--port")
        cmd2 = cmd[:i] + ["--socket", str(sock), "--state-dir", str(work / "s2")]
        cmd2 += cmd[i + 2 :]
        start(cmd2, env2, procs, pattern=r"listening on")
        env3 = dict(
            env,
            PATH=f"{ROOT / 'tests' / 'fakebin'}{os.pathsep}{env['PATH']}",
            FAKE_SSH_HOME=str(home2),
            # the "remote" shell's environment, as helper 2 has it
            XDG_STATE_HOME=env2["XDG_STATE_HOME"],
            FAKE_PYTHON=sys.executable,
        )
        tunnel = [sys.executable, "-m", "browserlink.cli", "connect", "cluster",
                  "--port", str(free_port())]  # fmt: skip
        _, link2 = start(tunnel, env3, procs)
        r = subprocess.run(
            ["node", str(ROOT / "demo" / "e2e.mjs"), link, str(bids),
             str(work / "out"), str(work / "shots"), link2],
            env=env,
        )  # fmt: skip
        return r.returncode
    finally:
        for proc in reversed(procs):
            proc.terminate()
            proc.wait(30)
        site.shutdown()
        print(f"work folder: {work}")


def start(cmd, env, procs, pattern=r"(http://localhost:\d+/runs\.html#\S+)"):
    """Start cmd; wait for a line matching pattern; return (proc, group 1 or line)."""
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env
    )
    procs.append(proc)
    lines = []
    for line in proc.stdout:
        lines.append(line)
        m = re.search(pattern, line)
        if m:
            threading.Thread(
                target=lambda: [None for _ in proc.stdout], daemon=True
            ).start()
            return proc, (m.group(1) if m.groups() else line)
    raise SystemExit("".join(lines) + f"\n{cmd[3]}: no line matching {pattern}")


if __name__ == "__main__":
    sys.exit(main())
