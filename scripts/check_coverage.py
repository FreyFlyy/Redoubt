# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""Verify statement and branch coverage thresholds from a coverage.py JSON report."""

import json
import sys
from pathlib import Path

STATEMENT_THRESHOLD = 90.0
BRANCH_THRESHOLD = 80.0


def _percentage(covered: int, total: int) -> float:
    return 100.0 if total == 0 else covered / total * 100.0


def main(argv: list[str]) -> int:
    report_path = Path(argv[1]) if len(argv) > 1 else Path("coverage.json")
    with report_path.open(encoding="utf-8") as report_file:
        totals = json.load(report_file)["totals"]

    statements_total = totals["num_statements"]
    statements_covered = totals["covered_lines"]
    statements = _percentage(statements_covered, statements_total)

    branches_total = totals["num_branches"]
    branches_covered = totals["covered_branches"]
    branches = _percentage(branches_covered, branches_total)

    print(f"Statement coverage: {statements:.2f}% ({statements_covered}/{statements_total})")
    print(f"Branch coverage: {branches:.2f}% ({branches_covered}/{branches_total})")

    failed = False
    if statements < STATEMENT_THRESHOLD:
        print(
            f"Statement coverage {statements:.2f}% is below the required {STATEMENT_THRESHOLD:.0f}%",
            file=sys.stderr,
        )
        failed = True
    if branches < BRANCH_THRESHOLD:
        print(
            f"Branch coverage {branches:.2f}% is below the required {BRANCH_THRESHOLD:.0f}%",
            file=sys.stderr,
        )
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
