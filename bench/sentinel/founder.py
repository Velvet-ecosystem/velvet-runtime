"""Read-only Linux preflight. Python 3.8 syntax, standard library only."""
import argparse
import datetime
import json
import hashlib
import math
import os
from pathlib import Path
import platform
import sys
import time
from importlib import metadata

ROOT = Path(__file__).resolve().parent
GATES = ("board_identity", "isolated_bench", "runtime_posture", "network_boundaries",
         "emergency_independence", "performance", "restart_recovery", "vault_identity")
PROFILE = ("enp2s0", "enp3s0", "wlp4s0")
LIMIT = 1024*1024


def unique(pairs):
    result = {}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate field")
        result[k] = v
    return result


def load(path):
    with Path(path).open("rb") as f:
        raw = f.read(LIMIT+1)
    if len(raw) > LIMIT:
        raise ValueError("oversize")
    obj = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    if type(obj) is not dict:
        raise ValueError("expected object")
    return obj


def tier(version):
    if (3,8) <= version < (3,10):
        return "baseline"
    if (3,10) <= version < (3,13):
        return "preferred"
    return "outside-candidate"


def boot_tag():
    try:
        data = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    except OSError:
        return None
    if len(data) != 36:
        return None
    return hashlib.sha256(b"velvet-s10/"+data).hexdigest()


def probe():
    try:
        crypto = metadata.version("cryptography")
    except metadata.PackageNotFoundError:
        crypto = None
    interfaces = {}
    for interface in PROFILE:
        try:
            state = (Path("/sys/class/net")/interface/"operstate").read_text().strip()
            interfaces[interface] = state if state in ("up","down","dormant") else "unknown"
        except OSError:
            interfaces[interface] = "unobserved"
    try:
        memory = int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1])//1024
    except (OSError, ValueError, IndexError):
        memory = None
    return dict(platform=sys.platform, architecture=platform.machine(), python=platform.python_version(),
                runtime_candidate=tier(sys.version_info[:2]), crypto_pin_present=crypto=="50.0.0",
                memory_mib=memory, visible_cpu_count=os.cpu_count(), reference_interfaces=interfaces)


def snapshot_ok(s):
    if type(s) is not dict or s.get("schema") != "velvet.runtime.first_boot_snapshot.v1":
        return False
    captured = s.get("captured_at")
    return (type(captured) in (int,float) and 0 <= time.time()-captured <= 3600
            and type(s.get("host")) is dict and bool(platform.node())
            and s["host"].get("hostname") == platform.node()
            and type(s.get("doctor")) is dict
            and s["doctor"].get("ready") is True and s.get("actuation_performed") is False)


def bench_ok(r):
    if (type(r) is not dict or r.get("status") != "FULL_BENCH_PASS"
            or r.get("runtime_requested") is not True or r.get("deployment_authorized") is not False
            or not boot_tag() or r.get("boot_tag") != boot_tag()
            or r.get("platform") != "linux" or type(r.get("suites")) is not dict):
        return False
    expected = load(ROOT/"cases.json")
    if set(r["suites"]) != set(expected) or set(expected) != {"standalone","handoff","runtime"}:
        return False
    for name, ids in expected.items():
        s = r["suites"][name]
        if not ids or type(s) is not dict or s.get("ok") is not True or "error" in s:
            return False
        if any(type(s.get(k)) is not int or s[k]!=len(ids) for k in ("expected","ran","passed")):
            return False
        if any(s.get(k)!=[] for k in ("extra","missing","duplicates")) or s.get("problems")!={}:
            return False
        for k in ("peak_rss_kib","elapsed_seconds"):
            v = s.get(k)
            if type(v) not in (float,int) or not math.isfinite(v) or v <= 0:
                return False
    return True


def assess(host, snap, bench, evidence):
    checks = {"linux":host["platform"]=="linux",
              "candidate_python":host["runtime_candidate"] in ("baseline","preferred"),
              "snapshot_fields":snapshot_ok(snap),
              "regression_report":bench_ok(bench) and bench.get("architecture")==host["architecture"]}
    for gate in GATES:
        row = evidence.get(gate)
        checks[gate] = (type(row) is dict and row.get("result")=="pass"
                        and type(row.get("reference")) is str and bool(row["reference"].strip()))
    if set(evidence) - set(GATES):
        checks["unrecognized_gate"] = False
    return {"status":"REVIEW_REQUIRED" if all(checks.values()) else "HOLD",
            "deployment_authorized":False, "host":host, "checks":checks,
            "outstanding":[k for k,v in checks.items() if not v]}


def main():
    parser = argparse.ArgumentParser()
    for name in ("snapshot","bench","evidence"):
        parser.add_argument("--"+name, type=Path)
    args = parser.parse_args()
    try:
        inputs = [load(path) if path else {} for path in (args.snapshot,args.bench,args.evidence)]
        report = assess(probe(), *inputs)
    except (OSError,ValueError,OverflowError,RecursionError,TypeError):
        report = dict(status="HOLD",deployment_authorized=False,error="Invalid or unavailable input")
    report["utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    print(json.dumps(report,indent=2))
    return 0 if report["status"]=="REVIEW_REQUIRED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
