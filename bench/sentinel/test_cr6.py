import base64
import json
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives.serialization import load_der_public_key
from cr6_interop import challenge
from rotation import commit, prepare, recovery_pin
from cr6 import Founder, StatusRegistry, ZONES, respond
from devices import enrollment, revocation
from signature_provider import generate_test_key, verify


class CrossSurface(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.owner = generate_test_key()
        self.keys = {name: generate_test_key() for name in ZONES}
        self.args = Path(folder.name)/"bench.db", "bench", self.owner.public_key().public_bytes_raw()
        self.reg = StatusRegistry.provision(*self.args)
        self.now = 0
        self.reg.clock = lambda: self.now
        for name, key in self.keys.items():
            pub = key.public_key().public_bytes_raw()
            msg = enrollment("bench", name, pub, "observe")
            self.reg.enroll(name, pub, "observe", self.owner.sign(msg),
                            key.sign(b"device-proof/" + msg))
        backup = generate_test_key().public_key().public_bytes_raw()
        pin = recovery_pin("bench", self.args[2], backup)
        self.reg.initialize(recovery_key=backup, recovery_consent=self.owner.sign(pin))
        self.routes = {name: name for name in self.keys}
        self.host = Founder(self.reg, self.routes)

    def start(self, name="ios"):
        return self.host.begin(name, name, "session", "status")

    def reply(self, frame, name="ios"):
        key = self.keys[name]
        return respond(frame, "bench", name, key.public_key().public_bytes_raw(),
                       "session", "status", key.sign)

    def finish(self, response, name="ios"):
        return self.host.finish(name, name, "session", response)

    def test_profiles(self):
        self.assertEqual(set(self.keys), {"android", "ios", "wearable", "home", "hive"})
        for name in self.keys:
            with self.subTest(name=name):
                response = self.reply(self.start(name), name)
                self.assertEqual(len(response), 3378)
                result = self.finish(response, name)
                self.assertEqual((result.peer, result.route), (name, "runtime-status"))
                self.assertTrue(result.remote)
                self.assertFalse(result.physical_presence)
                self.assertIsNone(self.finish(response, name))

    def test_ingress(self):
        self.routes["ios"] = "android"
        self.assertIsNone(self.host.begin("ios", "android", "session", "status"))
        response = self.reply(self.start())
        self.assertIsNone(self.host.finish("ios", "android", "session", response))
        self.assertIsNone(self.finish(response, "android"))
        self.assertIsNone(self.host.finish("ios", "ios", "other", response))
        self.assertIsNotNone(self.finish(response))

    def test_no_arbitrary_signing(self):
        q = self.start()
        pub = self.keys["ios"].public_key().public_bytes_raw()
        for bad in (None, bytearray(q), q[:-1], q+b"x", b"VCR5Q"+q[5:],
                    q.replace(b"runtime-status", b"vehicle-start"), q+b"x"*600,
                    q[:5]+b"!"*64+q[69:]):
            with self.assertRaises(ValueError):
                respond(bad, "bench", "ios", pub, "session", "status", self.fail)
        for field in range(5):
            args = ["bench", "ios", pub, "session", "status"]
            args[field] = self.keys["home"].public_key().public_bytes_raw() if field == 2 else "other"
            with self.assertRaises(ValueError):
                respond(q, *args, self.fail)

    def test_bad_frame(self):
        r = self.reply(self.start())
        for bad in (None, bytearray(r), r[:-1], r+b"x", b"VCR5R"+r[5:],
                    r[:5]+b"!"*64+r[69:], r[:69]+bytes(64)):
            self.assertIsNone(self.finish(bad))
        self.assertIsNone(self.finish(r[:69]+self.keys["home"].sign(b"wrong")))
        self.assertIsNone(self.finish(r))

    def test_expiry(self):
        r = self.reply(self.start())
        self.now = 30
        self.assertIsNone(self.finish(r))

    def test_revocation(self):
        r = self.reply(self.start())
        self.reg.revoke("ios", self.owner.sign(revocation("bench", "ios")))
        self.assertIsNone(self.finish(r))
        self.assertIsNone(self.start())
        self.assertIsNotNone(self.start("home"))

    def test_reboot(self):
        r = self.reply(self.start())
        self.host = Founder(StatusRegistry(*self.args), self.routes)
        self.assertIsNone(self.finish(r))
        self.assertIsNotNone(self.finish(self.reply(self.start())))

    def test_unknown_profile(self):
        with self.assertRaises(ValueError):
            Founder(self.reg, {"ios": "founder"})

    def test_rotation_between_frames(self):
        old = self.reply(self.start())
        new = generate_test_key()
        raw = new.public_key().public_bytes_raw()
        msg, approval = prepare(self.reg, "ios", raw, "rotate")
        commit(self.reg, "ios", raw, "rotate", owner_signature=self.owner.sign(msg),
               enrollment_signature=self.owner.sign(approval),
               witness_signature=self.keys["ios"].sign(b"witness/" + msg),
               replacement_signature=new.sign(b"replacement/" + msg))
        self.assertIsNone(self.finish(old))
        self.keys["ios"] = new
        self.assertIsNotNone(self.finish(self.reply(self.start())))

    def test_public_vector(self):
        data = json.loads(Path(__file__).with_name("cr6_vector.json").read_text())
        der, q, r = [base64.b64decode(data[k], validate=True)
                     for k in ("spki", "request", "response")]
        raw = load_der_public_key(der).public_bytes_raw()
        self.assertEqual(q, challenge(raw))
        self.assertEqual(r[:69], b"VCR6R" + q[5:69])
        verify(raw, r[69:], q[69:])
