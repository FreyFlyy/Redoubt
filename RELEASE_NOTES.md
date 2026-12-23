# Redoubt v2.3.4-rc.1

This candidate contains no application runtime or protocol changes. It adds pull-request CI testing, hardens the pinned dependency installation used by CI, packaging and local development, and resolves the open SonarCloud reliability and security findings.

## Security

No known exploited vulnerability fixes in the application. CI and supply-chain hardening:

- `requirements.txt` now lists the complete runtime dependency closure with exact pinned versions, aligned with `packaging/constraints-linux.txt` and `packaging/constraints-windows.txt`. This makes local installs and `pip-audit -r requirements.txt` audit the actual resolved versions instead of `>=` ranges, and satisfies the missing lock-file finding in `pyproject.toml`.
- The release workflow test job and the new pull-request test workflow install the pinned runtime and test dependencies explicitly with `--only-binary :all:` and `--no-deps`, while `PIP_CONSTRAINT` verifies they stay in sync with `packaging/constraints-linux.txt`. They run against the checked-out source instead of resolving an unpinned editable install from `pyproject.toml`.
- The release workflow security scanners are pinned to exact versions: `pip-audit==2.10.1` and `bandit==1.9.4`, installed with `--only-binary :all:`.
- `packaging/build-appimage.sh` now passes `--only-binary :all:` to both `pip` invocations, preventing source-distribution setup scripts from running during AppImage builds. Existing exact constraints continue to pin the resolved versions.
- All Shell test conditionals in the developer/release scripts and `packaging/build-appimage.sh` now use Bash `[[ ... ]]` instead of `[ ... ]`, including combined conditions where applicable.

## Improvements

### Pull-request CI

- Added `.github/workflows/pr_tests.yml`, which runs the full test suite with coverage on pull requests targeting `main` and once more when a pull request is merged. Closed-without-merge pull requests are skipped; after a merge it tests the merge commit on `main`.
- The workflow uses read-only repository permissions, cancels superseded runs per pull-request, pins GitHub Actions by commit SHA, sets up Python 3.12.16, installs the SQLCipher/OpenSSL/Tor system packages, enforces `--cov-fail-under=75` and writes no repository credentials back to the checkout.

### Documentation

- Moved the SonarCloud badges into the centered HTML badge block in `README.md` and added the **Quality gate status** and **Reliability Rating** badges.

### Testing

- `tests/test_protocol.py`: rewrote the message-ID uniqueness assertion to use two distinct variables, preserving the test semantics while removing the SonarCloud duplicate-expression finding.
- Full test suite: **788 passed**. No new test dependencies were introduced.

## Bug Fixes

- None in application runtime behaviour.

## Compatibility

**Full backward compatibility with 2.3.3:**

- No application source behaviour changes, no database schema change and no wire format change. Existing identities, databases and settings continue to work.
- `requirements.txt` now installs the exact runtime dependency versions already used by `packaging/constraints-linux.txt` and `packaging/constraints-windows.txt` rather than resolving `>=` ranges; the selected runtime versions are unchanged.
- Release artifact names follow the candidate version: `Redoubt-2.3.4-rc.1-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.4-rc.1-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
