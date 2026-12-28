# Redoubt v2.3.5-rc.4

This release candidate is a supply-chain security, CI and release-process update on top of v2.3.5-rc.3. It contains one packet-validation fix, no new application features and no database schema, runtime dependency version or wire-format changes: existing identities, databases, settings and contacts continue to work.

## Improvements

### Release integrity

- Release tags must now be SSH-signed. The release workflow and `developers/p6_verify_tag.sh` verify the signature against a key pinned outside the tag tree, and `developers/promote_rc_to_stable.sh` creates a signed tag and verifies it before pushing. The public key is in `docs/release-signing-key.pub`.
- The SLSA v1 build provenance attestation is now validated and attached to the Release as `Redoubt-<version>-provenance.intoto.jsonl`. The publish job also refuses an existing Release before downloading or attesting assets.

### Dependencies and builds

- Python dependencies used by CI and builds are pinned with SHA-256 hashes and installed with `--require-hashes`. New files: `requirements-dev.txt`, `requirements-lint.txt`, `requirements-security.txt` and `requirements-fuzz.txt`.
- The AppImage and Windows build scripts install the hashed requirements first, then the project with `--no-deps --no-build-isolation` (no longer an editable install).
- Added a dependency audit workflow (`pip-audit`, weekly and on dependency changes) and a Dependabot configuration that keeps security updates while disabling routine version-update PRs.

### CI and code quality

- Extended the Ruff rule set with `BLE`, `C4`, `PIE`, `PERF` and `RUF`.
- PR Tests and the release workflow now run the same `Test suite` checks: Ruff, exact Python version verification, crypto backend output, compile check with warnings as errors, pytest with coverage ≥ 90 and JUnit XML, Atheris fuzzers and SonarCloud (when credentials are available).
- PR Tests now runs the `Security scans` job. Bandit fails on all severities (previously medium and above); intentional patterns are annotated with `# nosec` and a justification.
- PR Tests skips changes limited to ignored documentation and asset files. It now also runs on direct pushes to `main`, and runs all checks if change detection fails.
- Added a weekly deprecation check that treats `DeprecationWarning` and `PendingDeprecationWarning` as errors, and an OpenSSF Scorecard workflow.

### Fixes

- Packet validation now rejects a non-string `type` field with `InvalidPacket` instead of raising an unhandled `TypeError` for unhashable values.
- `packaging/install.sh` honors `DESTDIR` and `XDG_DATA_HOME`.

### Documentation

- Added `QUICK_START.md` and `pipx` installation instructions.
- Documented release verification, dependency monitoring and the new workflows; `CONTRIBUTING.md` now requires tests for new functionality and major changes.

## Testing

- Added tests covering signing-key pinning, tag signature verification, install plan environment failures and non-string packet types.
- Added Atheris fuzz targets for the packet parser and text parsers, run for 30 seconds each.

## Compatibility

**Full backward compatibility with v2.3.5-rc.3:**

- No database schema, wire-format or runtime dependency version change. Existing identities, databases, settings and contacts continue to work.
- Release artifact names follow the release candidate version: `Redoubt-2.3.5-rc.4-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.5-rc.4-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS` and `Redoubt-2.3.5-rc.4-provenance.intoto.jsonl`.
