# Velvet E1–E4 integration and recovery

Use trusted, local checkouts of velvet-runtime and velvet-navigation with the matching edge changes. No patch application is needed. Run from the Runtime root on Linux with Python 3.10+ and pytest in the active environment. Set NAV_PYTHON to a trusted absolute Python 3.10+ executable with SQLite. Use disposable storage and synthetic data only.

```sh
set -eu
export NAV_PYTHON=/usr/bin/python3
export NAV_SRC="$(cd ../velvet-navigation/src && pwd)"
sh bench/edge/run.sh . ../velvet-navigation "$NAV_PYTHON"
PYTHONPATH="$PWD:$NAV_SRC" python3 bench/edge/soak.py 30 .1
python3 -m tools.edge_bench
```

The runner calls recovery_cases.py explicitly so Runtime-only test discovery does not require Navigation.

For the optional 72-hour rehearsal use 259200 10 instead of 15 .1 and capture output. The harness bounds each process's virtual address space to at most 512 MiB on Linux and simulates a one-core profile with healthy pressure readings. This does not impose a shared physical RAM or CPU cap. The archive grows by one synthetic observation per query in a temporary directory. Monitor disk headroom and temperature separately. Use disposable storage. Output includes progress every 100 operations and a final summary. A child starts per query. This intentionally targets occasional background lookups. Do not use this process model in a high-rate sensor loop.

## Wiring at the trusted host

After provisioning RuntimePipeline, the trusted host can own one EdgeNavigation instance. Supply an existing local E4 archive produced by Archive.add, a deployment-controlled interpreter and Navigation src directory. Set the thermal callback to a trusted, fast, local health check. The default assumes thermal health. No user, model or network input should control these paths. Archive and code directories must be protected from untrusted writes.

```python
from services.edge_navigation import EdgeNavigation

nancy = EdgeNavigation(pipeline, python_path, navigation_src, archive_path,
                       thermal_ok=thermal_health)
# When requested after startup, from an authorized observation workflow
future = nancy.nearby(frame_id, east_m, north_m, radius=100, seconds=5)
# On host shutdown, after requests stop
nancy.close()
```

Handle the future asynchronously before shutdown. None, busy, paused, timeout or any exception means unavailable. A summary contains the query cutoff, nearest distance in metres, count, truncation and authority none. The cutoff is the wall clock at request processing, never proof of sensor freshness. Reject stale results. Truncation can hide observations. An empty window never establishes clearance. Keep frames unique per origin and validate upstream timestamps and provenance. The result remains local and advisory. There is no control route, network listener, automated ingestion, permission grant or automatic service startup. The adapter shares the pipeline resource coordinator and reserves optional:navigation. The monitor samples Linux resource pressure, stops active queries on unhealthy readings and invalidates work queued before a pause. Use a bounded probe and supply the service cgroup path through a custom sample callback if needed. A changed profile requires recreating the adapter. A blocked custom probe can leave a daemon thread behind.

## Recovery and limits

The read-only worker uses isolated Python startup with an explicit trusted source path and a minimal environment. This process boundary separates Python versions and is not a sandbox for hostile code. Runtime submits bounded requests and rejects oversized, late or unexpected responses. Python 3.12.16 hosted the tests and Python 3.13.5 ran the worker. Runtime parsed with 3.8 grammar only. A real Python 3.8 execution and complete Founder startup remain untested. Tests use the real coordinator with a minimal pipeline stand-in. No changes to the default service launcher.

The focused runner covers 22 Runtime tests, 15 Navigation tests, 17 cross-process and failure checks, and a combined simulation. A SQLite page limit simulates a full database. Process kills test recovery after a committed token and an interrupted transaction. Neither exercises loss of power to physical media. Full CI, target hardware, actual thermal sensors, live ingestion, long-term archival and a 72-hour run remain outstanding.

Runtime now uses a disposable SQLite index for the existing replay ledger. This change applies even when the optional adapter is disabled. JSONL remains authoritative. Protect it and the private temporary storage. Cold opens and external modifications rebuild the index. Snapshots still materialize every ID. No protection against an entire ledger rollback across restarts is implied. The Navigation archive is append-preserving and needs a disk retention plan. The LRU is an opt-in helper for verified map bytes and is separate from nearby queries.

For rollback stop the adapter and Runtime, undo host wiring and restore the previous reviewed code revisions. Keep all durable token history, archives and receipts. Do not delete a replay ledger to resolve a startup error.
