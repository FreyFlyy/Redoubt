# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Tests for scripts/check_new_code_coverage.py."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_new_code_coverage.py"
SPEC = importlib.util.spec_from_file_location("check_new_code_coverage", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_added_lines_from_diff_parses_new_and_modified_files():
    diff = """\
diff --git a/redoubt/a.py b/redoubt/a.py
--- a/redoubt/a.py
+++ b/redoubt/a.py
@@ -10,2 +10,1 @@
-old1
-old2
+new1
@@ -30,0 +32,2 @@
+added1
+added2
@@ -40,2 +42,3 @@
 context1
-old
+new2
 context2
diff --git a/tests/test_x.py b/tests/test_x.py
--- a/tests/test_x.py
+++ b/tests/test_x.py
@@ -1 +1,2 @@
+ignored
"""
    assert MODULE.added_lines_from_diff(diff) == {"redoubt/a.py": {10, 32, 33, 43}}


def test_evaluate_new_code_coverage_restricts_to_changed_lines():
    coverage = {
        "files": {
            "redoubt/a.py": {
                "executed_lines": [10, 11, 13],
                "missing_lines": [12, 14],
                "executed_branches": [[11, 12], [11, 13]],
                "missing_branches": [[11, 14]],
            }
        }
    }
    rows, totals = MODULE.evaluate_new_code_coverage(coverage, {"redoubt/a.py": {11, 12, 13}})
    assert rows == [
        {
            "path": "redoubt/a.py",
            "statements_total": 3,
            "statements_covered": 2,
            "branches_total": 3,
            "branches_covered": 2,
        }
    ]
    assert totals == {
        "statements_total": 3,
        "statements_covered": 2,
        "branches_total": 3,
        "branches_covered": 2,
    }


def test_evaluate_new_code_coverage_fails_closed_when_file_is_missing():
    with pytest.raises(ValueError, match=r"redoubt/missing\.py"):
        MODULE.evaluate_new_code_coverage({"files": {}}, {"redoubt/missing.py": {1, 2}})


def test_cli_uses_diff_against_base(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "redoubt").mkdir()
    source = repo / "redoubt" / "sample.py"
    source.write_text("a = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=repo, check=True)
    source.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-qam", "change"], cwd=repo, check=True)

    report = tmp_path / "coverage.json"
    report.write_text(
        json.dumps(
            {
                "files": {
                    "redoubt/sample.py": {
                        "executed_lines": [1, 2],
                        "missing_lines": [3],
                        "executed_branches": [],
                        "missing_branches": [],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(report),
            "--base",
            "HEAD~1",
            "--head",
            "HEAD",
            "--diff-mode",
            "two-dot",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "New code statement coverage: 50.00% (1/2)" in result.stdout
    assert "below the required 90%" in result.stderr
