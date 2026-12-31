"""Read-only inventory of explicit names in tracked HEAD text. No file contents emitted."""
import json
from pathlib import Path
import subprocess
import sys

PATTERN = (r"ed25519|x25519|curve25519|ecdsa|secp256|p-?256\b|\bdsa\b|diffie.?hellman|"
           r"bls12|prime256|ecdh|es256|\brsa\b|ssh-rsa|ml-?dsa|ml-?kem|slh-?dsa")


def scan(root):
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              check=True).stdout
    if Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve() != root.resolve():
        raise ValueError("supply a repository root")
    rev = git("rev-parse", "HEAD").decode().strip()
    try:
        files = git("grep", "-IlziE", PATTERN, rev, "--")
    except subprocess.CalledProcessError as err:
        if err.returncode != 1 or err.stderr:
            raise
        files = b""
    return dict(repo=root.resolve().name, commit=rev,
                candidates=[name.decode().split(":", 1)[1] for name in files.split(b"\0") if name])


if __name__ == "__main__":
    if not sys.argv[1:]:
        sys.exit("supply one or more trusted Git checkout roots")
    print(json.dumps([scan(Path(p)) for p in sys.argv[1:]], indent=2))
