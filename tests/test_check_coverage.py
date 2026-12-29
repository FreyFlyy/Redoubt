# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Tests for scripts/check_coverage.py."""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_coverage.py"


def _run(tmp_path: Path, totals: dict[str, int]) -> subprocess.CompletedProcess[str]:
    report = tmp_path / "coverage.json"
    report.write_text(json.dumps({"totals": totals}), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(report)],
        capture_output=True,
        text=True,
    )


def test_passes_at_thresholds(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        {
            "num_statements": 100,
            "covered_lines": 90,
            "num_branches": 100,
            "covered_branches": 80,
        },
    )
    assert result.returncode == 0
    assert "Statement coverage: 90.00% (90/100)" in result.stdout
    assert "Branch coverage: 80.00% (80/100)" in result.stdout


def test_fails_below_statement_threshold(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        {
            "num_statements": 100,
            "covered_lines": 89,
            "num_branches": 100,
            "covered_branches": 100,
        },
    )
    assert result.returncode == 1
    assert "below the required 90%" in result.stderr


def test_fails_below_branch_threshold(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        {
            "num_statements": 100,
            "covered_lines": 100,
            "num_branches": 100,
            "covered_branches": 79,
        },
    )
    assert result.returncode == 1
    assert "below the required 80%" in result.stderr


def test_handles_zero_branches(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        {
            "num_statements": 10,
            "covered_lines": 10,
            "num_branches": 0,
            "covered_branches": 0,
        },
    )
    assert result.returncode == 0
    assert "Branch coverage: 100.00% (0/0)" in result.stdout
