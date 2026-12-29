import ast
import json
from pathlib import Path
import platform
import tempfile
import time
import unittest

import founder as f


class FounderTests(unittest.TestCase):
    def setUp(self):
        self.host = dict(platform="linux",architecture="x86_64",runtime_candidate="baseline")
        self.snap = dict(schema="velvet.runtime.first_boot_snapshot.v1",captured_at=time.time(),
                         host={"hostname":platform.node()},doctor={"ready":True},actuation_performed=False)
        self.report = f.load(f.ROOT/"bench-example.json")
        self.report["boot_tag"] = f.boot_tag()
        for name, ids in f.load(f.ROOT/"cases.json").items():
            self.report["suites"][name].update(expected=len(ids),ran=len(ids),passed=len(ids))
        self.ev = {k:dict(result="pass",reference="fixture") for k in f.GATES}

    def review(self):
        return f.assess(self.host,self.snap,self.report,self.ev)

    def test_never_authorizes(self):
        self.assertEqual(self.review()["status"],"REVIEW_REQUIRED")
        self.assertFalse(self.review()["deployment_authorized"])

    def test_empty(self):
        self.assertEqual(f.assess(self.host,{},{},{})["status"],"HOLD")

    def test_missing_gate(self):
        for k in f.GATES:
            e = dict(self.ev)
            del e[k]
            self.assertIn(k, f.assess(self.host,self.snap,self.report,e)["outstanding"])

    def test_unsafe_snapshot(self):
        for value in (True, 0, "false", None):
            self.assertFalse(f.snapshot_ok(dict(self.snap,actuation_performed=value)))

    def test_bad_doctor(self):
        for value in (False, 1, None, "true"):
            self.assertFalse(f.snapshot_ok(dict(self.snap,doctor={"ready":value})))

    def test_time(self):
        for value in (time.time()-3601,time.time()+500,float('nan')):
            self.assertFalse(f.snapshot_ok(dict(self.snap,captured_at=value)))

    def test_foreign_snapshot(self):
        self.assertFalse(f.snapshot_ok(dict(self.snap,host={"hostname":"different-"+platform.node()})))

    def test_no_private_echo(self):
        self.assertNotIn("fixture",json.dumps(self.review()))

    def test_standalone(self):
        self.assertFalse(f.bench_ok(dict(self.report,boot_tag="foreign")))
        self.report["status"]="STANDALONE_PASS"
        self.assertFalse(f.bench_ok(self.report))

    def test_missing_runtime(self):
        del self.report["suites"]["runtime"]
        self.assertFalse(f.bench_ok(self.report))

    def test_zero_resource_metric(self):
        self.report["suites"]["standalone"]["peak_rss_kib"]=0
        self.assertFalse(f.bench_ok(self.report))

    def test_wrong_count(self):
        self.report["suites"]["standalone"]["passed"]-=1
        self.assertFalse(f.bench_ok(self.report))

    def test_failed_evidence(self):
        self.ev["network_boundaries"]["result"]="fail"
        self.assertEqual(self.review()["status"],"HOLD")

    def test_no_reference(self):
        self.ev["performance"]["reference"]=" "
        self.assertEqual(self.review()["status"],"HOLD")

    def test_lanes(self):
        self.assertEqual([f.tier((3,v)) for v in (7,8,9,10,12,13)],
            ["outside-candidate","baseline","baseline","preferred","preferred","outside-candidate"])

    def test_syntax(self):
        ast.parse((f.ROOT/"founder.py").read_text(),feature_version=(3,8))

    def test_duplicate_fields(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"bad.json"
            p.write_text('{"ok":true,"ok":false}')
            with self.assertRaises(ValueError):
                f.load(p)
