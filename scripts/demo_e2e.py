"""End to end: the demo page (demo/runs.html) + a helper running the fake
snakebids app (tests/fake_snakebids_app.py), in headless Chromium.

    python scripts/demo_e2e.py [--work DIR]

Needs Node with Playwright (NODE_PATH to a node_modules holding playwright, or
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
    helper = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env
    )
    link = None
    lines = []
    for line in helper.stdout:
        lines.append(line)
        m = re.search(r"(http://localhost:\d+/runs\.html#\S+)", line)
        if m:
            link = m.group(1)
            break
    if link is None:
        helper.kill()
        print("".join(lines))
        return 1
    threading.Thread(target=lambda: [None for _ in helper.stdout], daemon=True).start()
    try:
        r = subprocess.run(
            ["node", str(ROOT / "demo" / "e2e.mjs"), link, str(bids),
             str(work / "out"), str(work / "shots")],
            env=env,
        )  # fmt: skip
        return r.returncode
    finally:
        helper.terminate()
        helper.wait(30)
        site.shutdown()
        print(f"work folder: {work}")


if __name__ == "__main__":
    sys.exit(main())
