"""Linux bench only. Ephemeral signed status traffic and no external I/O."""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import sys
import tempfile
import time

import cryptography
from cr6 import Founder, REQUEST, RESPONSE, StatusRegistry, respond
from cr7_frames import check_payload, receive, REPLY_SIZE
from devices import enrollment
from isolation import WINDOW
from rotation import recovery_pin
from signature_provider import generate_test_key


def transfer(frame, kind, payload):
    chunks = (frame[i:i+payload] for i in range(0, len(frame), payload))
    return receive(kind, len(frame), chunks, payload)


def summary(samples):
    ordered = sorted(samples)
    n = len(samples)
    return {name: round(ordered[(p*n-1)//100] / 1000, 3)
            for name, p in (("p50", 50), ("p95", 95), ("max", 100))}


def public(key):
    return key.public_key().public_bytes_raw()


def measure(payload=244, rounds=256):
    check_payload(payload)
    if type(rounds) is not int or not 1 <= rounds <= 2048:
        raise ValueError("rounds must be 1 through 2048")
    if sys.platform != "linux":
        raise RuntimeError("Linux RSS accounting required")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)/"cr7.db"
        owner = generate_test_key()
        reg = StatusRegistry.provision(path, "bench", public(owner))
        keys = {}
        for i in range(8):
            peer = "node-" + str(i)
            key = generate_test_key()
            pub = public(key)
            msg = enrollment("bench", peer, pub, "observe")
            reg.enroll(peer, pub, "observe", owner.sign(msg), key.sign(b"device-proof/"+msg))
            keys[peer] = (pub, key.sign)
        backup = public(generate_test_key())
        pin = recovery_pin("bench", public(owner), backup)
        reg.initialize(recovery_key=backup, recovery_consent=owner.sign(pin))
        host = Founder(reg, {peer: "hive" for peer in keys})
        # Simulate idle intervals only between completed batches. Real time
        # still elapses inside every exchange. No production limits are edited.
        idle = 0
        reg.clock = lambda: time.monotonic() + idle
        stages = {k: [] for k in ("begin", "request_copy", "respond", "reply_copy", "finish", "total")}
        cpu = []
        for i in range(-8, rounds):
            if i % 32 == 0:
                idle += WINDOW + 1
            peer = "node-" + str(i % 8)
            pub, sign = keys[peer]
            start = time.process_time_ns()
            times = [time.perf_counter_ns()]
            q = host.begin(peer, "hive", "session", "status")
            times.append(time.perf_counter_ns())
            if q is None:
                raise RuntimeError("challenge refused")
            request = transfer(q, REQUEST, payload)
            times.append(time.perf_counter_ns())
            r = respond(request, "bench", peer, pub, "session", "status", sign)
            times.append(time.perf_counter_ns())
            response = transfer(r, RESPONSE, payload)
            times.append(time.perf_counter_ns())
            result = host.finish(peer, "hive", "session", response)
            times.append(time.perf_counter_ns())
            elapsed = time.process_time_ns() - start
            if (result is None or result.peer != peer or result.route != "runtime-status"
                    or result.physical_presence or not result.remote or reg.pending):
                raise RuntimeError("invalid observation or pending state")
            if i >= 0:
                cpu.append(elapsed)
                for name, a, b in zip(list(stages)[:-1], times[:-1], times[1:], strict=True):
                    stages[name].append(b-a)
                stages["total"].append(times[-1]-times[0])
        return dict(schema="velvet-cr7-v1", deployment_authorized=False,
                    architecture=platform.machine(), python=platform.python_version(),
                    cryptography=cryptography.__version__, affinity_count=len(os.sched_getaffinity(0)),
                    rounds=rounds, warmups=8, peers=len(keys), simulated_idle=True,
                    network=False, payload_bytes=payload, request_bytes=len(q), reply_bytes=len(r),
                    request_chunks=(len(q)+payload-1)//payload,
                    reply_chunks=(len(r)+payload-1)//payload,
                    registry_bytes=path.stat().st_size,
                    stage_us={k: summary(v) for k, v in stages.items()},
                    process_cpu_us=summary(cpu),
                    peak_process_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=int, default=244, help=f"usable bytes, 1 to {REPLY_SIZE}")
    parser.add_argument("--rounds", type=int, default=256)
    args = parser.parse_args()
    try:
        print(json.dumps(measure(args.payload, args.rounds), indent=2))
    except ValueError as error:
        parser.error(str(error))
