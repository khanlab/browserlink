"""Drive a running helper from the command line (pilots, smoke tests).

    python scripts/drive.py URL TOKEN check INPUT OUTPUT [--dry-run] [-- ARGS]
    python scripts/drive.py URL TOKEN run INPUT OUTPUT [--level L] [-- ARGS]

``run`` queues a run, starts the queue, follows its events (one line each) and
prints the final run record as JSON. URL is e.g. http://127.0.0.1:8765.
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
import urllib.parse


class Helper:
    def __init__(self, url: str, token: str):
        u = urllib.parse.urlsplit(url)
        self.host, self.port = u.hostname, u.port
        self.token = token

    def conn(self, timeout=600):
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def call(self, method: str, path: str, body=None, timeout=600):
        c = self.conn(timeout)
        headers = {"Authorization": f"Bearer {self.token}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        raw = r.read()
        c.close()
        out = json.loads(raw) if raw else None
        if r.status >= 400:
            raise SystemExit(f"{method} {path}: {r.status} {out}")
        return out

    def events(self, rid: str):
        c = self.conn(timeout=None)
        c.request(
            "GET",
            f"/api/runs/{rid}/events",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        r = c.getresponse()
        buf = b""
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                if line.strip():
                    yield json.loads(line)
        c.close()


def short(ev: dict) -> str:
    t = ev.get("type")
    if t == "plan":
        return f"plan: {ev.get('total')} jobs {ev.get('jobs')}"
    if t == "step":
        extra = f" ({ev['seconds']} s)" if ev.get("seconds") is not None else ""
        err = f": {ev['error']}" if ev.get("error") else ""
        return f"step {ev.get('step')} {ev.get('status')}{extra}{err}"
    if t == "progress":
        where = ev.get("step") or "all"
        return f"progress {where} {ev.get('done')}/{ev.get('total')} {ev.get('unit')}"
    if t == "job":
        return f"job {ev.get('jobid')} {ev.get('rule')} {ev.get('status')}"
    if t == "log":
        return f"log {ev.get('level')}: {str(ev.get('message'))[:200]}"
    if t == "state":
        return f"state {ev.get('state')}" + (
            f": {ev['error']}" if ev.get("error") else ""
        )
    if t == "note":
        return f"note: {ev.get('message')}"
    return json.dumps(ev)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("token")
    p.add_argument("what", choices=["check", "run", "version"])
    p.add_argument("input", nargs="?")
    p.add_argument("output", nargs="?")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--level", default=None)
    argv = sys.argv[1:] if argv is None else argv
    extra = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1 :]
    a = p.parse_args(argv)
    h = Helper(a.url, a.token)
    if a.what == "version":
        print(json.dumps(h.call("GET", "/api/version"), indent=1))
        return 0
    body = {"input": a.input, "output": a.output}
    if a.level:
        body["analysis_level"] = a.level
    if extra:
        body["args"] = extra
    if a.what == "check":
        if a.dry_run:
            body["dry_run"] = True
        t0 = time.monotonic()
        res = h.call("POST", "/api/check", body)
        res["seconds"] = round(time.monotonic() - t0, 1)
        print(json.dumps(res, indent=1))
        return 0 if res["ok"] else 1
    run = h.call("POST", "/api/runs", body)
    rid = run["id"]
    print(f"queued {rid}: {' '.join(run['command'])}", flush=True)
    if h.call("GET", "/api/queue")["paused"]:
        h.call("POST", "/api/queue", {"paused": False})
    t0 = time.monotonic()
    for ev in h.events(rid):
        print(f"{time.monotonic() - t0:8.1f}  {short(ev)}", flush=True)
    final = h.call("GET", f"/api/runs/{rid}")
    print(json.dumps(final, indent=1))
    return 0 if final["state"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
