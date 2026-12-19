"""Stand-ins for sbatch / squeue / sacct / scancel (symlinked by those names).

Jobs run as local background processes; their state lives in $FAKE_SLURM_DIR:
<id>.pid, <id>.exit (written when the job ends), <id>.cancelled.
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

D = Path(os.environ["FAKE_SLURM_DIR"])


def opt(argv, name):
    for a in argv:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie isn't running
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except FileNotFoundError:  # no /proc (macOS)
        st = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
        )
        return st.stdout.strip()[:1] not in ("", "Z")
    except OSError:
        return False


def sbatch(argv):
    if os.environ.get("FAKE_SBATCH_FAIL"):
        print("sbatch: error: invalid partition specified", file=sys.stderr)
        return 1
    D.mkdir(parents=True, exist_ok=True)
    job = str(1000 + len(list(D.glob("*.args"))))
    (D / f"{job}.args").write_text("\n".join(argv))
    script, out, cwd = argv[-1], opt(argv, "--output"), opt(argv, "--chdir")
    wrapper = f'bash "{script}" >> "{out}" 2>&1; echo $? > "{D}/{job}.exit"'
    p = subprocess.Popen(
        ["bash", "-c", wrapper],
        cwd=cwd,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    (D / f"{job}.pid").write_text(str(p.pid))
    print(job)
    return 0


def state(job):
    pidf = D / f"{job}.pid"
    if not pidf.exists():
        return None
    if alive(int(pidf.read_text())):
        return "RUNNING"
    if (D / f"{job}.cancelled").exists():
        return "CANCELLED"
    code = (
        int((D / f"{job}.exit").read_text() or 0) if (D / f"{job}.exit").exists() else 1
    )
    return "COMPLETED" if code == 0 else "FAILED"


def squeue(argv):
    job = argv[argv.index("-j") + 1]
    st = state(job)
    if st == "RUNNING":
        print(st)
    return 0


def sacct(argv):
    job = argv[argv.index("-j") + 1]
    st = state(job)
    if st is None:
        return 0
    fields = argv[argv.index("-o") + 1]
    exitf = D / f"{job}.exit"
    code = exitf.read_text().strip() if exitf.exists() else "0"
    if st == "CANCELLED":
        code = "0"
    print(st if fields == "State" else f"{st}|{code}:0")
    return 0


def scancel(argv):
    job = argv[-1]
    pidf = D / f"{job}.pid"
    if pidf.exists():
        (D / f"{job}.cancelled").write_text("")
        sig = signal.SIGTERM if "--signal=TERM" in argv else signal.SIGKILL
        try:
            os.killpg(int(pidf.read_text()), sig)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    cmds = {"sbatch": sbatch, "squeue": squeue, "sacct": sacct, "scancel": scancel}
    sys.exit(cmds[sys.argv[1]](sys.argv[2:]))
