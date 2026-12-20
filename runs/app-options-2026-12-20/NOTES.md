# App options and containers, real apps (2026-12-20)

On the workstation, through `browserlink serve` (branch app-options), with
`APPTAINER_BINDPATH` unset, on hippunfold's `test_data/bids_singleT2w`. The output
folder was outside Apptainer's default mounts.

| `--app` | Options read | Form | Snakemake | Dry run | Real run (`--until import_t2`) |
|---|---|---|---|---|---|
| `pixi run --manifest-path …/pyproject.toml hippunfold` | 13 s (warm) | 58 | 9.24.0 | 45 s, 491 jobs | not run |
| `apptainer run -e hippunfold_v2.2.0.sif hippunfold` | 4 s | 55 | 9.24.0 | 10-13 s, 456 jobs | done, progress by rule |
| `hippunfold_v1.5.2.sif` | 2 s | 47 | 7.32.4 | 3 s, 276 jobs | done, log only |

- A cold start through pixi took about 40 s (hippunfold, and SPIMquant with `-e dev`).
- The missing required `--modality` is reported before anything runs.
- The plan for Snakemake 7 comes from the job table it prints.
