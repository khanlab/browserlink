# Data or compute on another machine

The helper always runs as you, on the machine that has the data. The page in your
browser reaches it over an ssh tunnel, and runs can go to slurm.

## A helper on a login node, runs on slurm

On the cluster's login node:

```bash
browserlink serve --adapter snakemake --app spimquant \
    --socket --executor slurm --state-dir ~/akhan488/browserlink-state
```

- `--socket` serves on a Unix socket only you can open, at
  `$XDG_RUNTIME_DIR/browserlink/<app>.sock`. Nothing listens on a TCP port, so other
  users of the login node can't reach the helper. The token is still required.
  The socket path and the token go in a connection file,
  `~/.local/state/browserlink/helpers/<app>.json` (mode 0600).
- `--executor slurm` makes each run a batch job (`sbatch`). The run's state comes
  from `squeue`/`sacct`, and cancel is `scancel`.
  - Jobs keep running when the helper stops. The next helper follows them again.
  - Set the sbatch options in serve.yaml:

    ```yaml
    executor: slurm
    slurm:
      partition: hx
      time: "24:00:00"
      mem: 64G
      cpus_per_task: 32
      extra: ["--tmp=500G"]
    ```

- `--state-dir` must be on a filesystem the compute nodes share, because the run
  records, events and logs are written there by the job.

For a Snakemake app, you can instead keep the runs local to the login node
(`--executor local`) and pass the app's own slurm executor (`--app-arg=--executor
--app-arg=slurm`). The Snakemake head then runs on the login node and the rules run
as jobs.

## Connecting from your computer

```bash
browserlink connect rri-cbs-slurm
```

This reads the connection file over ssh and forwards a free local port (8765 and up)
to the socket with `ssh -N -L`. It then prints the site link for that port. Ctrl+C
stops the tunnel; the helper keeps running.

To tunnel by hand:

```bash
ssh -N -L 8765:/run/user/<uid>/browserlink/<app>.sock rri-cbs-slurm
```

Then open the link the helper printed.
