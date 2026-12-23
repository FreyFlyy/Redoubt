# Redoubt v2.3.4-rc.3

No application runtime or protocol changes have been made since v2.3.4-rc.2: this candidate adds SonarCloud coverage reporting to release builds, enables manual workflow dispatch, and updates the documentation (including the CI/CD workflow architecture). Application behaviour, database schema, wire format and runtime dependencies are unchanged.

## Improvements

### CI and SonarCloud coverage

- `.github/workflows/build-release.yml` now generates `coverage.xml` explicitly (`--cov-report=xml:coverage.xml`) and runs the pinned `SonarSource/sonarqube-scan-action` (`v9.0.0`) after a green test suite, with `-Dsonar.branch.name=main` so release tags update the main-branch SonarCloud analysis and coverage.
- `.github/workflows/pr_tests.yml` adds `workflow_dispatch` so tests and the SonarCloud scan can be run manually; the `detect` job enables the test job for manual runs, and the SonarCloud scan runs on manual runs as well.
- Both test workflows now import the pytest-cov Cobertura report into SonarCloud only after tests pass; fork PRs still skip the scan because repository secrets are unavailable.

### Documentation

- `ARCHITECTURE.md` adds a **CI/CD workflows** section documenting `PR Tests` and `Build and publish release assets` (triggers, job graphs, steps, permissions, artifacts and concurrency) plus the SonarCloud project configuration, authentication, coverage import and badges.
- `README.md` adds the green Shields.io coverage badge, documents the pinned `appimagetool` `1.9.1` release and checksum, notes the `PIP_CONSTRAINT`/`--only-binary :all:` build behavior, and clarifies packet padding, contact revocation, installer checksum verification and Windows archive layout.
- `CONTRIBUTING.md` and `RELEASE_WORKFLOW.md` document the pinned CI test tools (`pytest==9.2.0`, `pytest-cov==7.1.0`, `coverage==7.18.0`) and the local coverage command (`--cov=redoubt --cov-report=term-missing --cov-fail-under=75`).
- `RELEASE_STRUCTURE.md`, `RELEASE_WORKFLOW.md` and `developers/DOCUMENTATION.md` correct document filename references (`RELEASE_STRUCTURE.md`, `RELEASE_WORKFLOW.md`), include `*.pyo` in hygiene checks and clarify that P2 validates the AppImage filename pattern rather than the version string.

## Bug Fixes

- None in application runtime behaviour.

## Compatibility

**Full backward compatibility with 2.3.4-rc.2**

- No application behaviour change, no database schema change and no wire format change; only CI workflows and documentation were updated.
- Release artifact names follow the candidate version: `Redoubt-2.3.4-rc.3-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.4-rc.3-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
