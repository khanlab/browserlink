"""Run small workflows with ``--logger browserlink`` and check the events."""

import json
import os
import subprocess
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")

SNAKEFILE = """
SAMPLES = ["a", "b", "c"]

rule all:
    input: expand("out/{s}.sum", s=SAMPLES)

rule make:
    output: "work/{s}.txt"
    shell: "echo {wildcards.s} > {output}"

rule summarize:
    input: "work/{s}.txt"
    output: "out/{s}.sum"
    log: "logs/{s}.log"
    run:
        if wildcards.s == config.get("fail", ""):
            raise RuntimeError("boom")
        Path(output[0]).write_text(Path(input[0]).read_text())
"""


def run(tmp_path, *extra, env_file=False):
    (tmp_path / "Snakefile").write_text("from pathlib import Path\n" + SNAKEFILE)
    events = tmp_path / "events.ndjson"
    env = dict(os.environ, PYTHONPATH=SRC)  # found on the path: no install
    args = [sys.executable, "-m", "snakemake", "-c1", "--logger", "browserlink"]
    if env_file:
        env["SNAKEMAKE_LOGGER_BROWSERLINK_FILE"] = str(events)
    else:
        args += ["--logger-browserlink-file", str(events)]
    p = subprocess.run(
        [*args, *extra], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    evs = [json.loads(line) for line in events.read_text().splitlines()]
    return p, evs


def test_success(tmp_path):
    p, evs = run(tmp_path)
    assert p.returncode == 0, p.stderr
    assert all("t" in e for e in evs)
    plan = next(e for e in evs if e["type"] == "plan")
    assert plan["jobs"] == {"make": 3, "summarize": 3, "all": 1}
    assert plan["total"] == 7
    starts = [e["step"] for e in evs if e["type"] == "step" and e["status"] == "start"]
    ends = [e["step"] for e in evs if e["type"] == "step" and e["status"] == "end"]
    assert sorted(starts) == sorted(ends) == ["all", "make", "summarize"]
    jobs = [e for e in evs if e["type"] == "job"]
    assert len([j for j in jobs if j["status"] == "end"]) == 7
    assert {
        j["wildcards"]["s"]
        for j in jobs
        if j.get("rule") == "make" and "wildcards" in j
    } == {"a", "b", "c"}
    rule_prog = [e for e in evs if e["type"] == "progress" and e.get("step") == "make"]
    assert [e["done"] for e in rule_prog] == [1, 2, 3]
    overall = [e for e in evs if e["type"] == "progress" and "step" not in e]
    assert overall[-1]["done"] == overall[-1]["total"] == 7
    assert evs[-1] == {"t": evs[-1]["t"], "type": "state", "state": "done"}


def test_failure(tmp_path):
    p, evs = run(tmp_path, "--config", "fail=b", env_file=True)
    assert p.returncode != 0
    failed = [e for e in evs if e["type"] == "step" and e["status"] == "failed"]
    assert failed and failed[0]["step"] == "summarize"
    assert "logs/b.log" in failed[0]["error"]
    assert any(e["type"] == "log" and e["level"] == "ERROR" for e in evs)
    last = evs[-1]
    assert last["type"] == "state" and last["state"] == "failed"
    assert last["error"].startswith("error in rule summarize")
    # one failed event per job (Snakemake logs the error again at the end)
    assert len([e for e in evs if e["type"] == "job" and e["status"] == "failed"]) == 1


def test_until_total(tmp_path):
    p, evs = run(tmp_path, "--until", "make")
    assert p.returncode == 0, p.stderr
    plan = next(e for e in evs if e["type"] == "plan")
    assert plan["total"] == 3
    overall = [e for e in evs if e["type"] == "progress" and "step" not in e]
    assert (overall[-1]["done"], overall[-1]["total"]) == (3, 3)
    assert evs[-1]["state"] == "done"


def test_nothing_to_do(tmp_path):
    p, _ = run(tmp_path)
    assert p.returncode == 0
    (tmp_path / "events.ndjson").unlink()
    p, evs = run(tmp_path)
    assert p.returncode == 0
    assert evs[-1]["type"] == "state" and evs[-1]["state"] == "done"


def test_dryrun_writes_no_state(tmp_path):
    p, evs = run(tmp_path, "-n")
    assert p.returncode == 0
    assert not [e for e in evs if e["type"] in ("state", "step", "job")]
    assert next(e for e in evs if e["type"] == "plan")["total"] == 7
