# Redoubt v2.3.5-rc.3

This release candidate is a code-quality, CI and release-process update on top of v2.3.5-rc.2. It contains no new application features and no database schema, dependency or wire-format changes: existing identities, databases, settings and contacts continue to work.

## Improvements

### Code quality and linting

- Added Ruff configuration to `pyproject.toml`: line length 120, target Python 3.12, lint rule families `E`, `F`, `I`, `UP`, `B`, `BLE`, `C4`, `PIE`, `PERF` and `RUF`, with double quotes and space indentation for formatting.
- PR Tests and the release workflow (`build-release.yml`) now run the same `Test suite` checks: pinned `ruff==0.14.10` with `ruff check .` and `ruff format --check .`, exact Python version verification, crypto backend output, compile check with warnings as errors, pytest with coverage ≥ 90 and JUnit XML, Atheris fuzzers, SonarCloud (when credentials are available), and `junit.xml`/`coverage.xml` report upload. Any lint or formatting violation fails the job before tests. PR Tests also runs the same `Security scans` job as releases (`pip-audit -r requirements.txt` and `bandit -r redoubt --skip B104`, all severities). Intentional low-severity Bandit patterns and the validated HTTPS URL open are annotated in source with `# nosec` and a justification.
- Reformatted the Python source, tests and `scripts/llm_pr_review.py` to the Ruff style and cleaned them to comply with the selected rules: sorted imports, modern Python 3.12 syntax (`X | None` annotations, `removesuffix`, `yield from`), removed unused imports and redundant `pass` statements, added `ClassVar` annotations for class-level Textual bindings and themes, and collapsed nested conditions.
- Exception handling is cleaner: `raise ... from` chaining is used consistently, base64 validation in the protocol and contact PubKey loading catches only `TypeError`/`ValueError`, and `logger.exception` messages no longer repeat the exception text (the traceback is still logged).
- `ARCHITECTURE.md` now documents the Ruff configuration and CI enforcement.
- Added a weekly `.github/workflows/deprecation-check.yml` workflow that runs the full test suite with `DeprecationWarning` and `PendingDeprecationWarning` treated as errors, so deprecated Python/dependency APIs are detected even without a pull request.

### Release tooling and process documentation

- Added `developers/PR_a_release.sh`: it commits the three release files (`RELEASE_NOTES.md`, `pyproject.toml`, `redoubt/__init__.py`) as `Prepare vX.Y.Z[-rc.N]`, pushes the `prepare/` branch and opens the release PR with the `release` label, without merging or tagging. It validates branch, file scope, version declarations, notes heading, previous tag and tag availability before making any change.
- Reworked `developers/promote_rc_to_stable.sh` to run after the stable PR is squash-merged: it checks that `main` is clean and equal to `origin/main`, that `HEAD` is a single commit on top of the validated RC, that only the three release files changed with one changed line in each version file, and verifies versions and the notes heading. It then creates and pushes the annotated stable tag with the `Validated-RC` trailer and verifies it with `p6_verify_tag.sh`.
- Updated `RELEASE_WORKFLOW.md`, `RELEASE_STRUCTURE.md` and `developers/DOCUMENTATION.md` for the PR-based release preparation: release branches `prepare/vX.Y.Z[-rc.N]`, squash merges, branch protection and required checks, the single-maintainer review rule, and the distinction between candidate notes (changes since the previous RC or stable) and stable notes (changes since the previous stable).
- Documentation corrections: Windows builds run on GitHub-hosted `windows-2022`, with Windows 10 22H2 compatibility established by manual post-publication verification, and build provenance verification is described as optional.

## Testing

- Full test suite: **900 passed** (same count as v2.3.5-rc.2). No test was added or removed; existing tests were reformatted and cleaned to satisfy Ruff.
- No runtime or build dependency changes. Ruff `0.14.10` is installed in the PR Tests and release workflows.

## Compatibility

**Full backward compatibility with v2.3.5-rc.2:**

- No application feature, database schema change, wire-format change or dependency version change. Existing identities, databases, settings and contacts continue to work.
- Release artifact names follow the release candidate version: `Redoubt-2.3.5-rc.3-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.5-rc.3-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
