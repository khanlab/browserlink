# Slurm executor + Unix socket + connect: real test, 2026-12-18

Helper on the rri-cbs-slurm login node, started with start-helper.sh:

    browserlink serve --adapter snakemake --config serve.yaml --socket

- serve.yaml: executor slurm (hx, 15 min, 2G, 2 cpus), state_dir on /nfs, queue auto.
- The app is tests/fake_snakebids_app.py, run through bin/fakeapp. It has 2 subjects
  and a summary; FAKE_APP_SLEEP sets how long each job sleeps.

On the desktop, `browserlink connect rri-cbs-slurm` read the connection file over
ssh and opened `127.0.0.1:8765 -> /run/user/<uid>/browserlink/fakeapp.sock`. Runs
were driven through the tunnel (scripts/drive.py, plain HTTP calls).

| run | test | slurm job | result |
|---|---|---|---|
| r-20261218-090556-a3d4 | full run, sleep 20 s | 363655 (h4) | done; 46 s from request to done, 30 s in slurm |
| r-20261218-090712-b273 | sleep 120 s; helper killed (SIGTERM) 20 s in, restarted | 363656 (h4) | the job kept running; the new helper said "1 still running" and followed it to done |
| r-20261218-090928-c15c | cancel through the API 25 s in | 363657 | cancelled about 20 s after the request; sacct FAILED 1:0 (Snakemake exits 1 on TERM) |

Checks:
- A clean shutdown removes the socket and the connection file.
- No jobs were left in squeue afterwards.
- The token in helper.log is redacted.

Notes:
- Cancel latency was the poll interval (15 s) plus Snakemake's shutdown. Fixed
  afterwards: the executor polls every second for 10 s after scancel.
- The desktop .venv (/usr/bin/python3.12) also works on the login node, which has
  the same Python 3.12.3.

## Demo page with two helpers (2d)

`scripts/demo_e2e.py` (headless Chromium) runs two helpers:
- helper 1 on a port;
- helper 2 on a Unix socket, reached with `browserlink connect` through the fake ssh
  in tests/fakebin.

All checks pass:
- both pills are shown;
- a run on helper 2 is chosen with "Run on" and finishes as done;
- the runs of both helpers are merged in the list;
- forgetting a helper (×) drops its runs.

The screenshot is demo-two-helpers.png.

Opening a second helper's link in the same tab only changes the hash, so the page
listens for `hashchange` (found by the e2e).
