"""Local Linux regression runner. Only run against trusted, reviewed test code."""
import argparse
import collections
import json
import os
from pathlib import Path
import platform
import resource
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent
GROUPS = ("standalone", "handoff", "runtime")
SEED = 20261228


def verdict(expected, completed, passed, problems):
    return (bool(expected) and len(set(expected)) == len(expected)
            and collections.Counter(expected) == collections.Counter(completed)
            and collections.Counter(expected) == collections.Counter(passed)
            and not problems)


class Record(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.seen = []
        self.passed = []

    def startTest(self, test):
        self.seen.append(test.id())
        super().startTest(test)

    def addSuccess(self, test):
        self.passed.append(test.id())
        super().addSuccess(test)


def run_group(group, expected, runtime):
    if group == "standalone":
        tests = unittest.defaultTestLoader.discover(str(ROOT))
    else:
        for name in ("services/local_intent_gateway.py", "services/court_intent.py",
                     "services/request_origin.py"):
            if not (runtime / name).is_file():
                raise FileNotFoundError(name)
        sys.path.insert(0, str(runtime))
        if group == "handoff":
            tests = unittest.defaultTestLoader.discover(str(ROOT / "integration"))
        else:
            sys.path.insert(0, str(runtime / "tests"))
            tests = unittest.defaultTestLoader.loadTestsFromNames(
                ["test_gateway_request_origin", "test_local_intent_gateway"])
    r = Record()
    r.startTestRun()
    tests.run(r)
    r.stopTestRun()
    problems = {kind: [t.id() for t, _ in getattr(r, kind)] for kind in
                ("errors", "failures", "skipped", "expectedFailures")}
    problems["unexpectedSuccesses"] = [t.id() for t in r.unexpectedSuccesses]
    problems = {k:v for k,v in problems.items() if v}
    return dict(ok=verdict(expected, r.seen, r.passed, problems),
                expected=len(expected), ran=len(r.seen), passed=len(r.passed),
                missing=sorted(set(expected)-set(r.seen)),
                extra=sorted(set(r.seen)-set(expected)),
                duplicates=sorted(k for k,v in collections.Counter(r.seen).items() if v>1),
                problems=problems, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                cpu_seconds=round(time.process_time(), 4))


def supervise(group, runtime, timeout):
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp)/"out.json"
        cmd = [sys.executable, "-B", str(ROOT/"acceptance.py"), "--worker", group,
               "--output", str(output)]
        if runtime:
            cmd.extend(["--runtime", str(runtime)])
        p = subprocess.Popen(cmd, cwd=ROOT, start_new_session=True)
        try:
            code = p.wait(timeout=timeout)
            result = (json.loads(output.read_text()) if code == 0 and output.exists()
                      else dict(ok=False, error="worker failed", exit_code=code))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            result = dict(ok=False, error="timeout")
    result["elapsed_seconds"] = round(time.monotonic()-start, 4)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--worker", choices=GROUPS, help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    if args.worker:
        cases = json.loads((ROOT/"cases.json").read_text())
        result = run_group(args.worker, cases[args.worker], args.runtime)
        args.output.write_text(json.dumps(result))
        return 0
    if args.timeout < 1:
        parser.error("timeout must be positive")
    path = Path("acceptance.json")
    path.write_text('{"status":"INCOMPLETE"}\n')
    runtime = args.runtime.resolve() if args.runtime else None
    results = {g:supervise(g, runtime, args.timeout) for g in (GROUPS if runtime else GROUPS[:1])}
    ok = all(v["ok"] for v in results.values())
    status = ("FULL_BENCH_PASS" if runtime else "STANDALONE_PASS") if ok else "FAIL"
    from founder import boot_tag
    report = dict(boot_tag=boot_tag(), status=status, runtime_requested=bool(runtime), deployment_authorized=False,
                  python=platform.python_version(), architecture=platform.machine(),
                  platform=sys.platform, seed=SEED, suites=results)
    rendered = json.dumps(report, indent=2)
    path.write_text(rendered+"\n")
    print(rendered)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
