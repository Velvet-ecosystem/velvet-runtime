# SPDX-License-Identifier: GPL-3.0-only
import multiprocessing
import threading
from unittest.mock import patch
import pytest
from services.board_budget import budget, probe, Pressure
from services.optional_work import OptionalWork
from services.resource_coordinator import ResourceCoordinator
from services.token_replay_ledger import TokenReplayLedger


def race(path):
    ledger = TokenReplayLedger(path)
    return ledger.consume("shared")


def test_process_race(tmp_path):
    with multiprocessing.get_context("spawn").Pool(4) as pool:
        assert sum(pool.map(race, [tmp_path/"used"]*16)) == 1


def test_restart_and_missing_newline(tmp_path):
    p = tmp_path/"used"
    first = TokenReplayLedger(p)
    first.consume("old")
    first.close()
    p.write_bytes(p.read_bytes().rstrip())
    second = TokenReplayLedger(p)
    assert not second.consume("old")
    assert second.consume("new")
    assert TokenReplayLedger(p).snapshot() == {"old", "new"}


def test_sync_error_and_truncated_tail(tmp_path):
    p = tmp_path/"used"
    ledger = TokenReplayLedger(p)
    with patch("os.fsync", side_effect=OSError):
        with pytest.raises(OSError):
            ledger.consume("one")
    assert not ledger.consume("one")
    with p.open("ab") as f:
        f.write(b'{"state":')
    with pytest.raises(ValueError):
        ledger.consume("two")
    with pytest.raises(ValueError):
        TokenReplayLedger(p)


def test_shortening_and_deletion(tmp_path):
    p = tmp_path/"used"
    ledger = TokenReplayLedger(p)
    ledger.consume("one")
    p.write_bytes(b"")
    with pytest.raises(ValueError):
        ledger.consume("one")
    p.unlink()
    with pytest.raises(OSError):
        ledger.consume("one")


def test_profiles(tmp_path):
    assert [budget(m, 4).profile for m in (64, 512, 1024, 4096, 8192)] == [
        "micro", "tiny", "light", "standard", "enhanced"]
    with pytest.raises(ValueError):
        budget(0, 1)
    (tmp_path/"mem").write_text("MemTotal: 8192000 kB\nMemAvailable: 4096000 kB")
    (tmp_path/"memory.max").write_text(str(512 << 20))
    (tmp_path/"memory.current").write_text(str(384 << 20))
    (tmp_path/"cpu.max").write_text("100000 100000")
    b, available, _ = probe(tmp_path, tmp_path/"mem", tmp_path)
    assert b.profile == "tiny" and available == .25


def test_pressure():
    p = Pressure()
    for bad in [(.09, 1<<30), (.6, 1024), (.8, 1<<30, False), (float("nan"), 1<<30)]:
        assert not p.update(*bad)
        assert [p.update(.4, 1<<30) for _ in range(3)] == [False, False, True]
        assert p.update(.15, 1<<30)


def test_watchdog_and_overflow():
    now = [0]
    start, finish = threading.Event(), threading.Event()
    coordinator = ResourceCoordinator()
    pool = OptionalWork(coordinator, budget(512, 1), Pressure(), clock=lambda: now[0])
    def job(heartbeat, stop):
        assert heartbeat()
        start.set()
        assert finish.wait(4)
        return stop.is_set() and not heartbeat()
    try:
        assert pool.submit("map", job) is None
        for i in range(3):
            pool.sample(.5, 1<<30)
        future = pool.submit("map", job)
        assert start.wait(3)
        waiting = [pool.submit("map", job) for _ in range(4)]
        assert pool.submit("map", job) is None
        now[0] = 11
        assert len(pool.check()) == 1 and coordinator.count() == 1
        pool.sample(.01, 1<<30)
        finish.set()
        assert future.result(3)
        assert all(x.result(3) == "paused" for x in waiting)
        assert coordinator.count() == 0
    finally:
        finish.set()
        pool.close()


def test_exception_releases_lease():
    coordinator = ResourceCoordinator()
    pool = OptionalWork(coordinator, budget(1024, 1), Pressure())
    try:
        for _ in range(3):
            pool.sample(.5, 1<<30)
        with pytest.raises(ZeroDivisionError):
            pool.submit("map", lambda *_: 1/0).result(3)
        assert coordinator.count() == 0
    finally:
        pool.close()


def test_rewrite_cannot_discard_known_ids(tmp_path):
    p = tmp_path/"used"
    ledger = TokenReplayLedger(p)
    ledger.consume("one")
    p.write_text(p.read_text().replace('"one"', '"another"'))
    for _ in range(2):
        with pytest.raises(ValueError, match="missing"):
            ledger.consume("one")


def test_micro_no_worker():
    pool = OptionalWork(ResourceCoordinator(), budget(64, 1), Pressure())
    for _ in range(3):
        pool.sample(.8, 1<<30)
    assert pool.submit("map", lambda *_: True) is None
    pool.close()
