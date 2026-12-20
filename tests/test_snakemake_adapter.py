"""The snakemake adapter: a (fake) snakebids app run through the helper, with
the logger plugin found on the run's PYTHONPATH."""

import sys
import threading
from pathlib import Path

import pytest
from test_runs import get, post_run, stream, wait_state
from test_server import SITE, TOKEN, as_json, no_user_config, request

from browserlink import config as serve_config
from browserlink import server as serve_server
from browserlink.adapters.snakemake import SnakemakeAdapter

pytest.importorskip("snakemake")
pytest.importorskip("snakemake_logger_plugin_browserlink")

APP = str(Path(__file__).with_name("fake_snakebids_app.py"))


@pytest.fixture
def bids(tmp_path):
    d = tmp_path / "bids"
    for s in ("sub-01", "sub-02", "sub-03"):
        (d / s / "anat").mkdir(parents=True)
    (d / "dataset_description.json").write_text('{"Name": "t", "BIDSVersion": "1.9"}')
    return d


@pytest.fixture
def smk_helper(no_user_config, monkeypatch):
    servers = []

    # the user's default Snakemake profile isn't the tests'
    monkeypatch.delenv("SNAKEMAKE_PROFILE", raising=False)

    def start(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, str(v))
        adapter = SnakemakeAdapter()
        cfg, _ = serve_config.load(
            None,
            {
                "port": 0,
                "queue": "auto",
                "app": [sys.executable, APP],
                "app_args": ["--cores", "1"],
                "allow_origins": [SITE],
            },
            adapter=adapter,
            system_files=[],
            user_files=[],
        )
        adapter.configure(cfg)
        srv = serve_server.make_server(cfg, adapter, no_user_config / "state", TOKEN)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return srv

    yield start
    for srv in servers:
        srv.runs.shutdown()
        srv.stopping.set()
        srv.shutdown()
        srv.server_close()


def test_version_and_listing(smk_helper, bids):
    srv = smk_helper()
    v = get(srv, "/api/version")
    assert v["adapter"]["name"] == "fake_snakebids_app.py"
    assert v["adapter"]["version"] == "fake-app 0.4.2"
    assert v["logger_plugin"] is True and "snakemake" in v["features"]
    plugin = Path(srv.adapter._plugin_dir)
    assert [p.name for p in plugin.iterdir()] == ["snakemake_logger_plugin_browserlink"]
    # a second helper reuses the same copy
    from browserlink.adapters.snakemake import plugin_dir

    assert plugin_dir(plugin.parent.parent) == plugin
    import urllib.parse

    listing = get(srv, "/api/fs?" + urllib.parse.urlencode({"path": str(bids.parent)}))
    assert {e["name"]: e.get("bids") for e in listing["entries"]}["bids"] is True


def test_check_dry_run(smk_helper, bids, tmp_path):
    srv = smk_helper()
    body = {"input": str(bids), "output": str(tmp_path / "out")}
    r, raw = request(srv, "POST", "/api/check", origin=SITE, body=body)
    assert r.status == 200, raw
    assert as_json(raw) == {"ok": True, "problems": []}
    # the dry run takes longer than the test client waits: call the adapter
    res, recent = srv.adapter.check({**body, "dry_run": True}, None)
    assert recent == [str(bids)]
    assert res["ok"] and res["problems"] == []
    assert res["plan"] == {"jobs": {"subject": 3, "summary": 1, "all": 1}, "total": 5}
    # not BIDS: a warning; the output is a file: an error
    (tmp_path / "f").write_text("x")
    body = {"input": str(bids / "sub-01"), "output": str(tmp_path / "f")}
    res = as_json(request(srv, "POST", "/api/check", origin=SITE, body=body)[1])
    assert not res["ok"]
    assert [p["level"] for p in res["problems"]] == ["warning", "error"]


@pytest.mark.parametrize(
    "extra, field",
    [
        ({"args": ["--logger", "x"]}, "args"),
        ({"args": "--cores 2"}, "args"),
        ({"analysis_level": "--dataset"}, "analysis_level"),
        ({"bogus": 1}, "bogus"),
    ],
)
def test_bad_requests(smk_helper, bids, tmp_path, extra, field):
    srv = smk_helper()
    body = {"input": str(bids), "output": str(tmp_path / "out"), **extra}
    r, raw = post_run(srv, body)
    assert r.status == 422 and as_json(raw)["field"] == field


def test_options_form(smk_helper, bids, tmp_path):
    srv = smk_helper()
    first = get(srv, "/api/options")
    assert first["state"] in ("loading", "ready")
    assert first["analysis_levels"]
    srv.adapter._options.wait(60)
    o = get(srv, "/api/options")
    assert o["state"] == "ready", o["error"]
    assert o["analysis_levels"] == ["participant", "group", "qc"]
    assert o["snakemake"].split(".")[0] == "9" and o["progress"] is True
    assert {x["name"] for x in o["options"]} == {
        "participant_label", "smooth", "smooth_fwhm", "kernel", "hemi"
    }  # fmt: skip
    # now the app's own levels are checked
    body = {"input": str(bids), "output": str(tmp_path / "out")}
    r, raw = post_run(srv, {**body, "analysis_level": "dataset"})
    assert r.status == 422 and as_json(raw)["field"] == "analysis_level"
    # the app's option and Snakemake's
    args = ["--participant-label", "01", "03", "--until", "subject"]
    run = as_json(post_run(srv, {**body, "args": args})[1])
    v = wait_state(srv, run["id"], ("done", "failed"))
    assert v["state"] == "done", v
    made = sorted(p.parent.name for p in (tmp_path / "out").glob("*/result.txt"))
    assert made == ["sub-01", "sub-03"]


def test_run_without_the_plugin(smk_helper, bids, tmp_path):
    srv = smk_helper()
    srv.adapter._plugin_dir = None
    run = as_json(post_run(srv, {"input": str(bids), "output": str(tmp_path / "o")})[1])
    assert "--logger" not in run["command"]
    assert wait_state(srv, run["id"], ("done", "failed"))["state"] == "done"


def test_run_done(smk_helper, bids, tmp_path):
    srv = smk_helper()
    out = tmp_path / "out"
    r, raw = post_run(srv, {"input": str(bids), "output": str(out)})
    assert r.status == 201, raw
    run = as_json(raw)
    assert run["command"][:4] == [
        "fake_snakebids_app.py",
        str(bids),
        str(out),
        "participant",
    ]
    assert "--logger" in run["command"]
    events = stream(srv, run["id"])
    v = wait_state(srv, run["id"], ("done", "failed"))
    assert v["state"] == "done", v
    assert v["fraction"] == 1.0
    assert set(v["steps"]) == {"subject", "summary", "all"}
    types = {e["type"] for e in events}
    assert {"plan", "step", "job", "progress", "state"} <= types
    overall = [e for e in events if e["type"] == "progress" and "step" not in e]
    assert overall[-1]["done"] == overall[-1]["total"] == 5
    assert (out / "summary.txt").read_text() == "sub-01sub-02sub-03"


def test_run_failed(smk_helper, bids, tmp_path):
    srv = smk_helper(FAKE_APP_FAIL="sub-02")
    run = as_json(post_run(srv, {"input": str(bids), "output": str(tmp_path / "o")})[1])
    v = wait_state(srv, run["id"], ("done", "failed"))
    assert v["state"] == "failed"
    assert v["error"].startswith("error in rule subject")
    assert "logs/sub-02.log" in v["error"]
    assert v["steps"]["subject"]["error"]


def test_run_cancel(smk_helper, bids, tmp_path):
    srv = smk_helper(FAKE_APP_SLEEP=30)
    run = as_json(post_run(srv, {"input": str(bids), "output": str(tmp_path / "o")})[1])
    import time

    end = time.monotonic() + 60
    while time.monotonic() < end:
        v = get(srv, f"/api/runs/{run['id']}")
        if v["step"] == "subject":
            break
        time.sleep(0.2)
    assert v["step"] == "subject"
    r, _ = request(srv, "POST", f"/api/runs/{run['id']}/cancel", origin=SITE)
    assert r.status == 202
    v = wait_state(srv, run["id"], ("cancelled", "failed", "done"), timeout=60)
    assert v["state"] == "cancelled"
