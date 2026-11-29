#!/usr/bin/env python3
"""Compatibility alias — the battery now runs under pytest.

    pytest tests/                  everything (live tests skip if no endpoint)
    pytest -m "not live" tests/    unit tests only
    python3 tests/run_battery.py   same as the first form
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _pytest_argv():
    if shutil.which("pytest"):
        return ["pytest", "-q", "tests/"] + sys.argv[1:]
    for py in (sys.executable, "/usr/bin/python3"):
        probe = subprocess.run([py, "-c", "import pytest"],
                               capture_output=True)
        if probe.returncode == 0:
            return [py, "-m", "pytest", "-q", "tests/"] + sys.argv[1:]
    sys.exit("pytest not found: pip install pytest (or pacman -S python-pytest)")


if __name__ == "__main__":
    sys.exit(subprocess.run(_pytest_argv(), cwd=ROOT).returncode)
