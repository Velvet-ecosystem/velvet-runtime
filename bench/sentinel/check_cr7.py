"""Optional desktop compiler check, separate from board acceptance."""
import base64
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    fixture = json.loads((HERE/"cr6_vector.json").read_text())
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder)/"check"
        subprocess.run(["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        str(HERE/"check_cr7.c"), "-o", str(output)], check=True)
        subprocess.run([str(output)], input=base64.b64decode(fixture["response"], validate=True),
                       check=True, timeout=20)
