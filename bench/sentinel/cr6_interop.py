"""Optional cross-language fixture. No network or persisted private keys."""
import base64
from pathlib import Path
import subprocess

from cryptography.hazmat.primitives.serialization import load_der_public_key
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey
from cr6 import REQUEST, RESPONSE, expected
from signature_provider import verify

HERE = Path(__file__).resolve().parent


def challenge(raw):
    nonce = b"0123456789abcdef" * 4
    return REQUEST + nonce + expected("bench", "client", raw, "session", "status", nonce)


def main():
    # Fixed nonce only for reproducible encoding examples. Never use in a dispatcher.
    with subprocess.Popen(["node", str(HERE/"cr6_peer.cjs")], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as peer:
        try:
            key = load_der_public_key(base64.b64decode(peer.stdout.readline().strip(), validate=True))
            if not isinstance(key, MLDSA65PublicKey):
                raise ValueError("unexpected fixture key")
            frame = challenge(key.public_bytes_raw())
            line, _ = peer.communicate(base64.b64encode(frame)+b"\n", timeout=10)
            response = base64.b64decode(line.strip(), validate=True)
            if peer.returncode or response[:69] != RESPONSE + frame[5:69]:
                raise ValueError("unexpected response")
            verify(key.public_bytes_raw(), response[69:], frame[69:])
        finally:
            if peer.poll() is None:
                peer.kill()
    print("Node signer to Python verifier OK")
    subprocess.run(["node", str(HERE/"cr6_peer.cjs"), "--verify"],
                   input=(HERE/"cr6_vector.json").read_bytes(), check=True, timeout=10)
    print("Python fixture to Node verifier OK")


if __name__ == "__main__":
    main()
