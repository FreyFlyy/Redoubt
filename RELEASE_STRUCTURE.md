# Redoubt Release Structure

Reference rules for the Redoubt release process. The step-by-step procedure is in `RELEASE_WORKFLOW.md`; this file defines the terms, states, prohibitions and policies that the checklist relies on. If the checklist and this file conflict, this file takes precedence.

## 1. Purpose and normative terms

Every release MUST be: traceable to an immutable Git commit and tag; built from a defined environment; tested before publication; verified after publication; distributed with accurate release notes and checksums.

All requirements are mandatory unless explicitly marked optional.

| Term | Force |
|---|---|
| **MUST** / `must` | Absolute requirement |
| **MUST NOT** / `must not` | Absolute prohibition |
| **SHOULD** / `should` | Recommendation; depart only after considering the consequences and documenting the reason |
| **SHOULD NOT** / `should not` | Discouraged; allowed only with a documented reason |
| **MAY** / `may` | Optional |

## 2. Versioning

### 2.1. Stable format: `vA.B.C`
- Examples: `v1.2.3`, `v2.4.3`, `v3.0.0`. Semantic Versioning principles.
- **Major (`A`)**: breaks the compatibility contract.
- **Minor (`B`)**: adds functionality, preserves the compatibility contract.
- **Patch (`C`)**: fixes defects or improves existing functionality without a feature requiring a minor increment.
- Compatibility contract (where applicable): persistent data formats; network protocol compatibility; public APIs; supported operating systems and architectures; required runtime versions.
- Compatibility changes MUST be documented in `RELEASE_NOTES.md`.
- Initial stable release is `v1.0.0`.
- Version numbers MUST never decrease or be reused.

### 2.2. Release candidate format: `vA.B.C-rc.N`
- Examples: `v2.3.0-rc.1`, `v2.3.0-rc.2`, `v2.3.0-rc.3`.
- `N` is a positive integer, increasing for each new candidate of the same release cycle.
- Every candidate has a unique Git tag; a candidate number MUST NOT be reused.
- A new candidate MUST be created after every source or configuration change that affects the release.
- An abandoned candidate tag MUST remain in the repository.
- A candidate MUST NOT be presented or distributed as stable.
- A stable release MUST have a validated candidate with the same `A.B.C`.

### 2.3. Version declarations
- Exactly two declarations: `redoubt/__init__.py` (`__version__`) and `pyproject.toml` (`project.version`). They MUST contain the same value, and the release workflow MUST compare both with the Git tag and fail on mismatch.
- No other file may maintain an independent project version. Packaging scripts, AppImage metadata, PyInstaller configuration, Windows version resources and other consumers MUST derive the version from project metadata.

### 2.4. Tag integrity
- Every release tag MUST be an annotated Git tag carrying a valid SSH signature from the project's release signing key (public copy: `docs/release-signing-key.pub`).
- The release workflow and `developers/p6_verify_tag.sh` MUST verify the signature against a key pinned outside the tag tree (in the workflow / script), not against a file from the checked-out tag commit.
- The release workflow MUST verify the tag annotation, its signature and its commit relationship before building.
- After a release tag is pushed, it is immutable.
- A stable version identifier is **consumed** when its stable tag has been pushed, even if the workflow fails before publishing a GitHub Release, including when the tag is later `BROKEN`. A consumed identifier MUST NOT be reused; the next eligible version needs a new RC cycle.

## 3. Release states and check results

These are lifecycle states or check results, not one mutually exclusive field.

| Term | Type | Meaning |
|---|---|---|
| `FAILED` | Check result | A mandatory automated or manual check did not pass; not by itself a lifecycle state |
| `ABANDONED` | Candidate lifecycle | The maintainer stopped the RC cycle |
| `PUBLISHED` | Publication | A GitHub Release exists and is visible to users |
| `VALIDATED` | Candidate verdict | Passed the automated pipeline and all required post-publication artifact verification |
| `VERIFIED` | Stable verdict | The maintainer checked the exact published stable assets and every mandatory check passed |
| `BROKEN` | Stable verdict | Stable tag has a confirmed code, configuration, build or mandatory verification defect |

- A candidate may be `PUBLISHED` before it is `VALIDATED`; a stable may be `PUBLISHED` before it is `VERIFIED`.
- A failed check MUST be recorded with: job or procedure, run identifier, affected tag and commit, result, cause when known.
- A later successful run does not erase an earlier `FAILED` result; failure and resolution remain traceable.
- Candidate with any failed mandatory check → `ABANDONED`.
- Stable with a failed mandatory check caused by a code, configuration, build, artifact or verification defect → `BROKEN`.
- `BROKEN` handling: no GitHub Release published for that tag; an existing draft stays unpublished; if already published → changed to pre-release, marked `BROKEN`, clear warning added; tag and assets unchanged.
- No separate `PARTIAL` release state is defined or used.

## 4. Standing prohibitions

- **Tags**: MUST NOT delete a published release tag, move it to another commit, force-push a replacement, or reuse a published version identifier. A correction uses a new version identifier.
- **Commits**: MUST NOT rewrite published commits; MUST NOT amend a commit referenced by a published release tag; MUST NOT combine unrelated changes in one commit without a clear reason; MUST NOT commit generated files, caches, build directories or local configuration.
- **Assets**: MUST NOT replace, silently modify or overwrite published assets; a re-run MUST NOT modify an immutable published artifact.
- **Checks**: a failed mandatory check MUST NOT be waived (not even as "flaky"); a retry MAY be used for investigation only and never converts a failed candidate into `VALIDATED`; retries MUST NOT skip or weaken a mandatory check.
- **Publication**: a manual publication command MUST NOT substitute the workflow; the workflow MUST NOT publish if a mandatory job fails, MUST NOT publish assets from a different commit or run, MUST NOT reuse or relabel candidate artifacts for stable.
- **Manual diagnostic runs**: MUST NOT create, edit or publish releases or upload/replace/delete assets (`gh release create|upload|edit|delete` are prohibited).
- **Release notes**: MUST NOT describe every bug as a security vulnerability; MUST NOT claim a vulnerability is fixed unless the fix is included.
- **Compatibility claims**: the AppImage MUST NOT be declared compatible with a Linux environment whose glibc is below the verified minimum.
- **Reproducibility**: a build MUST NOT be claimed reproducible unless an independent rebuild confirmed it.

## 5. Failure classification (stable)

Classify using objective evidence. A log line containing only `timeout`, `network` or `runner` is not sufficient. Record the failed job, run identifier, relevant logs and the evidence.

- **Infrastructure failure**: the job could not execute or complete because an external service, runner, network or package registry was unavailable, independently of source, tests, configuration or produced artifact.
- **Release defect**: a test, validation, build, packaging, checksum, compatibility, runtime or other mandatory check failed due to source, configuration, build process or artifact. → stable tag `BROKEN`; version consumed; correction uses a new version identifier and a new candidate cycle.

Only a confirmed infrastructure failure **before stable publication** permits a re-run on the same immutable tag: one immediate retry; if it persists, stop retrying, wait for the service or runner, then start a new workflow run on the same tag. The tag and version stay unchanged and consumed.

A failed test or failed source/configuration/build/packaging/checksum/compatibility/artifact check is never an infrastructure failure.

## 6. Test acceptance criteria

The suite passes only if: no unexpected failures; no unexpected execution errors; no unexplained skips; no unexpected `XPASS`; every `XFAIL` has a documented reason; every intentional skip has a documented reason; the release test configuration includes the complete required suite (no silent exclusions).

- `xfail_strict = true` under `[tool.pytest.ini_options]` in `pyproject.toml` is mandatory and MUST NOT be overridden by release configuration.
- A successful exit code alone is not sufficient; the complete report MUST be inspected.
- **Flaky test** = different results without a change in the tested implementation or environment (race conditions, timing assertions, network latency, resource contention, environment-dependent behavior, wrong timeouts). Every known flaky test MUST be investigated and documented (affected test, observed failure and report, suspected cause, investigation, remediation plan). Documentation does not waive the failure; the correction is tested in a new candidate cycle.
- Test environment: Python version, OS, architecture and dependency versions are recorded; dependency versions SHOULD be pinned; CI and local configuration SHOULD be equivalent; tests MUST NOT depend on uncontrolled external services (if required, the handling of unavailability is defined).

## 7. Build and packaging policy

| | Linux | Windows |
|---|---|---|
| Stable artifact | `Redoubt-X.Y.Z-x86_64.AppImage` | `Redoubt-X.Y.Z-windows-x86_64.zip` |
| Candidate artifact | `Redoubt-X.Y.Z-rc.N-x86_64.AppImage` | `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip` |
| Build OS | Ubuntu 22.04 | GitHub-hosted `windows-2022` |
| Python (exact, no other 3.12 patch) | 3.12.16 | 3.12.10 |
| Architecture | x86_64 | x86_64 |
| Other | glibc baseline 2.35 | PyInstaller `--onedir` |

- Current implementation (`.github/workflows/build-release.yml`): builds run on Ubuntu 22.04 / Python 3.12.16 (Linux) and GitHub-hosted `windows-2022` / Python 3.12.10 (Windows; `windows-2022` is Windows Server 2022, so compatibility with Windows 10 22H2 is established by the manual post-publication verification). The workflow validates, tests, scans, builds, checks and publishes the Release automatically on tag push; it refuses to modify an existing Release.
- Candidate names and embedded metadata include `-rc.N`; stable ones MUST NOT include a pre-release suffix.
- Build tools and dependencies use exact recorded versions declared in a committed lock/constraints file or equivalent version-controlled build configuration; the workflow fails if it cannot establish them.
- Windows archive structure: `redoubt/Redoubt.exe` and `redoubt/_internal/...`; all runtime dependencies included.
- **Python package (PyPI)**: distribution name `redoubt-messenger` (import package `redoubt`, console script `redoubt`), built from the tagged commit as an sdist and wheel by `build-pypi` with hashed `requirements-pypi.txt` (`python -m build --no-isolation`). Only stable tags are published, by `publish-pypi` using PyPI Trusted Publishing (OIDC, `id-token: write`, GitHub environment `pypi`, `pypa/gh-action-pypi-publish` pinned to a full commit SHA) with no long-lived API token. Release candidates are not uploaded to PyPI.
- **Hygiene**: the artifact contains only files required to run. Prohibited unless explicitly required: `__pycache__/`, `*.pyc`, `*.pyo`, `.pytest_cache/`, temporary build files, local configuration, development-only dependencies, unintended logs, debugging artifacts.
- **Traceability record**: Git tag, commit hash, workflow run identifier, build OS, build architecture, Python version, build-tool versions, dependency versions, artifact filenames, artifact SHA-256. The build container SHOULD be pinned by immutable image digest where supported; otherwise the exact image/runner identifier and toolchain versions are recorded. Traceable ≠ reproducible.
- **glibc**: the build baseline is not evidence by itself; the AppImage's actual requirements are verified (ELF version requirements, no `GLIBC_*` symbol above 2.35, test on glibc 2.35 or older equivalent).

## 8. Integrity and trust model

- SHA-256 verifies artifact integrity: the downloaded file must match the checksum published with the release.
- The checksum does not authenticate the publisher or the build workflow. Release tags are SSH-signed with the project's release signing key (`docs/release-signing-key.pub`, fingerprint `SHA256:vQkfqz2ypEh7Psvvq/k5TwY6VnQQ+Y7zX5PmpEY+fzk`); users can verify a tag with `git verify-tag` and the published key, and the workflow rejects unsigned or wrongly signed tags. The tag signature authenticates the tagged commit, not the built artifacts. The workflow also creates a signed SLSA v1 build provenance attestation for the AppImage, ZIP and `SHA256SUMS` and attaches the Sigstore bundle to the Release as `Redoubt-<version>-provenance.intoto.jsonl`. Verify a downloaded artifact against GitHub's attestation store with `gh attestation verify <asset> --repo FreyFlyy/Redoubt`, or verify directly against the attached bundle with `gh attestation verify <asset> --bundle Redoubt-<version>-provenance.intoto.jsonl --repo FreyFlyy/Redoubt`.
- `SHA256SUMS` contains one entry per distributable binary asset and never an entry for itself; the manifest is verified against the checksum in the build record where such comparison is required.
- Pre-publication inspection never replaces post-publication verification. The maintainer verifies the exact published assets, not local build outputs, when published assets are available.
- `VALIDATED` is declared by the maintainer after all mandatory checks on the published candidate assets pass. The candidate tag, Pre-release and its assets remain immutable; no separate validation record block is used.

## 9. CI/CD integrity

- **Triggers**: candidate tag pushes (`vX.Y.Z-rc.N`) and stable tag pushes (`vX.Y.Z`) matching `v*` start the release workflow; `workflow_dispatch` can run the same pipeline for an existing tag. Candidate and stable tags are validated independently.
- **Workflow validates**: tag format; annotated tag object type; SSH signature against the release signing key pinned in the workflow; tag-to-commit relationship; version declarations; complete test suite; security scans (`pip-audit`, `bandit`); Linux and Windows build results; static artifact checks (P2/P4); `SHA256SUMS` and checksums (P1); SLSA v1 provenance for the AppImage, ZIP and `SHA256SUMS`; publication result.
- Builds come from the exact commit referenced by the tag, never the branch head; the workflow verifies that the release tag matches the commit used for the build.
- **Publication**: after all checks pass, the workflow creates the GitHub Release (pre-release for RC tags, latest stable Release for stable tags) with exactly the AppImage, ZIP, `SHA256SUMS` and SLSA provenance (`Redoubt-<version>-provenance.intoto.jsonl`) attached. `RELEASE_NOTES.md` on the tagged commit is used as the Release description. If a Release for the tag already exists, the publish job fails and does not modify it. For stable tags, after the GitHub Release is created, `publish-pypi` uploads the verified sdist and wheel to PyPI (`redoubt-messenger`) via Trusted Publishing; RC tags build the Python distributions but do not upload them.
- **Manual execution**: `workflow_dispatch` with an existing tag runs the same build/test/package/publish pipeline for that tag; it does not validate `main` and may publish a Release if none exists. It must not be used to bypass or replace a failed tag-triggered workflow.
- **On failure**: the workflow reports it; if a job before `publish` fails, no Release is created; the affected tag stays unchanged. A successful run must refer to the exact tag and commit intended for publication.
- **Concurrency**: the workflow uses a per-tag concurrency group with `cancel-in-progress: false`; duplicate Releases are prevented; the publish job refuses to overwrite an existing Release or its assets.
- **Permissions**: minimum per job; validation/test/security/build/package jobs are read-only; only the `publish` job gets write permissions (`contents: write`, `id-token: write`, `attestations: write`) and `publish-pypi` gets only `id-token: write` for PyPI Trusted Publishing; third-party Actions are pinned to full commit SHAs.
- **Repository protection**: every change to `main` goes through a Pull Request. Required status checks (PR Tests, LLM review and every other mandatory check) MUST pass on a branch that is up to date with `main`. Required approvals: 0 while the project has one maintainer. Direct and force pushes are prohibited; release-tag creation is restricted; published tags are protected against deletion, force updates and replacement.
- **Release preparation**: both candidates and stable releases are prepared on `prepare/vA.B.C[-rc.N]` and merged into `main` through a Pull Request that changes only `RELEASE_NOTES.md`, `pyproject.toml` and `redoubt/__init__.py`. Release PRs are merged with **Squash and merge**. The tag is created on `main` after the merge. The stable squash commit MUST be the direct child of the validated RC commit.
- **Reviewed (single-maintainer rule)**: a change is reviewed when, on the latest commit of its Pull Request: PR Tests pass; the LLM review has run and the maintainer has read it; every finding is fixed or answered in the PR with the reason for not fixing it. A failed or missing LLM review does not count. Where it cannot run (fork PRs), the maintainer reviews the full diff and records this in a PR comment. This rule expires when a second maintainer joins: approval by a maintainer other than the author is then required.
- GitHub Releases are the official distribution mechanism for binaries and release documentation, created by the workflow.

## 9.1. Release notes (`RELEASE_NOTES.md`)

```md
# Redoubt vX.Y.Z        (candidates: # Redoubt vX.Y.Z-rc.N)

## Security
- Security fixes and improvements.

## Improvements
- New features and significant improvements.

## Bug Fixes
- Corrected issues.

## Compatibility
- Compatibility changes and supported environments.
```

- Use only applicable sections.
- Candidate notes describe changes since the **previous release** (RC or stable) and may describe the candidate state and known limitations.
- Stable notes describe all changes since the **previous stable release**; they MUST NOT describe only changes since the last candidate.
- Security entries describe, when available: nature of the vulnerability, potential impact, affected versions, version containing the correction.
