"""A stand-in for a tool run by the helper in the tests (see fake_adapter.py).

Accepts `run INPUT OUTPUT ... --events FILE`, writes a few events like
a real tool would, and sleeps FAKE_TOOL_SLEEP seconds in the middle (so a test
can cancel it). FAKE_TOOL_EXIT sets the exit code (non-zero: a failed
state event first, unless FAKE_TOOL_SILENT=1). FAKE_TOOL_PIDFILE: write
the pid of a child process (to check that cancel stops the whole tree).
"""

import datetime
import json
import os
import subprocess
import sys
import time


def main(argv):
    events = argv[argv.index("--events") + 1]

    def emit(type, **f):
        t = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
        with open(events, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": t, "type": type, **f}) + "\n")

    print("fake tool", " ".join(argv), flush=True)
    sleep = float(os.environ.get("FAKE_TOOL_SLEEP", "0"))
    code = int(os.environ.get("FAKE_TOOL_EXIT", "0"))
    pidfile = os.environ.get("FAKE_TOOL_PIDFILE")
    if pidfile:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        with open(pidfile, "w") as fh:
            fh.write(str(child.pid))
    emit("step", step="import", status="start")
    for i in range(1, 5):
        emit("progress", step="import", done=i, total=4, unit="tile slabs")
    emit("step", step="import", status="end", seconds=0.1)
    emit("step", step="fuse", status="start")
    emit("progress", step="fuse", done=1, total=2, unit="blocks")
    end = time.monotonic() + sleep
    while time.monotonic() < end:
        time.sleep(0.05)
    if code:
        if os.environ.get("FAKE_TOOL_SILENT") != "1":
            emit("step", step="fuse", status="failed", seconds=0.1, error="boom")
            emit("state", state="failed", error="RuntimeError: boom")
        print("Traceback: RuntimeError: boom", file=sys.stderr, flush=True)
        return code
    emit("progress", step="fuse", done=2, total=2, unit="blocks")
    emit("step", step="fuse", status="end", seconds=0.2)
    emit("qc", status="pass", n_flags=0, flags=[])
    emit("state", state="done")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
