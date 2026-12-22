# browserlink

A local helper that lets a web page browse folders, read files and run a tool on your computer.

Try it with a Snakemake or snakebids app:

```bash
uv tool install "browserlink[snakemake]"     # or pipx install
browserlink serve --adapter snakemake --app spimquant
```

and open the link it prints. It goes to the runs page at
<https://www.khanlab.ca/browserlink/runs.html>.

The app needs no changes: the page's form is built from the app's own arguments. Apps
that run with pixi or Apptainer work too:

```bash
browserlink serve --adapter snakemake \
    --app "pixi run --manifest-path /path/to/hippunfold/pyproject.toml hippunfold"
browserlink serve --adapter snakemake \
    --app "apptainer run -e /path/to/hippunfold_v2.2.0.sif hippunfold"
```

See [docs/snakebids-apps.md](docs/snakebids-apps.md).

Work in progress; see docs/helper-api.md, and docs/scaling-out.md for helpers on
another machine (ssh tunnel to a Unix socket) and runs on slurm.

## Packages

- `browserlink`: the helper (`browserlink serve`, `browserlink connect`).
- `snakemake-logger-plugin-browserlink` (in plugins/): the Snakemake logger plugin
  the snakemake adapter gives its runs. Install both with
  `pip install "browserlink[snakemake]"`.
- `browserlink` on npm (in [packages/client](packages/client)): the TypeScript client
  for web pages that use a helper. The demo page (demo/) is built on it.

## Releasing

All packages are released together, with the version from a `v<version>` git
tag. Publishing a GitHub release (usually the draft that release-drafter keeps
up to date) builds them and uploads them to PyPI and npm. See [RELEASING.md](RELEASING.md).
