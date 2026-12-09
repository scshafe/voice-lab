"""A hard time bound on every verify step (review #155, Q5b; scripts/bounded-step).

The desktop suite once hung for 2.7 days with nothing to stop it. Each pytest step of
scripts/verify now runs under scripts/bounded-step, which stops the step's whole process group
with SIGABRT past its bound, so faulthandler prints every thread's traceback, and fails.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "scripts" / "verify"
BOUNDED = ROOT / "scripts" / "bounded-step"

pytestmark = pytest.mark.skipif(
    shutil.which("timeout") is None and shutil.which("gtimeout") is None,
    reason="needs GNU timeout (coreutils)",
)


def _logical_lines(text: str) -> list[str]:
    """The script's commands, continuation lines joined, comments dropped."""
    lines: list[str] = []
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        current += line.removesuffix("\\").strip() + " "
        if not line.endswith("\\"):
            lines.append(current.strip())
            current = ""
    return lines


def test_every_pytest_step_of_verify_is_bounded() -> None:
    steps = [line for line in _logical_lines(VERIFY.read_text()) if "-m pytest" in line]
    assert len(steps) == 4
    for step in steps:
        assert step.startswith("scripts/bounded-step "), step
        limit = step.split()[1]
        assert limit.endswith("m") and 1 <= int(limit[:-1]) <= 30, step


def _bounded(*arguments: str, timeout: float = 90) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BOUNDED), *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={**os.environ, "PYTHONFAULTHANDLER": "1"},
    )


def test_a_step_past_its_bound_is_stopped_with_every_processs_traceback(tmp_path: Path) -> None:
    # A parent and the child it waits on both hang, as pytest and an xdist worker would.
    child = tmp_path / "child.py"
    child.write_text("import time\ntime.sleep(120)\n")
    child_errors = tmp_path / "child.err"
    # The child writes to its own file, so the two tracebacks do not interleave.
    parent = (
        "import subprocess, sys\n"
        f"with open({str(child_errors)!r}, 'w') as errors:\n"
        f"    subprocess.run([sys.executable, {str(child)!r}], stderr=errors)\n"
    )
    started = time.monotonic()
    result = _bounded("2s", "the hung step", sys.executable, "-c", parent)
    assert time.monotonic() - started < 30
    assert result.returncode == 124
    assert "verify: the hung step did not finish within 2s and was stopped" in result.stderr
    # Both processes printed their traceback: the parent's wait and the child's sleep.
    assert "Fatal Python error: Aborted" in result.stderr, result.stderr
    assert "in communicate" in result.stderr or "in wait" in result.stderr
    errors = child_errors.read_text()
    assert "Fatal Python error: Aborted" in errors and 'child.py", line 2' in errors, errors


def test_a_steps_own_status_passes_through() -> None:
    assert _bounded("30s", "a step", "sh", "-c", "exit 0").returncode == 0
    assert _bounded("30s", "a step", "sh", "-c", "exit 5").returncode == 5
    assert _bounded("30s", "a step").returncode == 64
