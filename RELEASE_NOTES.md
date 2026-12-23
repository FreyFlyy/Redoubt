# Redoubt v2.3.4-rc.2

No application runtime or protocol changes have been made since v2.3.4-rc.1: this candidate enables SonarCloud CI-based analysis with Python coverage reporting and updates the test workflow accordingly. Application behaviour, database schema, wire format, runtime dependencies and artifacts are unchanged.

## Improvements

### CI and SonarCloud coverage

- Added `sonar-project.properties` for project `FreyFlyy_Redoubt` (organization `freyflyy`), configuring `redoubt` as source, `tests` as test sources, Python 3.12, and `coverage.xml` as the Cobertura coverage report path.
- `.github/workflows/pr_tests.yml` now generates `coverage.xml` via pytest-cov and runs the pinned `SonarSource/sonarqube-scan-action` (`v9.0.0`) after the tests, importing coverage into SonarCloud. The scan is skipped on pull requests from forks because they do not receive repository secrets.
- The PR Tests workflow runs on pull requests targeting `main` and, on pushes to `main`, only when the pushed commit is associated with a merged pull request. A detection job queries the GitHub API for associated merged PRs, so direct pushes to `main` do not run the test suite while merged PRs still refresh the main-branch SonarCloud analysis and coverage.
- The checkout now fetches full Git history (`fetch-depth: 0`) for accurate SonarCloud new-code and blame detection.
- Added `[tool.coverage.run] relative_files = true` to `pyproject.toml` so the Cobertura report uses repository-relative paths that the SonarScanner can resolve.

## Compatibility

**Full backward compatibility with 2.3.4-rc.1**

- No application behaviour change, no database schema change and no wire format change; only CI, SonarCloud configuration and coverage-reporting settings were updated.
- Release artifact names follow the candidate version: `Redoubt-2.3.4-rc.2-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.4-rc.2-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
