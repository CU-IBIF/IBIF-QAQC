"""Try a built package: self-test, then the pages (SHR-09). Needs only the standard library.

python packaging/smoke.py dist/ibifqa
"""

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main() -> int:
    program = Path(sys.argv[1]).resolve() / ("ibifqa.exe" if os.name == "nt" else "ibifqa")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env |= {"IBIFQA_LOCAL": str(Path(place) / "own")}
        drive = Path(place) / "drive"
        drive.mkdir()
        done = subprocess.run([program, "selftest", drive], env=env, timeout=300, check=False)
        if done.returncode:
            return 1
        app = subprocess.Popen([program, "app", "--port", "8597", "--no-browser"], env=env)
        try:
            for _ in range(60):
                time.sleep(1)
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8597/_stcore/health") as answer:
                        print("pages:", answer.read().decode())
                        return 0
                except OSError:
                    if app.poll() is not None:
                        break
            print("the pages did not start")
            return 1
        finally:
            app.kill()


if __name__ == "__main__":
    raise SystemExit(main())
