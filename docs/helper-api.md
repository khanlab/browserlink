# browserlink helper API (version 1)

A browserlink helper is a small HTTP server that you run yourself, on the computer
that has the data. A static web page (on GitHub Pages, say) talks to it to:

- browse folders with their real paths;
- read files (byte ranges), so the page's viewers work on files the helper can see;
- check an input before running a tool on it;
- start, queue, follow and cancel runs of the tool, and show their QC;
- update the tool (when the adapter has an updater).

The helper serves no web pages, only this API. Without a helper, a site works as
it would without one: drag-and-drop, commands to copy.

The core (this package) has the server, security, config, folders, files, the
run queue and events. Web pages can use the
TypeScript client in [packages/client](../packages/client) (npm `browserlink`).
An **adapter** has the tool-specific parts: what a check
does, which command a run is, where its QC is, and how the tool updates. An
**executor** runs the command: a local process, or a slurm job. Adapters:

- `snakemake` (in this package): any Snakemake or snakebids app, with progress
  from the logger plugin `snakemake-logger-plugin-browserlink`. See
  [Snakemake adapter](#snakemake-adapter).
- `spimprep` (in SPIMprep): `spimprep serve` for the SPIM QC site. That site's
  version 1 clients depend on `spimprep_version` in `/api/version`, which the
  spimprep adapter keeps.

## Starting and connecting

```
browserlink serve --adapter NAME [adapter options]
                  [--port 8765] [--allow-origin URL ...] [--root DIR ...]
                  [--max-runs 1] [--queue manual|auto] [--work-root DIR] [--keep-work]
                  [--socket [PATH]] [--executor local|slurm] [--state-dir DIR]
                  [--site-url URL] [--config FILE] [--open] [--print-config]
browserlink adapters
browserlink connect HOST [--name NAME] [--port 8765] [--ssh-opt OPT ...]
```

`--adapter` takes an installed adapter's name (the `browserlink.adapters` entry
points; `browserlink adapters` lists them) or `module:Class`. A tool can also
have its own command, as `spimprep serve` does.

- The helper listens on **127.0.0.1 only**, port 8765 by default. If that port
  is taken it uses the next free one, up to 8775, and prints the port it used.
- At every start it makes a new random **token** and prints a link with it:

  ```
  https://example.org/app/runs.html#helper=127.0.0.1:8765&token=Zx3…
  ```

  The token is after `#`, so the browser never sends it to the web server.
  `--open` opens the link in the default browser.
- The page reads `helper` and `token` from the fragment and removes them from the
  address bar. It keeps them in browser storage, then calls `GET /api/version`.
  A page can hold several helpers at once: it stores one `{helper, token}` per
  address, and a new link for the same address replaces the old one. A page
  already open only sees a `hashchange` when another link is opened in it.
- Runs keep going when the browser tab closes. Local runs stop when the helper
  stops (Ctrl+C asks first when runs are active). Slurm runs keep going.
- **One helper per user.** Config, state and runs live in the user's own
  folders. Several people can share a workstation, each with their own helper.
  Tokens keep the helpers apart, since every local user can reach 127.0.0.1.

### Another computer: Unix socket and `connect`

On a shared machine (a cluster login node) a TCP port on 127.0.0.1 is open to
every user there, and only the token protects it. `--socket` serves on a Unix
socket instead:
- The socket is mode 0600, so only you can open it. Its default path is
  `$XDG_RUNTIME_DIR/browserlink/<app>.sock`.
- The helper writes a connection file, `~/.local/state/browserlink/helpers/<app>.json`
  (also 0600), with the socket path, the token, its pid and its executor. It
  removes the file when it stops.

`browserlink connect HOST` reads the connection files of running helpers on HOST
over ssh. It forwards a free local port (8765 and up) to the socket with
`ssh -N -L 127.0.0.1:PORT:SOCKET HOST`, then prints the site link for that port.
To the browser the helper is then at 127.0.0.1:PORT, as a local one would be.
See [scaling-out.md](scaling-out.md).

### Config file

Settings that rarely change go in a YAML file; flags override it.

```yaml
# serve.yaml
port: 8765
allow_origins: [https://example.org]   # added to the adapter's built-in list
roots: null          # null = unrestricted; or a list of folders
max_runs: 1
queue: manual        # manual: runs wait for POST /api/queue; auto: start at once
work_root: null      # runs' work folders (adapters that have them)
clean_work: true
open_browser: false
site_url: https://example.org/app/runs.html   # page the link opens
socket: null         # a Unix socket path (or "auto") instead of a port
state_dir: null      # run records; null: the user's state folder
executor: local      # local | slurm
slurm: {}            # partition, time, mem, cpus_per_task, gres, account, extra
# ...and the adapter's own keys (e.g. app, app_args for snakemake)
```

`allow_origins` from every file and flag are added to the built-in list. The
other keys are replaced by later sources. Unknown keys are an error. The files
are read in this order, and later ones win (`<app>` is the adapter's folder
name, `browserlink` for the snakemake adapter):

1. system-wide, for a lab-wide setup:
   - `/etc/<app>/serve.yaml` on Linux;
   - `/Library/Application Support/<app>/serve.yaml` on macOS;
   - `%PROGRAMDATA%\<app>\serve.yaml` on Windows;
2. per user:
   - `$XDG_CONFIG_HOME/<app>/serve.yaml` on Linux (default
     `~/.config/<app>/serve.yaml`);
   - `~/Library/Application Support/<app>/serve.yaml` on macOS;
   - `%APPDATA%\<app>\serve.yaml` on Windows;
3. `--config FILE`;
4. flags.

`--print-config` shows the result and which files it came from.

## Security

The helper can read the user's files and run a tool as the user, so every
request is checked:

1. **Loopback only**: bound to 127.0.0.1 (or a 0600 Unix socket), never 0.0.0.0.
2. **Host header** must be `127.0.0.1`, `localhost` or `[::1]`, with any port,
   so a forwarded port works. This blocks DNS rebinding, where a hostile site
   points its own name at 127.0.0.1.
3. **Origin allowlist**: `Origin`, when present, must be on the list. The list is
   the adapter's defaults plus `allow_origins`. It is checked on the preflight
   **and on the request itself**, because simple GETs are not preflighted.
   Requests without `Origin` (curl, scripts) are allowed but still need the token.
4. **Token** on every request: `Authorization: Bearer <token>`, compared in
   constant time. Never in URLs, which end up in logs and history.
5. **CORS**: `Access-Control-Allow-Origin` echoes the allowed origin (never `*`),
   with `Vary: Origin`. Preflights also answer the Private/Local Network Access
   header (`Access-Control-Allow-Private-Network: true`).
6. **No arbitrary commands**: the adapter builds each run's argument list from
   validated fields, and no shell runs it. The snakemake adapter passes `args`
   through to the app but refuses `--logger`.
7. **Files**: read-only and **unrestricted by default**: whatever the user can
   read. `--root DIR` (repeatable, or `roots:`) limits `/api/fs`, `/files`, inputs
   and outputs to those folders, after resolving symlinks.

On the browser side, a public site needs the user's one-time **local network
access** permission to reach 127.0.0.1 (Chrome, Edge; Firefox asks too). Until
it's granted, `fetch` fails with `TypeError` before anything reaches the helper.
The page should explain this when a helper link is present but requests fail
that way.

## Conventions

- JSON in and out (`Content-Type: application/json`), UTF-8.
- Paths are absolute and native to the helper's OS (`D:\data\x` on Windows), in
  JSON strings. In `/files` URLs the path is URL-encoded after `/files/`.
- Times are ISO 8601 strings; sizes are in bytes.
- Errors look like `{"error": "message", "code": "slug", "field": "name"?,
  "problems": [...]?}`, with these statuses:
  - 401: token;
  - 403: origin, host, outside roots;
  - 404;
  - 409: wrong state, e.g. cancelling a finished run;
  - 422: invalid request.

## Versioning

`api_version` is an integer. Adding fields or endpoints doesn't change it;
removing or changing them does. Optional abilities are listed in `features`,
so a page can hide what a helper doesn't offer.

## Endpoints

### `GET /api/version`

```json
{
  "api_version": 1,
  "helper_version": "0.1.0",
  "adapter": {"name": "spimquant", "version": "0.6.0"},
  "app": "spimquant", "app_command": ["…/spimquant"], "logger_plugin": true,
  "latest_version": null,
  "features": ["check", "files", "runs", "queue", "snakemake", "options"],
  "executor": "slurm",
  "platform": {"os": "Linux", "release": "6.8.0", "machine": "x86_64", "python": "3.12.3"},
  "cpus": 12,
  "memory_bytes": 50000000000,
  "gpus": [],
  "roots": null,
  "max_runs": 1,
  "work_root": null,
  "clean_work": false,
  "queue": {"mode": "manual", "paused": true, "queued": 0, "running": 0}
}
```

- The adapter adds its own fields: `app`, `app_command` and `logger_plugin`
  here; `spimprep_version` for spimprep.
- `latest_version` comes from the adapter's cached update check. It is `null`
  without an updater.
- `gpus` comes from `nvidia-smi`.
- `executor` is `local` or `slurm`.

### `GET /api/options`

The options of the app, for building a form (feature `options`; other adapters answer
`404`). The snakemake adapter reads them from the app's argparse parser when the helper
starts, which can take a minute: poll while `state` is `loading`.

```json
{
  "state": "ready", "error": null,
  "analysis_levels": ["participant", "group"],
  "snakemake": "9.24.0", "progress": true,
  "options": [
    {"flag": "--modality", "flags": ["--modality"], "name": "modality",
     "group": "options", "help": "Type of image…", "kind": "choice",
     "choices": ["T1w", "T2w"], "multiple": false, "repeat": false, "count": null,
     "default": null, "required": true}
  ]
}
```

- `state`: `loading`, `ready`, or `failed` with the reason in `error`. Runs still work
  when it failed, without the form.
- `progress`: whether runs report their progress. It is `false` without the logger
  plugin, and for an app with Snakemake 8 or older.
- `flag` is the one to use; `flags` has all spellings.
- `kind`: `flag` (no value), `switch` (`choices` has the two flags, on and off),
  `choice`, `int`, `float` or `text`.
- `multiple`: takes several values, after one flag (`--x a b`) or, with `repeat`, with
  the flag repeated (`--x a --x b`). `count` is their number, if it is fixed.

### `GET /api/fs/roots`

Starting points for a folder browser: home, drives (`C:\`… on Windows;
`/Volumes/*` on macOS), `--root` folders, and recently used input and output
folders.

```json
{"roots": [{"path": "/home/me", "label": "Home", "free_bytes": 3.1e12}],
 "recent": ["/data/bids"]}
```

### `GET /api/fs?path=PATH`

```json
{
  "path": "/data", "parent": "/", "free_bytes": 3100000000000, "bids": false,
  "entries": [
    {"name": "bids", "kind": "dir", "mtime": "…", "bids": true},
    {"name": "notes.txt", "kind": "file", "size": 120, "mtime": "…"}
  ]
}
```

Folders come first. `parent` is `null` at the top of a drive or of a `--root`
folder. Adapters can mark folders, checking cheaply by name: `bids` (has
`dataset_description.json`) for snakemake, `blaze` (raw tiles) for spimprep. The
mark appears on each folder entry and on the listed folder itself.

### `GET /files/{path}` (and `HEAD`)

Read-only file access with `Range: bytes=a-b` (also `a-` and `-n`):
- a single range gives `206` with `Content-Range`;
- a range past the end gives `416`;
- several ranges give the whole file (`200`).

The response exposes `Content-Range` and `Content-Length` to the page.

### `POST /api/check`

The adapter's check of a request, before it is queued. The response is
`{"ok": bool, "problems": [{"level": "error"|"warning", "text": "…"}], …}` plus
adapter fields. A failed check is still `200`, with `ok: false`.
- **snakemake:** `{"input", "output", "analysis_level"?, "args"?, "dry_run"?}`.
  With `dry_run: true` the app runs with `-n` and the result has the `plan`:
  `{"jobs": {"rule": n, …}, "total": N}`. A dry run of a large workflow can take
  a minute or two.
- **spimprep:** reads the acquisition with spimprep's reader and estimates the
  disk space needed (see SPIMprep's docs).

Adapters without a check answer `404`.

### `POST /api/runs`

The body is adapter-specific (see [Snakemake adapter](#snakemake-adapter)). The
helper validates it with the adapter, refuses it if it fails, and queues it.
Returns `201`:

```json
{"id": "r-20261218-090556-a3d4", "state": "queued", "position": 0,
 "command": ["spimquant", "/data/bids", "/data/out", "participant", "…"]}
```

- `422` if the request is invalid or its check fails. The error then has the
  check's `problems`.
- `409` if a queued or running run already writes to the same output. The
  adapter's `claims` say which folders a run writes.
- Warnings from the check become `note` events of the run.

`command` is what to type to run the same thing by hand. The executor then runs
it:
- **local:** a subprocess in a process group of its own, with stdout and stderr
  in the run's `output.log`.
- **slurm:** an sbatch job of a `job.sh` in the run's folder, with
  `--output=output.log`, `--export=ALL` and the `slurm:` options.

### `GET /api/runs`, `GET /api/runs/{id}`

```json
{
  "id": "r-20261218-090556-a3d4",
  "state": "running",
  "input": "…", "output": "…",
  "created": "…", "started": "…", "finished": null,
  "step": "subject", "fraction": 0.41, "step_fraction": 0.5,
  "steps": {"all": {"seconds": 0.0}},
  "qc": null, "error": null, "exit_code": null,
  "notes": [{"t": "…", "message": "queued again after …"}],
  "last_seq": 35,
  "command": ["…"],
  "executor": "slurm"
}
```

`GET /api/runs` gives `{"runs": [...], "queue": {...}}`, with runs newest first.

- Queued runs also have a `position` (0 is next).
- `step` is the innermost step that has started and not ended. `step_fraction`
  is `done/total` of that step's latest progress event.
- `fraction` is a rough share of the whole run:
  - a progress event without a `step` sets it directly, as the snakemake plugin
    does with jobs done out of the planned total;
  - otherwise it is finished steps plus the current one, weighted by the
    adapter's `step_weights`.
- `error` is the failed step's error. When the process died without one, it is
  the exit code and the last lines of its output; for a slurm job that ended
  TIMEOUT, OUT_OF_MEMORY and so on, it is the job's end state.

States are `queued` → `running` → `done` | `failed` | `cancelled`, plus
`interrupted` for a local run whose helper stopped while it ran.

**After a restart of the helper:**
- queued runs are queued again, in their old order, with a note;
- a run whose process or slurm job still runs is followed again;
- a local run whose process is gone becomes `interrupted`, unless its events say
  it finished.

### `GET /api/queue`, `POST /api/queue`

```json
{"mode": "manual", "paused": true, "queued": 2, "running": 0}
```

In `manual` mode (the default) the queue starts paused. Runs posted to
`/api/runs` wait (`queued`) until `POST /api/queue {"paused": false}`. They then
start in order, `max_runs` at a time, and the queue pauses again once nothing
is queued or running. `{"paused": true}` starts no new runs, and running ones
finish. In `auto` mode runs start as soon as they are queued.

### `GET /api/runs/{id}/events?since=SEQ`

A stream of the run's events as **NDJSON** (one JSON object per line, chunked).
Read it with `fetch`: EventSource can't send the token header.
- The stream starts with the events after `since` (all of them when it's
  missing), then follows the run until it finishes.
- On reconnect, the page passes the last `seq` it saw.

#### Events

The run's tool appends events to a file (the adapter's `command` gets its path).
The helper tails the file and gives every line a `seq`.

```json
{"seq": 1, "t": "…", "type": "state", "state": "running"}
{"seq": 2, "t": "…", "type": "plan", "jobs": {"subject": 3, "summary": 1, "all": 1}, "total": 5}
{"seq": 3, "t": "…", "type": "step", "step": "subject", "status": "start"}
{"seq": 4, "t": "…", "type": "job", "jobid": 1, "rule": "subject", "wildcards": {"sub": "01"}, "status": "start"}
{"seq": 5, "t": "…", "type": "progress", "step": "subject", "done": 1, "total": 3, "unit": "jobs"}
{"seq": 6, "t": "…", "type": "progress", "done": 1, "total": 5, "unit": "jobs"}
{"seq": 7, "t": "…", "type": "log", "level": "INFO", "message": "…"}
{"seq": 12, "t": "…", "type": "step", "step": "subject", "status": "end", "seconds": 18.2}
{"seq": 20, "t": "…", "type": "qc", "status": "pass", "n_flags": 0}
{"seq": 21, "t": "…", "type": "state", "state": "done"}
```

Event types:

| Type | Fields | Meaning |
|---|---|---|
| `state` | `state`, `error`? | the run's state. The tool's own last event is `done` or `failed`; the helper adds one only when that isn't already the last (`cancelled`, `interrupted`, a process that died without saying why) |
| `step` | `step`, `status` (`start`, `end`, `failed`), `seconds`?, `error`? | a step: a rule for snakemake, a pipeline stage for spimprep |
| `progress` | `step`?, `done`, `total`, `unit` | progress in a step, or of the whole run without `step` |
| `plan` | `jobs` (per rule), `total` | snakemake: the jobs to run |
| `job` | `jobid`, `rule`, `wildcards`?, `status` | snakemake: one job started, ended or failed |
| `log` | `level`, `message` | a log line worth showing (errors, a rule's log path) |
| `qc` | `status`, `n_flags`, `flags`, `report` | the run's QC result (spimprep) |
| `note` | `message` | from the helper, e.g. "queued again after a restart" |

Pages should ignore event types they don't know.

### `POST /api/runs/{id}/cancel`

Returns `202`. The run goes to `cancelled` once it has stopped:
- **local, POSIX:** SIGTERM to the run's process group, then SIGKILL after the
  grace period (30 s).
- **local, Windows:** CTRL_BREAK_EVENT, then `taskkill /T /F`.
- **slurm:** `scancel --full --signal=TERM` (so Snakemake can cancel the jobs it
  submitted), then `scancel`.

`409` if the run already finished. A queued run is just removed from the queue
(state `cancelled`).

### `GET /api/runs/{id}/qc`, `GET /api/runs/{id}/report`

The run's QC summary (JSON) and its HTML report, when the adapter has them
(`404` otherwise). A page fetches the report with the token and shows it from a
blob URL, so the token never goes into a URL.

### `GET /api/update`, `POST /api/update`

Only for adapters with an updater (`404` otherwise; `update` is then not in
`features`). For spimprep:
- `GET` looks up the latest release on PyPI and gives the update command.
- `POST` runs it, then the helper exits so it can be started again with the new
  version. On Windows with `uv tool`, the command runs after the helper exits.

See SPIMprep's docs for the fields.

## Snakemake adapter

```
browserlink serve --adapter snakemake --app APP [--app-arg ARG ...]
```

Settings (flags or serve.yaml):
- `app`: the command, e.g. `spimquant`, or
  `pixi run --manifest-path /path/hippunfold/pyproject.toml hippunfold`.
- `app_args`: arguments for every run. The default is `["--cores", "all"]`.
- `analysis_levels`: the levels a run may ask for. The default is the levels the
  app has.

For apps run with pixi or Apptainer, see [snakebids-apps.md](snakebids-apps.md). For a
container, the helper adds `--bind` for the input and output folders, for existing
paths in the arguments and for its own event file.

The printed link opens the demo page at
<https://www.khanlab.ca/browserlink/runs.html> (`demo/` in this repository,
published from `main`). Use `--site-url` or `site_url:` for another page, e.g.
`http://localhost:5173/runs.html` for `python -m http.server -d demo 5173` (after
`npm ci && npm run demo` in `packages/client`, which copies the client into `demo/`).

A run is `APP INPUT OUTPUT LEVEL [app_args] [args] --logger browserlink
--logger-browserlink-file EVENTS`, the snakebids command line.

Run request:

```json
{"input": "/data/bids", "output": "/data/derivatives/spimquant",
 "analysis_level": "participant", "args": ["--participant-label", "01"]}
```

- `args` is a list of strings passed to the app. `--logger` is refused, because
  the helper sets it.
- A missing `dataset_description.json` is a warning; an output that is a file is
  an error. So is a missing required option of the app.

The logger plugin is installed with the helper (`pip install
"browserlink[snakemake]"`), not in the app's environment. The helper copies it
into its state folder and puts it on the run's `PYTHONPATH`, so any Snakemake 9
app can use it without changes. Without the plugin, or with an app on
Snakemake 8 or older, the helper leaves out `--logger`: runs work but show no progress.
