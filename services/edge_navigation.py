# SPDX-License-Identifier: GPL-3.0-only
"""Trusted host adapter. Only the host chooses executable, source tree and archive."""
import json
import math
import os
from pathlib import Path
import selectors
import subprocess
import threading
from time import monotonic
from datetime import datetime, timezone
from .board_budget import Pressure, probe
from .optional_work import OptionalWork

_BOOT = ("import runpy,sys;sys.path.append(sys.argv.pop(1));"
         "runpy.run_module('velvet_navigation.edge_query',run_name='__main__')")


def _reply(raw, limit, radius):
    data = json.loads(raw)
    if type(data) is not dict or set(data) != {"version", "matches", "truncated", "nearest_m"}:
        raise ValueError("response schema")
    count, near = data["matches"], data["nearest_m"]
    if (type(data["version"]) is not int or data["version"] != 1
            or type(data["truncated"]) is not bool
            or type(count) is not int or not 0 <= count <= limit):
        raise ValueError("invalid summary")
    if count == 0:
        if near is not None:
            raise ValueError("unexpected distance")
    elif type(near) not in (int, float) or not math.isfinite(near) or not 0 <= near <= radius:
        raise ValueError("invalid distance")
    return data


def _run(command, request, heartbeat, stop, deadline):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={"LC_ALL": "C"}, cwd="/") as child:
        try:
            child.stdin.write(request)
            child.stdin.close()
            raw = bytearray()
            with selectors.DefaultSelector() as sel:
                sel.register(child.stdout, selectors.EVENT_READ)
                while True:
                    if stop.is_set() or monotonic() >= deadline or not heartbeat():
                        raise TimeoutError("navigation interrupted")
                    if not sel.select(.05):
                        continue
                    part = os.read(child.stdout.fileno(), 513)
                    if not part:
                        break
                    raw.extend(part)
                    if len(raw) > 512:
                        raise ValueError("oversized reply")
            if child.wait(timeout=max(0, deadline-monotonic())) != 0:
                raise RuntimeError("navigation unavailable")
            return raw
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()


class EdgeNavigation:
    """Own one instance per RuntimePipeline. Close from the host lifecycle."""
    def __init__(self, pipeline, python, src, archive, *, sample=probe,
                 thermal_ok=lambda: True, timeout=3.0, interval=1.0):
        if not 0 < timeout <= 10 or not .02 <= interval <= 10:
            raise ValueError("invalid timing")
        if not all(Path(p).is_absolute() for p in (python, src, archive)):
            raise ValueError("absolute paths required")
        self.command = [str(python), "-I", "-S", "-c", _BOOT, str(src), str(archive)]
        self.root = Path(archive).parent
        self.sample, self.thermal_ok = sample, thermal_ok
        self.timeout, self.interval = timeout, interval
        self.budget = sample(self.root)[0]
        self.work = OptionalWork(pipeline.resource_coordinator, self.budget, Pressure())
        self.done = threading.Event()
        self.healthy = threading.Event()
        self.last_sample = None
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def _watch(self):
        while not self.done.is_set():
            try:
                profile, available, space = self.sample(self.root)
                ready = self.work.sample(available, space,
                                         profile == self.budget and self.thermal_ok())
            except Exception:
                ready = self.work.sample(0, 0, False)
            self.work.check()
            self.last_sample = monotonic()
            if ready:
                self.healthy.set()
            else:
                self.healthy.clear()
            self.done.wait(self.interval)

    def _available(self):
        return (not self.done.is_set() and self.healthy.is_set()
                and self.thread.is_alive() and self.last_sample is not None
                and monotonic() - self.last_sample <= max(.25, 3*self.interval))

    def nearby(self, frame, east, north, radius, seconds=5):
        if not self._available():
            return None
        if (type(frame) is not str or not frame.strip() or len(frame) > 128
                or any(type(x) not in (int, float) or not math.isfinite(x)
                       for x in (east, north, radius, seconds))
                or not 0 < seconds <= 60 or not 0 < radius <= 10000):
            raise ValueError("invalid search")
        deadline = monotonic() + self.timeout
        def job(heartbeat, stop):
            if not self._available() or monotonic() >= deadline or not heartbeat():
                raise TimeoutError("expired request")
            now = datetime.now(timezone.utc).isoformat()
            payload = json.dumps(dict(now=now, seconds=seconds, frame=frame,
                                      east=east, north=north, radius=radius,
                                      limit=self.budget.hot_rows)).encode()
            summary = _reply(_run(self.command, payload, heartbeat, stop, deadline),
                             self.budget.hot_rows, radius)
            if not self._available() or monotonic() >= deadline or not heartbeat():
                raise TimeoutError("late navigation reply")
            return dict(summary, observed_through=now, authority="none")
        return self.work.submit("navigation", job)

    def close(self):
        self.done.set()
        self.thread.join(timeout=1)
        self.healthy.clear()
        self.work.close()
