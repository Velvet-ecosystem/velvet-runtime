"""Linux integration suite. Set NAV_PYTHON and NAV_SRC to trusted paths."""
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from pathlib import Path
import subprocess
import threading
import time
import sys
import os
import sqlite3
import json
import pytest

from services.board_budget import budget, Pressure
from services.optional_work import OptionalWork
from services.resource_coordinator import ResourceCoordinator
from services.token_replay_ledger import TokenReplayLedger
from services.edge_navigation import EdgeNavigation, _reply, _run
from velvet_navigation.edge_store import Archive
from velvet_navigation.world_context import (SpatialEvidence, SpatialKnowledgeClass,
    SpatialObservationKind, SpatialFrameKind, SpatialUseClass)


def item(name, t, east=3, frame="enu:bench"):
    return SpatialEvidence(evidence_id=name, source_id="synthetic", observed_at=t,
        knowledge_class=SpatialKnowledgeClass.OBSERVED,
        observation_kind=SpatialObservationKind.DERIVED, frame_kind=SpatialFrameKind.LOCAL_ENU,
        frame_id=frame, use_class=SpatialUseClass.EVIDENCE_ONLY,
        measurements={"east_m": east, "north_m":4., "up_m":0.})


@pytest.fixture
def host(tmp_path):
    path = tmp_path/"world"
    signals = [True]
    pipeline = SimpleNamespace(resource_coordinator=ResourceCoordinator())
    def sample(root):
        if not signals[0]:
            raise OSError("probe failure")
        return budget(512,1), .5, 1<<30
    client = EdgeNavigation(pipeline, os.getenv("NAV_PYTHON",sys.executable),
                            os.environ["NAV_SRC"], path, sample=sample, interval=.025)
    try:
        assert client.healthy.wait(2)
        yield client, path, signals, pipeline.resource_coordinator
    finally:
        client.close()
        assert pipeline.resource_coordinator.count() == 0
        assert client.nearby("enu:bench", 0,0,10) is None


def query(client):
    return client.nearby("enu:bench",0,0,10,seconds=30).result(5)


def test_neighborhood(host):
    client, path, _, coord = host
    db = Archive(path,64)
    now = datetime.now(timezone.utc)
    for entry in [item("a",now),item("b",now,frame="other"),item("c",now,20),
                  item("d",now-timedelta(minutes=1)),item("e",now+timedelta(minutes=1)),
                  item("f",now-timedelta(seconds=1)),item("f",now,100)]:
        db.add(entry)
    db.close()
    result = query(client)
    assert result["matches"] == 1 and result["nearest_m"] == 5
    assert result["authority"] == "none" and not result["truncated"]
    assert coord.count() == 0
    assert coord.acquire(owner_id="busy", resources=("optional:navigation",)).granted
    try:
        assert query(client) == "busy"
    finally:
        coord.release(owner_id="busy")


def test_truncation(host):
    client, path, _, _ = host
    db = Archive(path,64)
    for i in range(65):
        db.add(item(str(i), datetime.now(timezone.utc)))
    db.close()
    result = query(client)
    assert result["truncated"] and result["matches"] == 64


def test_bad_archive_then_recovery(host):
    client, path, _, coord = host
    with pytest.raises(RuntimeError):
        query(client)
    assert not path.exists()
    db = Archive(path,64)
    db.add(item("a",datetime.now(timezone.utc)))
    db.db.execute("UPDATE spatial_v1 SET id='mismatch'")
    db.db.commit()
    with pytest.raises(RuntimeError):
        query(client)
    assert coord.count() == 0
    db.db.execute("UPDATE spatial_v1 SET id='a'")
    db.db.commit()
    db.close()
    assert query(client)["matches"] == 1


def test_pressure_recovery(host):
    client, path, signals, _ = host
    signals[0] = False
    for _ in range(100):
        if not client.healthy.is_set():
            break
        time.sleep(.01)
    assert client.nearby("enu:bench",0,0,10) is None
    signals[0] = True
    assert client.healthy.wait(2)
    Archive(path,64).close()
    assert query(client)["matches"] == 0


def test_stale_queue():
    pool = OptionalWork(ResourceCoordinator(),budget(512,1),Pressure())
    arrived, finish = threading.Event(), threading.Event()
    try:
        for _ in range(3):
            pool.sample(.5,1<<30)
        active = pool.submit("a",lambda *_: (arrived.set(),finish.wait(3)))
        assert arrived.wait(2)
        old = pool.submit("b", lambda *_: "stale")
        pool.sample(.01,1<<30)
        for _ in range(3):
            pool.sample(.5,1<<30)
        finish.set()
        active.result(2)
        assert old.result(2) == "paused"
    finally:
        finish.set()
        pool.close()


@pytest.mark.parametrize("change", [dict(authority="grant"),dict(matches=True),
    dict(nearest_m=11),dict(nearest_m=float("nan")),dict(truncated=0),dict(version=2)])
def test_reply_validation(change):
    data = dict(version=1,truncated=False,matches=1,nearest_m=5)
    data.update(change)
    with pytest.raises(ValueError):
        _reply(json.dumps(data),64,10)


def test_worker_timeout_and_output_bound():
    for code, exc in [("import time;time.sleep(5)",TimeoutError),
                      ("print('a'*600)",ValueError)]:
        with pytest.raises(exc):
            _run([sys.executable,"-c",code],b"{}",lambda:True,threading.Event(),time.monotonic()+.5)


def test_commit_then_process_death(tmp_path):
    path = tmp_path/"tokens"
    result = subprocess.run([sys.executable,"-c", """
import os,sys,signal
from services.token_replay_ledger import TokenReplayLedger
ledger=TokenReplayLedger(sys.argv[1])
if ledger.consume("first"):
    os.kill(os.getpid(),signal.SIGKILL)
""",str(path)])
    assert result.returncode == -9
    ledger = TokenReplayLedger(path)
    assert not ledger.consume("first")
    ledger.close()


def test_sqlite_interrupted_transaction(tmp_path):
    path = tmp_path/"archive"
    t = datetime.now(timezone.utc)
    db = Archive(path,64)
    db.add(item("old",t))
    db.close()
    result = subprocess.run([sys.executable,"-c", """
import sqlite3,os,signal,sys
db=sqlite3.connect(sys.argv[1])
db.execute("BEGIN IMMEDIATE")
db.execute("DELETE FROM spatial_v1")
os.kill(os.getpid(),signal.SIGKILL)
""",str(path)])
    assert result.returncode == -9
    db = Archive(path,64)
    assert db.get("old",t) == item("old",t)
    assert db.db.execute("pragma integrity_check").fetchone() == ("ok",)
    db.close()


def test_sqlite_full(tmp_path):
    path = tmp_path/"archive"
    db = Archive(path,64)
    t = datetime.now(timezone.utc)
    db.add(item("first",t))
    n = db.db.execute("pragma page_count").fetchone()[0]
    db.db.execute("pragma max_page_count=%d"%n)
    with pytest.raises(sqlite3.OperationalError,match="full"):
        for i in range(500):
            db.add(item(str(i),t))
    db.close()
    db = Archive(path,64)
    assert db.get("first",t) == item("first",t)
    assert db.add(item("after",t))
    db.close()


def test_no_new_jobs_with_stalled_monitor(host):
    client, _, _, _ = host
    entered, finish = threading.Event(), threading.Event()
    original = client.sample
    def blocked(root):
        entered.set()
        finish.wait(2)
        return original(root)
    client.sample = blocked
    try:
        assert entered.wait(1)
        time.sleep(.35)
        assert client.nearby("enu:bench",0,0,10) is None
    finally:
        finish.set()


def test_thermal_stop_and_restart(host):
    client, path, _, coord = host
    Archive(path,64).close()
    original = client.command
    client.command = [sys.executable, "-c", "import time;time.sleep(10)"]
    future = client.nearby("enu:bench",0,0,10)
    for _ in range(100):
        if coord.count():
            break
        time.sleep(.005)
    assert coord.count() == 1
    client.thermal_ok = lambda: False
    with pytest.raises(TimeoutError):
        future.result(2)
    assert coord.count() == 0
    client.command = original
    client.thermal_ok = lambda: True
    assert client.healthy.wait(2)
    assert query(client)["matches"] == 0
