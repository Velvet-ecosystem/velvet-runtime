# SPDX-License-Identifier: GPL-3.0-only
"""Bounded cooperative background work for trusted local callers only."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Event, Lock
from time import monotonic
from math import isfinite
from uuid import uuid4


class OptionalWork:
    """Owner calls sample and check periodically. Jobs get heartbeat and stop."""
    def __init__(self, coordinator, budget, pressure, timeout=10, clock=monotonic):
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("invalid heartbeat timeout")
        self.coordinator, self.pressure = coordinator, pressure
        self.clock, self.timeout = clock, timeout
        self.lock = Lock()
        self.running = {}
        self.closed = False
        self.slots = BoundedSemaphore(budget.workers + budget.queue_slots)
        self.pool = ThreadPoolExecutor(budget.workers) if budget.workers else None
        self.ready = False
        self.generation = 0

    def sample(self, *args):
        with self.lock:
            self.ready = self.pressure.update(*args)
            if not self.ready:
                self.generation += 1
                for _, stop in self.running.values():
                    stop.set()
            return self.ready

    def check(self):
        with self.lock:
            now = self.clock()
            overdue = []
            for owner, (deadline, stop) in self.running.items():
                if now >= deadline:
                    stop.set()
                    overdue.append(owner)
            return tuple(overdue)

    def submit(self, resource, job):
        if not isinstance(resource, str) or not resource.strip():
            raise ValueError("missing optional resource")
        with self.lock:
            if self.closed or not self.ready or not self.pool or not self.slots.acquire(False):
                return None
            try:
                future = self.pool.submit(self._run, self.generation, "optional:" + resource, job)
            except BaseException:
                self.slots.release()
                raise
            future.add_done_callback(lambda _: self.slots.release())
            return future

    def _run(self, generation, resource, job):
        owner = "background:" + uuid4().hex
        stop = Event()
        with self.lock:
            if self.closed or not self.ready or generation != self.generation:
                return "paused"
            deadline = self.clock() + self.timeout
            decision = self.coordinator.acquire(owner_id=owner, resources=(resource,))
            if not decision.granted:
                return "busy"
            self.running[owner] = (deadline, stop)

        def heartbeat():
            with self.lock:
                now = self.clock()
                if owner not in self.running or stop.is_set() or now >= self.running[owner][0]:
                    stop.set()
                    return False
                self.running[owner] = (now + self.timeout, stop)
                return True
        try:
            return job(heartbeat, stop)
        finally:
            # Never reassign a timed-out job's resource until the worker exits.
            with self.lock:
                del self.running[owner]
                self.coordinator.release(owner_id=owner)

    def close(self):
        with self.lock:
            self.closed = True
            for _, stop in self.running.values():
                stop.set()
        if self.pool:
            self.pool.shutdown(wait=True)
