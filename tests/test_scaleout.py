"""Step 2: Unix socket serving, the slurm executor (fake sbatch/squeue/sacct/
scancel in fakebin/), and `browserlink connect` (fake ssh in fakebin/)."""

import http.client
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fake_adapter import FAKE, FakeAdapter
from test_server import SITE, TOKEN, load, no_user_config  # noqa: F401

from browserlink import config as serve_config
from browserlink import connect
from browserlink import runs as runs_mod
from browserlink import server as serve_server
from browserlink.executors import LocalExecutor, SlurmExecutor, from_config

HERE = Path(__file__).resolve().parent
# Unix sockets, the fake slurm (bash, process groups) and the fake ssh
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
FAKEBIN = HERE / "fakebin"


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=10):
        super().__init__("127.0.0.1", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def unix_get(path, url, host="127.0.0.1:8765", token=TOKEN):
    conn = UnixHTTPConnection(path)
    conn.putrequest("GET", url, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host)
    conn.putheader("Authorization", f"Bearer {token}")
    conn.putheader("Origin", SITE)
    conn.endheaders()
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r, raw


@pytest.fixture
def short_dir():
    # Unix socket paths are limited to ~100 characters: pytest's tmp_path can be longer
    d = tempfile.mkdtemp(prefix="bl-", dir="/tmp")
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


def socket_helper(tmp, sock):
    cfg, _ = load(overrides={"socket": str(sock)})
    srv = serve_server.make_server(cfg, FakeAdapter(), tmp / "state", TOKEN)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---- Unix socket ------------------------------------------------------------------


@posix
def test_unix_socket_serving(no_user_config, short_dir):
    sock = short_dir / "h.sock"
    srv = socket_helper(no_user_config, sock)
    try:
        assert srv.port is None and srv.socket_path == str(sock)
        assert stat.S_IMODE(os.stat(sock).st_mode) == 0o600
        r, raw = unix_get(str(sock), "/api/version")
        assert r.status == 200, raw
        assert json.loads(raw)["executor"] == "local"
        # the Host check still holds through a tunnel
        r, _ = unix_get(str(sock), "/api/version", host="evil.example:8765")
        assert r.status == 403
        r, _ = unix_get(str(sock), "/api/version", token="wrong")
        assert r.status == 401
        # a second helper on the same socket is refused
        with pytest.raises(OSError, match="another helper"):
            socket_helper(no_user_config, sock)
    finally:
        srv.shutdown()
        srv.server_close()
    assert not sock.exists()


@posix
def test_unix_socket_stale_file_replaced(no_user_config, short_dir):
    sock = short_dir / "h.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(sock))
    s.close()  # a socket file nobody listens on
    srv = socket_helper(no_user_config, sock)
    try:
        r, _ = unix_get(str(sock), "/api/version")
        assert r.status == 200
    finally:
        srv.shutdown()
        srv.server_close()


# ---- config -----------------------------------------------------------------------


def test_config_executor_keys(no_user_config):
    cfg, _ = load(
        overrides={
            "executor": "slurm",
            "slurm": {"partition": "hx", "mem": "8G", "extra": ["--gres=gpu:1"]},
            "state_dir": "~/x",
        }
    )
    assert cfg["state_dir"] == os.path.abspath(os.path.expanduser("~/x"))
    assert isinstance(from_config(cfg), SlurmExecutor)
    assert isinstance(from_config({"executor": "local"}), LocalExecutor)
    for bad in (
        {"executor": "pbs"},
        {"slurm": {"queue": "x"}},
        {"slurm": {"extra": "--x"}},
        {"socket": ""},
    ):
        with pytest.raises(ValueError):
            load(overrides=bad)


def test_sbatch_args():
    ex = SlurmExecutor(
        {
            "partition": "hx",
            "time": "1:00:00",
            "mem": "16G",
            "cpus_per_task": 8,
            "gres": "gpu:1",
            "account": "",
            "extra": ["--tmp=100G"],
        }
    )
    assert ex.sbatch_args() == [
        "--partition=hx",
        "--time=1:00:00",
        "--mem=16G",
        "--cpus-per-task=8",
        "--gres=gpu:1",
        "--tmp=100G",
    ]


# ---- slurm executor --------------------------------------------------------------


@pytest.fixture
def fake_slurm(monkeypatch, tmp_path):
    d = tmp_path / "slurm"
    monkeypatch.setenv("PATH", f"{FAKEBIN}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SLURM_DIR", str(d))
    monkeypatch.setenv("FAKE_PYTHON", sys.executable)
    return d


def slurm_manager(state, poll=0.2, **env):
    e = dict(os.environ)
    e.update({k: str(v) for k, v in env.items()})
    return runs_mod.RunManager(
        state,
        FakeAdapter(program=[sys.executable, FAKE]),
        max_runs=1,
        cancel_grace=5.0,
        env=e,
        queue_mode="auto",
        executor=SlurmExecutor({"partition": "hx"}, poll=poll),
    )


def wait_run(m, rid, states, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = m.view(rid)
        if v["state"] in states:
            return v
        time.sleep(0.1)
    raise AssertionError(f"run {rid} still {v['state']}")


def submit(m, tmp_path):
    inp = tmp_path / "in"
    inp.mkdir(exist_ok=True)
    (inp / "data.txt").write_text("x")
    req = {"input": str(inp), "output": str(tmp_path / "out.ome.zarr")}
    return m.submit(m.adapter.prepare(req, None, {}))["id"]


@posix
def test_slurm_run_done(no_user_config, fake_slurm, tmp_path):
    m = slurm_manager(tmp_path / "state")
    m.load()
    rid = submit(m, tmp_path)
    v = wait_run(m, rid, {"done", "failed"})
    assert v["state"] == "done", v
    rec = m.get(rid).rec
    assert rec["executor"] == "slurm" and rec["slurm_job"] == "1000"
    args = (fake_slurm / "1000.args").read_text().split("\n")
    assert "--partition=hx" in args and "--parsable" in args
    assert "fake tool" in (m.get(rid).folder / runs_mod.OUTPUT_LOG).read_text()
    m.shutdown()


@posix
def test_slurm_run_failed(no_user_config, fake_slurm, tmp_path):
    m = slurm_manager(tmp_path / "state", FAKE_TOOL_EXIT=3)
    m.load()
    rid = submit(m, tmp_path)
    v = wait_run(m, rid, {"done", "failed"})
    assert v["state"] == "failed"
    m.shutdown()


@posix
def test_slurm_submit_error(no_user_config, fake_slurm, tmp_path, monkeypatch):
    m = slurm_manager(tmp_path / "state", FAKE_SBATCH_FAIL=1)
    m.load()
    rid = submit(m, tmp_path)
    v = wait_run(m, rid, {"done", "failed"})
    assert v["state"] == "failed" and "invalid partition" in v["error"], v


@posix
def test_slurm_cancel(no_user_config, fake_slurm, tmp_path):
    # a long poll: the cancel itself makes the executor check again soon
    m = slurm_manager(tmp_path / "state", poll=120, FAKE_TOOL_SLEEP=60)
    m.load()
    rid = submit(m, tmp_path)
    wait_run(m, rid, {"running"})
    time.sleep(0.5)
    m.cancel(rid)
    v = wait_run(m, rid, {"cancelled", "failed", "done"}, timeout=15)
    assert v["state"] == "cancelled", v
    assert (fake_slurm / "1000.cancelled").exists()


@posix
def test_slurm_runs_outlive_helper(no_user_config, fake_slurm, tmp_path):
    m = slurm_manager(tmp_path / "state", FAKE_TOOL_SLEEP=2)
    m.load()
    rid = submit(m, tmp_path)
    wait_run(m, rid, {"running"})
    assert m.shutdown() == 0  # the job keeps running
    m2 = slurm_manager(tmp_path / "state")
    counts = m2.load()
    assert counts["followed"] == 1
    v = wait_run(m2, rid, {"done", "failed", "interrupted"}, timeout=30)
    assert v["state"] == "done", v


# ---- connect ---------------------------------------------------------------------


@posix
def test_connect_through_fake_ssh(no_user_config, short_dir, monkeypatch):
    home = no_user_config / "home"
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local" / "state"))
    sock = short_dir / "h.sock"
    srv = socket_helper(no_user_config, sock)
    conn_file = connect.write_connection(
        "fake",
        {
            "name": "fake",
            "socket": str(sock),
            "token": TOKEN,
            "pid": os.getpid(),
            "site_url": "http://localhost:5173/runs.html",
            "executor": "local",
        },
    )
    assert stat.S_IMODE(os.stat(conn_file).st_mode) == 0o600
    env = dict(
        os.environ,
        PATH=f"{FAKEBIN}{os.pathsep}{os.environ['PATH']}",
        FAKE_SSH_HOME=str(home),
        FAKE_PYTHON=sys.executable,
    )
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("FAKE_SSH_HOME", str(home))
    monkeypatch.setenv("FAKE_PYTHON", sys.executable)
    assert [h["name"] for h in connect.remote_helpers("login", [])] == ["fake"]

    port = connect.free_port(18765)
    p = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "browserlink.cli",
            "connect",
            "login",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        link = None
        for line in p.stdout:
            if "#helper=" in line:
                link = line.strip()
                break
        assert link and f"helper=127.0.0.1:{port}" in link and f"token={TOKEN}" in link
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request(
            "GET",
            "/api/version",
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Origin": SITE,
            },
        )
        r = c.getresponse()
        assert r.status == 200 and json.loads(r.read())["adapter"]["name"]
    finally:
        os.killpg(p.pid, 15)
        p.wait()
        srv.shutdown()
        srv.server_close()
        connect.remove_connection(conn_file, TOKEN)
    assert not conn_file.exists()
