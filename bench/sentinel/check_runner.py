"""Exercise the real supervisor against disposable local fixtures."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
NAME = "test_probe.Probe.test_check"


def check():
    probes = {
        "positive": ("pass", None),
        "failure": ("self.fail('synthetic')", "failures"),
        "missing": (None, "missing"),
        "skip": ("self.skipTest('synthetic')", "skipped"),
        "error": ("raise ValueError('synthetic')", "errors"),
        "timeout": ("import time; time.sleep(5)", "timeout"),
        "aborted": ("import os; os._exit(5)", "worker failed"),
    }
    for name, (body, expected) in probes.items():
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            shutil.copy(ROOT / "acceptance.py", path)
            shutil.copy(ROOT / "founder.py", path)
            (path / "cases.json").write_text(json.dumps({"standalone":[NAME]}))
            if body:
                (path/"test_probe.py").write_text(
                    "import unittest\nclass Probe(unittest.TestCase):\n    def test_check(self):\n        "+body+"\n")
            result = subprocess.run([sys.executable,"-B","acceptance.py","--timeout","1" if name=="timeout" else "15"],
                                    cwd=tmp, stdout=subprocess.PIPE, timeout=25)
            report = json.loads((path/"acceptance.json").read_text())
            r = report["suites"]["standalone"]
            if expected is None:
                ok = result.returncode == 0 and report["status"] == "STANDALONE_PASS"
            else:
                ok = result.returncode == 1 and report["status"] == "FAIL" and (
                    r.get("error")==expected or r.get("problems",{}).get(expected)==[NAME]
                    or (expected=="missing" and r.get("missing")==[NAME]))
            if not ok:
                raise RuntimeError(name)
            print(name, "OK")


if __name__ == "__main__":
    check()
