# SPDX-License-Identifier: GPL-3.0-only
"""Advisory optional-work limits. No permission or actuator policy."""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil


@dataclass(frozen=True)
class Budget:
    profile: str
    workers: int
    queue_slots: int
    hot_rows: int
    map_bytes: int


def budget(memory_mib, cores):
    if any(type(n) is not int or n < 1 for n in (memory_mib, cores)):
        raise ValueError("positive integer resources required")
    if memory_mib < 256:
        return Budget("micro", 0, 0, 0, 0)
    if memory_mib < 768:
        return Budget("tiny", 1, 4, 64, 1 << 20)
    if memory_mib < 2048:
        return Budget("light", 1, 8, 256, 4 << 20)
    if memory_mib < 8192 or cores < 4:
        return Budget("standard", min(2, cores), 16, 1024, 16 << 20)
    return Budget("enhanced", min(4, cores), 32, 2048, 32 << 20)


def probe(root=".", proc="/proc/meminfo", group="/sys/fs/cgroup"):
    mem = {}
    for line in Path(proc).read_text().splitlines():
        key, rest = line.split(":", 1)
        if key in ("MemTotal", "MemAvailable"):
            mem[key] = int(rest.split()[0]) * 1024
    total, available = mem["MemTotal"], mem["MemAvailable"]
    cores = len(os.sched_getaffinity(0))
    group = Path(group)
    if (group / "memory.max").exists():
        limit = (group / "memory.max").read_text().strip()
        if limit != "max":
            total = min(total, int(limit))
            available = min(available, max(0, total - int((group / "memory.current").read_text())))
    if (group / "cpu.max").exists():
        quota, period = (group / "cpu.max").read_text().split()
        if quota != "max":
            cores = min(cores, max(1, int(quota) // int(period)))
    return budget(total >> 20, cores), available / total, shutil.disk_usage(root).free


class Pressure:
    """Pause admission immediately. Require three healthy samples to resume."""
    def __init__(self):
        self.healthy = 0

    def update(self, free_fraction, free_bytes, thermal_ok=True):
        if (type(free_fraction) not in (float, int) or not 0 <= free_fraction <= 1
                or type(free_bytes) is not int or thermal_ok is not True
                or free_fraction < .10 or free_bytes < 128 << 20):
            self.healthy = 0
        elif free_fraction >= .20 and free_bytes >= 256 << 20:
            self.healthy = min(3, self.healthy + 1)
        elif self.healthy < 3:
            self.healthy = 0
        return self.healthy == 3
