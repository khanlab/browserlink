# snakemake-logger-plugin-browserlink

Writes a Snakemake run's progress as browserlink events: one JSON object per
line, appended to a file, so the browserlink helper (and the web page talking
to it) can show which rules run, how many jobs are done, and what failed.

```bash
snakemake --logger browserlink --logger-browserlink-file events.ndjson ...
```

`SNAKEMAKE_LOGGER_BROWSERLINK_FILE` works in place of the flag. Needs Snakemake 9
or newer.

| Snakemake | event |
|---|---|
| job stats (`run_info`) | `{"type": "plan", "jobs": {rule: n}, "total": N}` |
| first job of a rule starts | `{"type": "step", "step": RULE, "status": "start"}` |
| a job starts / ends / fails | `{"type": "job", "jobid": ID, "rule": RULE, "status": "start" \| "end" \| "failed"}` |
| a job of a rule ends | `{"type": "progress", "step": RULE, "done": d, "total": n, "unit": "jobs"}` |
| the last job of a rule ends | `{"type": "step", "step": RULE, "status": "end", "seconds": s}` |
| a job fails | `{"type": "step", "step": RULE, "status": "failed", "error": ...}` |
| progress | `{"type": "progress", "done": d, "total": N, "unit": "jobs"}` (no `step`: the whole run) |
| messages (info and up) | `{"type": "log", "level": "INFO", "message": ...}` |
| the end | `{"type": "state", "state": "done"}`, or `"failed"` with `error` |

Every event also has `t` (ISO time with UTC offset).
