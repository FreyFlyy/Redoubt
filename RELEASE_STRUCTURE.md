# Redoubt Release Structure

Reference rules for the Redoubt release process. The step-by-step procedure is in `release_workflow.md`; this file defines the terms, states, prohibitions and policies that the checklist relies on. If the checklist and this file conflict, this file takes precedence.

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
- Every release tag MUST be an annotated Git tag.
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
| Build OS | Ubuntu 22.04 | Windows 10 22H2 |
| Python (exact, no other 3.12 patch) | 3.12.16 | 3.12.10 |
| Architecture | x86_64 | x86_64 |
| Other | glibc baseline 2.35 | PyInstaller `--onedir` |

- Candidate names and embedded metadata include `-rc.N`; stable ones MUST NOT include a pre-release suffix.
- Build tools and dependencies use exact recorded versions declared in a committed lock/constraints file or equivalent version-controlled build configuration; the workflow fails if it cannot establish them.
- Windows archive structure: `redoubt/Redoubt.exe` and `redoubt/_internal/...`; all runtime dependencies included.
- **Hygiene**: the artifact contains only files required to run. Prohibited unless explicitly required: `__pycache__/`, `*.pyc`, `.pytest_cache/`, temporary build files, local configuration, development-only dependencies, unintended logs, debugging artifacts.
- **Traceability record**: Git tag, commit hash, workflow run identifier, build OS, build architecture, Python version, build-tool versions, dependency versions, artifact filenames, artifact SHA-256. The build container SHOULD be pinned by immutable image digest where supported; otherwise the exact image/runner identifier and toolchain versions are recorded. Traceable ≠ reproducible.
- **glibc**: the build baseline is not evidence by itself; the AppImage's actual requirements are verified (ELF version requirements, no `GLIBC_*` symbol above 2.35, test on glibc 2.35 or older equivalent).

## 8. Integrity and trust model

- SHA-256 verifies artifact integrity: the downloaded file must match the checksum published with the release.
- The checksum does not authenticate the publisher or the build workflow. The maintainer trusts repository changes and release publication because only authorized maintainers can push the relevant changes and tags. No separate cryptographic provenance attestation is required.
- `SHA256SUMS` contains one entry per distributable binary asset and never an entry for itself; the manifest is verified against the checksum in the validation or build record where such comparison is required.
- Pre-publication inspection never replaces post-publication verification. The maintainer verifies the exact published assets, not local build outputs, when published assets are available.
- The validation record in the candidate Pre-release description is the authoritative declaration of `VALIDATED`. Repository permissions MUST restrict who can edit candidate release descriptions. Any later change to the record invalidates it until checks are repeated and a correct record is restored. The stable workflow verifies the current record and asset checksums, never a cached result.

## 9. CI/CD integrity

- **Triggers**: candidate tag pushes, stable tag pushes, manual diagnostic execution; candidate and stable tags are validated independently.
- **Workflow validates**: tag format; annotated tag object type; tag-to-commit relationship (remote tag object and peeled commit where applicable); version declarations; repository state; associated candidate and validation record (stable); stable preparation diff; test results; build results; automated artifact checks; artifact checksums; publication result.
- Builds come from the exact commit referenced by the tag, never the branch head; the workflow verifies that the release tag matches the commit used for the build.
- **Manual execution**: diagnostics only; identifies the exact ref and reports the resolved commit SHA; a run on `main` does not validate a release tag and does not replace the tag-triggered workflow; diagnostic commands are read-only. A manual recovery publication procedure, if ever needed, must be defined separately (explicit authorization, tag verification, SHA-256 checks, publication controls).
- **On failure**: the workflow reports it; the release is not validated; no dependent release is created or published; the affected tag stays unchanged; a successful run must refer to the exact tag and commit intended for publication.
- **Concurrency**: concurrent publication attempts for the same tag are prevented; no duplicate releases per tag; no overwrite of existing assets; a re-run first inspects the existing release and assets.
- **Permissions**: minimum per job; test/build jobs read-only; only jobs that create GitHub Releases or upload assets get `contents: write`; third-party Actions SHOULD be pinned to full commit SHAs.
- **Repository protection**: `main` protected against unreviewed changes; release-tag creation restricted; published tags protected against deletion, force updates and replacement; rules prevent unauthorized direct changes and force-pushes.
- GitHub Releases are the official distribution mechanism for binaries and release documentation, created by the workflow.

## 9.1. Release notes (`RELEASE_NOTES.md`)

```md
# Redoubt vX.Y.Z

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
- Notes describe changes since the **previous stable release**; stable notes MUST NOT describe only changes since the last candidate. Candidate notes may describe the candidate state and known limitations.
- Security entries describe, when available: nature of the vulnerability, potential impact, affected versions, version containing the correction.
