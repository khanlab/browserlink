# Running a snakebids app from the browser

The app needs no changes and no registration. You install the helper once, then
start it with the command you already use to run the app. The page builds its form
from the app's own arguments.

## 1. Install the helper

Install browserlink on its own, not in the app's environment or container
(Python 3.10+; 3.11+ for progress):

```bash
uv tool install "browserlink[snakemake]"     # or: pipx install "browserlink[snakemake]"
```

## 2. Start it with the app's command

`--app` is everything you type before the input folder.

### pixi

From a checkout of the app:

```bash
browserlink serve --adapter snakemake \
    --app "pixi run --manifest-path /path/to/hippunfold/pyproject.toml hippunfold"
```

- `--manifest-path` is the app's `pixi.toml`, or its `pyproject.toml` if it has no
  `pixi.toml`. With it, the helper can be started from any folder.
- For another environment of the project, add `-e NAME` after `pixi run`.
- Run the app once by hand first (`pixi run ... hippunfold --help`), so that pixi
  has installed the environment.

Installed with `pixi global`, the app is a plain command:

```bash
pixi global install --channel https://prefix.dev/conda-forge \
    --channel https://prefix.dev/akhanf/khanlab \
    --channel https://prefix.dev/bioconda hippunfold
browserlink serve --adapter snakemake --app hippunfold
```

### Apptainer

What follows the image depends on how the image was built:

```bash
# the image runs the command it is given: name the app (hippunfold v2)
browserlink serve --adapter snakemake \
    --app "apptainer run -e /path/to/hippunfold_v2.2.0.sif hippunfold"

# the image runs the app itself (hippunfold v1, scattr): only the image
browserlink serve --adapter snakemake --app /path/to/hippunfold_v1.5.2.sif
```

If `apptainer run -e IMAGE.sif --help` prints the app's help, it is the second kind.
An image on its own (`IMAGE.sif`) means `apptainer run -e IMAGE.sif`. `singularity`
works in the same way.

- **Keep `-e`** (`--cleanenv`). Without it, your own settings, such as
  `SNAKEMAKE_PROFILE`, also apply inside the container.
- **Folders are bound for you**: the input and output folders, and existing paths in
  the run's arguments (e.g. `--derivatives /data/fmriprep`).
- **Bind other folders yourself**, such as a model cache or the targets of symlinks
  inside the dataset: add `--bind /data` after `apptainer run`, or set
  `APPTAINER_BINDPATH=/data` before starting the helper.
- **Paths with `:` or `,`** can't be bound, and the check says so.
- For a GPU, add `--nv` after `apptainer run`.

### pip, conda

Give the command, or its full path if it isn't on the `PATH`:
`--app /path/to/env/bin/spimquant`.

## 3. Open the link

Open the link that the helper prints. Your browser asks once to allow access to apps
on this device.

- The helper starts the app with `--help` to read its options. The first time can take
  a minute for a large environment; until then, the page says it is reading them.
- Required options and the participant labels come first, the others are in the app's
  groups. Only what you set is passed to the app, so its defaults still apply.
- *Other arguments* takes anything else on the command line, including Snakemake's
  options (`--keep-going`, `--rerun-incomplete`).
- *Check (dry run)* lists the jobs to run. *Add to queue* queues the run; it starts
  when you press *Start queue*.

## Keep the settings in a file

Put them in `~/.config/browserlink/serve.yaml`
([other places](helper-api.md#config-file)), then start with
`browserlink serve --adapter snakemake`:

```yaml
app: apptainer run -e /path/to/hippunfold_v2.2.0.sif hippunfold
app_args: [--cores, "16"]        # every run gets these; the default is --cores all
```

## Which apps work

| | Form | Runs | Progress by rule |
|---|---|---|---|
| Snakemake 9 or newer | yes | yes | yes |
| Snakemake 8 or older (e.g. hippunfold v1) | yes | yes | no, only the log |

The form needs an app whose `--help` comes from Python's argparse, as it does for
snakebids apps. For other apps the page says why it has no form, and you can type the
arguments.

For apps on a cluster, see [scaling-out.md](scaling-out.md). The same `--app` commands
work there, if the image or the pixi project is on a filesystem that the compute nodes
share.
