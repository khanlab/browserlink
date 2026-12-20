"""Reading an app's argparse options, and apps in containers (no container needed:
the commands are checked, with a stand-in ``apptainer``)."""

import os
import sys
from pathlib import Path

import pytest
from fake_adapter import FakeAdapter

from browserlink.adapter import RequestError
from browserlink.adapters import containers
from browserlink.adapters.app_options import AppOptions, missing_required
from browserlink.adapters.snakemake import SnakemakeAdapter, printed_plan

APP = """
import argparse
p = argparse.ArgumentParser()
p.add_argument("bids_dir")
p.add_argument("output_dir")
p.add_argument("analysis_level", choices=["participant", "qc"])
p.add_argument("--modality", choices=["T1w", "T2w"], required=True)
p.add_argument("--crop_box", "--crop-box", default="1x1", help="box, %(default)s")
p.add_argument("--size", nargs=3, type=int, default=[1, 2, 3])
p.add_argument("--labels", nargs="+")
p.add_argument("--tag", action="append")
p.add_argument("--gpu", action=argparse.BooleanOptionalAction, default=True)
p.add_argument("--off", action="store_false")
p.add_argument("--hidden", help=argparse.SUPPRESS)
p.add_argument("--help-snakemake", action="store_true")
print(p.parse_args())
"""


def read(tmp_path, text):
    script = tmp_path / "app.py"
    script.write_text(text)

    def launch(pythonpath, env, folder):
        return [sys.executable, str(script)], {
            **os.environ,
            **env,
            "PYTHONPATH": str(pythonpath),
        }

    o = AppOptions(launch)
    o.wait(60)
    return o


def test_read_options(tmp_path):
    o = read(tmp_path, APP)
    assert o.state == "ready", o.error
    by = {x["name"]: x for x in o.get("options")}
    assert list(by) == ["modality", "crop_box", "size", "labels", "tag", "gpu", "off"]
    assert o.get("analysis_levels") == ["participant", "qc"]
    assert by["modality"]["kind"] == "choice" and by["modality"]["required"]
    assert by["modality"]["choices"] == ["T1w", "T2w"]
    assert by["crop_box"]["flag"] == "--crop-box"  # dashes preferred
    assert by["crop_box"]["help"] == "box, 1x1"
    assert (by["size"]["kind"], by["size"]["count"]) == ("int", 3)
    assert by["size"]["default"] == [1, 2, 3] and by["size"]["multiple"]
    assert by["labels"]["multiple"] and not by["labels"]["repeat"]
    assert by["tag"]["multiple"] and by["tag"]["repeat"]
    assert by["gpu"]["kind"] == "switch"
    assert by["gpu"]["choices"] == ["--gpu", "--no-gpu"]
    assert by["off"]["kind"] == "flag"

    options = o.get("options")
    assert missing_required(options, ["--labels", "a"]) == ["--modality"]
    for args in (["--modality", "T1w"], ["--modality=T1w"], ["--mod", "T1w"]):
        assert missing_required(options, args) == []


@pytest.mark.parametrize(
    "text, why",
    [
        ("print('usage: something else')", "argparse"),
        ("import sys; sys.exit('no such module')", "exit code 1: no such module"),
    ],
)
def test_options_not_readable(tmp_path, text, why):
    o = read(tmp_path, text)
    assert o.state == "failed" and why in o.error
    assert o.get("options") is None and o.has_logger()


def test_old_snakemake_has_no_logger(tmp_path):
    o = read(tmp_path, APP)
    for v, has in (("7.32.4", False), ("9.5.1", True), ("10.0", True), (None, True)):
        o.data["snakemake"] = v
        assert o.has_logger() is has


def test_printed_plan():
    table = "Building DAG of jobs...\nJob stats:\njob      count{0}\n-----  -----{0}\n"
    table += "all          1{1}\nsub_1        3{1}\ntotal        4{1}\n\nrule all:\n"
    want = {"jobs": {"all": 1, "sub_1": 3}, "total": 4}
    assert printed_plan(table.format("", "")) == want
    threads = table.format("    min threads    max threads", "     1     1")
    assert printed_plan(threads + threads) == want  # printed again at the end
    assert printed_plan("Nothing to be done.") == {"jobs": {}, "total": 0}
    assert printed_plan("something else") is None


def test_no_options_by_default():
    with pytest.raises(RequestError):
        FakeAdapter().options()


# ---- containers ---------------------------------------------------------------------

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX paths")


@posix
def test_container_binds(tmp_path):
    tmp = Path(os.path.realpath(tmp_path))
    (tmp / "in").mkdir()
    (tmp / "link").symlink_to(tmp / "in")
    app = ["/usr/bin/apptainer", "run", "-e", "hippunfold_v2.sif", "hippunfold"]
    assert containers.is_container(app) and containers.app_name(app) == "hippunfold"
    assert containers.app_name(app[:-1]) == "hippunfold_v2"

    # an output that isn't there yet: its parent; a symlink: both paths; the
    # container's own /opt and paths that aren't here: nothing
    got = containers.bind(
        app,
        [tmp / "in", tmp / "link", tmp / "out" / "x"],
        ["--a=/opt/nothing-here", "/nowhere/x", "T1w=" + str(tmp / "in/{s}.nii")],
    )
    i = str(tmp / "in")
    binds = [i, f"{i}:{tmp / 'link'}", str(tmp)]
    assert got == [*app[:2], *(x for b in binds for x in ("--bind", b)), *app[2:]]
    # not a container: as it is
    assert containers.bind(["pixi", "run", "x"], [tmp]) == ["pixi", "run", "x"]
    assert containers.bad_path(app, ["/a:b"]) == "/a:b"
    assert containers.bad_path(["x"], ["/a:b"]) is None


@posix
def test_container_command_and_env(tmp_path, monkeypatch):
    fake = tmp_path / "bin" / "apptainer"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    bids = tmp_path / "bids"
    bids.mkdir()
    ad = SnakemakeAdapter()
    cfg = {
        "app": ["/images/app_v1.sif"],
        "app_args": ["--cores", "2"],
        "state_dir": str(tmp_path / "state"),
    }
    ad.configure(cfg)
    assert ad.app == [str(fake), "run", "-e", "/images/app_v1.sif"]
    assert ad.name == "app_v1"
    ad._plugin_dir = tmp_path  # as if the plugin is installed
    req = {"input": str(bids), "output": str(tmp_path / "out")}
    argv, shown = ad.command(ad.prepare(req, None, {}), tmp_path / "events.ndjson")
    assert argv[:3] == [str(fake), "run", "--bind"]
    assert str(bids) in argv[: argv.index("/images/app_v1.sif")]
    assert shown[:4] == ["app_v1", str(bids), str(tmp_path / "out"), "participant"]
    assert "--logger" in argv
    env = ad.run_env({"PYTHONPATH": "/mine"})
    assert env["APPTAINERENV_PYTHONPATH"] == str(tmp_path)
    assert env["PYTHONPATH"] == "/mine"
    # an image with an older Snakemake: no logger, and a warning
    ad._options.state, ad._options.data = "ready", {"snakemake": "7.32.4"}
    prepared = ad.prepare(req, None, {})
    assert "Snakemake 7.32.4" in prepared["problems"][-1]["text"]
    assert "--logger" not in ad.command(prepared, tmp_path / "e")[0]
