# Pilot: snakebids apps through browserlink (2026-12-18)

Helper: `browserlink serve --adapter snakemake --queue auto --app "<pixi run ...>"`
on the CBS desktop; requests sent with `scripts/drive.py` (the same API the page
uses). Plugin: snakemake-logger-plugin-browserlink, put on the run's
PYTHONPATH by the helper (not installed in the apps' environments).

| App | Command (`--app`) | Snakemake |
|---|---|---|
| hippunfold 2.0.0 | `pixi run --manifest-path hippunfold/pyproject.toml hippunfold` | 9.24.0 (python 3.14) |
| SPIMquant | `pixi run --manifest-path SPIMquant/pyproject.toml -e dev spimquant` | 9.x (python 3.12) |

## Results

- **hippunfold check + dry run** (`test_data/bids_singleT2w`, `--modality T2w`):
  plan of 491 jobs over ~70 rules, 64 s.
- **SPIMquant check + dry run** (`tests/bids_ds`): plan of 127 jobs over 55
  rules, 123 s (`spimquant-check.json`).
- **hippunfold run** `--until n4_t2 --cores 2`: plan 2 jobs; `import_t2` ran and
  ended; `n4_t2` failed (N4 on the dummy test image), reported once as
  `error in rule n4_t2 (job 21)`; run `failed`, fraction 0.5
  (`hippunfold-run-until.txt`).
- **SPIMquant run** `--until get_downsampled_nii --cores 2`: 5 jobs, one at a
  time, ~25 s each; per-rule and overall progress; `done`, fraction 1.0, 4 min
  27 s in total of which ~2 min is Snakemake building the DAG
  (`spimquant-run-until.txt`).

snakebids forwards `--logger browserlink --logger-browserlink-file ...` to
Snakemake in both apps; no per-app code was needed.

## Found and fixed during the pilot

- Dry runs logged every job as started: the plugin now writes only the plan.
- Snakemake logs a failed job twice (again in its summary): one event now.
- `--until`: Snakemake's progress total counts the whole DAG (1/491); the plugin
  now uses the plan's total.
- The run's error was "RuleException:"; now the first failed rule.
- Two helpers starting together raced on copying the plugin: copies are now in
  hash-named folders.

## Gotchas

- Calling an app's `bin/` script directly misses its environment's PATH
  (hippunfold's profile has `use-conda`: "conda: command not found"); use
  `pixi run --manifest-path ...` as the app.
- hippunfold's pixi manifest is `pyproject.toml` (no `pixi.toml`).
- The user's `SNAKEMAKE_PROFILE` applies to runs (wanted); tests unset it.
- `spimquant --version` gives no version (shown as "unknown").
- The start-up banner prints work_root/clean_work lines that mean nothing for
  the snakemake adapter (to tidy).
