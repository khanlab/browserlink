# browserlink

A local helper that lets a web page browse folders, read files and run a tool on your computer.

Try it with a Snakemake or snakebids app:

```bash
pip install "browserlink[snakemake]"
browserlink serve --adapter snakemake --app spimquant
```

and open the link it prints. It goes to the runs page at
<https://www.khanlab.ca/browserlink/runs.html>.

Work in progress; see docs/helper-api.md, and docs/scaling-out.md for helpers on
another machine (ssh tunnel to a Unix socket) and runs on slurm.

## Packages

- `browserlink`: the helper (`browserlink serve`, `browserlink connect`).
- `snakemake-logger-plugin-browserlink` (in plugins/): the Snakemake logger plugin
  the snakemake adapter gives its runs. Install both with
  `pip install "browserlink[snakemake]"`.

## Releasing

Both packages are released together, with the version from a `v<version>` git
tag. Publishing a GitHub release (usually the draft that release-drafter keeps
up to date) builds them and uploads them to PyPI. See [RELEASING.md](RELEASING.md).
