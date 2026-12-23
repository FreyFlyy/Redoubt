# Redoubt v2.3.4

This stable release rolls up everything introduced in v2.3.4-rc.1, v2.3.4-rc.2 and v2.3.4-rc.3 on top of v2.3.3. There are no new features or database/wire-format changes: the release adds pull-request CI with SonarCloud coverage analysis, hardens dependency installation and base64 input validation, and aligns packaging, scripts and documentation with the actual release process.

## Security

No known exploited vulnerability fixes. Hardening:

- `protocol.unb64()` now verifies that decoded base64 re-encodes to the exact input string (after whitespace normalization) and rejects non-canonical encodings, including excess `=` padding. Previously `base64.b64decode(..., validate=True)` accepted some non-canonical forms.
- `requirements.txt` now lists the complete runtime dependency closure with exact pinned versions (`cryptography==51.0.1`, `sqlcipher3==0.7.0`, `textual==8.2.8`, `rich==15.0.0`, `cffi==2.1.1`, `pycparser==3.12`, `linkify-it-py==2.2.3`, `markdown-it-py==4.4.0`, `mdit-py-plugins==0.8.0`, `mdurl==0.1.2`, `platformdirs==4.16.0`, `pygments==2.21.0`, `typing-extensions==4.16.0`), aligned with `packaging/constraints-linux.txt` and `packaging/constraints-windows.txt`. This makes local installs and `pip-audit -r requirements.txt` audit the actual resolved versions instead of `>=` ranges.
- The release and PR test workflows install the pinned runtime and test dependencies explicitly with `--only-binary :all:` and `--no-deps`, while `PIP_CONSTRAINT` verifies they stay in sync with `packaging/constraints-linux.txt`. Tests run against the checked-out source rather than resolving an unpinned editable install from `pyproject.toml`.
- Release security scanners are pinned to exact versions: `pip-audit==2.10.1` and `bandit==1.9.4`, installed with `--only-binary :all:`.
- `packaging/build-appimage.sh` passes `--only-binary :all:` to both `pip` invocations, preventing source-distribution setup scripts from running during AppImage builds.
- Shell conditionals in the developer/release scripts and `packaging/build-appimage.sh` now use Bash `[[ ... ]]` instead of `[ ... ]`, including combined conditions where applicable.

## Improvements

### CI and SonarCloud coverage

- Added `.github/workflows/pr_tests.yml`, which runs the full test suite with coverage on pull requests targeting `main`, on pushes to `main` associated with a merged pull request, and on manual `workflow_dispatch`. Direct pushes to `main` not associated with a merged PR are skipped; closed-without-merge PRs are skipped.
- The PR Tests workflow uses read-only repository permissions, cancels superseded runs per pull request, pins GitHub Actions by commit SHA, sets up Python 3.12.16, installs SQLCipher/OpenSSL/Tor system packages, enforces `--cov-fail-under=75` and writes no repository credentials back to the checkout.
- Added `sonar-project.properties` for project `FreyFlyy_Redoubt` (organization `freyflyy`), configuring `redoubt` as source, `tests` as test sources, Python 3.12 and `coverage.xml` as the Cobertura coverage report path.
- `.github/workflows/build-release.yml` generates `coverage.xml` explicitly (`--cov-report=xml:coverage.xml`) and runs the pinned `SonarSource/sonarqube-scan-action` (`v9.0.0`) after a green test suite, with `-Dsonar.branch.name=main` so release tags update the main-branch SonarCloud analysis and coverage.
- Both test workflows import the Cobertura report into SonarCloud only after tests pass; fork PRs skip the scan because repository secrets are unavailable.
- `pyproject.toml` adds `[tool.coverage.run] relative_files = true` so the Cobertura report uses repository-relative paths resolvable by the SonarScanner.

### Packaging and release tooling

- AppImage builds now install `pip` and project dependencies in binary-only mode, using the existing exact constraints for resolved versions.
- `developers/p2_appimage.sh`, `p6_verify_tag.sh`, `promote_rc_to_stable.sh`, `release_checks.sh`, `verify_versions.sh` and `packaging/build-appimage.sh` consistently use Bash `[[ ... ]]` conditions.
- Documentation pins the `appimagetool` `1.9.1` release and checksum used by the release workflow.

### Documentation

- `README.md` adds SonarCloud **Quality gate status**, **Reliability Rating** and **Coverage** badges, documents the pinned `appimagetool` `1.9.1` release/checksum and binary-only build behavior, and clarifies packet padding (4096-byte padded packet, 4124-byte wire frame), contact revocation, installer checksum verification and Windows archive layout (`redoubt\Redoubt.exe`).
- `ARCHITECTURE.md` adds a **CI/CD workflows** section documenting `PR Tests` and `Build and publish release assets` (triggers, job graphs, steps, permissions, artifacts and concurrency) plus SonarCloud project configuration, authentication, coverage import and badges.
- `CONTRIBUTING.md` and `RELEASE_WORKFLOW.md` document the pinned CI test tools (`pytest==9.2.0`, `pytest-cov==7.1.0`, `coverage==7.18.0`) and the local coverage command (`--cov=redoubt --cov-report=term-missing --cov-fail-under=75`).
- `RELEASE_STRUCTURE.md`, `RELEASE_WORKFLOW.md` and `developers/DOCUMENTATION.md` correct document filename references (`RELEASE_STRUCTURE.md`, `RELEASE_WORKFLOW.md`), include `*.pyo` in hygiene checks and clarify that P2 validates the AppImage filename pattern rather than the version string.

### Testing

- `tests/test_protocol.py`: rewrote the message-ID uniqueness assertion to use two distinct variables and verify the 64-character bound, preserving semantics while removing the SonarCloud duplicate-expression finding.
- Full test suite: **788 passed** at v2.3.4-rc.1; no new test dependencies were introduced.

## Bug Fixes

- Fixed `protocol.unb64()` accepting non-canonical base64 encodings (including excess padding); such inputs are now rejected with `ValueError`.
- Fixed documentation filename references in `RELEASE_STRUCTURE.md`, `RELEASE_WORKFLOW.md` and `developers/DOCUMENTATION.md`.
- Fixed AppImage hygiene checks to include `*.pyo` in both documentation and `developers/p2_appimage.sh`.
- No other application runtime behaviour changes.

## Compatibility

**Full backward compatibility with 2.3.3, with stricter base64 validation:**

- No application feature behaviour change, no database schema change and no wire format change. Existing identities, databases, settings and contacts continue to work.
- `protocol.unb64()` is stricter: non-canonical base64 strings (for example with redundant padding) are now rejected. Base64 values produced by Redoubt peers are canonical and unaffected.
- Runtime dependency versions are unchanged; `requirements.txt` now records the exact versions already selected by the packaging constraints instead of `>=` ranges.
- CI and release tooling changes only affect build/validation workflows, not the installed application runtime.
- Release artifact names follow the stable version: `Redoubt-2.3.4-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.4-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
