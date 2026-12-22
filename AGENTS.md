# Notes for coding agents

## Layout

- `src/browserlink/`: the helper. Its generic core is in `server.py`,
  `runs.py`, `config.py`, `paths.py`, `events.py`, `procs.py`, `selfupdate.py`
  and `sysinfo.py`. `adapter.py` is the base for tool-specific parts.
  `executors.py` has the local and slurm executors. `connect.py` has `--socket`
  and `browserlink connect`. Adapters live in `adapters/`, including
  `snakemake.py`.
- `plugins/snakemake-logger-plugin-browserlink/`: its own PyPI package (Snakemake
  finds logger plugins by package name). It is released together with
  browserlink.
- `packages/client/`: the TypeScript client for web pages, npm `browserlink`. It is
  released together with browserlink. `src/` has no DOM code outside `src/ui/`, and
  the package has no runtime dependencies. mind-spim-qc uses it too.
- `demo/`: a static page of plain ES modules on that client. `npm run demo` in
  `packages/client` builds the client into `demo/browserlink/` (not in git).
  `scripts/demo_e2e.py` drives the page in headless Chromium.
- `docs/helper-api.md` documents the API and must change along with it, as must
  the types in `packages/client/src/helper.ts`.
- `docs/scaling-out.md` covers sockets, `connect` and slurm.
- `runs/`: notes from real tests (pilots, slurm). Don't commit outputs or state
  folders.

## Checks

```
ruff check . && ruff format --check .
pytest -q                                          # core; SNAKEMAKE_PROFILE unset
pytest -q plugins/snakemake-logger-plugin-browserlink/tests
(cd packages/client && npm ci && npm run typecheck && npm test && npm run demo)
python scripts/demo_e2e.py                         # needs Node + Playwright, and `npm run demo`
```

- Test helpers in `tests/fakebin/` (fake sbatch/squeue/sacct/scancel and ssh)
  must stay executable in git (`git update-index --chmod=+x`).
- CI runs on Linux and Windows, and on macOS weekly and in manual runs
  (`gh workflow run test.yml --ref BRANCH`): do one for changes to sockets, paths
  or processes. Socket, slurm and ssh tests are
  POSIX-only.

## Pull requests

- One issue per change. A PR body says `Closes #N`.
- Label every PR for the release notes: `enhancement`, `bug`, `maintenance`,
  `test`, `documentation`, or `breaking`. `skip_changelog` leaves it out.
- Ask before opening a PR. Open it as a draft.

## Releases

Releases are made by publishing a GitHub release, never by pushing a tag or
editing a version. See [RELEASING.md](RELEASING.md).

- The version comes from git tags `v<version>` (hatch-vcs), for all packages.
  Don't add a version number to the source or to `pyproject.toml`, and leave
  `packages/client/package.json` at `0.0.0`.
- release-drafter (`.github/workflows/release_draft.yml`) keeps a draft release
  up to date after every push to `main`. The PR labels pick the next version:
  `enhancement`/`breaking` bump the minor version, anything else the patch.
- A person edits and publishes the draft. That starts
  `.github/workflows/release.yml`, which tests the tag, builds both packages,
  checks the version, attaches the files, and uploads to PyPI by trusted
  publishing. The plugin uploads first, from environment `pypi-plugin`; then
  browserlink, from `pypi`. The client goes to npm from environment `npm`.
- Agents don't publish releases or push `v*` tags unless asked to. If asked,
  publish the existing draft (`gh release edit <tag> --draft=false`) rather than
  creating a tag.
- PyPI and npm never accept the same version twice. If an upload fails, fix the cause
  and re-run the failed jobs; don't delete and recreate the release.
