"""Run current pytest, all JS contracts, and the isolated legacy HTTP smoke test."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, check=True)
for path in sorted((ROOT / "tests").glob("*.js")):
    subprocess.run(["node", str(path)], cwd=ROOT, check=True, timeout=30)
subprocess.run([sys.executable, "tests/test_engine_retouch.py"], cwd=ROOT, check=True, timeout=60)
