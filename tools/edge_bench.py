# SPDX-License-Identifier: GPL-3.0-only
"""Run from the Runtime root with python3 -m tools.edge_bench."""
from pathlib import Path
import json
import statistics
import tempfile
import time
import platform
import resource
from dataclasses import asdict
from services.token_replay_ledger import TokenReplayLedger
from services.board_budget import probe


def measure(root, n):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp) / "synthetic.jsonl"
        with path.open("w") as f:
            for i in range(n):
                print(json.dumps(dict(schema="velvet.token.replay.v1", state="consumed",
                                      token_id="%032x" % i)), file=f)
        start = time.perf_counter()
        ledger = TokenReplayLedger(path)
        cold = time.perf_counter() - start
        samples = []
        for i in range(n, n+15):
            key = "%032x" % i
            start = time.perf_counter()
            accepted = ledger.consume(key)
            samples.append((time.perf_counter()-start)*1000)
            if not accepted:
                raise RuntimeError("new token rejected")
        if ledger.consume(key):
            raise RuntimeError("duplicate accepted")
        if hasattr(ledger, "close"):
            ledger.close()
        return dict(rows=n, cold_ms=round(cold*1000, 3),
                    median_ms=round(statistics.median(samples), 4),
                    max_ms=round(max(samples), 4),
                    peak_process_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    profile, fraction, space = probe()
    if space < 128 << 20:
        raise SystemExit("insufficient test space")
    print(json.dumps(dict(python=platform.python_version(), budget=asdict(profile),
                          synthetic=[measure(".", n) for n in (1000, 10000, 100000)]), indent=2))
