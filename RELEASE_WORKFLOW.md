# Redoubt Development & Release Workflow

This document defines the mandatory development, testing, packaging,
validation, and publication procedures for Redoubt.

Its objective is to ensure that every release is reproducible,
traceable, tested, and consistent with its declared version. All
requirements are mandatory unless explicitly marked otherwise.

## 1. Release model and versioning

### 1.1. Version format

Stable releases follow `vA.B.C` (for example, `v1.2.3`, `v2.4.3`,
`v3.0.0`) and Semantic Versioning principles:

-   **Major (`A`)**: backward-incompatible changes to the established
    compatibility contract, including incompatible architectural or
    structural changes.
-   **Minor (`B`)**: new functionality or significant improvements that
    preserve backward compatibility.
-   **Patch (`C`)**: bug fixes, security fixes, performance
    improvements, and minor changes that do not warrant a minor release.

The initial stable release is `v1.0.0`. Version numbers must never
decrease or be reused.

### 1.2. Release candidates

Every stable release must be preceded by a release-candidate cycle.
Candidates use:

`vA.B.C-rc.X`

Examples: `v2.2.2-rc.1`, `v2.2.2-rc.2`.

Rules:

-   RC identifiers are monotonically increasing integers.
-   Every candidate has a unique Git tag.
-   Any change after a candidate is tagged requires a new candidate
    number and tag.
-   An abandoned candidate's tag remains in the repository; its number
    is never reused.
-   An RC is never represented or distributed as a stable release.
-   A stable release may be prepared only after an RC has completed the
    entire candidate validation procedure in §4.3 and §6.

### 1.3. Tag integrity

All release tags must be annotated. Once pushed to the remote
repository, a release tag is immutable.

The following are prohibited:

-   Deleting a published release tag.
-   Moving an existing release tag to another commit.
-   Reusing a published release identifier.
-   Force-pushing changes to a published release tag.

Corrections require a new version identifier. Every tag must reference
the exact commit intended for publication.

A stable version identifier is permanently consumed once its tag is pushed.
A stable release is valid only if every mandatory step succeeds, including
post-publication artifact verification. If even one failure occurs, the
release must immediately be classified as **BROKEN** and its GitHub Release
marked as a pre-release. The tag and assets must never be moved, deleted,
or recreated. The failure must be documented in the release description,
and the next release notes must explicitly record the broken version and
its failure. Any correction requires a new, higher version and a new RC
cycle.

## 2. Development and repository preparation

### 2.1. Release source and version declarations

All release candidates must originate from `main`.

The project version is declared in exactly two places:

-   `__version__` in `redoubt/__init__.py`
-   `version` in `pyproject.toml`

No other file may hard-code the project version. Packaging scripts,
AppImage metadata, PyInstaller specifications, Windows version
resources, and other consumers must derive it from these declarations.

### 2.2. Development preflight

Before preparing a candidate:

1.  Complete the intended implementation.
2.  Run relevant local tests.
3.  Review all changes.
4.  Remove temporary files, debugging code, generated artifacts, and
    unintended modifications.
5.  Verify dependency declarations and packaging configuration.
6.  Ensure that the repository contains no unintended changes.

### 2.3. Commit requirements

Commits must represent logically distinct changes and have clear
purpose-oriented messages.

Avoid:

-   Unrelated changes in one commit.
-   Unnecessary temporary commits on `main`.
-   Committing generated files, caches, build directories, or local
    configuration.
-   Amending or rewriting commits that have already been published.

Stage files explicitly whenever practical:

``` bash
git status
git add <specific-files>
git diff --cached
git commit -m "..."
git push origin main
```

Before tagging, verify:

``` bash
git status --short
git log -1 --oneline
git ls-remote origin refs/heads/main
```

The working tree must be clean, and the intended commit must be present
on the remote repository.

## 3. Testing requirements

Every release candidate and every stable release must pass the complete
automated test suite.

Run tests from the repository root:

``` bash
PYTHONPATH=. python -m pytest -v -ra tests/
```

### 3.1. Acceptance criteria

A test suite is successful only when:

-   No unexpected test failures occur.
-   No unexpected test execution errors occur.
-   No unexplained skipped tests remain.
-   No unexpected `XPASS` results occur.
-   All expected failures (`XFAIL`) have documented reasons.
-   All intentional skips have documented reasons.
-   No test has been silently excluded from the release test
    configuration.

Strict XPASS handling is mandatory in `pyproject.toml`:

``` toml
[tool.pytest.ini_options]
xfail_strict = true
```

This setting must not be overridden or shadowed by another pytest
configuration file (for example, `pytest.ini`) or by command-line
options in the release test configuration. A successful exit code alone
does not replace inspection of the complete test report.

### 3.2. Flaky tests

A flaky test is one whose outcome changes without a corresponding change
in the tested implementation or environment.

Potential causes include race conditions, timing-dependent assertions,
network latency, resource contention, environment-dependent behavior,
and incorrect timeout thresholds.

Flaky tests must be investigated. A later successful execution does not
invalidate an earlier failure.

Temporary exceptions require:

-   Identification of the affected test.
-   Documentation of the failure and its suspected cause.
-   Justification for the exception.
-   A defined remediation plan.

Exceptions must never conceal known failures.

### 3.3. Reproducibility

Release validation should use a consistent environment. Where possible:

-   Pin dependency versions.
-   Use the same Python version across equivalent test environments.
-   Record the Python version and operating system.
-   Keep CI and local test configurations consistent.
-   Avoid tests that depend on external services unless their
    availability is explicitly controlled.

## 4. Release candidate lifecycle

### 4.1. Candidate creation

Create an annotated tag on the intended commit:

``` bash
git tag -a v2.2.2-rc.1 -m "Release candidate v2.2.2-rc.1"
git push origin v2.2.2-rc.1
```

Verify the remote tag:

``` bash
git ls-remote origin refs/tags/v2.2.2-rc.1
```

The tag must reference the intended commit. From this point onward, it
is immutable.

### 4.2. Candidate pipeline

Every pushed RC tag must trigger the release CI/CD workflow. The
candidate pipeline has two stages.

**Stage 1 --- Gate (always executed)**

1.  Repository and version consistency checks.
2.  Python dependency installation.
3.  Complete automated test suite.

**Stage 2 --- Build and publication (only if Stage 1 passes and no other
error is known)**

1.  Package and generate distributable artifacts.
2.  Verify artifact structure.
3.  Generate SHA-256 checksums.
4.  Validate the generated artifacts.
5.  Publish a GitHub pre-release (§8).

After publication, verify the published assets independently (§6). An RC
is validated only when Stage 1, Stage 2, and published-artifact
verification all succeed.

The workflow must fail if any mandatory step in an executed stage fails.

### 4.3. Candidate failure and iteration

Abandon a candidate as soon as an error is identified, whether by CI/CD,
artifact verification, or a maintainer. Examples include a failing test,
an oversight, or any issue requiring a correction.

When a candidate is abandoned:

1.  Stop the candidate pipeline; remaining steps need not be completed.
2.  Document the failure or issue.
3.  Implement the correction, commit it, and push it to `main`.
4.  Create the next candidate tag.

The point of failure determines what may already exist:

-   **Stage 1 failure:** no build or GitHub Release is required.
-   **Stage 2 or published-artifact verification failure:** a GitHub
    pre-release may already exist. Leave its tag and assets unchanged;
    the candidate remains abandoned and must not be promoted.

Example:

``` text
v2.2.2-rc.1 → ABANDONED (test failure; no build, no release)
v2.2.2-rc.2 → ABANDONED (artifact verification failed; published release left unchanged)
v2.2.2-rc.3 → VALIDATED
```

A validated candidate is frozen. It must not be modified before stable
publication except for the version and release-note changes explicitly
permitted by §7.1.

## 5. Build and packaging requirements

Every release that reaches the build stage must produce both required
distributable artifacts. This includes stable releases and RCs that pass
Stage 1.

Candidate artifact names and embedded metadata must include
`X.Y.Z-rc.N`; stable artifact names and metadata must include `X.Y.Z`.

### 5.1. Linux x86_64

Required artifact:

-   Stable: `Redoubt-X.Y.Z-x86_64.AppImage`
-   Candidate: `Redoubt-X.Y.Z-rc.N-x86_64.AppImage`

Build requirements:

-   Build environment: Ubuntu 22.04.
-   glibc baseline: 2.35.
-   Python: 3.12.16 or earlier.
-   Architecture: x86_64.

The AppImage must be tested on supported Linux environments.

### 5.2. Windows x86_64

Required artifact:

-   Stable: `Redoubt-X.Y.Z-windows-x86_64.zip`
-   Candidate: `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`

Build requirements:

-   Build environment: Windows 10 22H2.
-   Python: 3.12.10 or earlier.
-   Architecture: x86_64.
-   Packaging: PyInstaller `--onedir`.

Expected archive structure:

``` text
Redoubt-X.Y.Z-windows-x86_64.zip
└── redoubt/
    ├── Redoubt.exe
    └── _internal/
        └── ...
```

The archive must contain all required runtime dependencies. The
executable must be tested on Windows before the release is considered
validated.

### 5.3. Artifact hygiene

Distributable archives must not contain unintended files, including:

-   `__pycache__/`, `*.pyc`, or `.pytest_cache/`.
-   Temporary build files.
-   Local configuration files.
-   Development-only dependencies.
-   Unintended logs or debugging artifacts.

Include only files required for distribution.

## 6. Artifact verification

Passing the Python test suite does not establish that packaged
applications work correctly.

Every release whose artifacts are built and published, whether an RC or
stable release, must undergo independent verification. Verify the exact
published assets, after confirming that their SHA-256 checksums match
`SHA256SUMS`.

Verification results do not carry over between releases. Stable
artifacts are separate builds from candidate artifacts and must be
verified independently.

### 6.1. Linux verification

-   Confirm that the AppImage exists and is executable.
-   Launch it and verify successful initialization.
-   Verify core application functionality.
-   Verify encrypted storage operations.
-   Verify cryptographic operations.
-   Verify that required runtime dependencies are available.

### 6.2. Windows verification

-   Extract the ZIP archive.
-   Launch `Redoubt.exe` and verify successful initialization.
-   Verify core application functionality.
-   Verify encrypted storage operations.
-   Verify cryptographic operations.
-   Verify that all required runtime dependencies are bundled.

### 6.3. Verification outcome

-   **RC:** failed verification abandons the candidate (§4.3). It is not
    validated and cannot be promoted.
-   **Stable:** verification occurs after publication. A failed check
    makes the stable release **BROKEN** immediately. Change its GitHub
    Release status to pre-release and clearly mark it `BROKEN` in the
    title or description, including the failure reason. Do not move,
    delete, recreate, or replace the tag or assets. If no GitHub Release
    exists yet, create one for the consumed tag as a pre-release, with a
    failure notice; attach only artifacts that have passed their required
    validation. Record the broken version and failure in the next release
    notes. Correct the issue through a new RC cycle and a higher version.

## 7. Stable release preparation and promotion

A stable release must be built from a dedicated stable-version commit.
Its tag must not point to the RC commit: the final validated RC and the
stable release must have different version identifiers in project
metadata.

The RC validates the application at its candidate version. After
validation, create a separate commit that changes only the version
declarations and release notes.

### 7.1. Stable-version preparation

After the RC has passed all checks in §4.2, §4.3, and §6:

1.  Change `__version__` in `redoubt/__init__.py` from `X.Y.Z-rc.N` to
    `X.Y.Z`.
2.  Change `version` in `pyproject.toml` from `X.Y.Z-rc.N` to `X.Y.Z`.
3.  Update `RELEASE_NOTES.md` to describe changes since the previous
    stable release.
4.  Verify that no release-candidate suffix remains in any version
    declaration.
5.  Verify that the diff against the validated candidate contains only
    the permitted changes.
6.  Commit and push the stable-version changes to `main`.

These are the only permitted changes between the validated RC tag and
its associated stable tag:

-   `__version__` in `redoubt/__init__.py`.
-   `version` in `pyproject.toml`.
-   Release notes.

Any other change---including application code, tests, dependencies,
packaging or build configuration, CI/CD configuration, or
documentation---requires a new version, a new RC, and full validation.
This applies even to changes considered trivial.

### 7.2. Stable tag creation

Create an annotated stable tag on the stable-version preparation commit:

``` bash
git tag -a v2.3.0 -m "Release v2.3.0"
git push origin v2.3.0
```

The tag must reference the commit containing stable metadata (`X.Y.Z`),
not the preceding RC commit (`X.Y.Z-rc.N`).

Verify the tag and project version:

``` bash
git show v2.3.0:pyproject.toml
git show v2.3.0:redoubt/__init__.py
git rev-parse v2.3.0^{commit}
git diff --stat v2.2.2-rc.2 v2.3.0
```

The stable tag is immutable once pushed.

### 7.3. Stable build and publication

Every stable tag must result in a GitHub Release with its assets. Unlike
an RC, a stable release has no early-abort publication path: pushing the
stable tag must trigger the complete stable workflow.

The workflow must independently:

1.  Verify that the tag version matches `__version__` and
    `pyproject.toml`.
2.  Verify that the diff from the associated validated RC contains only
    the changes permitted by §7.1.
3.  Run the complete automated test suite.
4.  Build Linux and Windows artifacts in the required environments (§5).
5.  Generate SHA-256 checksums.
6.  Validate the generated artifacts.
7.  Create the stable GitHub Release and upload artifacts, checksums,
    and release notes after all mandatory jobs succeed.

Stable artifacts must be built from the exact commit referenced by the
stable tag. Do not relabel or reuse RC artifacts because stable and
candidate builds have different embedded version identifiers.

After publication, verify the stable artifacts independently (§6). No
commits or source modifications may be introduced between stable tag
creation and GitHub Release publication.

**Promotion rule: zero failures.** A stable release is considered
successfully promoted only when every mandatory check, build, publication,
and independent artifact-verification step succeeds. A single failure,
including a failure discovered after publication, immediately invalidates
its stable status.

On any failure, immediately mark the GitHub Release `BROKEN` and switch
it to pre-release status. If the GitHub Release has not yet been created,
create a pre-release entry for the already-pushed stable tag describing
the failure; upload only artifacts that passed validation. Keep the tag
and any already-published assets unchanged. The version identifier is
consumed. Document the broken version and failure in the next release
notes, then fix the issue through a new RC cycle and a higher version.

## 8. GitHub Release publication

GitHub Releases are the official distribution mechanism for Redoubt
binaries and release documentation.

The release CI/CD workflow must create a GitHub Release automatically
after the corresponding tag has passed all mandatory validation and
build procedures.

### 8.1. Publication rules

-   **Stable tag:** a stable GitHub Release with assets is always
    required.
-   **RC tag:** a GitHub pre-release is published only if Stage 1 and
    Stage 2 succeed. An abandoned RC may have no release.

Create releases using the GitHub CLI (`gh`). The following commands
illustrate the equivalent manual operation for diagnostic or recovery
purposes; they do not replace the automated workflow.

Stable release:

``` bash
gh release create v2.3.0 \
  Redoubt-2.3.0-x86_64.AppImage \
  Redoubt-2.3.0-windows-x86_64.zip \
  SHA256SUMS \
  --title "Redoubt 2.3.0" \
  --notes-file RELEASE_NOTES.md
```

Release candidate:

``` bash
gh release create v2.3.0-rc.2 \
  Redoubt-2.3.0-rc.2-x86_64.AppImage \
  Redoubt-2.3.0-rc.2-windows-x86_64.zip \
  SHA256SUMS \
  --title "Redoubt 2.3.0-rc.2" \
  --notes-file RELEASE_NOTES.md \
  --prerelease
```

### 8.2. Release requirements

Every GitHub Release must:

-   Reference the corresponding existing Git tag.
-   Use the correct version in its title.
-   Include the Linux AppImage.
-   Include the Windows ZIP distribution.
-   Include accurate release notes.
-   Include SHA-256 checksums for all distributable artifacts.

RCs must be marked as pre-releases (`--prerelease`). Stable releases
must not use that flag.

The workflow must have the permissions required to publish releases,
including `contents: write`. It must not publish a release if any
mandatory validation or build job fails.

### 8.3. Release notes

Every published release must include accurate and concise release notes
stored in `RELEASE_NOTES.md`.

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

Include only relevant sections.

Security-related changes should describe, when appropriate:

-   The nature of the vulnerability.
-   Its potential impact.
-   Affected versions.
-   The version containing the correction.

Do not classify every bug as a security vulnerability. Release notes
must describe changes actually introduced by that release. Stable
release notes describe changes since the previous stable release, not
merely since the last RC.

## 9. CI/CD integrity and failure policy

The release CI/CD pipeline is mandatory. It must validate RC and stable
tags independently.

### 9.1. Required triggers

The release workflow must support:

-   Release-candidate tag pushes.
-   Stable-release tag pushes.
-   Manual execution for diagnostic purposes.

### 9.2. Required validation

The workflow must verify:

-   Correct tag format.
-   Tag version matches `__version__` and `pyproject.toml` `version`.
-   Tag references the intended commit.
-   Repository state is consistent with the release.
-   For stable tags, the diff against the associated validated RC
    contains only the changes permitted by §7.1.
-   All mandatory tests and build operations complete successfully.

A green CI status must correspond to the exact commit and artifacts
intended for publication.

### 9.3. Failure policy

Any mandatory failure invalidates the current release attempt. The
failure must be investigated, and the affected tag must not be moved or
deleted. Recovery depends on the tag type:

| | Release candidate | Stable |
|---|---|---|
| Any mandatory failure | Abandon the candidate; no further pipeline steps are required | Immediately classify as `BROKEN`; mark/create the GitHub Release as a pre-release |
| Tag and assets | Keep any existing tag/release/assets unchanged | Keep tag and existing assets unchanged; do not replace them |
| Version identifier | RC number is consumed | Stable version is consumed |
| Recovery | Correct and create the next `rc.N` | Correct through a new RC cycle with a higher stable version |
| Release notes | Record relevant candidate failure as appropriate | Next release notes must explicitly identify the broken version and failure |

A broken stable release must not be presented as a successful stable
release. Its GitHub Release must be visibly labeled `BROKEN`, switched to
pre-release status, and include the failure reason. If publication had
not yet created a GitHub Release, create a pre-release record for the
consumed tag; attach only validated artifacts.

The stable promotion criterion is **zero failures across the entire
workflow**, including post-publication verification. A green CI status
must correspond to the exact commit and artifacts intended for
publication, and does not override a later verification failure.


## 10. Operational checklists

These checklists are an operational index of §§1--9, not alternative
definitions. The relevant section remains authoritative if a checklist
and a section disagree. Every sub-item must be satisfied before its
parent item is checked.

### 10.1. Release candidate (RC)

#### 10.1.1. Pre-tag: source preparation

- [ ] **Version**
    - [ ] Correct major/minor/patch increment; identifier is not reused
        or lower than a consumed version.
    - [ ] RC number is monotonic and the tag does not already exist.
    - [ ] `__version__` and `pyproject.toml` both equal `X.Y.Z-rc.N`.
    - [ ] No other file hard-codes the project version.

- [ ] **Implementation**
    - [ ] Implementation is complete and reviewed.
    - [ ] Candidate originates from `main`.
    - [ ] Dependencies and packaging configuration are verified.
    - [ ] Temporary files, debug code, generated artifacts, and
        unintended modifications are removed.

- [ ] **Repository**
    - [ ] Commits are logically distinct; published commits have not
        been rewritten.
    - [ ] No generated files, caches, build directories, or local
        configuration are committed.
    - [ ] Working tree is clean.
    - [ ] Intended commit is pushed to `main`.

- [ ] **Local test readiness**
    - [ ] Relevant local tests pass.
    - [ ] `xfail_strict = true` is configured and not shadowed.
    - [ ] Known flaky tests are addressed or documented.

- [ ] **Release notes**
    - [ ] `RELEASE_NOTES.md` is updated and includes only relevant
        sections.
    - [ ] Notes describe changes introduced by this release (even coming from another RC).
    - [ ] Security entries follow §8.3.

- [ ] **Tag**
    - [ ] Annotated tag points to the intended commit.
    - [ ] Remote tag points to the intended commit.
    - [ ] Tag is immutable; corrections will use a new candidate.

#### 10.1.2. Post-tag / pre-releasing

If any mandatory check fails, abandon the candidate and create the
next RC. Do not publish a candidate that has not passed validation.

- [ ] **Stage 1 --- Gate**
    - [ ] Tag format and version declarations match.
    - [ ] Repository and version consistency checks pass.
    - [ ] Dependencies install successfully.
    - [ ] Full test suite passes for the exact tag and commit.
    - [ ] Full test report is inspected: no unexpected failures,
        errors, or `XPASS`.
    - [ ] Every `XFAIL` and skip has a documented reason; no test is
        silently excluded.
    - [ ] Flaky-test exceptions, if any, include the test, suspected
        cause, justification, and remediation plan.
    - [ ] Python version and OS are recorded; CI and local
        configurations are consistent.

- [ ] **Stage 2 --- Build**
    - [ ] Linux build uses Ubuntu 22.04, glibc 2.35, Python ≤ 3.12.16,
        x86_64.
    - [ ] Windows build uses Windows 10 22H2, Python ≤ 3.12.10,
        x86_64, PyInstaller `--onedir`.
    - [ ] Artifacts are built from the exact candidate tag commit.
    - [ ] Artifact names and embedded metadata contain `X.Y.Z-rc.N`.
    - [ ] Build environments and versions are recorded.

- [ ] **Stage 3 --- Artifact validation**
    - [ ] Artifact structure verification passes.
    - [ ] SHA-256 checksums are generated.
    - [ ] Artifact validation passes.
    - [ ] Neither artifact contains caches, logs, local configuration,
        development dependencies, or temporary build files.

- [ ] **Linux AppImage**
    - [ ] AppImage exists and is executable.
    - [ ] AppImage launches and initializes.
    - [ ] Core functionality, encrypted storage, and cryptographic
        operations work.
    - [ ] Runtime dependencies are available; architecture is x86_64.
    - [ ] Tested on supported Linux environments.

- [ ] **Windows ZIP**
    - [ ] ZIP extracts to `redoubt/Redoubt.exe` and `_internal/`.
    - [ ] Executable launches and initializes.
    - [ ] Core functionality, encrypted storage, and cryptographic
        operations work.
    - [ ] Runtime dependencies are bundled; architecture is x86_64.

- [ ] **Publication**
    - [ ] GitHub pre-release uses the correct title and pre-release
        status.
    - [ ] Release contains AppImage, ZIP, `SHA256SUMS`, and release
        notes.
    - [ ] Published asset checksums match `SHA256SUMS`.

#### 10.1.3. Post-release: candidate disposition

- [ ] Every mandatory check in §10.1.2 passed on the exact candidate
    tag, commit, and published assets.
- [ ] Published tag and assets remain unchanged.
- [ ] Candidate is frozen; only the changes permitted by §7.1 may
    follow.
- [ ] Candidate is eligible for stable promotion only after completing
    the full RC validation process.

### 10.2. Stable release

#### 10.2.1. Pre-tag: promotion preparation

- [ ] **Validated source RC**
    - [ ] Associated RC completed §10.1.2 in full.
    - [ ] Stable version is not previously used or consumed.

- [ ] **Stable preparation commit**
    - [ ] Only `redoubt/__init__.py`, `pyproject.toml`, and
        `RELEASE_NOTES.md` differ from the validated RC.
    - [ ] The two version declarations contain `X.Y.Z`, with no RC
        suffix.
    - [ ] Release notes describe changes since the previous stable
        release.
    - [ ] `git merge-base --is-ancestor vX.Y.Z-rc.N <stable-commit>`
        succeeds.
    - [ ] `git diff --stat vX.Y.Z-rc.N <stable-commit>` lists only the
        three permitted files.
    - [ ] `git diff vX.Y.Z-rc.N <stable-commit> -- . ':!RELEASE_NOTES.md'`
        shows only the two version-line changes.
    - [ ] Any other required change stops promotion and requires a new
        candidate cycle.
    - [ ] Commit is pushed to `main`; working tree is clean.

- [ ] **Stable tag**
    - [ ] Annotated `vX.Y.Z` tag points to the stable preparation
        commit, not the RC commit.
    - [ ] `git show` confirms stable metadata in both version
        declarations.
    - [ ] `git rev-parse vX.Y.Z^{commit}` matches the intended commit.
    - [ ] Tag is immutable; no commits are introduced before
        publication.

#### 10.2.2. Post-tag / pre-releasing

- [ ] **CI gate**
    - [ ] Tag version matches both project version declarations.
    - [ ] Diff against the validated RC contains only permitted
        changes.
    - [ ] Full test suite passes and meets §3.1 acceptance criteria.
    - [ ] No unexpected failures, errors, or `XPASS` are present.
    - [ ] Every `XFAIL` and skip has a documented reason.

- [ ] **Build**
    - [ ] Linux and Windows artifacts are built in the required
        environments.
    - [ ] Artifacts come from the exact stable tag commit and are not
        reused or relabelled RC assets.
    - [ ] Embedded metadata contains `X.Y.Z` without an RC suffix.
    - [ ] Build environments and versions are recorded.

- [ ] **Artifact validation**
    - [ ] Artifact structure verification passes.
    - [ ] SHA-256 checksums are generated.
    - [ ] Neither artifact contains unintended files.
    - [ ] Linux AppImage passes launch, initialization, core,
        storage, crypto, and runtime checks.
    - [ ] Windows ZIP passes extraction, launch, initialization,
        core, storage, crypto, and dependency checks.
    - [ ] Published checksums will match the validated assets.

- [ ] **Publication gate**
    - [ ] All mandatory CI, build, and artifact validation jobs pass.
    - [ ] Workflow creates the GitHub Release only after all mandatory
        jobs succeed.
    - [ ] Release uses `vX.Y.Z`, title `Redoubt X.Y.Z`, and stable
        status (not pre-release).
    - [ ] Release contains AppImage, ZIP, `SHA256SUMS`, and final
        release notes.

- [ ] **Failure handling**
    - [ ] On workflow failure, tag is not moved, deleted, or
        recreated.
    - [ ] Version is consumed; recovery uses a higher version through
        a new RC cycle.

#### 10.2.3. Post-release: stable verification and disposition

- [ ] **Published asset verification**
    - [ ] Published Linux AppImage checksum matches `SHA256SUMS`.
    - [ ] Published Windows ZIP checksum matches `SHA256SUMS`.
    - [ ] Published Linux AppImage exists, is executable, launches,
        initializes, and passes core, storage, crypto, and runtime
        checks.
    - [ ] Published Windows ZIP extracts correctly, launches,
        initializes, and passes core, storage, crypto, and dependency
        checks.

- [ ] **Release disposition**
    - [ ] Stable release remains valid only if every mandatory
        verification passes.
    - [ ] Any single stable failure immediately marks the release
        `BROKEN` and switches it to pre-release status (or creates a
        pre-release entry if publication had not occurred).
    - [ ] Tag and existing assets remain unchanged.
    - [ ] The next release notes explicitly record the broken version
        and failure.
    - [ ] Correction follows a new RC cycle with a higher version.
     
No commits or source modifications may occur between stable tag creation
and GitHub Release publication. If source changes are required after
tagging, do not move or reuse the tag; restart the release process with
a new valid version identifier.
