"""Synthetic, bounded, offline rehearsal. No existing archive or hardware needed."""
import os
import sys
import json
import resource
import time
import tempfile
import statistics
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from services.edge_navigation import EdgeNavigation
from services.resource_coordinator import ResourceCoordinator
from services.board_budget import budget
from velvet_navigation.edge_store import Archive
from velvet_navigation.world_context import (SpatialEvidence, SpatialKnowledgeClass,
    SpatialObservationKind, SpatialFrameKind, SpatialUseClass)


def run(seconds, delay):
    if not 1 <= seconds <= 259200 or not .1 <= delay <= 60:
        raise ValueError("duration 1..259200 and delay 0.1..60 required")
    cap = 512 << 20
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (cap if soft < 0 else min(soft,cap),hard))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"observations.db"
        db = Archive(path,64)
        coord = ResourceCoordinator()
        client = EdgeNavigation(SimpleNamespace(resource_coordinator=coord),
            os.environ["NAV_PYTHON"],os.environ["NAV_SRC"],path,
            sample=lambda _: (budget(512,1), .5, 1<<30), interval=.1)
        try:
            if not client.healthy.wait(3):
                raise RuntimeError("supervisor unavailable")
            start = time.monotonic()
            count = 0
            times = []
            while time.monotonic()-start < seconds:
                t = datetime.now(timezone.utc)
                db.add(SpatialEvidence(evidence_id="fixture", source_id="bench", observed_at=t,
                    knowledge_class=SpatialKnowledgeClass.OBSERVED, observation_kind=SpatialObservationKind.DERIVED,
                    frame_kind=SpatialFrameKind.LOCAL_ENU, frame_id="bench", use_class=SpatialUseClass.EVIDENCE_ONLY,
                    measurements={"east_m":3., "north_m":4., "up_m":0.}))
                then = time.monotonic()
                result = client.nearby("bench",0,0,10).result(5)
                times.append((time.monotonic()-then)*1000)
                if result["matches"] != 1 or result["nearest_m"] != 5 or coord.count():
                    raise RuntimeError("unexpected query or lease result")
                count += 1
                if count % 100 == 0:
                    print(json.dumps(dict(complete=count, median_last_100_ms=statistics.median(times),
                        parent_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)),flush=True)
                    times.clear()
                if time.monotonic()-start+delay >= seconds:
                    break
                time.sleep(delay)
            print(json.dumps(dict(queries=count, elapsed_s=round(time.monotonic()-start,2),
                parent_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                child_peak_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                last_batch_median_ms=round(statistics.median(times),2) if times else None,
                leases=coord.count())))
        finally:
            client.close()
            db.close()


if __name__ == "__main__":
    run(int(sys.argv[1]),float(sys.argv[2]))
