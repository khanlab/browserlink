# browserlink

A local helper that lets a web page browse folders, read files and run a tool on your computer.

Work in progress; see docs/helper-api.md, and docs/scaling-out.md for helpers on
another machine (ssh tunnel to a Unix socket) and runs on slurm.

## Packages

- `browserlink`: the helper (`browserlink serve`, `browserlink connect`).
- `snakemake-logger-plugin-browserlink` (in plugins/): the Snakemake logger plugin
  the snakemake adapter gives its runs. Install both with
  `pip install "browserlink[snakemake]"`.

## Releasing

Both packages are released together with the same version:

1. Set the version in `src/browserlink/__init__.py` and
   `plugins/snakemake-logger-plugin-browserlink/pyproject.toml`.
   `python scripts/check_versions.py` checks they match.
2. Merge that change, then tag it: `git tag vX.Y.Z && git push origin vX.Y.Z`.

The release workflow then runs the tests and builds both packages. It publishes
them to PyPI with trusted publishing and makes a GitHub release. Each package
has its own GitHub environment, because PyPI allows only one pending publisher
per repository, workflow and environment:

| PyPI project | workflow | environment |
|---|---|---|
| `browserlink` | `release.yml` | `pypi` |
| `snakemake-logger-plugin-browserlink` | `release.yml` | `pypi-plugin` |
