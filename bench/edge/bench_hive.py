"""Run with Runtime and Navigation src directories on PYTHONPATH, Python >=3.10."""
from datetime import datetime, timezone, timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
import json
from services.board_budget import budget, Pressure
from services.optional_work import OptionalWork
from services.resource_coordinator import ResourceCoordinator
from services.token_replay_ledger import TokenReplayLedger
from velvet_navigation.edge_store import Archive, MapCache
from velvet_navigation.world_context import (SpatialEvidence, SpatialKnowledgeClass,
    SpatialObservationKind, SpatialFrameKind, SpatialUseClass)


def bench(root):
    profile = budget(512, 1)
    coordinator = ResourceCoordinator()
    worker = OptionalWork(coordinator, profile, Pressure())
    ledger = TokenReplayLedger(root / "used")
    def ingest(heartbeat, stop):
        db = Archive(root / "archive", profile.hot_rows)
        cache = MapCache(profile.map_bytes)
        t = datetime(2026, 1, 1, tzinfo=timezone.utc)
        try:
            for i in range(256):
                if not heartbeat() or not ledger.consume("synthetic-%d" % i):
                    raise RuntimeError("job interrupted or duplicate")
                db.add(SpatialEvidence(evidence_id="sample", source_id="fixture",
                    observed_at=t+timedelta(seconds=i), knowledge_class=SpatialKnowledgeClass.OBSERVED,
                    observation_kind=SpatialObservationKind.DERIVED, frame_kind=SpatialFrameKind.LOCAL_ENU,
                    frame_id="bench", use_class=SpatialUseClass.EVIDENCE_ONLY,
                    measurements={"east_m": float(i), "north_m": 0., "up_m": 0.}))
                cache.read("mock", "1", "bench", str(i), lambda *args: bytes(32768))
            view, truncated = db.window("bench", t, t+timedelta(seconds=255))
            if not truncated or len(view) != 64 or not db.get("sample", t) or cache.size != 1048576:
                raise RuntimeError("unexpected archive or cache result")
            return dict(profile=profile.profile, inserted=256, hot=len(view), truncated=truncated,
                        first_revision_recovered=True, cached_tile_bytes=cache.size)
        finally:
            db.close()
    try:
        for _ in range(3):
            worker.sample(.5, 1<<30)
        result = worker.submit("synthetic", ingest).result()
        worker.sample(.05, 1<<30)
        if worker.submit("synthetic", ingest) is not None or coordinator.count() or ledger.consume("synthetic-0"):
            raise RuntimeError("admission, lease or replay error")
        print(json.dumps(dict(result, paused_under_pressure=True, replay_rejected=True,
                              outstanding_leases=0), indent=2))
    finally:
        worker.close()
        ledger.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        bench(Path(directory))
