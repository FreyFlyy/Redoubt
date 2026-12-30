# Redoubt Release Workflow — Complete Guide and Checklist

This document is written so that a person who has never released Redoubt can follow it from zero, in order, without guessing. Every step says **what** to do, **why**, **how**, **what you should see**, and **what to do if you don't**.

Formal policy (full state definitions, prohibitions, failure classification, CI/CD rules) lives in `RELEASE_STRUCTURE.md`. You do not need to read it first: everything you need to act is here. If the two ever disagree, `RELEASE_STRUCTURE.md` wins.

---

## 0. Read this first

### 0.1. Legend

| Mark | Meaning |
|---|---|
| **[YOU]** | A manual action by the maintainer |
| **[CI]** | Done automatically by the release workflow (GitHub Actions). Your job is to *check* that it happened and passed |
| `Why` | The reason for the step. If a step feels pointless, read this |
| `Expect` | The exact result of a correct step |
| `If not` | What to do when the result differs |
| `[ ]` | A checkbox: tick it only when the step is fully done |

### 0.2. Five golden rules

1. **A pushed tag is permanent.** After `git push` of a release tag you can never delete it, move it, overwrite it, or reuse its version. (Before pushing, a *local* tag may still be deleted.) The commit and tree identified by the tag never change. After a stable Release reaches `VERIFIED`, optional post-tag non-core changes may be committed in one or more commits under the rules in phase 14. They must not alter the stable tag, the published Release or its assets. No post-tag non-core change is allowed for an RC.
2. **A failed check is never waived.** Not "it's flaky", not "it passed on retry". The failed release is abandoned and fixed in a *new* version.
3. **If you cannot establish a result, it counts as a failure.** Missing log, unreadable report, unverifiable checksum: stop and treat it as failed.
4. **Never change anything already published.** No replacing, adding or removing assets, no moving tags, no silent edits to a published Release's assets or tag. The assets are attached once by the release workflow, when it creates the Release, and never touched again. The narrowly scoped post-tag non-core commit in phase 14 changes only the repository branch, not the tag, Release metadata or assets. Corrections to the product, tests, build, packaging or CI always use a new version number.
5. **Verify the published files, not your local build.** What users download is what must be checked.

### 0.3. The whole process on one page

```
LOCAL VALIDATION (before any tag): tests + every checklist of phase 1 pass

PART A — RELEASE CANDIDATE (RC).  Repeat with rc.1, rc.2, ... until one is VALIDATED
  1 Prepare on prepare/vX.Y.Z-rc.N + validate locally  →  PR (PR_a_release.sh)  →  merge
  →  2 Tag RC on the merged main (push starts the workflow)
  →  3 CI: validate tag/versions → tests → security scans
        → build Linux AppImage + Windows ZIP + Python sdist/wheel → static checks → SHA256SUMS
        → publish the Pre-release with the four assets automatically
        (RC tags do not publish to PyPI)
  →  4–5 YOU inspect the workflow run and the published Pre-release
  →  6 YOU verify the published files on Linux and Windows
  →  7 YOU declare VALIDATED + freeze
        any failure at 3–7  →  F1 abandon this RC, fix on main, go back to 1 with rc.(N+1)

PART B — STABLE.  Only from a VALIDATED RC
  8 ONE version-only commit via PR (PR_a_release.sh, squash merge) → 9 Tag stable via promote_rc_to_stable.sh
  →  10–11 CI builds, checks, writes SHA256SUMS, publishes the stable Release and publishes redoubt-messenger to PyPI automatically
  →  12 YOU inspect the workflow run, the published stable Release and the PyPI release
  →  13 YOU verify the published files  →  VERIFIED
  →  14 Optional post-tag non-core updates (one or more commits), merged into main through a PR
        any release failure  →  F2 (BROKEN, or infrastructure retry)  →  new version, back to 1
```

Why two parts: the RC is the rehearsal. It proves a commit can be built, published and verified. The stable release is the *same code* with only the version number changed (exactly one commit apart, touching only the version lines and the release notes), so what you ship is what you validated. After the stable Release is VERIFIED, optional documentation-only/non-core updates may be added in one or more commits; they are not part of the release and are never used to rebuild its artifacts.

### 0.4. How the CI is started (read this once)

- The release workflow (`.github/workflows/build-release.yml`) runs **automatically on every tag push matching `v*`** (candidate and stable tags alike). It can also be started manually with `workflow_dispatch` by supplying an existing tag.
- Pushing the tag starts the **whole pipeline**: tag/version validation → test suite → security scans (`pip-audit`, `bandit`) → Linux AppImage build → Windows ZIP build → Python sdist/wheel build → static checks and `SHA256SUMS` → creation of the GitHub Release with the four assets attached. On stable tags only, after the GitHub Release exists, `publish-pypi` uploads the verified Python distributions to PyPI as `redoubt-messenger` via Trusted Publishing (OIDC); RC tags build the distributions but do not upload them.
- If any job fails before the `publish` job, **no Release is created**. If a Release for that tag already exists, the `publish` job refuses to modify or overwrite it.
- The tag name, the Release title and the project version all coincide:

| | Tag | Release title | Version in `__init__.py` and `pyproject.toml` | Release type |
|---|---|---|---|---|
| RC | `vX.Y.Z-rc.N` | `vX.Y.Z-rc.N` | `X.Y.Z-rc.N` | Pre-release (`--prerelease`) |
| Stable | `vX.Y.Z` | `vX.Y.Z` | `X.Y.Z` | Release (marked `--latest`) |

- The Release description is taken from `RELEASE_NOTES.md` on the tagged commit. Make sure it is final before pushing the tag.
- Tags must be **annotated and SSH-signed**: the workflow checks that the tag object type is `tag`, that `git verify-tag` accepts its SSH signature against the release signing key pinned in the workflow (public copy: `docs/release-signing-key.pub`), and that its peeled commit matches the checked-out commit.
- Builds run on GitHub-hosted runners: Ubuntu 22.04 with Python 3.12.16 (AppImage) and `windows-2022` with Python 3.12.10 (ZIP). GitHub-hosted `windows-2022` is Windows Server 2022, not Windows 10 22H2; for an exact Windows 10 22H2 build a self-hosted runner must be used.
- The workflow does **not** run the manual smoke tests S1–S7. Those remain the maintainer's post-publication checks (phase 6 for RC, phase 13 for stable).
- Editing a Release description afterwards does not restart the workflow.

### 0.5. Glossary

| Term | Plain meaning |
|---|---|
| **Tag** | A permanent label on one commit, e.g. `v2.3.0`. Releases are built from tags |
| **Annotated tag** | A tag that is a full Git object (has author, date, message). Created with `git tag -a`. A *lightweight* tag (no `-a`) is not allowed |
| **Signed tag** | An annotated tag carrying an SSH signature made with the release signing key (`docs/release-signing-key.pub`). Created with `git tag -s`; every release tag must be signed |
| **Tag object vs peeled commit** | For an annotated tag, Git has two hashes: the tag object itself, and the commit it points to (the *peeled* commit, written `refs/tags/NAME^{}`). You compare the peeled commit with the commit you intended |
| **RC (release candidate)** | `vX.Y.Z-rc.N`. A rehearsal build of version X.Y.Z. Never shipped as stable |
| **Stable** | `vX.Y.Z`. The real release |
| **Consumed version** | A stable version whose tag was ever pushed. Even if everything failed, that number can never be used again |
| **Workflow / CI** | The automated GitHub Actions pipeline that validates, tests, builds, verifies and publishes a Release when a release tag is pushed |
| **Pre-release** | A GitHub Release flagged "pre-release". Used for candidates |
| **Published** | Visible to users on GitHub Releases |
| **Asset** | A file attached to a GitHub Release (AppImage, ZIP, `SHA256SUMS`, SLSA provenance `.intoto.jsonl`) |
| **SHA-256 checksum** | A fingerprint of a file. If one byte changes, the fingerprint changes |
| **`SHA256SUMS`** | A text file listing one SHA-256 per distributable binary asset. It never lists itself |
| **Build record** | Optional summary of the build environment and tool versions; the workflow logs dependency versions (`pip freeze`) and records the run/traceability data in the Actions log |
| **Build info** | A small file that would be embedded in each artifact stating its version and the commit it was built from (proposed — not implemented, see P7.4) |
| **AppImage** | The single-file Linux app format Redoubt ships |
| **glibc** | The C library of Linux. An app built against a new glibc will not start on an older one. Baseline here: **2.35** |
| **ELF** | The Linux executable/library file format. You can read which glibc versions it needs |
| **`GLIBC_x.y` symbol** | A marker inside an ELF file saying "needs glibc x.y or newer" |
| **PyInstaller `--onedir`** | Packages the Windows app as a folder (`Redoubt.exe` + `_internal/`) instead of one exe |
| **XFAIL** | A test *expected* to fail (documented reason) |
| **XPASS** | An XFAIL test that unexpectedly passed. Treated as a failure here (`xfail_strict = true`) |
| **Skipped test** | A test that did not run. Must have a documented reason |
| **Flaky test** | A test whose result changes without any change in code or environment |
| **VALIDATED** | RC verdict: passed everything, including your manual checks on the published files |
| **VERIFIED** | Stable verdict: published files checked by you, all passed |
| **ABANDONED** | RC that failed or was stopped. Its tag and files stay forever |
| **BROKEN** | Stable that has a confirmed defect |
| **Core files** | Runtime source, tests, dependencies, build/packaging configuration, CI/CD, release tooling and any file that can affect product behavior, tests, build output or release verification |
| **Non-core allowlist** | Only `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md` and files below `docs/`; no other path is implicitly allowed |
| **Post-tag non-core update** | An optional change committed after stable `VERIFIED`; one or more commits are allowed, and every changed path must satisfy the non-core allowlist |

### 0.6. Placeholders

| Placeholder | Meaning | Example |
|---|---|---|
| `X.Y.Z` | Stable version | `2.3.0` |
| `N` | RC number | `1` |
| `vX.Y.Z-rc.N` | RC tag | `v2.3.0-rc.1` |
| `<stable-commit>` | Hash of the stable preparation commit | `a1b2c3d…` |
| `<workflow-run-id>` | Number in the URL of the GitHub Actions run (`…/actions/runs/<id>`) | `1234567890` |

---

## 1. Before you start

### 1.1. Tools and machines

- [ ] `git`, with push rights to the repository.
- [ ] GitHub CLI `gh`, logged in (`gh auth status`). Used for inspecting runs/Releases and downloading published assets.
- [ ] Python 3.12 and the project's dev dependencies plus the CI test tools (`pytest==9.2.0`, `pytest-cov==7.1.0`, `coverage==7.18.0`), to run tests locally.
- [ ] **Linux verification machine**: Ubuntu 22.04 x86_64 (**glibc 2.35**; a VM or container is fine) to run the published AppImage through P3/S1–S7. Check: `ldd --version | head -1` → ends in `2.35`.
- [ ] **Windows verification machine**: Windows 10 22H2 x86_64 to run the published ZIP through P5/S1–S7.
- [ ] Linux tools: `sha256sum`, `file`, `objdump` (package `binutils`), `unzip`.
- [ ] **PyPI Trusted Publisher** configured once for the project `redoubt-messenger`: GitHub owner `FreyFlyy`, repository `Redoubt`, workflow filename `build-release.yml`, environment `pypi`. For the first release, add it as a pending publisher on PyPI; no API token or repository secret is needed. Create the GitHub `pypi` environment (optionally with required reviewers).
- [ ] Builds are executed by GitHub Actions in `.github/workflows/build-release.yml`; the maintainer does not need local Linux/Windows build machines for the release pipeline.

### 1.2. Project values that must be written down once

The release rules require tests on "supported environments" and of "core functionality", but do not list them. Fill this section once so nobody improvises. **The entries below are proposals; confirm or replace them, and keep this list current.**

- [ ] **Supported Linux environments** (proposed): Ubuntu 22.04 x86_64 (glibc 2.35) is the oldest supported and is the mandatory test target. Add any other distribution you want to claim, with its glibc version. Never claim a distribution with glibc below the verified minimum.
- [ ] **Smoke test (what "works" means)**, run on both Linux and Windows. Proposed list, to be adapted to the real app:
  - [ ] S1. Starts with no traceback and no missing-module error (this also proves required runtime dependencies are bundled, including the SQLCipher library).
  - [ ] S2. The About screen shows exactly the expected version (`X.Y.Z-rc.N` for a candidate, `X.Y.Z` for stable).
  - [ ] S3. First-run initialization works: a fresh identity is created in a clean data directory.
  - [ ] S4. **Core functionality**: with two independent instances (separate data directories or machines), add each other as contacts and send a message in both directions; each is received and readable.
  - [ ] S5. **Cryptographic operations**: the message exchange in S4 succeeds (encrypt/decrypt, key exchange). Contact fingerprints shown match between the two instances.
  - [ ] S6. **Encrypted storage**: after S4, close the app, then check that the database file in the data directory is **not** a readable plain SQLite file (`file <db>` must not say "SQLite 3.x database"; message text must not appear in `strings <db>`). Reopen the app: history is still readable.
  - [ ] S7. Close and reopen cleanly, no errors.
- [ ] **Where failure records are kept**: choose one place (suggested: the GitHub Release description if a release exists, otherwise a dedicated GitHub issue per tag) and always use it. A failure before the workflow publishes a Release has no Release, so it goes in the issue.

### 1.3. Failure record template (used in F1 and F2)

```text
Tag / commit:
Job or procedure that failed:
Workflow run id (if any):
Result (what was observed):
Cause (if known):
Resolution (what was done, what new tag fixes it):
```

A later success never erases this record.

---

# PART A — RELEASE CANDIDATE

## Phase 1 — Prepare and validate locally  **[YOU]**

*Goal: a clean, reviewed, fully validated commit on `main`, with the RC version written in the two version files. The release files are prepared on a `prepare/vX.Y.Z-rc.N` branch and reach `main` through a Pull Request. Everything in this phase happens before any tag exists.*

**Order:** 1.1 → 1.2 → 1.3 → 1.5 → 1.6 → 1.7 → 1.4. The PR is opened last, when tests and release notes are ready.

**A failure before the tag does not consume `rc.N`:** fix it and reuse the number. F1 applies only once the tag has been pushed.

- [ ] **1.1 Choose the stable version `X.Y.Z`.**
  - Why: the RC must be a rehearsal of exactly the version you plan to ship.
  - How (Semantic Versioning):
    - **Major (X)**: breaks the compatibility contract (e.g. an incompatible change to stored data or the network protocol).
    - **Minor (Y)**: adds functionality and keeps compatibility.
    - **Patch (Z)**: fixes bugs or improves existing behavior, no new feature that would need a minor bump.
  - [ ] Review the **compatibility contract**: persistent data formats, network protocol compatibility, public APIs, supported operating systems and architectures, required runtime versions.
  - [ ] Any compatibility change will be written in `RELEASE_NOTES.md` (step 1.7).
  - [ ] Initial stable release of the project is `v1.0.0`.
  - [ ] Check the version is free: `git ls-remote --tags origin 'vX.Y.Z*'`. Expect **no** line for `vX.Y.Z`. If `vX.Y.Z` appears, it is consumed: pick the next version.
  - [ ] Check the RC number is free in the same output: `vX.Y.Z-rc.N` must not appear. `N` is a positive integer, one higher than the last candidate of this cycle.
  - [ ] If the intended stable version changes after an RC, start a new cycle with the new `X.Y.Z` and `rc.1`.

- [ ] **1.2 Create the release branch, then set the RC version in both files.** -> **Automation:** `./developers/verify_versions.sh X.Y.Z-rc.N` (exits with 0 if correct)
  - [ ] Branch from an up-to-date `main` (the script does not create it):
    ```bash
    git switch main
    git pull --ff-only origin main
    git switch -c prepare/vX.Y.Z-rc.N
    ```
  - [ ] `redoubt/__init__.py`: `__version__ = "X.Y.Z-rc.N"`
  - [ ] `pyproject.toml`: `version = "X.Y.Z-rc.N"` under `[project]`
  - [ ] They are identical. Check: `grep -n "__version__" redoubt/__init__.py` and `grep -n "^version" pyproject.toml`.
  - [ ] No other file keeps its own project version. Check by searching for the *previous* version string: `git grep -n "<previous version>"`. Packaging scripts, AppImage metadata, PyInstaller configuration and Windows version resources must read the version from project metadata.
  - Why: the workflow compares both files with the tag and fails if they differ; the Release title is set to the tag by the workflow.

- [ ] **1.3 Make sure the work is complete and reviewed.**
  - [ ] The candidate comes from `main`: all code changes are already merged through their own PRs.
  - [ ] The intended implementation is finished.
  - [ ] You reviewed all source and configuration changes (`git diff`, `git log`). Never release an unreviewed working tree.
  - [ ] Temporary files and debugging code are removed.
  - [ ] Unintended generated files and build artifacts are removed.
  - [ ] Dependency declarations are correct.
  - [ ] Build and packaging configuration is correct, and exact versions of build tools and dependencies are pinned in a committed lock or constraints file (or equivalent version-controlled build config) for both Linux and Windows.
  - Why: the build is made from the repository only; anything missing there cannot be rebuilt.

- [ ] **1.4 Open and merge the release PR** (after 1.5–1.7). -> **Automation:** `./developers/PR_a_release.sh X.Y.Z-rc.N`
  - Preconditions: tests already passed (the script does not run them); current branch is `prepare/vX.Y.Z-rc.N`; the only changes compared with `main` are in `RELEASE_NOTES.md`, `pyproject.toml` and `redoubt/__init__.py`, and all three are updated; the `release` label exists.
  - The script commits `Prepare vX.Y.Z-rc.N`, pushes the branch and opens a PR into `main` with that title and the `release` label. It does not merge and does not tag.
  - Its PR body names the nearest earlier tag (RC or stable) reachable from `main`. Check that `RELEASE_NOTES.md` starts from the same point.
  - [ ] The PR is reviewed as defined in `RELEASE_STRUCTURE.md` §9.
  - [ ] Merge it with **Squash and merge**.
  - [ ] Align `main` and check it (keep the local branch until this check is done):
    ```bash
    git switch main
    git pull --ff-only origin main
    git status --short
    git diff --quiet prepare/vX.Y.Z-rc.N HEAD && echo MATCH || echo MISMATCH
    ```
    - Expect: `git status --short` prints nothing, and `MATCH`.
    - If `MISMATCH`: do not tag. Something else reached `main`: review it and repeat 1.3 and 1.5–1.7 on the current `main`.

- [ ] **1.5 Run the full tests locally.**
  - [ ] From the repository root:
    ```bash
    PYTHONPATH=. python -m pytest -v -ra --cov=redoubt --cov-report=term-missing --cov-report=json:coverage.json tests/
    python scripts/check_coverage.py coverage.json
    ```
  - [ ] **Read the whole report**, not only the exit code. In the final summary (`-ra`) check:
    - [ ] 0 failed, 0 errors.
    - [ ] 0 unexpected `XPASS` (with strict mode they appear as failures).
    - [ ] Every `XFAIL` shows a documented reason.
    - [ ] Every skipped test shows a documented reason; no unexplained skips.
    - [ ] The complete suite ran (no silently excluded tests, no changed test paths).
  - [ ] `pyproject.toml` contains:
    ```toml
    [tool.pytest.ini_options]
    xfail_strict = true
    ```
    and the release configuration does not override it.
  - [ ] Tests do not depend on uncontrolled external services; if one is needed, the test defines what happens when it is unavailable.
  - [ ] CI and local test settings are equivalent (recommended).
  - If not: fix it. Do not tag.

- [ ] **1.6 Handle flaky tests.**
  - A flaky test gives different results with no change in code or environment (race conditions, timing assertions, network latency, resource contention, environment-dependent behavior, wrong timeouts).
  - [ ] Every known flaky test is investigated and documented: affected test, observed failure and report, suspected cause, investigation done, remediation plan.
  - [ ] No failure is waived because "it is flaky". If it fails later, the RC is abandoned (F1); documentation does not change that.

- [ ] **1.7 Write the release notes in `RELEASE_NOTES.md`.**
  - Heading `# Redoubt vX.Y.Z-rc.N` for a candidate, `# Redoubt vX.Y.Z` for stable (the release scripts check it exactly); use only sections that apply:
    ```md
    ## Security
    ## Improvements
    ## Bug Fixes
    ## Compatibility
    ```
  - [ ] Describe changes since the **previous release** (since the last stable OR RC).
  - [ ] Security entries state, when known: nature of the vulnerability, impact, affected versions, version containing the fix.
  - [ ] Do not call a normal bug a vulnerability. Do not say a vulnerability is fixed unless the fix is in this release.
  - [ ] Compatibility changes are listed.
  - (The RC's own release notes may also describe candidate state and known limitations.)

## Phase 2 — Tag the RC  **[YOU]**

*Goal: a permanent, annotated, signed tag on exactly the intended commit.*

- [ ] **2.1 Confirm the commit.** `git rev-parse HEAD` is the result of merging the release PR (step 1.4), its content matches what you validated, and it is on remote `main`.
- [ ] **2.2 Create the signed annotated tag and push it.**
  ```bash
  git tag -s vX.Y.Z-rc.N -m "Release candidate vX.Y.Z-rc.N"
  git push origin vX.Y.Z-rc.N
  ```
  - Why `-s`: lightweight tags are not allowed, and every release tag must carry a valid SSH signature from the release signing key. Configure it once with `git config gpg.format ssh`, `git config user.signingkey ~/.ssh/redoubt_sign` (the private key matching `docs/release-signing-key.pub`) and `git config tag.gpgSign true`.
  - Pushing the tag **starts the release workflow automatically** (see 0.4), which builds and publishes the Pre-release if all checks pass.
  - Mistake before the `push`? Delete the local tag (`git tag -d vX.Y.Z-rc.N`) and redo. **After** the push it is permanent.
- [ ] **2.3 Verify the remote tag (Procedure P6).** -> **Automation:** `./developers/p6_verify_tag.sh vX.Y.Z-rc.N <commit-sha>` (exits `0` if the tag is annotated and signed, the remote is consistent, and the peeled commit is the expected one).
  ```bash
  git ls-remote origin refs/tags/vX.Y.Z-rc.N 'refs/tags/vX.Y.Z-rc.N^{}'
  INTENDED=$(git rev-parse HEAD)
  PEELED=$(git ls-remote origin 'refs/tags/vX.Y.Z-rc.N^{}' | cut -f1)
  [ "$INTENDED" = "$PEELED" ] && echo MATCH || echo MISMATCH
  ```
  - Expect two lines from `ls-remote`: first = tag object, second (`^{}`) = commit. And `MATCH`.
  - If `MISMATCH`: **stop**. The tag cannot be fixed. Abandon this RC (F1) and create the next `rc.N`.
- [ ] **2.4 From now on the tag is immutable.** Never delete, move or force-push it.

## Phase 3 — Automated build and Pre-release publication  **[CI]**

*Goal: pushing the tag triggers the workflow, which builds both artifacts, verifies them and publishes the Pre-release with its four assets attached.*

- [ ] **3.1** After pushing the annotated tag `vX.Y.Z-rc.N` (phase 2), `.github/workflows/build-release.yml` starts automatically for that tag.
- [ ] **3.2** The workflow runs, in order:
  - `validate`: tag format `vX.Y.Z-rc.N`, annotated and SSH-signed tag (verified against the release signing key pinned in the workflow), peeled tag commit = checked-out commit, both version declarations equal `X.Y.Z-rc.N`;
  - `test`: complete test suite on the tagged commit, identical to PR Tests: Ruff lint/format, compile check with warnings as errors, pytest with coverage ≥ 90 and JUnit report, Atheris fuzzers, SonarCloud; Python 3.12.16;
  - `security`: `pip-audit -r requirements.txt` and `bandit -r redoubt --skip B104` (all severities);
  - `build-linux`: AppImage from the tagged commit (Ubuntu 22.04, Python 3.12.16, pinned appimagetool 1.9.1 and hashed requirements) + P2 static checks (glibc ≤ 2.35);
  - `build-windows`: ZIP from the tagged commit (`windows-2022`, Python 3.12.10, PyInstaller `--onedir`, hashed requirements) + P4 structure/hygiene/PE x86_64 checks;
  - `build-pypi`: sdist and wheel from the tagged commit (Python 3.12.16, hashed `requirements-pypi.txt`, `python -m build --no-isolation`) + metadata/content checks; uploads the `pypi-dist` artifact;
  - `package`: downloads both artifacts, verifies ZIP structure and PE architecture, writes `SHA256SUMS`, runs P1;
  - `publish`: creates a signed SLSA v1 build provenance attestation for the AppImage, ZIP and `SHA256SUMS`, stages it as `Redoubt-X.Y.Z-rc.N-provenance.intoto.jsonl`, then creates the GitHub Pre-release on the existing tag (title = tag, notes = `RELEASE_NOTES.md`, assets = AppImage, ZIP, `SHA256SUMS`, provenance, `--prerelease`). It refuses if a Release for the tag already exists;
  - `publish-pypi`: skipped for `-rc.*` tags.
- [ ] **3.3** Candidate artifacts are:
  - `Redoubt-X.Y.Z-rc.N-x86_64.AppImage`
  - `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`
  - `SHA256SUMS`
  - `Redoubt-X.Y.Z-rc.N-provenance.intoto.jsonl`
- [ ] **3.4** If any job before `publish` fails, no Release is created → the tag is already pushed → **F1**. Record the failure, abandon this RC, fix through a PR into `main`, and create the next `rc.N`.
- [ ] **3.5** If all jobs pass, the Pre-release is public automatically with the four assets attached. Never add, replace or remove assets afterwards.

## Phase 4 — Watch the workflow and read its report  **[YOU]**

*Goal: confirm that the automated run belongs to the intended tag/commit and inspect the test/security logs.*

- [ ] **4.1** Watch the run:
  ```bash
  gh run list --limit 10
  gh run view <workflow-run-id>
  ```
- [ ] **4.2** Confirm the run is for **your exact tag and commit** (tag name and commit hash in the run header).
- [ ] **4.3** Confirm every mandatory job succeeded: `validate`, `test`, `security`, `build-linux`, `build-windows`, `build-pypi`, `package`, `publish` (`publish-pypi` is skipped for RC tags).
- [ ] **4.4** Open and read the `test` job log/report yourself (exit code alone is not enough): 0 failed, 0 errors, no unexpected `XPASS`, every `XFAIL`/skip documented, complete suite ran. Also inspect the `security` and asset-check logs.
- [ ] **4.5** If any mandatory job failed or could not be established → **F1**. If the failure happened before `publish`, no Release exists; record it in the GitHub issue for the tag. If the Pre-release exists, mark it abandoned in its description as required by F1.

## Phase 5 — Review the automated checks and the published Pre-release  **[CI]**, you check

*Goal: verify that the pipeline checked and published exactly the expected candidate.*

- [ ] **Stage 1 — validation gate.** The workflow validated, in this order:
  - [ ] The tag format is correct (`vA.B.C-rc.N`), the tag is **annotated and signed**, and its peeled commit is the checked-out commit.
  - [ ] Both version declarations equal the tag version (`X.Y.Z-rc.N`); it fails if they differ.
  - [ ] Required Python dependencies were installed from the pinned hashed requirements file (`--require-hashes`).
  - [ ] The complete test suite ran on the tagged commit (same pytest suite and coverage threshold as phase 1, plus Ruff, compile check with warnings as errors, Atheris fuzzers and SonarCloud; nothing excluded).
  - [ ] Security scans (`pip-audit`, `bandit`) passed.
- [ ] **Stage 2 — build and asset verification.**
  - [ ] The Linux AppImage was built from the tagged commit on Ubuntu 22.04 / Python 3.12.16 and passed P2 (x86_64, extraction, hygiene, glibc ≤ 2.35).
  - [ ] The Windows ZIP was built from the tagged commit on `windows-2022` / Python 3.12.10 with PyInstaller `--onedir` and passed P4 (structure `redoubt/Redoubt.exe` + `redoubt/_internal/...`, hygiene, PE x86_64).
  - [ ] `SHA256SUMS` has one entry per binary asset, none for itself, and every listed checksum matches (P1).
- [ ] **Stage 3 — publication.**
  - [ ] The Release exists on the exact tag, title equals the tag, marked **pre-release**, not draft.
  - [ ] Exactly the four expected assets are attached: `Redoubt-X.Y.Z-rc.N-x86_64.AppImage`, `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`, `SHA256SUMS`, `Redoubt-X.Y.Z-rc.N-provenance.intoto.jsonl`.
- [ ] **Traceability** is recorded in the workflow log: tag, commit hash, workflow run id, asset file names and SHA-256, dependency versions (`pip freeze`). The workflow does not perform manual smoke tests; those are phase 6.
- [ ] If any mandatory job failed before `publish`, no Release exists → **F1** (record in the tag issue). If the Pre-release exists and a check failed → **F1** (mark the Pre-release abandoned).

## Phase 6 — Verify the published candidate files  **[YOU]**

*Goal: prove that what users can download works. The workflow's static checks are not enough: use the published assets.*

- [ ] **6.1 Download** the Linux asset, the Windows asset, `SHA256SUMS` and `Redoubt-X.Y.Z-rc.N-provenance.intoto.jsonl` from the Pre-release into one empty folder (browser, or `gh release download vX.Y.Z-rc.N --dir ./dl`).
- [ ] **6.2 Run Procedure P1** (checksums). Must pass **before** you launch anything. -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z-rc.N-x86_64.AppImage Redoubt-X.Y.Z-rc.N-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **6.3** The published checksums match the `SHA256SUMS` attached to the Pre-release and the `release-assets` workflow artifact of the same run, if downloaded. A difference means the files changed: failed check.
- [ ] **6.4 Run Procedure P2** (static checks on the AppImage) and **P3** (run it on glibc 2.35 and record the result). -> **Automation P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-rc.N-x86_64.AppImage [MAX_GLIBC]` (checks x86_64 arch, hygiene, and that the highest `GLIBC_*` symbol is ≤ `MAX_GLIBC`, default `2.35`; exits `0` if OK).
- [ ] **6.5 Run Procedure P4** (static checks on the Windows ZIP) and **P5** (run it on Windows).
- [ ] **6.6** Asset names and versions are right; the assets are the ones the CI checked.
- [ ] **6.7** Any check failed or could not be completed → **F1**.
- Why again after the workflow: the workflow checks static properties of the artifacts; they do not replace running the published files (S1–S7) on Linux glibc 2.35 and Windows.

## Phase 7 — Declare VALIDATED and freeze  **[YOU]**

*Goal: declare that this RC passed everything and lock it.*

- [ ] **7.1 Confirm all conditions are true:**
  - [ ] The automated workflow (`validate`, `test`, `security`, `build-linux`, `build-windows`, `build-pypi`, `package`, `publish`) succeeded for the exact candidate tag and commit (`publish-pypi` is skipped for RC tags).
  - [ ] Phase 5 Stage 1–3 checks passed.
  - [ ] The Pre-release contains exactly the four required assets attached by the workflow and unchanged since.
  - [ ] Published checksums match the published `SHA256SUMS`.
  - [ ] You completed every check of phase 6 on Linux and Windows.
  - [ ] No unresolved mandatory failure.
  - Why: you may only declare the RC VALIDATED when all of this is true. Never declare it early or "provisionally".

- [ ] **7.2 Freeze.** The candidate commit, tag and assets are now unchangeable. The only allowed change before the stable tag is the single commit of phase 8. Nothing else may be merged to `main` in between.

## F1 — RC failure  **[YOU]**

*Use when: any mandatory workflow job failed; a smoke test failed; you found a defect; the version, configuration or an asset is wrong; a required result cannot be established; the published candidate failed verification; the tag points to the wrong commit.*

- [ ] The RC is **ABANDONED**. It is never promoted to stable.
- [ ] Record the failure (template 1.3): job or procedure, run id (if any), tag, commit, result, cause if known. Where it goes: the Pre-release description if one exists, otherwise the GitHub issue for the tag.
- [ ] Leave the RC tag untouched. Leave published RC assets untouched (no replacing, no deleting).
- [ ] If a Pre-release exists, mark it as abandoned in its description with the reason.
- [ ] If the workflow failed before `publish` and no Pre-release was created, do **not** create one now; the record goes in the GitHub issue for the tag.
- [ ] Investigate the original failure and document its resolution. Retrying is allowed **for investigation only**; a retry never turns a failed RC into VALIDATED, even when you suspect a timing, network or resource cause.
- [ ] Fix through a separate PR into `main`; never add the fix to a `prepare/` branch.
- [ ] Create a new RC with the next number (a new cycle if the intended `X.Y.Z` changed) and **restart at phase 1**.
- Example history: `v2.3.0-rc.1 ABANDONED — smoke test failed after build (Pre-release published and marked ABANDONED)` / `v2.3.0-rc.2 ABANDONED — CI Stage 1 test failure` / `v2.3.0-rc.3 VALIDATED`.
- You do not need to complete stages that had not started when the failure occurred.

---

# PART B — STABLE RELEASE

*Starts only when an RC for the same `X.Y.Z` is VALIDATED and frozen.*

## Phase 8 — Prepare the stable commit  **[YOU]**

*Goal: exactly one commit between the validated RC and the stable tag. It changes only the version numbers and the release notes, so the stable code is the validated code. It reaches `main` through a PR merged with **Squash and merge**, which produces a single commit on top of the RC commit.*

**Automation:** `./developers/PR_a_release.sh X.Y.Z` opens the stable PR (8.5); `./developers/promote_rc_to_stable.sh vX.Y.Z-rc.N` checks the merged commit, tags it and verifies the tag (phase 9). Neither script selects the validated candidate, edits files or runs the tests. Both scripts must already be part of the validated RC commit.

- [ ] **8.1 Identify the validated candidate.**
  - [ ] Same `X.Y.Z` as the stable you are preparing.
  - [ ] Its state is `VALIDATED` (no other state is acceptable).
  - [ ] The Pre-release exists, is a pre-release (not a draft), contains exactly the four required assets, and its tag and assets are unchanged.
  - [ ] You choose this candidate **explicitly**. It is never picked automatically as "the highest rc".
- [ ] **8.2 Create the branch and edit the release files** (the stable tag must not point to the candidate commit, because the version files must change):
  ```bash
  git switch main
  git pull --ff-only origin main
  git switch -c prepare/vX.Y.Z
  ```
  - [ ] `main` is exactly at the validated RC commit. Nothing else was merged after it.
  - [ ] `__version__` in `redoubt/__init__.py`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `project.version` in `pyproject.toml`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `RELEASE_NOTES.md` is the final stable version, covering all changes since the **previous stable release** (not just since the RC).
  - [ ] No pre-release suffix remains in the version declarations.
  - [ ] **Nothing else changes**: no source, tests, dependencies, build or packaging configuration, CI/CD configuration, or other documentation.
  - If another change is needed: **stop**. Abandon the promotion and start a new candidate cycle.
- [ ] **8.3 Verify the diff:**
  ```bash
  git diff --stat vX.Y.Z-rc.N
  git diff vX.Y.Z-rc.N -- . ':!RELEASE_NOTES.md'
  ```
  - Expect: only the three release files; the second command shows only the two version lines.
  - If not: stop.
- [ ] **8.4 Run the full local test suite** (as in step 1.5). No unexpected failures, errors or `XPASS`.
- [ ] **8.5 Open and merge the PR.**
  - [ ] `./developers/PR_a_release.sh X.Y.Z`
  - [ ] The PR is reviewed as defined in `RELEASE_STRUCTURE.md` §9.
  - [ ] Merge it with **Squash and merge**. A merge commit breaks the one-commit rule.
  - [ ] `git switch main && git pull --ff-only origin main`

## Phase 9 — Tag the stable release  **[YOU]**

- [ ] **9.1** `vX.Y.Z` has never been pushed before (`git ls-remote --tags origin 'vX.Y.Z'` prints nothing).
- [ ] **9.2 Create and push the signed annotated tag:** `./developers/promote_rc_to_stable.sh vX.Y.Z-rc.N`
  - The script tags only if `HEAD` equals `origin/main`, its parent is the RC commit, only the release files changed, and the version files differ by one line each. It requires `gpg.format=ssh`, writes the `Validated-RC` trailer naming the candidate from step 8.1, signs the tag with `git tag -s`, verifies the local signature against the pinned key **before** pushing (deleting the local tag on failure so an invalid tag cannot consume the version), then pushes and verifies signature, remote and commit with `p6_verify_tag.sh`.
  - Pushing the tag **starts the release workflow automatically**.
  - If the script refuses because of the parent or the diff: do not tag. Start a new RC cycle.
- [ ] **9.3 Verify locally:**
  ```bash
  git cat-file -t refs/tags/vX.Y.Z
  git rev-parse refs/tags/vX.Y.Z
  git show vX.Y.Z
  git show vX.Y.Z:pyproject.toml
  git show vX.Y.Z:redoubt/__init__.py
  git rev-parse 'vX.Y.Z^{commit}'
  git rev-parse 'vX.Y.Z-rc.N^{commit}'
  git diff --stat vX.Y.Z-rc.N vX.Y.Z
  git show -s --format=%B vX.Y.Z
  ```
  - [ ] `git cat-file -t` prints `tag` (annotated), and `p6_verify_tag.sh` confirms the SSH signature against the pinned release signing key.
  - [ ] The tag message contains `Validated-RC: vX.Y.Z-rc.N` with the right RC.
  - [ ] The tag points to the stable preparation commit.
  - [ ] Both version files in the tag contain `X.Y.Z`.
  - [ ] The diff stat is the permitted files only.
- [ ] **9.4 Verify remotely** (Procedure P6 applied to the stable tag): `git ls-remote origin refs/tags/vX.Y.Z 'refs/tags/vX.Y.Z^{}'` returns a tag-object hash and a peeled commit hash **equal** to the local ones. If either differs: **stop**; the tag is already pushed and the workflow may have started, so cancel the workflow if possible and follow F2.5.
- [ ] **9.5 From now on:** the tag and its tree are immutable; the identifier `X.Y.Z` is **consumed** forever. Do not push any product/source, test, dependency, build, packaging, CI/CD or release-tooling change for this version. The only exception is the optional post-tag non-core commit in phase 14, and it is forbidden until phase 13 has recorded `VERIFIED`.

## Phase 10 — Automated stable build and checks  **[CI]**

*Goal: pushing the stable tag starts the workflow, which builds the stable artifacts from the stable tag's commit and runs all checks before publication.*

- [ ] **10.1** The push of tag `vX.Y.Z` starts `.github/workflows/build-release.yml` automatically.
- [ ] **10.2** The workflow runs, in order:
  - `validate`: tag format `vX.Y.Z`, annotated and SSH-signed tag (verified against the release signing key pinned in the workflow), peeled tag commit = checked-out commit, both version declarations equal `X.Y.Z`;
  - `test`: complete test suite on the tagged commit, identical to PR Tests (Ruff lint/format, compile check with warnings as errors, pytest with coverage ≥ 90 and JUnit report, Atheris fuzzers, SonarCloud), Python 3.12.16;
  - `security`: `pip-audit -r requirements.txt` and `bandit -r redoubt --skip B104` (all severities);
  - `build-linux`: stable AppImage from the tagged commit (Ubuntu 22.04, Python 3.12.16, pinned appimagetool 1.9.1 and hashed requirements) + P2 static checks (glibc ≤ 2.35);
  - `build-windows`: stable ZIP from the tagged commit (`windows-2022`, Python 3.12.10, PyInstaller `--onedir`, hashed requirements) + P4 checks (structure `redoubt/Redoubt.exe` + `redoubt/_internal/...`, hygiene, PE x86_64);
  - `build-pypi`: stable sdist and wheel from the tagged commit (Python 3.12.16, hashed `requirements-pypi.txt`, `python -m build --no-isolation`) + metadata/content checks;
  - `package`: verifies the ZIP from Linux, writes `SHA256SUMS`, runs P1.
  - `publish`: creates the signed SLSA provenance asset and attaches it with the other assets.
  - `publish-pypi`: downloads `pypi-dist` and publishes the sdist and wheel to PyPI (`redoubt-messenger`) in the `pypi` environment using `pypa/gh-action-pypi-publish` pinned to a full commit SHA and OIDC Trusted Publishing (`id-token: write` only; no API token).
  - Stable artifacts: `Redoubt-X.Y.Z-x86_64.AppImage`, `Redoubt-X.Y.Z-windows-x86_64.zip`, `SHA256SUMS`, `Redoubt-X.Y.Z-provenance.intoto.jsonl`; **no `-rc` anywhere**; the checkout is the stable tag. PyPI receives the sdist and wheel for the same commit/version (`redoubt-messenger`).
- [ ] **10.3** If any job before `publish` fails, no Release is created → **F2**. The tag is already pushed and immutable; `X.Y.Z` stays consumed.

## Phase 11 — Automatic stable Release publication  **[CI]**

*Goal: the workflow publishes the stable Release on the existing tag with its four assets attached.*

- [ ] **11.1** When all previous jobs pass, the `publish` job creates the GitHub Release automatically:
  - [ ] tag `vX.Y.Z`, title exactly `vX.Y.Z`;
  - [ ] description read from `RELEASE_NOTES.md` on the tagged commit;
  - [ ] exactly four assets attached by the workflow: AppImage, ZIP, `SHA256SUMS`, `Redoubt-X.Y.Z-provenance.intoto.jsonl`;
  - [ ] not a pre-release, not a draft;
  - [ ] marked as **latest** by the workflow (`--latest`).
- [ ] **11.2** If a Release for `vX.Y.Z` already exists, the `publish` job fails and refuses to modify or re-upload assets. Never add, replace or remove assets manually.
- [ ] **11.3** The stable Release is public as soon as the workflow publishes it; the manual phase 13 verification is still required before the verdict `VERIFIED`. Any failure after publication → **F2**.
- [ ] **11.4** When the GitHub Release has been created, `publish-pypi` publishes the same stable version to PyPI as `redoubt-messenger` via Trusted Publishing. Check the PyPI release page and the PEP 740 attestations on the uploaded files. RC tags are not published to PyPI.

## Phase 12 — Check the stable workflow run and published Release  **[YOU]**

*Goal: confirm the automated pipeline succeeded for the stable tag and that the published Release is consistent.*

- [ ] The run belongs to your stable tag and commit (note the run id from `gh run list`).
- [ ] `validate`, `test`, `security`, `build-linux`, `build-windows`, `build-pypi`, `package`, `publish`, `publish-pypi` all succeeded.
- [ ] Tag format valid and tag **annotated and signed**; both version files equal `X.Y.Z`.
- [ ] The complete automated test suite passed on the stable tag's commit; security scans passed.
- [ ] Automated asset checks passed: stable names with no `-rc`, x86_64, `redoubt/Redoubt.exe` + `redoubt/_internal/...`, hygiene, glibc ceiling ≤ 2.35, `SHA256SUMS` valid.
- [ ] The Release is consistent with the tag: title equals the tag; **not** a pre-release; not a draft; exactly the four expected assets.
- [ ] Traceability is recorded in the workflow log: tag, commit hash, run id, asset names/SHA-256, dependency versions (`pip freeze`).
- [ ] The workflow does not automatically verify the association with the validated RC or the one-commit diff; those remain maintainer checks in phase 8 / phase 13.
- [ ] If any mandatory job failed: if no Release exists, do not create one and follow **F2.2**; if the Release exists, it is already public → **F2**.

## Phase 13 — Verify the published stable release  **[YOU]**

*The final proof. The stable Release has been public since phase 11; nothing it contains is VERIFIED until this phase passes.*

- [ ] **13.1** The Release shows the right tag, title, final release notes, and all expected assets with correct names and versions. No candidate assets, no unintended files.
- [ ] **13.2** Download the **published** AppImage, ZIP, `SHA256SUMS` and `Redoubt-X.Y.Z-provenance.intoto.jsonl` into a fresh empty folder.
- [ ] **13.3 Run P1.** -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z-x86_64.AppImage Redoubt-X.Y.Z-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **13.4** The published checksums match the `SHA256SUMS` attached to the Release and, if downloaded, the `release-assets` workflow artifact of the same run. A difference means the files changed: failed check.
- [ ] **13.5** Asset names and versions are correct (no `-rc`); the assets correspond to the stable tag and the workflow run.
- [ ] **13.6 Run P2, P3, P4, P5** on the published files. P3 must use glibc 2.35 (or the oldest supported environment with equal or older glibc); record the distribution and glibc version. The About screen shows `X.Y.Z`.
  - [ ] **Automation for P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-x86_64.AppImage` (checks x86_64 arch, hygiene, and glibc ceiling ≤ 2.35; exits `0` if OK).
  - Automated workflow checks (phase 10/12) never substitute these post-publication checks.
- [ ] **13.7 Verdict.**
  - [ ] **All passed → record `VERIFIED`**, only if every condition holds: stable tag valid and immutable; the Release was created by the workflow from that tag with the four assets attached; the stable workflow passed; you downloaded the exact published assets; checksums match `SHA256SUMS`; post-publication checks passed; no unresolved mandatory failure.
  - Never call it VERIFIED before this step is completed.
  - [ ] **Even one mandatory check failed → F2 immediately.**
  - [ ] The workflow already marks the stable Release as latest. Do not touch the tag, assets or title afterwards.

## Phase 14 — Optional post-tag non-core updates  **[YOU]**

*Goal: allow non-core repository updates after the stable Release is VERIFIED, without changing the tag, the published Release or any artifact.*

**This phase is optional. It is not part of the release build and must never be used to repair, modify or supplement the released product.** The stable tag remains the source of truth for the version's code and all downloadable artifacts. There is **no fixed limit on the number of post-tag non-core commits**: one or more commits may be made, provided every commit and the cumulative diff comply with this phase.

### 14.1 Preconditions

- [ ] Phase 13 is complete and the stable version is recorded as `VERIFIED`.
- [ ] The stable tag still points to the exact commit verified in phases 9–13.
- [ ] The intended changes are limited to the allowlist below.
- [ ] Every commit added after the stable tag for this exception contains only allowlisted changes. A prohibited change cannot be hidden by reverting it in a later commit.

### 14.2 Strict allowlist

Only these paths may be changed:

- `README.md`
- `CHANGELOG.md`
- `CONTRIBUTING.md`
- files below `docs/`

Everything else is prohibited, including all runtime source, tests, dependencies, lockfiles, build and packaging configuration, CI/CD workflows, release scripts, developer automation, project metadata, version files, `RELEASE_NOTES.md`, generated files and hidden configuration. A file is not non-core merely because it has a non-code extension. If there is any doubt about whether a file can affect the product, tests, build, packaging or release verification, it is not eligible.

### 14.3 Make the non-core updates

Work from the current `main` tip, after fetching the stable tag and remote branch. Do not reset `main` to the stable tag merely to satisfy this exception: `main` may already contain earlier compliant post-tag non-core commits.

```bash
git fetch origin --tags
git switch main
git pull --ff-only origin main
git switch -c docs/post-vX.Y.Z
# Confirm that the stable tag is an ancestor of main.
git merge-base --is-ancestor vX.Y.Z HEAD || { echo TAG-NOT-ANCESTOR; exit 1; }

# Edit only the allowlisted paths. You may make one or more logical commits.
git status --short
git diff --check
```

For each commit, stage only the intended files, review the complete staged diff, and reject every path outside the allowlist:

```bash
git add <specific-allowlisted-files>
git diff --cached --check
git diff --cached --name-only

while IFS= read -r -d '' path; do
  case "$path" in
    README.md|CHANGELOG.md|CONTRIBUTING.md|docs/*) ;;
    *) echo "FORBIDDEN-PATH: $path"; exit 1 ;;
  esac
done < <(git diff --cached --name-only -z)

git diff --cached
git commit -m "docs: describe the non-core update"
```

Repeat the staging, review and commit steps as needed. There is no prescribed number of commits. Each commit must be independently limited to allowlisted paths; do not combine unrelated changes merely to reduce the commit count.

### 14.4 Verify the complete post-tag history

Before pushing, verify both the cumulative diff and every individual commit after the stable tag. This catches a prohibited change even if a later commit reverted it.

```bash
TAG_COMMIT=$(git rev-parse 'vX.Y.Z^{commit}')
MAIN_COMMIT=$(git rev-parse HEAD)

git merge-base --is-ancestor "$TAG_COMMIT" "$MAIN_COMMIT" || exit 1

# The cumulative tree difference must contain only allowlisted paths.
while IFS= read -r -d '' path; do
  case "$path" in
    README.md|CHANGELOG.md|CONTRIBUTING.md|docs/*) ;;
    *) echo "FORBIDDEN-CUMULATIVE-PATH: $path"; exit 1 ;;
  esac
done < <(git diff --name-only -z "$TAG_COMMIT" "$MAIN_COMMIT")

# Audit every commit in the post-tag range, including merge-parent diffs.
while IFS= read -r commit; do
  while IFS= read -r -d '' path; do
    case "$path" in
      README.md|CHANGELOG.md|CONTRIBUTING.md|docs/*) ;;
      *) echo "FORBIDDEN-COMMIT-PATH: $commit $path"; exit 1 ;;
    esac
  done < <(git diff-tree --no-commit-id --name-only --root -r -m -z "$commit")
done < <(git rev-list "$TAG_COMMIT..$MAIN_COMMIT")

git diff --check "$TAG_COMMIT" "$MAIN_COMMIT"
git diff --stat "$TAG_COMMIT" "$MAIN_COMMIT"
git diff "$TAG_COMMIT" "$MAIN_COMMIT"
```

Review every changed line. Confirm that all changes are genuinely non-core and documentation-only in effect, not merely files with allowed names containing operational instructions or generated/runtime material. If any check fails or any change is ambiguous, do not push under this exception.

### 14.5 Push and verify

- [ ] Push the branch, open a PR, have it reviewed (`RELEASE_STRUCTURE.md` §9) and merge it. Do not push directly to `main`, force-push or rewrite published history. After the merge, update local `main` and repeat 14.4 on it.
- [ ] Verify the remote `main` SHA equals the intended final commit:

```bash
git ls-remote origin refs/heads/main
```

- [ ] Verify the remote stable tag still peels to the original `TAG_COMMIT`:

```bash
git ls-remote origin refs/tags/vX.Y.Z 'refs/tags/vX.Y.Z^{}'
```

- [ ] Confirm the stable tag still points to `TAG_COMMIT`; no post-tag commit is allowed to move or replace it.
- [ ] Do not rebuild, re-upload, replace or otherwise touch the stable Release assets. Their build commit remains `TAG_COMMIT`; post-tag non-core commits are not part of the released product.
- [ ] Do not edit the stable Release description, title, tag or assets as part of this phase.

### 14.6 Failure handling

- If any check fails before pushing: do not publish the non-compliant changes. The verified release remains unchanged.
- If `main` contains a post-tag commit that changes a prohibited path, stop further post-tag updates, record the policy violation and do not rewrite the stable tag or published history. Product changes still require a new RC/stable release cycle.
- If the stable tag no longer points to its original commit, treat this as a release-process violation; do not attempt to repair it by moving or recreating the tag.
- A post-tag non-core update never changes the verdict `VERIFIED` of the artifacts, because it is not part of the tagged release. It must not be described as a new build or a new release.

## F2 — Stable failure  **[YOU]**

*Use when: any mandatory workflow job failed (before or after publication); a smoke test failed; a check of phase 13 failed; the tag or Release was created wrongly.*

### F2.1. Decide what kind of failure it is

Use evidence, not impressions. A log containing only the words `timeout`, `network` or `runner` is **not** evidence. Record: failed job or procedure, run id (if any), relevant logs, why you classified it this way.

| Kind | Definition |
|---|---|
| **Infrastructure failure** | A job or build step could not run or finish because an external service, runner, network or package registry was unavailable, **independently** of the source, tests, configuration or artifact |
| **Release defect** | A test, validation, build, packaging, checksum, compatibility, runtime or other mandatory check failed because of the source, configuration, build process or artifact |

A failed test, or a failed source/config/build/packaging/checksum/compatibility/artifact check, is **never** an infrastructure failure. When unsure, you have no evidence for infrastructure: treat it as a release defect.

### F2.2. If it is a release defect (or a failed verification)

- [ ] Classify the stable tag as **BROKEN**. Record the failure (template 1.3).
- [ ] **If the workflow failed before `publish` and no Release exists yet** (phases 10–11): do **not** create one manually. The record goes in the GitHub issue for the tag.
- [ ] **If the Release exists** (failure in phases 12 or 13), immediately:
  - [ ] Mark the Release **BROKEN**.
  - [ ] Change it to a **pre-release**.
  - [ ] Make sure it is **not** marked as latest (the workflow marks stable Releases as latest automatically).
  - [ ] Add a clear warning to the description naming the affected artifact and the observed failure.
  - [ ] Leave the tag and published assets unchanged. Never replace or silently edit an asset.
  - [ ] Do **not** retry the check to avoid or reverse the verdict. Later investigation may explain the cause but can never silently restore VERIFIED.
  - [ ] It is not presented as a successful stable release.
- [ ] The version `X.Y.Z` stays consumed. The fix uses a **new version identifier** and a **new RC cycle**: restart at phase 1.

### F2.3. If it is a confirmed infrastructure failure

- [ ] **Before the Release is published (workflow failed before `publish`):** you may re-run the failed workflow run **once** immediately on the same tag and commit. If the same failure persists, stop, wait until the service is available, then do one new run of the same workflow on the same tag. A retry never skips or weakens a check.
- [ ] **After publication:** do not re-run the build/publish workflow; never re-upload or modify assets. If a phase 12/13 verification could not complete because of an external service, retry only that verification once.
- [ ] While verification is pending, state it in the Release description. Keep it not marked as latest if you can.
- [ ] The tag and version stay consumed. If the retry exposes a real failure, go to F2.2.

### F2.4. If publication itself went wrong

- [ ] Wrong or missing asset, extra file, or wrong flags noticed after publishing: the assets cannot be fixed (rule 4). Go to F2.2: mark BROKEN, pre-release, not latest, warning listing the assets that exist.
- [ ] Tag and attached assets stay unchanged; the failure is recorded.
- [ ] It is not described as complete or VERIFIED. A corrected release = new version + new RC cycle.

### F2.5. If the tag or the Release was created wrongly

- [ ] The tag points to the wrong commit, carries a wrong `Validated-RC`, or was created lightweight: this is a confirmed configuration defect → F2.2. The workflow may already have started from the tag push; cancel it if possible and do not publish manually.
- [ ] The Release has the wrong title or flags (for example not marked pre-release when it should be): F2.2 as well. Do not correct it silently.

---

# PROCEDURES (referenced above)

These are defined once so the phases do not repeat them. The commands are suggested tools; any equivalent method that gives the same evidence is acceptable. Run P1 to P6 on the **exact files downloaded from the release**, in an empty working folder; P7 describes the automated build and static checks performed by the release workflow after a tag push.

**Automation:** repeatable steps and checks are also available as scripts in `developers/` (alternative to manual commands, exits `0` if all OK): `PR_a_release.sh` (step 1.4), `verify_versions.sh` (phase 1.2), `p6_verify_tag.sh` (P6), `p1_checksums.sh` (P1), `p2_appimage.sh` (P2), `promote_rc_to_stable.sh` (step 9.2). Full script documentation is in `developers/DOCUMENTATION.md`.

## P1 — Verify checksums (always before launching anything)

- [ ] Put the AppImage, the ZIP, `SHA256SUMS` and `Redoubt-<version>-provenance.intoto.jsonl` in the same folder, with their original names.
- [ ] Confirm `SHA256SUMS` lists every published binary asset and does not list itself.
- [ ] **Linux:**
  ```bash
  sha256sum -c SHA256SUMS
  ```
  Expect: `<file>: OK` for each file. Any `FAILED` or "No such file" = the check failed.
- [ ] **Windows PowerShell:**
  ```powershell
  Get-FileHash .\Redoubt-X.Y.Z-windows-x86_64.zip -Algorithm SHA256
  ```
  Compare the `Hash` (case-insensitive) with the matching line in `SHA256SUMS`. For candidates the file name contains `-rc.N`.
- [ ] `SHA256SUMS` never lists itself; a manifest cannot contain its own checksum. Where a checksum of the manifest is recorded in a build record, `sha256sum SHA256SUMS` verifies it.
- Why: a checksum proves the file you downloaded is exactly the file the release published (integrity). It does not prove who built it; the project trusts that only authorized maintainers can push tags and publish.

## P2 — Static checks on the Linux AppImage

- [ ] It exists and is executable: `chmod +x Redoubt-*.AppImage`, then `ls -l` shows `x`.
- [ ] Architecture is x86_64: `file Redoubt-*.AppImage` mentions `x86-64`.
- [ ] Name and version are correct (`X.Y.Z` stable, `X.Y.Z-rc.N` candidate).
- [ ] Extract and inspect:
  ```bash
  ./Redoubt-*.AppImage --appimage-extract > /dev/null
  ```
  This creates `squashfs-root/`.
- [ ] **Hygiene** (no prohibited content):
  ```bash
  find squashfs-root \( -name '__pycache__' -o -name '*.pyc' -o -name '*.pyo' -o -name '.pytest_cache' \)
  ```
  Expect: no output. Also look for local configuration files, development-only dependencies, logs and debugging artifacts.
- [ ] **glibc requirement** (the build baseline alone is not proof):
  ```bash
  find squashfs-root -type f -exec file {} + | grep ELF | cut -d: -f1 | \
    while read -r f; do objdump -T "$f" 2>/dev/null | grep -o 'GLIBC_[0-9.]*'; done | sort -uV | tail -n 1
  ```
  Expect: `GLIBC_2.35` or lower. Anything higher (e.g. `GLIBC_2.36`) = **failed check**. This covers the executable and every bundled native library.
- [ ] Required runtime dependencies are present in the extracted tree.

## P3 — Run the AppImage on glibc 2.35 and record it

- [ ] On the glibc 2.35 machine (or the oldest supported one with equal/older glibc): `ldd --version | head -1`. Record the distribution (`cat /etc/os-release`) and the glibc version.
- [ ] Run the smoke test from section 1.2 (S1–S7) with the AppImage under test.
- [ ] Any traceback, missing library, wrong version string, or failed step = failed check.
- [ ] Record the tested distribution and glibc version in your verification notes (for example the Release description or failure record).
- [ ] The AppImage is never declared compatible with an environment whose glibc is lower than the verified minimum.

## P4 — Static checks on the Windows ZIP

- [ ] Extract the ZIP.
- [ ] Structure: `redoubt/Redoubt.exe` exists and `redoubt/_internal/` exists with the bundled runtime.
- [ ] Name and version are correct.
- [ ] **Hygiene**, from Linux: `unzip -l Redoubt-*.zip | grep -E '__pycache__|\.py[co]$|\.pytest_cache'` → no output. Also check for local configuration files, development-only dependencies, logs, debugging artifacts.
- [ ] **Architecture x86_64.** PowerShell, from the folder containing `redoubt\`:
  ```powershell
  $b=[IO.File]::ReadAllBytes("$PWD\redoubt\Redoubt.exe"); $pe=[BitConverter]::ToInt32($b,0x3C); '{0:X4}' -f [BitConverter]::ToUInt16($b,$pe+4)
  ```
  Expect `8664` (x86_64). Alternative on Linux: `file redoubt/Redoubt.exe` shows `PE32+ ... x86-64`.

## P5 — Run the Windows build

- [ ] On Windows 10 22H2, launch `redoubt\Redoubt.exe`.
- [ ] Run the smoke test from section 1.2 (S1–S7). The data directory path differs from Linux; the checks are identical.
- [ ] Confirm all required runtime dependencies are bundled (no missing DLL or module).
- [ ] Any failure = failed check.

## P6 — Verify a tag (local intent vs remote)

- [ ] The tag carries a valid SSH signature from the release signing key: `developers/p6_verify_tag.sh` builds the allowed-signers file from the release signing key pinned in the script (public copy: `docs/release-signing-key.pub`) and runs `git verify-tag`; manually, `git -c gpg.ssh.allowedSignersFile=<allowed_signers> verify-tag <TAG>` must report a good signature.
- [ ] `git ls-remote origin refs/tags/<TAG> 'refs/tags/<TAG>^{}'` prints two lines: tag object and peeled commit.
- [ ] The peeled commit equals the commit you intended (`git rev-parse HEAD` before tagging, or `git rev-parse '<TAG>^{commit}'` locally).
- [ ] For the stable tag, both hashes also equal the local ones.
- [ ] Any mismatch: **stop** and follow F1 (candidate) or F2 (stable).

## P7 — Automated build and static checks in the release workflow  **[CI]**

*This procedure describes what `.github/workflows/build-release.yml` does after a tag push. It uses GitHub-hosted runners, not the maintainer's machines. Manual smoke tests P3/P5 are performed after publication in phases 6 and 13.*

- [ ] **P7.1 Exact tag checkout and validation**: `validate` checks that `<TAG>` is annotated and SSH-signed (signature verified against the release signing key pinned in the workflow), that its peeled commit equals the checked-out commit, and that both version declarations equal `<VER>` (tag without leading `v`).
- [ ] **P7.2 Linux build**: `build-linux` runs on Ubuntu 22.04 x86_64 (glibc 2.35) with Python exactly 3.12.16 and hashed `packaging/constraints-linux.txt`. It installs pinned appimagetool 1.9.1, runs `packaging/build-appimage.sh`, and produces `Redoubt-<VER>-x86_64.AppImage`.
- [ ] **P7.3 Windows build**: `build-windows` runs on GitHub-hosted `windows-2022` (Windows Server 2022; for exact Windows 10 22H2 a self-hosted runner is required) with Python exactly 3.12.10 and hashed `packaging/constraints-windows.txt`. It runs `packaging/build-windows.ps1` with PyInstaller `--onedir` and produces `Redoubt-<VER>-windows-x86_64.zip` containing `redoubt/Redoubt.exe` and `redoubt/_internal/...`.
- [ ] **P7.4 Embedded build info** *(proposed; not implemented)*: artifacts do not currently embed a build-info file; the workflow run log and `pip freeze` output provide the toolchain/dependency traceability.
- [ ] **P7.5 Static checks**: `build-linux` runs `developers/p2_appimage.sh` (x86_64, extraction, hygiene, glibc ceiling 2.35); `build-windows` checks ZIP structure, hygiene and PE x86_64; `package` re-checks the ZIP from Linux.
- [ ] **P7.6 `SHA256SUMS` and provenance**: `package` computes `sha256sum` for the AppImage and ZIP, writes `SHA256SUMS`, verifies it with `developers/p1_checksums.sh`, and uploads the `release-assets` workflow artifact. `publish` generates the signed SLSA v1 provenance attestation via `actions/attest-build-provenance`, stages it as `Redoubt-<version>-provenance.intoto.jsonl`, and attaches exactly the AppImage, ZIP, `SHA256SUMS` and provenance to the Release. For stable tags, `publish-pypi` then publishes the verified sdist and wheel to PyPI with Trusted Publishing and PyPI attestations.
- [ ] **P7.7 Manual smoke tests**: the workflow does **not** run S1–S7. Run **P3** (AppImage on glibc 2.35) and **P5** (Windows ZIP) on the published files in phase 6 (RC) or phase 13 (stable).
- [ ] **P7.8 Build record** *(optional)*: the workflow records tag, commit, run id, runner OS, Python versions and dependency versions in its logs. If you want a summary in the Release description, add it manually without touching tag or assets.
- [ ] **P7.9 Failure**: any job failing before `publish` means no Release is created → **F1** (candidate) or **F2** (stable), depending on tag type. A failed check is not repeated until it passes (rule 2); the only retry allowed is the infrastructure retry of F2.3.

---

# WORKED EXAMPLE

Releasing `2.3.0`:

1. `rc.1`: phases 1–2 done (local validation, release PR merged, signed annotated tag `v2.3.0-rc.1` pushed). The tag push starts the workflow; it builds and publishes the Pre-release, but phase 6 smoke test fails → **F1**. `v2.3.0-rc.1` = ABANDONED, marked in its Pre-release description. The tag stays forever. You fix it through a PR into `main`.
2. `rc.2`: on `prepare/v2.3.0-rc.2` set both files and the notes, validate locally, open and merge the release PR, tag and push `v2.3.0-rc.2`. The workflow fails at `test` before `publish` → no Release is created → **F1**. `v2.3.0-rc.2` = ABANDONED, recorded in a GitHub issue for the tag. Fix the cause.
3. `rc.3`: after its release PR is merged, tag and push `v2.3.0-rc.3`; the workflow passes all jobs and publishes the Pre-release with the four assets. Phase 6 on the downloaded files passes. `rc.3` = VALIDATED, frozen.
4. Phase 8: on `prepare/v2.3.0` set versions `2.3.0` and the final notes, run `./developers/PR_a_release.sh 2.3.0`, squash merge.
5. Phase 9: run `./developers/promote_rc_to_stable.sh v2.3.0-rc.3`. It checks the merged commit, then creates and pushes the signed annotated tag `v2.3.0` with `Validated-RC: v2.3.0-rc.3`.
6. Phases 10–11: the tag push starts the workflow, which tests, scans, builds both stable artifacts and the Python sdist/wheel, writes and verifies `SHA256SUMS`, publishes the stable Release `v2.3.0` (not pre-release, marked latest) with the four assets, and publishes `redoubt-messenger` 2.3.0 to PyPI via Trusted Publishing.
7. Phase 12: you inspect the workflow run and the published Release.
8. Phase 13: you download the published files, run P1/P2/P3/P4/P5; all pass → `VERIFIED`.
9. Optional phase 14: after `VERIFIED`, compliant non-core documentation commits may be made under the allowlist. The tag and published assets remain unchanged.

---

# "WHAT IF…?" — QUICK ANSWERS

| Situation | What to do |
|---|---|
| I typed the wrong tag name **before** pushing | `git tag -d <tag>` and recreate |
| I pushed an RC tag on the wrong commit | Tag is permanent and the workflow may have started; cancel it if possible. Record it, abandon that RC (F1), create the next `rc.N` on the right commit |
| I pushed the stable tag with a wrong commit or wrong `Validated-RC` | Tag is permanent and `X.Y.Z` is consumed. The workflow may have started; cancel it if possible. Treat it as a confirmed configuration defect → BROKEN (F2.5, F2.2); fix under a **new** version with a new RC cycle |
| The workflow failed before `publish` (no Release created) | The tag is permanent. Do not create a Release manually. RC → F1 (next `rc.N`); Stable → F2.2 (BROKEN, new version). Record it in the GitHub issue for the tag |
| The workflow failed because a package registry was down | Needs evidence (F2.1). For a stable before publication: one immediate re-run of the same workflow run on the same tag (F2.3). For an RC: still F1 |
| The Windows ZIP has a different hash after I moved it to the Linux machine | Repeat the transfer and compare again. If it persists, failed check (F1 or F2) |
| A published asset is missing, extra or wrong | Assets cannot be added or replaced after publication (rule 4). Failed check: F1 for an RC, F2.2 for a stable |
| The tag was created lightweight or unsigned | The workflow `validate` job rejects it. RC → F1. Stable → F2.5. Never delete or retag |
| I pushed the tag but no workflow started | Check that the tag matches `v*`, that the workflow file exists on the tagged commit, and that the tag is annotated and signed. If it still does not start, record the failure; do not bypass the workflow |
| A test failed but passes when I re-run | The RC is still abandoned (F1). You may investigate with the retry, but the same RC can never become VALIDATED. Fix the cause, tag the next `rc.N` |
| The workflow failed on a stable and the log says "network error" | Not enough evidence by itself. Find proof the external service was down (F2.1). If proven and before publication: one re-run of the same workflow run (F2.3). If not proven: release defect (F2.2) |
| A build or asset check failed but the files look fine on my machine | The check failed: not waived. RC → F1. Stable → F2.2 |
| I need to change a non-core documentation file after stable `VERIFIED` | It may be committed under phase 14 if its path is allowlisted; one or more commits are permitted. Product, test, build, packaging or CI changes require a new RC/stable release cycle |
| Someone merged another change into `main` between the RC and my stable commit | The stable commit will not be the direct child of the RC commit. Stop; start a new RC cycle |
| The checksum of a published stable asset does not match | Failed mandatory check: F2.2 immediately (BROKEN, pre-release, warning). Never re-upload the asset |
| I forgot a step and already published | A skipped mandatory check cannot be assumed passed: run it now on the published files; if it cannot be completed or fails → F1 or F2.2 |
| I can't tell whether a check passed | Golden rule 3: a result you cannot establish is a failure |
| Can I run the workflow by hand? | `workflow_dispatch` accepts an existing tag and runs the same build/package/publish pipeline for it; it does not validate `main` and will publish a Release if none exists. Use it only for an existing tag whose Release is missing |
