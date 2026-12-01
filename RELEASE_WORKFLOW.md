# Redoubt Development & Release Workflow

## Purpose and scope

This document defines the mandatory development, testing, build,
validation, and release procedures for Redoubt.

The procedure applies to release candidates and stable releases. It
defines the actions required from the maintainer and from the release
CI/CD workflow.

The objectives are to ensure that every release is:

-   Traceable to an immutable Git commit and tag.
-   Built from a defined environment.
-   Tested before publication.
-   Verified after publication.
-   Distributed with accurate release notes and checksums.

All requirements in this document are mandatory unless a requirement is
explicitly marked as optional.

### Normative terms

The key words below define the force of each requirement:

- **MUST**: An absolute requirement. The release process must satisfy it.
- **MUST NOT**: An absolute prohibition. The release process must not perform the stated action.
- **SHOULD**: A recommendation. The maintainer may depart from it only after considering the consequences and documenting the reason.
- **SHOULD NOT**: A discouraged action. The maintainer may use it only when a documented reason justifies the exception.
- **MAY**: An optional action. It is permitted but not required.

These terms apply throughout this document. The lowercase forms
`must`, `must not`, `should`, `should not`, and `may` have the same meaning.

The sections define the normative requirements. Section 10 provides
operational checklists. If a checklist conflicts with a normative
section, the normative section takes precedence.

------------------------------------------------------------------------

## 1. Versioning and tag integrity

### 1.1. Stable version format

Every stable release must use the following format:

`vA.B.C`

Examples:

-   `v1.2.3`
-   `v2.4.3`
-   `v3.0.0`

Redoubt uses Semantic Versioning principles.

The maintainer must select the version increment according to the
compatibility impact of the changes.

-   **Major (`A`)**: The release breaks the established compatibility
    contract.
-   **Minor (`B`)**: The release adds functionality and preserves the
    established compatibility contract.
-   **Patch (`C`)**: The release fixes defects or improves existing
    functionality without adding a feature that requires a minor
    increment.

The compatibility contract includes, where applicable:

-   Persistent data formats.
-   Network protocol compatibility.
-   Public APIs.
-   Supported operating systems and architectures.
-   Required runtime versions.

The maintainer must document compatibility changes in
`RELEASE_NOTES.md`.

The initial stable release is `v1.0.0`.

Version numbers must never decrease or be reused.

### 1.2. Release candidate format

Every release candidate must use the following format:

`vA.B.C-rc.N`

Examples:

-   `v2.3.0-rc.1`
-   `v2.3.0-rc.2`
-   `v2.3.0-rc.3`

The following rules apply:

-   `N` must be a positive integer.
-   The candidate number must increase for each new candidate in the
    same release cycle.
-   Every candidate must have a unique Git tag.
-   The maintainer must create a new candidate after every source or
    configuration change that affects the release.
-   The maintainer must not reuse a candidate number.
-   An abandoned candidate tag must remain in the repository.
-   A candidate must never be presented or distributed as a stable
    release.

A stable release must have a validated candidate with the same `A.B.C`
version.

### 1.3. Git tag integrity

Every release tag must be an annotated Git tag.

After the maintainer pushes a release tag to the remote repository, the
tag becomes immutable.

The maintainer must not:

-   Delete a published release tag.
-   Move a published release tag to another commit.
-   Force-push a replacement tag.
-   Reuse a published version identifier.

A correction must use a new version identifier.

A stable version identifier becomes **consumed** when its stable tag has
been pushed. This rule applies even if the workflow fails before it
publishes a GitHub Release, including when the tag is later classified
as `BROKEN`.

The maintainer must not reuse a consumed stable version identifier.

The maintainer must create a new release candidate cycle for the next eligible version.

### 1.4. Release states

The following terms have specific meanings in this document.

| State | Meaning |
|---|---|
| `FAILED` | A mandatory automated check did not pass. |
| `ABANDONED` | The maintainer has stopped a release candidate cycle. |
| `PUBLISHED` | A GitHub Release exists and is visible to users. |
| `VERIFIED` | The maintainer has checked the exact published assets and all required checks passed. |
| `VALIDATED` | A release candidate has passed the automated pipeline and post-publication artifact verification. |
| `BROKEN` | A published stable release has a confirmed defect or has failed post-publication verification. |

These states are not interchangeable.

A release candidate can be `PUBLISHED` but not `VALIDATED`.

A stable release can be `PUBLISHED` but not `VERIFIED`.

A stable tag whose validation or build has a confirmed defect must be
classified as `BROKEN`. No GitHub Release may be created for that tag.
If a GitHub Release object already exists, it must be marked `BROKEN`
and changed to a pre-release.

A published stable release that is confirmed to be BROKEN must be
marked `BROKEN` and changed to a GitHub pre-release. Its tag and assets
must remain unchanged.

------------------------------------------------------------------------

## 2. Development workflow

All release candidates must originate from `main`.

Before creating a release candidate, the maintainer must:

1.  Complete the intended implementation.
2.  Run the relevant local tests.
3.  Review all source and configuration changes.
4.  Remove temporary files and debugging code.
5.  Remove unintended generated files and build artifacts.
6.  Verify dependency declarations.
7.  Verify build and packaging configuration.
8.  Verify that the working tree contains no unintended changes.

The maintainer must not create a release candidate from an unreviewed
working tree.

### 2.1. Commit requirements

Each commit should contain one logically distinct change.

Commit messages must describe the purpose of the change.

The maintainer must not:

-   Combine unrelated changes in one commit without a clear reason.
-   Commit generated files, caches, build directories, or local
    configuration.
-   Rewrite commits that have already been published.
-   Amend a commit that is referenced by a published release tag.

Stage files explicitly whenever practical.

Example:

``` bash
git status
git add <specific-files>
git diff --cached
git commit -m "Describe the change"
git push origin main
```

Before creating a candidate tag, run:

``` bash
git status --short
git log -1 --oneline
git ls-remote origin refs/heads/main
```

The working tree must be clean.

The intended commit must be present on the remote `main` branch.

### 2.2. Project version declarations

The project version is declared in:

-   `redoubt/__init__.py`, as `__version__`.
-   `pyproject.toml`, as `project.version`.

These are two version declarations. They must contain the same value.

The release workflow must compare both values with the version in the
Git tag.

No other file may contain an independently maintained project version.

Packaging scripts, AppImage metadata, PyInstaller configuration, Windows
version resources, and other consumers must obtain the version from the
project metadata or from a value derived from it.

The release workflow must fail if the two declarations do not match.

------------------------------------------------------------------------

## 3. Release candidate procedure

Every stable release must follow a release candidate cycle.

A release candidate is an immutable tagged commit that undergoes
automated validation, build, publication, and post-publication artifact
verification.

The maintainer must not promote a candidate that has not reached the
`VALIDATED` state.

### 3.1. Select the candidate version

The maintainer must select `A.B.C` according to Section 1.1.

The candidate version must use that same `A.B.C` value.

Example:

``` text
Stable version: 2.3.0
Candidate:      2.3.0-rc.1
```

If the candidate requires a correction, the maintainer must increment
`N`.

If the correction changes the intended stable version, the maintainer
must start a new candidate cycle with the new `A.B.C` value.

### 3.2. Create and verify the candidate tag

Create an annotated tag on the intended commit:

``` bash
git tag -a v2.3.0-rc.1 -m "Release candidate v2.3.0-rc.1"
git push origin v2.3.0-rc.1
```

Verify the remote tag:

``` bash
git ls-remote origin \
  refs/tags/v2.3.0-rc.1 \
  'refs/tags/v2.3.0-rc.1^{}'
```

For an annotated tag, the first hash identifies the tag object. The
peeled `^{}` reference identifies the commit.

The maintainer must compare the peeled commit hash with the intended
commit hash.

The maintainer must not continue if the tag points to another commit.

### 3.3. Candidate pipeline

Every pushed candidate tag must trigger the release CI/CD workflow.

The workflow must run two stages.

**Stage 1 --- Validation gate**

The workflow must:

1.  Validate the tag format.
2.  Verify the tag and repository state.
3.  Verify both project version declarations.
4.  Install the required Python dependencies.
5.  Run the complete automated test suite.
6.  Inspect the test result and fail if an acceptance criterion is not
    met.

The workflow must not start Stage 2 if a mandatory Stage 1 job fails.

**Stage 2 --- Build and publication**

The workflow must run Stage 2 only if Stage 1 passes.

The workflow must:

1.  Build the required Linux artifact.
2.  Build the required Windows artifact.
3.  Verify the artifact structure.
4.  Check artifact hygiene.
5.  Generate SHA-256 checksums.
6.  Validate the generated artifacts.
7.  Publish the GitHub pre-release.

The workflow must not publish the pre-release if a mandatory Stage 2 job
fails.

The workflow must build all artifacts from the exact commit referenced
by the candidate tag.

After publication, the maintainer must verify the published assets
according to Section 6.

The candidate reaches the `VALIDATED` state only when:

-   Stage 1 passes.
-   Stage 2 passes.
-   The GitHub pre-release contains the required assets.
-   The published asset checksums match `SHA256SUMS`.
-   The maintainer completes all required artifact checks in Section 6.

### 3.4. Candidate failure and abandonment

The maintainer must abandon a candidate if any of the following occurs:

-   A mandatory CI job fails.
-   An artifact check fails.
-   The maintainer identifies a defect.
-   The maintainer identifies an incorrect version, configuration, or
    release asset.
-   A required validation result cannot be established.

When a candidate fails:

1.  The maintainer must record the failure.
2.  The maintainer must identify the cause, if known.
3.  The maintainer must not modify or delete the candidate tag.
4.  The maintainer must not replace published candidate assets.
5.  The maintainer must implement the correction on `main`.
6.  The maintainer must commit and push the correction.
7.  The maintainer must create a new candidate tag with the next
    candidate number.

A failed candidate does not need to complete stages that have not
started.

If the candidate has already been published, the maintainer must leave
its tag and assets unchanged. The maintainer should mark the GitHub
pre-release as abandoned and explain the reason in its release
description.

Example:

``` text
v2.3.0-rc.1  ABANDONED — Stage 1 test failure
v2.3.0-rc.2  ABANDONED — published artifact verification failed
v2.3.0-rc.3  VALIDATED
```

A successful execution after a previous failure does not erase the
previous failure. The maintainer must investigate the original failure
and document its resolution.

### 3.5. Candidate freeze

After a candidate reaches `VALIDATED`, the maintainer must freeze its
source commit and tag.

The maintainer must not modify the validated candidate.

Only the stable-version changes listed in Section 7.1 are permitted in
the stable preparation commit.

If any other change is required, the maintainer must abandon the
promotion and create a new candidate cycle.

------------------------------------------------------------------------

## 4. Testing requirements

Every release candidate and every stable release must pass the complete
automated test suite.

Run the tests from the repository root:

``` bash
PYTHONPATH=. python -m pytest -v -ra tests/
```

The release workflow must run the same complete test suite.

The release workflow must not silently exclude tests.

### 4.1. Test acceptance criteria

The test suite passes only if all the following conditions are met:

-   No unexpected test failures occur.
-   No unexpected test execution errors occur.
-   No unexplained skipped tests remain.
-   No unexpected `XPASS` results occur.
-   Every expected failure (`XFAIL`) has a documented reason.
-   Every intentional skip has a documented reason.
-   The release test configuration includes the complete required test
    suite.

Strict XPASS handling is mandatory.

Declare it in `pyproject.toml`:

``` toml
[tool.pytest.ini_options]
xfail_strict = true
```

The release configuration must not override this setting.

The maintainer must inspect the complete test report. A successful
process exit code is not sufficient by itself.

### 4.2. Flaky tests

A flaky test produces different results without a corresponding change
in the tested implementation or test environment.

Possible causes include:

-   Race conditions.
-   Timing-dependent assertions.
-   Network latency.
-   Resource contention.
-   Environment-dependent behavior.
-   Incorrect timeout thresholds.

The maintainer must investigate every known flaky test.

A later successful execution does not invalidate an earlier failure.

If the maintainer accepts a temporary exception, the maintainer must
document:

-   The affected test.
-   The observed failure.
-   The suspected cause.
-   The reason for accepting the exception.
-   The remediation plan.

An exception must not conceal a known defect.

A candidate must not reach `VALIDATED` while an unexplained test failure
or an undocumented flaky test remains.

### 4.3. Test environment

The release workflow must use a defined test environment.

The workflow must record:

-   Python version.
-   Operating system.
-   Architecture.
-   Dependency versions.

The project should pin dependency versions used by the release workflow.

The CI and local test configurations should use equivalent settings.

Tests must not depend on uncontrolled external services. If an external
service is required, the test must define how the workflow handles
service unavailability.

------------------------------------------------------------------------

## 5. Build and packaging requirements

Every candidate that passes Stage 1 and every stable release must
produce the required distributable artifacts.

Candidate artifact names and embedded version metadata must include the
`-rc.N` suffix.

Stable artifact names and embedded version metadata must not include a
pre-release suffix.

### 5.1. Linux x86_64

Required artifact:

``` text
Redoubt-X.Y.Z-x86_64.AppImage
```

Candidate artifact:

``` text
Redoubt-X.Y.Z-rc.N-x86_64.AppImage
```

Build requirements:

-   Build operating system: Ubuntu 22.04.
-   glibc baseline: 2.35.
-   Python: 3.12.16 or earlier.
-   Architecture: x86_64.

The build environment must use a defined Python version and defined
build-tool versions.

The AppImage must be tested on supported Linux environments.

The maintainer must verify the AppImage's actual glibc requirements.
The build environment's glibc baseline is not sufficient evidence by
itself.

The verification must:

-   Inspect the ELF version requirements of the executable and bundled
    native libraries.
-   Confirm that no required `GLIBC_*` symbol version exceeds the
    declared glibc baseline of 2.35.
-   Test the AppImage on a supported Linux environment with glibc 2.35,
    or on the oldest supported environment with an equivalent or older
    glibc version.
-   Record the tested distribution and glibc version.

The AppImage must not be declared compatible with a Linux environment
whose glibc version is below the verified minimum.

### 5.2. Windows x86_64

Required artifact:

``` text
Redoubt-X.Y.Z-windows-x86_64.zip
```

Candidate artifact:

``` text
Redoubt-X.Y.Z-rc.N-windows-x86_64.zip
```

Build requirements:

-   Build operating system: Windows 10 22H2.
-   Python: 3.12.10 or earlier.
-   Architecture: x86_64.
-   Packaging mode: PyInstaller `--onedir`.

Expected archive structure:

``` text
Redoubt-X.Y.Z-windows-x86_64.zip
└── redoubt/
    ├── Redoubt.exe
    └── _internal/
        └── ...
```

The archive must contain all required runtime dependencies.

The executable must be tested on Windows before the release is
considered validated.

### 5.3. Artifact hygiene

The build process must not include files that the distribution does not
require.

The maintainer or workflow must inspect the contents of every
distributable archive.

The following files and directories must not be included unless the
application explicitly requires them:

-   `__pycache__/`
-   `*.pyc`
-   `.pytest_cache/`
-   Temporary build files.
-   Local configuration files.
-   Development-only dependencies.
-   Unintended logs.
-   Debugging artifacts.

The artifact must contain only the files required to run the
application.

### 5.4. Build traceability

The release workflow must record:

-   Git tag.
-   Commit hash.
-   Workflow run identifier.
-   Build operating system.
-   Build architecture.
-   Python version.
-   Build-tool versions.
-   Dependency versions.
-   Artifact filenames.
-   Artifact SHA-256 checksums.

A traceable build is not necessarily a reproducible build.

The project must not claim that a build is reproducible unless an
independent rebuild has confirmed the required level of reproducibility.

------------------------------------------------------------------------

## 6. Artifact verification

A successful Python test suite does not prove that a packaged
application works.

The maintainer must verify the exact assets published in the
corresponding GitHub Release.

The maintainer must not verify only local build outputs when published
assets are available.

The maintainer must download the published assets and verify their
SHA-256 checksums against the published `SHA256SUMS` file before testing
them.

Example:

``` bash
sha256sum -c SHA256SUMS
```

The checksum verification must pass before the maintainer launches an
artifact.

The release process uses SHA-256 checksums to verify artifact
integrity: the downloaded file must match the checksum published with
the release.

Publisher and build-workflow provenance are not independently
authenticated by the checksum. Under the project's trust model, the
maintainer trusts repository changes and release publication because
only authorized maintainers can push the relevant changes and tags.
This document does not require a separate cryptographic provenance
attestation.

### 6.1. Linux verification

The maintainer must:

1.  Confirm that the AppImage exists.
2.  Confirm that the AppImage has the executable permission.
3.  Confirm that the artifact targets x86_64.
4.  Launch the AppImage.
5.  Verify successful application initialization.
6.  Verify core application functionality.
7.  Verify encrypted storage operations.
8.  Verify cryptographic operations.
9.  Verify that required runtime dependencies are available.

The maintainer must test the AppImage on the supported Linux
environments defined by the project.

### 6.2. Windows verification

The maintainer must:

1.  Extract the ZIP archive.
2.  Confirm the expected directory structure.
3.  Confirm that `Redoubt.exe` exists.
4.  Confirm that the artifact targets x86_64.
5.  Launch `Redoubt.exe`.
6.  Verify successful application initialization.
7.  Verify core application functionality.
8.  Verify encrypted storage operations.
9.  Verify cryptographic operations.
10. Verify that all required runtime dependencies are bundled.

### 6.3. Candidate verification failure

If a published candidate fails artifact verification:

1.  The maintainer must abandon the candidate.
2.  The maintainer must leave its tag and assets unchanged.
3.  The maintainer must document the failure in the candidate release
    description.
4.  The maintainer must create a new candidate after implementing the
    correction.

The failed candidate must not be promoted to stable.

### 6.4. Stable verification failure

The stable release workflow publishes the stable release after all
mandatory automated jobs pass.

The maintainer must then verify the published stable assets.

If a stable artifact fails verification, the maintainer must:

1.  Mark the GitHub Release as `BROKEN`.
2.  Change the GitHub Release to a pre-release.
3.  Add a clear warning to the release description.
4.  Describe the affected artifact and the observed failure.
5.  Leave the stable tag and published assets unchanged.
6.  Implement the correction under a new version identifier.
7.  Complete a new candidate cycle before publishing the correction.

The maintainer must not replace or silently modify a published stable
asset.

------------------------------------------------------------------------

## 7. Stable release preparation and promotion

A stable release must use a dedicated stable-version commit.

The stable tag must not point to the validated candidate commit because
the project version declarations must contain the stable version.

The maintainer must create a new commit after the candidate has reached
`VALIDATED`.

### 7.1. Stable version preparation

After the candidate has reached `VALIDATED`, the maintainer must:

1.  Change `__version__` in `redoubt/__init__.py` from `X.Y.Z-rc.N` to
    `X.Y.Z`.
2.  Change `project.version` in `pyproject.toml` from `X.Y.Z-rc.N` to
    `X.Y.Z`.
3.  Update `RELEASE_NOTES.md` for the stable release.
4.  Verify that no pre-release suffix remains in the project version
    declarations.
5.  Verify that the diff contains only the permitted changes.
6.  Commit and push the stable preparation commit to `main`.

The following are the only permitted changes between the validated
candidate tag and the stable tag:

-   The version declaration in `redoubt/__init__.py`.
-   The version declaration in `pyproject.toml`.
-   The stable release notes in `RELEASE_NOTES.md`.

No other file may change.

This restriction includes:

-   Application source code.
-   Tests.
-   Dependencies.
-   Build configuration.
-   Packaging configuration.
-   CI/CD configuration.
-   Other documentation.

If another change is required, the maintainer must not continue the
promotion. The maintainer must create a new candidate cycle.

Verify the stable preparation diff.

Replace the example tags and commit with the actual values:

``` bash
git merge-base --is-ancestor vX.Y.Z-rc.N <stable-commit>

git diff --stat vX.Y.Z-rc.N <stable-commit>

git diff vX.Y.Z-rc.N <stable-commit> -- . ':!RELEASE_NOTES.md'
```

The first command must succeed.

The `--stat` output must list only:

-   `redoubt/__init__.py`
-   `pyproject.toml`
-   `RELEASE_NOTES.md`

The last command must show only the permitted version declaration
changes.

### 7.2. Associate the validated candidate

The stable release workflow must identify the validated candidate
associated with the stable version.

The associated release candidate MUST be in the `VALIDATED` state.
No other candidate state is acceptable. The workflow must fail if the
candidate is not `VALIDATED`.

The stable annotated tag message must include this trailer:

``` text
Validated-RC: vX.Y.Z-rc.N
```

Example:

``` bash
git tag -a v2.3.0 \
  -m "Release v2.3.0

Validated-RC: v2.3.0-rc.3"
```

The stable release workflow must:

1.  Read the `Validated-RC` trailer.
2.  Verify that the referenced candidate tag exists.
3.  Verify that the candidate belongs to the same `X.Y.Z` version.
4.  Verify that the candidate has a successful release workflow run.
5.  Verify that the candidate GitHub pre-release exists.
6.  Verify that the candidate is explicitly recorded as `VALIDATED`.
7.  Verify that the stable preparation commit descends from the
    candidate commit.
8.  Verify that the diff contains only the changes permitted by Section
    7.1.

The workflow must fail if it cannot establish any of these conditions.
A successful pipeline run or a published candidate release alone does
not imply `VALIDATED`.

The maintainer must not associate a stable tag with an abandoned or
unverified candidate.

The stable workflow must use the exact candidate tag declared in the
trailer. It must not select a candidate automatically by choosing the
highest tag number.

### 7.3. Create and verify the stable tag

Create an annotated stable tag on the stable preparation commit:

``` bash
git tag -a v2.3.0 -m "Release v2.3.0"
git push origin v2.3.0
```

Verify the tag:

``` bash
git show v2.3.0
git show v2.3.0:pyproject.toml
git show v2.3.0:redoubt/__init__.py
git rev-parse v2.3.0^{commit}
git rev-parse v2.3.0-rc.3^{commit}
git diff --stat v2.3.0-rc.3 v2.3.0
```

The stable tag must point to the stable preparation commit.

The stable version declarations must contain `X.Y.Z`.

The stable tag must remain immutable after it is pushed.

The maintainer must not push source changes after creating the stable
tag.

### 7.4. Stable build and publication

Every stable tag must trigger the complete stable release workflow.

The workflow must independently:

1.  Validate the stable tag format.
2.  Verify the stable version declarations.
3.  Verify the associated candidate according to Section 7.2.
4.  Verify the stable preparation diff.
5.  Run the complete automated test suite.
6.  Build the Linux artifact.
7.  Build the Windows artifact.
8.  Verify artifact structure and hygiene.
9.  Generate SHA-256 checksums.
10. Validate the generated artifacts.
11. Publish the GitHub stable Release.

The workflow must build the stable artifacts from the exact commit
referenced by the stable tag.

The workflow must not reuse or relabel candidate artifacts.

The workflow must publish the GitHub Release only if every mandatory
automated job passes.

A stable tag does not authorize publication when validation fails.

If a mandatory job fails:

-   The workflow must not publish the GitHub Release.
-   The workflow must report the failed job.
-   The maintainer must investigate the failure.
-   The stable tag must remain unchanged.
-   The stable version identifier remains consumed.
-   The correction must use a new version identifier and a new candidate
    cycle.

After publication, the maintainer must verify the published stable
assets according to Section 6.

### 7.5. Stable release completion

A stable release is complete only when:

-   The stable tag is valid and immutable.
-   The stable workflow has passed.
-   The GitHub Release exists.
-   The required assets and release notes are published.
-   The published checksums are correct.
-   The maintainer has completed post-publication artifact verification.

The release may be visible before the final verification is complete.
Until verification passes, the release must not be described as
`VERIFIED`.

If post-publication verification fails, the release must be marked
`BROKEN` and changed to a pre-release. It must not remain presented as
a stable release.

------------------------------------------------------------------------

## 8. GitHub Release publication

GitHub Releases are the official distribution mechanism for Redoubt
binaries and release documentation.

The release CI/CD workflow must create GitHub Releases.

The maintainer must not use a manual publication command as a substitute
for the required workflow.

### 8.1. Candidate publication

The workflow must create a GitHub pre-release only after all mandatory
Stage 1 and Stage 2 jobs pass.

The candidate release must:

-   Reference the corresponding candidate tag.
-   Use the correct candidate version in its title.
-   Be marked as a pre-release.
-   Include the Linux AppImage.
-   Include the Windows ZIP archive.
-   Include `SHA256SUMS`.
-   Include the candidate release notes.

Example manual command for diagnostics only:

``` bash
gh release create v2.3.0-rc.3 \
  Redoubt-2.3.0-rc.3-x86_64.AppImage \
  Redoubt-2.3.0-rc.3-windows-x86_64.zip \
  SHA256SUMS \
  --title "Redoubt 2.3.0-rc.3" \
  --notes-file RELEASE_NOTES.md \
  --prerelease
```

This command does not replace the automated workflow.

### 8.2. Stable publication

The workflow must create the stable GitHub Release only after every
mandatory stable workflow job passes.

The stable release must:

-   Reference the corresponding stable tag.
-   Use the correct stable version in its title.
-   Not be marked as a pre-release.
-   Include the Linux AppImage.
-   Include the Windows ZIP archive.
-   Include `SHA256SUMS`.
-   Include the final stable release notes.

Example manual command for diagnostics only:

``` bash
gh release create v2.3.0 \
  Redoubt-2.3.0-x86_64.AppImage \
  Redoubt-2.3.0-windows-x86_64.zip \
  SHA256SUMS \
  --title "Redoubt 2.3.0" \
  --notes-file RELEASE_NOTES.md
```

This command does not replace the automated workflow.

### 8.3. Publication integrity

The release workflow must have only the permissions required to perform
its tasks.

The workflow must have `contents: write` permission when it creates
GitHub Releases or uploads release assets.

The workflow must not publish a release if a mandatory validation or
build job fails.

The workflow must not publish assets from a different commit or workflow
run.

The workflow must verify that the release tag matches the commit used
for the build.

The workflow must not overwrite an existing published asset.

The workflow must not define or use a separate `PARTIAL` release state.
If a GitHub Release object exists but the required asset set is incomplete,
the release must be classified as `BROKEN` and changed to a pre-release.

If publication fails after a stable GitHub Release object or one or more
assets have been created, the maintainer must:

1.  Identify the release object and every asset already uploaded.
2.  Mark the GitHub Release as `BROKEN`.
3.  Change the GitHub Release to a pre-release.
4.  Add a warning that identifies the publication failure and lists
    the available assets.
5.  Leave the stable tag and already uploaded assets unchanged.
6.  Record the failure.
7.  Use a new version identifier and a new candidate cycle for any
    corrected release.

The release must not be described as complete or `VERIFIED`.

If the stable workflow fails before creating a GitHub Release, the stable
tag must be classified as `BROKEN` when the cause is a confirmed code,
configuration, or build defect. No GitHub Release may be created for
that tag. A confirmed infrastructure failure may be re-run under
Section 9.3.

The maintainer must not silently replace an uploaded asset.

### 8.4. Release notes

Every published release must include accurate and concise release notes
stored in `RELEASE_NOTES.md`.

Use only sections that apply to the release.

Recommended structure:

``` md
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

Release notes must describe changes introduced since the previous stable
release.

Stable release notes must not describe only the changes since the last
candidate.

Candidate release notes may describe the candidate state and its known
limitations.

Security-related entries should describe, when the information is
available:

-   The nature of the vulnerability.
-   The potential impact.
-   The affected versions.
-   The version that contains the correction.

The maintainer must not describe every bug as a security vulnerability.

The maintainer must not claim that a vulnerability is fixed unless the
correction is included in the release.

------------------------------------------------------------------------

## 9. CI/CD integrity

The release CI/CD workflow is a mandatory part of the release process.

It must validate candidate and stable tags independently.

### 9.1. Trigger requirements

The workflow must support:

-   Candidate tag pushes.
-   Stable tag pushes.
-   Manual diagnostic execution.

The workflow must validate:

-   The tag format.
-   The tag type.
-   The tag-to-commit relationship.
-   The project version declarations.
-   The repository state.
-   The associated candidate for stable tags.
-   The stable preparation diff.
-   The required test results.
-   The required build results.
-   The artifact checksums.
-   The publication result.

The workflow must build from the exact commit referenced by the tag.

The workflow must not use the current branch head as a substitute for
the tagged commit.

### 9.2. Manual execution

Manual execution is for diagnostics.

A manual run must not publish a GitHub Release or upload release assets.

A manual run must identify the exact ref that it tests.

A manual run on `main` does not validate a release tag.

A manual run does not replace the workflow triggered by a release tag.

If the project later requires manual recovery publication, that
procedure must be defined separately. It must include explicit
authorization, tag verification, SHA-256 integrity checks, and
publication controls.

### 9.3. Failure handling

If a mandatory CI/CD job fails:

-   The workflow must report the failure.
-   The release must not be considered validated.
-   The workflow must not publish a release that depends on the failed
    job.
-   The maintainer must investigate the failure.
-   The affected tag must remain unchanged.

For candidate failures, follow Sections 3.4 and 6.3.

For stable failures, classify the cause as an infrastructure failure or
a confirmed code/build failure and follow Section 7.4. Only a confirmed
infrastructure failure permits a re-run against the same immutable
stable tag. A confirmed code/build failure makes the tag `BROKEN` and
the version identifier remains consumed.

If a published stable release fails post-publication verification,
follow Section 6.4: mark it `BROKEN`, change it to a pre-release, and
leave its tag and assets unchanged.

A successful workflow run must refer to the exact tag and commit
intended for publication.

### 9.4. Concurrency and duplicate publication

The release workflow must prevent concurrent publication attempts for
the same tag.

The workflow must not create duplicate releases for the same tag.

The workflow must not overwrite existing release assets.

If a workflow is re-run, it must first inspect the existing release and
its assets.

A re-run must not modify an immutable published artifact.

### 9.5. Repository and tag protection

The repository should protect `main` against unreviewed changes.

The repository should restrict who can create or modify release tags.

Published release tags must be protected against deletion and force
updates.

The maintainer must configure repository rules that support the
immutability requirements in Section 1.3.

------------------------------------------------------------------------

## 10. Release checklists

These checklists are an operational index of Sections 1--9.

Each checklist item refers to the section that defines the requirement.

A checklist must not introduce a new requirement. The maintainer must
add any new requirement to the relevant normative section before adding
it to a checklist.

The maintainer must complete every child item before checking its parent
item.

### 10.1. Candidate tag checklist

Complete this checklist before pushing `vX.Y.Z-rc.N`.

-   [ ] **Version is valid** ([Section
    1](#1-versioning-and-tag-integrity))
    -   [ ] Major, minor, or patch increment matches the compatibility
        impact.
    -   [ ] Version identifier has not been used or consumed.
    -   [ ] Candidate number is positive and has not been used.
    -   [ ] `__version__` equals `X.Y.Z-rc.N`.
    -   [ ] `project.version` equals `X.Y.Z-rc.N`.
    -   [ ] No other file maintains an independent project version.
-   [ ] **Implementation is complete** ([Section
    2](#2-development-workflow))
    -   [ ] Intended implementation is complete.
    -   [ ] Source and configuration changes have been reviewed.
    -   [ ] Temporary files and debugging code have been removed.
    -   [ ] Dependencies and packaging configuration have been checked.
    -   [ ] Candidate commit originates from `main`.
-   [ ] **Commit is clean and published** ([Section
    2.1](#21-commit-requirements))
    -   [ ] Commits represent logically distinct changes.
    -   [ ] No generated files, caches, build directories, or local
        configuration have been committed unintentionally.
    -   [ ] No published commit has been rewritten.
    -   [ ] `git status --short` is empty.
    -   [ ] The intended commit is present on remote `main`.
-   [ ] **Test configuration is valid** ([Section
    4](#4-testing-requirements))
    -   [ ] Relevant local tests pass.
    -   [ ] `xfail_strict = true` is set in `pyproject.toml`.
    -   [ ] The release configuration does not override strict XPASS
        handling.
    -   [ ] Known flaky tests have been investigated and documented.
-   [ ] **Release notes are prepared** ([Section
    8.4](#84-release-notes))
    -   [ ] `RELEASE_NOTES.md` describes the changes.
    -   [ ] Only applicable sections are included.
    -   [ ] Security entries use accurate vulnerability descriptions.
-   [ ] **Candidate tag is correct** ([Sections
    1.3](#13-git-tag-integrity) and
    [3.2](#32-create-and-verify-the-candidate-tag))
    -   [ ] Tag is annotated.
    -   [ ] Tag points to the intended commit.
    -   [ ] Remote tag verification confirms the peeled commit hash.
    -   [ ] The tag will remain unchanged after publication.

### 10.2. Candidate pipeline and validation checklist

Complete this checklist after pushing the candidate tag.

If a mandatory item fails, abandon the candidate. Do not complete checks
that depend on the failed item.

-   [ ] **Stage 1 passed** ([Section 3.3](#33-candidate-pipeline))
    -   [ ] Tag format and repository state are valid.
    -   [ ] Tag version matches both project version declarations.
    -   [ ] Dependencies installed successfully.
    -   [ ] Complete test suite passed.
    -   [ ] Workflow run refers to the exact candidate tag and commit.
-   [ ] **Test results are acceptable** ([Section
    4](#4-testing-requirements))
    -   [ ] Complete test report inspected.
    -   [ ] No unexpected failures or execution errors remain.
    -   [ ] No unexpected `XPASS` results remain.
    -   [ ] Every `XFAIL` and skip has a documented reason.
    -   [ ] No test was silently excluded.
    -   [ ] Flaky-test exceptions are documented and justified.
    -   [ ] Test environment details are recorded.
-   [ ] **Stage 2 passed** ([Sections 3.3](#33-candidate-pipeline) and
    [5](#5-build-and-packaging-requirements))
    -   [ ] Linux artifact built in the required environment.
    -   [ ] Windows artifact built in the required environment.
    -   [ ] Artifact names contain the candidate version.
    -   [ ] Embedded version metadata contains the candidate version.
    -   [ ] Artifact structure is correct.
    -   [ ] Artifact hygiene checks passed.
    -   [ ] SHA-256 checksums generated.
    -   [ ] Build environment and tool versions recorded.
-   [ ] **Candidate GitHub Release is correct** ([Section
    8.1](#81-candidate-publication))
    -   [ ] Release references the candidate tag.
    -   [ ] Release title contains the candidate version.
    -   [ ] Release is marked as a pre-release.
    -   [ ] Linux AppImage is present.
    -   [ ] Windows ZIP is present.
    -   [ ] `SHA256SUMS` is present.
    -   [ ] Release notes are present.
-   [ ] **Published Linux artifact verified** ([Section
    6.1](#61-linux-verification))
    -   [ ] Published asset downloaded.
    -   [ ] SHA-256 matches `SHA256SUMS`.
    -   [ ] Artifact exists and is executable.
    -   [ ] Architecture is x86_64.
    -   [ ] Application launches and initializes.
    -   [ ] Core functionality works.
    -   [ ] Encrypted storage works.
    -   [ ] Cryptographic operations work.
    -   [ ] ELF glibc requirements do not exceed the declared baseline.
    -   [ ] AppImage runs on the oldest supported glibc environment.
    -   [ ] Tested distribution and glibc version are recorded.
    -   [ ] Supported Linux environment checks pass.
-   [ ] **Published Windows artifact verified** ([Section
    6.2](#62-windows-verification))
    -   [ ] Published asset downloaded.
    -   [ ] SHA-256 matches `SHA256SUMS`.
    -   [ ] ZIP extracts successfully.
    -   [ ] Expected directory structure is present.
    -   [ ] Architecture is x86_64.
    -   [ ] Application launches and initializes.
    -   [ ] Core functionality works.
    -   [ ] Encrypted storage works.
    -   [ ] Cryptographic operations work.
    -   [ ] Runtime dependencies are available.
-   [ ] **Candidate is validated and frozen** ([Sections
    3.4](#34-candidate-failure-and-abandonment), 3.5, and 6)
    -   [ ] All required automated checks passed.
    -   [ ] All published assets passed verification.
    -   [ ] Candidate tag and assets remain unchanged.
    -   [ ] Candidate is recorded as `VALIDATED`.
    -   [ ] No further source changes are planned.

### 10.3. Stable release checklist

Complete this checklist only after the associated candidate reaches
`VALIDATED`. A candidate in any other state must not be promoted.

**Before creating the stable tag**

-   [ ] **Validated candidate identified** ([Sections
    3.5](#35-candidate-freeze) and 7.2)
    -   [ ] Candidate has the same `X.Y.Z` version.
    -   [ ] Candidate is recorded as `VALIDATED`.
    -   [ ] Candidate GitHub pre-release exists.
    -   [ ] Candidate tag and assets are unchanged.
-   [ ] **Stable version declarations updated** ([Section
    7.1](#71-stable-version-preparation))
    -   [ ] `__version__` contains `X.Y.Z`.
    -   [ ] `project.version` contains `X.Y.Z`.
    -   [ ] `RELEASE_NOTES.md` describes changes since the previous
        stable release.
    -   [ ] No pre-release suffix remains in the project version
        declarations.
-   [ ] **Stable preparation diff is valid** ([Section
    7.1](#71-stable-version-preparation))
    -   [ ] Stable commit descends from the validated candidate commit.
    -   [ ] Diff contains only `redoubt/__init__.py`, `pyproject.toml`,
        and `RELEASE_NOTES.md`.
    -   [ ] Version declaration changes are the only non-release-note
        changes.
    -   [ ] No application, test, dependency, packaging, or CI/CD
        changes are present.
-   [ ] **Stable preparation commit is published** ([Section
    2.1](#21-commit-requirements))
    -   [ ] Working tree is clean.
    -   [ ] Stable preparation commit is pushed to `main`.
    -   [ ] Remote `main` contains the intended commit.

**Stable tag creation**

-   [ ] **Stable tag is correct** ([Sections 1.3](#13-git-tag-integrity)
    and 7.3)
    -   [ ] Tag is annotated.
    -   [ ] Tag points to the stable preparation commit.
    -   [ ] Tag message contains the `Validated-RC` trailer.
    -   [ ] Trailer identifies the validated candidate.
    -   [ ] Stable version declarations match the tag.
    -   [ ] Tag is pushed and remains immutable.

**After stable tag creation**

-   [ ] **Stable workflow passed** ([Sections
    7.2](#72-associate-the-validated-candidate), 7.4, and 9)
    -   [ ] Workflow validates the stable tag.
    -   [ ] Workflow validates the associated candidate.
    -   [ ] Workflow validates the stable preparation diff.
    -   [ ] Complete test suite passed.
    -   [ ] Linux artifact built from the stable tag commit.
    -   [ ] Windows artifact built from the stable tag commit.
    -   [ ] Artifacts contain the stable version.
    -   [ ] Artifact structure and hygiene checks passed.
    -   [ ] SHA-256 checksums generated.
    -   [ ] No candidate artifacts were reused or relabelled.
-   [ ] **Stable GitHub Release is correct** ([Section
    8.2](#82-stable-publication))
    -   [ ] Release references the stable tag.
    -   [ ] Release title contains the stable version.
    -   [ ] Release is not marked as a pre-release while it is a valid
        stable release.
    -   [ ] If the release is `BROKEN`, it is marked as a pre-release
        and the checklist records the failure instead of treating
        publication as successful.
    -   [ ] Linux AppImage is present.
    -   [ ] Windows ZIP is present.
    -   [ ] `SHA256SUMS` is present (generated with `sha256sum Redoubt-*-x86_64.AppImage Redoubt-*-windows-x86_64.zip > SHA256SUMS`).
    -   [ ] Stable release notes are present.
    -   [ ] Published assets belong to the stable workflow run.
-   [ ] **Published Linux artifact verified** ([Section
    6.1](#61-linux-verification))
    -   [ ] Published asset downloaded.
    -   [ ] SHA-256 matches `SHA256SUMS`.
    -   [ ] Artifact exists and is executable.
    -   [ ] Architecture is x86_64.
    -   [ ] Application launches and initializes.
    -   [ ] Core functionality works.
    -   [ ] Encrypted storage works.
    -   [ ] Cryptographic operations work.
    -   [ ] ELF glibc requirements do not exceed the declared baseline.
    -   [ ] AppImage runs on the oldest supported glibc environment.
    -   [ ] Tested distribution and glibc version are recorded.
    -   [ ] Supported Linux environment checks pass.
-   [ ] **Published Windows artifact verified** ([Section
    6.2](#62-windows-verification))
    -   [ ] Published asset downloaded.
    -   [ ] SHA-256 matches `SHA256SUMS`.
    -   [ ] ZIP extracts successfully.
    -   [ ] Expected directory structure is present.
    -   [ ] Architecture is x86_64.
    -   [ ] Application launches and initializes.
    -   [ ] Core functionality works.
    -   [ ] Encrypted storage works.
    -   [ ] Cryptographic operations work.
    -   [ ] Runtime dependencies are available.
-   [ ] **Stable release is verified** ([Sections
    6.4](#64-stable-verification-failure) and 7.5)
    -   [ ] All required published assets passed verification.
    -   [ ] No source changes occurred after stable tag creation.
    -   [ ] Release is recorded as `VERIFIED`.
    -   [ ] If verification failed, the release is marked `BROKEN` and changed to a pre-release.
    -   [ ] A BROKEN release has a warning in its release
        description.
    -   [ ] Any correction uses a new version identifier and a new
        candidate cycle.
