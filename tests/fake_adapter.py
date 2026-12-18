"""A small adapter for the tests: runs fake_tool.py.

Requests: ``{"input": DIR, "output": PATH, "work": DIR?, "clean_work": bool?}``.
The input must hold a file named ``data.txt`` (else the check fails); the work
folder defaults to ``<work_root>/<output stem>_work`` or ``<output>_work`` next
to the output; QC is ``<work>/qc/summary.json``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from browserlink import paths as paths_mod
from browserlink.adapter import Adapter, RequestError

FAKE = str(Path(__file__).with_name("fake_tool.py"))
SITE = "https://site.example.org"
KEYS = {"input", "output", "work", "clean_work"}


class FakeAdapter(Adapter):
    name = "fake"
    serve_command = "fake serve"
    app_dir = "fake"
    default_origins = [SITE, "http://localhost:5173"]
    default_site_url = SITE + "/runs.html"
    step_weights = {"import": 0.4, "fuse": 0.6}
    run_env_defaults = {"FAKE_NO_UPDATE_CHECK": "1"}

    def __init__(self, program=None):
        super().__init__()
        self.program = program or [sys.executable, FAKE]

    def version(self):
        return "1.2.3"

    def version_fields(self):
        return {"fake_version": "1.2.3"}

    def dir_entry_fields(self, path):
        return {"data": os.path.isfile(os.path.join(path, "data.txt"))}

    def listing_fields(self, path, file_names):
        return {"data": "data.txt" in file_names}

    def _check(self, input_dir):
        ok = os.path.isfile(os.path.join(input_dir, "data.txt"))
        problems = [] if ok else [{"level": "error", "text": "no data.txt here"}]
        return {"ok": ok, "problems": problems}

    def check(self, req, roots):
        input_dir = paths_mod.resolve(req.get("input"), roots, "input")
        if not os.path.isdir(input_dir):
            raise RequestError(
                404, "not_found", f"no such folder: {input_dir}", "input"
            )
        return self._check(input_dir), [input_dir]

    def prepare(self, req, roots, defaults):
        unknown = set(req) - KEYS
        if unknown:
            raise RequestError(
                422,
                "bad_field",
                f"unknown field(s) {sorted(unknown)}",
                sorted(unknown)[0],
            )
        input_dir = paths_mod.resolve(req.get("input"), roots, "input")
        if not os.path.isdir(input_dir):
            raise RequestError(
                404, "not_found", f"no such folder: {input_dir}", "input"
            )
        if not req.get("output"):
            raise RequestError(422, "missing", "output is required", "output")
        output = paths_mod.resolve(req["output"], roots, "output")
        if os.path.exists(output):
            raise RequestError(422, "exists", f"the output exists: {output}", "output")
        clean_work = req.get("clean_work")
        if clean_work is None:
            clean_work = bool(defaults.get("clean_work", False))
        if not isinstance(clean_work, bool):
            raise RequestError(
                422, "bad_value", "clean_work must be true or false", "clean_work"
            )
        work = req.get("work")
        if work is not None:
            work = paths_mod.resolve(work, roots, "work")
        else:
            name = Path(output).name.split(".")[0] + "_work"
            root = defaults.get("work_root")
            work = str(Path(root) / name if root else Path(output).with_name(name))
        result = self._check(input_dir)
        if not result["ok"]:
            raise RequestError(
                422,
                "check_failed",
                "the input can't be read",
                "input",
                problems=result["problems"],
            )
        return {
            "request": dict(req),
            "fields": {"input": input_dir, "output": output, "work": work},
            "clean_work": clean_work,
            "claims": [output, work],
            "recent": [input_dir],
            "problems": [{"level": "warning", "text": "just a test"}],
        }

    def command(self, prepared, events_file):
        f = prepared["fields"]
        args = ["run", f["input"], f["output"], "--work", f["work"]]
        if prepared["clean_work"]:
            args.append("--clean-work")
        args += ["--events", str(events_file)]
        return self.program + args, ["fake", *args]

    def qc_summary(self, rec):
        f = Path(rec["fields"]["work"]) / "qc" / "summary.json"
        if not f.is_file():
            return None
        return json.loads(f.read_text(encoding="utf-8"))

    def qc_report(self, rec):
        s = self.qc_summary(rec)
        if s is None:
            raise RequestError(404, "no_qc", f"no QC for run {rec['id']} yet")
        return s.get("report")
