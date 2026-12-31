# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Verify statement and branch coverage thresholds for lines changed relative to a base revision."""

import argparse
import codecs
import json
import re
import subprocess
import sys
from pathlib import Path

STATEMENT_THRESHOLD = 90.0
BRANCH_THRESHOLD = 80.0

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _percentage(covered: int, total: int) -> float:
    return 100.0 if total == 0 else covered / total * 100.0


def _diff_path(raw_path: str) -> str:
    """Normalize a +++ header path (trailing tab and optional C-style quoting)."""
    path = raw_path.rstrip("\t")
    if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
        try:
            path = codecs.escape_decode(path[1:-1].encode("utf-8"))[0].decode("utf-8")
        except (ValueError, UnicodeDecodeError) as error:
            raise ValueError(f"Cannot decode diff path {raw_path!r}: {error}") from error
    return path


def added_lines_from_diff(diff_text: str) -> dict[str, set[int]]:
    """Map changed Python files under redoubt/ to their added/modified line numbers."""
    added: dict[str, set[int]] = {}
    current: str | None = None
    in_hunk = False
    new_line = 0
    for raw_line in diff_text.split("\n"):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if line.startswith("diff --git "):
            in_hunk = False
        elif not in_hunk and line.startswith("+++ "):
            path = _diff_path(line[4:])
            if path == "/dev/null":
                current = None
                continue
            if path.startswith("b/"):
                path = path[2:]
            current = path if path.startswith("redoubt/") and path.endswith(".py") else None
            if current is not None:
                added.setdefault(current, set())
        elif line.startswith("@@") and current is not None:
            match = _HUNK_RE.match(line)
            if match is None:
                in_hunk = False
                continue
            new_line = int(match.group(1))
            in_hunk = True
        elif in_hunk and current is not None:
            if line.startswith("+"):
                added[current].add(new_line)
                new_line += 1
            elif line.startswith(" "):
                new_line += 1
    return added


def git_diff_added_lines(base: str, head: str, mode: str = "three-dot") -> dict[str, set[int]]:
    """Return added/modified lines in redoubt/*.py between base and head."""
    separator = ".." if mode == "two-dot" else "..."
    revision_range = f"{base}{separator}{head}"
    result = subprocess.run(
        [
            "git",
            "-c",
            "core.quotePath=false",
            "diff",
            "--unified=0",
            "--no-color",
            "--no-ext-diff",
            "--diff-filter=AMR",
            revision_range,
            "--",
            "redoubt",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git diff failed for {revision_range}")
    return added_lines_from_diff(result.stdout)


def evaluate_new_code_coverage(coverage_data: dict, added: dict[str, set[int]]) -> tuple[list[dict], dict]:
    """Compute statement and branch coverage restricted to added/modified lines."""
    files = coverage_data.get("files", {})
    rows: list[dict] = []
    totals = {
        "statements_total": 0,
        "statements_covered": 0,
        "branches_total": 0,
        "branches_covered": 0,
    }
    missing_files = []
    for path, changed_lines in sorted(added.items()):
        if not changed_lines:
            continue
        data = files.get(path)
        if data is None:
            missing_files.append(path)
            continue
        executed = set(data.get("executed_lines", []))
        missing = set(data.get("missing_lines", []))
        statements = executed | missing
        new_statements = changed_lines & statements
        covered_statements = new_statements & executed

        executed_branches = [tuple(branch) for branch in data.get("executed_branches", [])]
        missing_branches = [tuple(branch) for branch in data.get("missing_branches", [])]
        covered_branches = sum(1 for source, _target in executed_branches if source in changed_lines)
        total_branches = covered_branches + sum(1 for source, _target in missing_branches if source in changed_lines)

        if not new_statements and not total_branches:
            continue
        rows.append(
            {
                "path": path,
                "statements_total": len(new_statements),
                "statements_covered": len(covered_statements),
                "branches_total": total_branches,
                "branches_covered": covered_branches,
            }
        )
        totals["statements_total"] += len(new_statements)
        totals["statements_covered"] += len(covered_statements)
        totals["branches_total"] += total_branches
        totals["branches_covered"] += covered_branches
    if missing_files:
        raise ValueError(f"Changed files missing from coverage report: {', '.join(missing_files)}")
    return rows, totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", default="coverage.json", help="coverage.py JSON report")
    parser.add_argument("--base", required=True, help="Base revision/ref to diff against")
    parser.add_argument("--head", default="HEAD", help="Head revision/ref (default: HEAD)")
    parser.add_argument(
        "--diff-mode",
        choices=("three-dot", "two-dot"),
        default="three-dot",
        help="Diff mode: three-dot (merge-base, PRs) or two-dot (direct base..head, pushes)",
    )
    args = parser.parse_args(argv)

    try:
        coverage_data = json.loads(Path(args.report).read_text(encoding="utf-8"))
        added = git_diff_added_lines(args.base, args.head, mode=args.diff_mode)
        rows, totals = evaluate_new_code_coverage(coverage_data, added)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot compute new-code coverage: {error}", file=sys.stderr)
        return 2

    for row in rows:
        statement_pct = _percentage(row["statements_covered"], row["statements_total"])
        branch_pct = _percentage(row["branches_covered"], row["branches_total"])
        print(
            f"{row['path']}: statements {row['statements_covered']}/{row['statements_total']} "
            f"({statement_pct:.2f}%), branches {row['branches_covered']}/{row['branches_total']} ({branch_pct:.2f}%)"
        )

    statements = _percentage(totals["statements_covered"], totals["statements_total"])
    branches = _percentage(totals["branches_covered"], totals["branches_total"])
    print(
        f"New code statement coverage: {statements:.2f}% ({totals['statements_covered']}/{totals['statements_total']})"
    )
    print(f"New code branch coverage: {branches:.2f}% ({totals['branches_covered']}/{totals['branches_total']})")

    failed = False
    if statements < STATEMENT_THRESHOLD:
        print(
            f"New code statement coverage {statements:.2f}% is below the required {STATEMENT_THRESHOLD:.0f}%",
            file=sys.stderr,
        )
        failed = True
    if branches < BRANCH_THRESHOLD:
        print(
            f"New code branch coverage {branches:.2f}% is below the required {BRANCH_THRESHOLD:.0f}%",
            file=sys.stderr,
        )
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
