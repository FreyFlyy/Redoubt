# Redoubt Release Workflow — Complete Guide and Checklist

This document is written so that a person who has never released Redoubt can follow it from zero, in order, without guessing. Every step says **what** to do, **why**, **how**, **what you should see**, and **what to do if you don't**.

Formal policy (full state definitions, prohibitions, failure classification, CI/CD rules) lives in `release_structure.md`. You do not need to read it first: everything you need to act is here. If the two ever disagree, `release_structure.md` wins.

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
4. **Never change anything already published.** No replacing, adding or removing assets, no moving tags, no silent edits to a published Release's assets or tag. The assets are attached once, when you create the Release, and never touched again. The narrowly scoped post-tag non-core commit in phase 14 changes only the repository branch, not the tag, Release metadata or assets. Corrections to the product, tests, build, packaging or CI always use a new version number.
5. **Verify the published files, not your local build.** What users download is what must be checked.

### 0.3. The whole process on one page

```
LOCAL VALIDATION (before any tag): tests + every checklist of phase 1 pass on the commit

PART A — RELEASE CANDIDATE (RC).  Repeat with rc.1, rc.2, ... until one is VALIDATED
  1 Prepare + validate locally  →  2 Tag RC
  →  3 YOU build Linux + Windows from the tag, check them, smoke-test them, write SHA256SUMS
  →  4 YOU create the Pre-release WITH the assets attached and publish   [this starts the CI]
  →  5 CI verifies the Release and the attached assets
  →  6 YOU verify the published files  →  7 YOU write VALIDATED record + freeze
        any failure at 3–7  →  F1 abandon this RC, fix on main, go back to 1 with rc.(N+1)

PART B — STABLE.  Only from a VALIDATED RC
  8 ONE version-only commit  →  9 Tag stable
  →  10 YOU build Linux + Windows from the stable tag, check, smoke-test, SHA256SUMS
  →  11 YOU create the stable Release WITH the assets attached and publish   [this starts the CI]
  →  12 CI verifies the Release and the attached assets
  →  13 YOU verify the published files  →  VERIFIED
  →  14 Optional post-tag non-core updates (one or more commits), then push to main
        any release failure  →  F2 (BROKEN, or infrastructure retry)  →  new version, back to 1
```

Why two parts: the RC is the rehearsal. It proves a commit can be built, published and verified. The stable release is the *same code* with only the version number changed (exactly one commit apart, touching only the version lines and the release notes), so what you ship is what you validated. After the stable Release is VERIFIED, optional documentation-only/non-core updates may be added in one or more commits; they are not part of the release and are never used to rebuild its artifacts.

### 0.4. How the CI is started (read this once)

- The release workflow runs **only when a non-draft GitHub Release is published** (pre-releases included). It does **not** run when a tag is pushed, and a *draft* never starts it.
- The CI **does not build and does not upload anything**. It verifies a Release that already exists, with its assets already attached.
- The order is therefore always: push the annotated tag → **build and check on your machines** (P7) → create the Release from the existing tag, **attach the three assets in the creation form**, and publish → the CI verifies.
- Once published, the assets are public. The CI runs *after* that, so the pre-publication checks (P7) are yours and must all pass before you click Publish.
- The name of the tag, the title of the Release and the project version all coincide:

| | Tag | Release title | Version in `__init__.py` and `pyproject.toml` | Release type |
|---|---|---|---|---|
| RC | `vX.Y.Z-rc.N` | `vX.Y.Z-rc.N` | `X.Y.Z-rc.N` | Pre-release |
| Stable | `vX.Y.Z` | `vX.Y.Z` | `X.Y.Z` | Release (not pre-release, not draft) |

- Never type a new tag name in the Release form. GitHub would create a *lightweight* tag, which is not allowed. Always choose the tag you already pushed.
- Editing a Release afterwards (description, flags) must not start the workflow. It reacts only to publication.
- **Builds are manual for now** (Linux and Windows machines of the maintainer). The CI cannot prove how or where a file was built; it can only check the files themselves.

### 0.5. Glossary

| Term | Plain meaning |
|---|---|
| **Tag** | A permanent label on one commit, e.g. `v2.3.0`. Releases are built from tags |
| **Annotated tag** | A tag that is a full Git object (has author, date, message). Created with `git tag -a`. A *lightweight* tag (no `-a`) is not allowed |
| **Tag object vs peeled commit** | For an annotated tag, Git has two hashes: the tag object itself, and the commit it points to (the *peeled* commit, written `refs/tags/NAME^{}`). You compare the peeled commit with the commit you intended |
| **RC (release candidate)** | `vX.Y.Z-rc.N`. A rehearsal build of version X.Y.Z. Never shipped as stable |
| **Stable** | `vX.Y.Z`. The real release |
| **Consumed version** | A stable version whose tag was ever pushed. Even if everything failed, that number can never be used again |
| **Workflow / CI** | The automated GitHub Actions pipeline that verifies a Release when it is published |
| **Pre-release** | A GitHub Release flagged "pre-release". Used for candidates |
| **Published** | Visible to users on GitHub Releases |
| **Asset** | A file attached to a GitHub Release (AppImage, ZIP, `SHA256SUMS`) |
| **SHA-256 checksum** | A fingerprint of a file. If one byte changes, the fingerprint changes |
| **`SHA256SUMS`** | A text file listing one SHA-256 per distributable binary asset. It never lists itself |
| **Build record** | The block you write in the Release description: who built what, where, from which commit, with which tools |
| **Build info** | A small file embedded in each artifact stating its version and the commit it was built from (see P7) |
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
| **Validation record** | A fixed-format block you paste in the RC Pre-release description to declare it VALIDATED |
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
- [ ] GitHub CLI `gh`, logged in (`gh auth status`). Used only for **read-only** inspection and downloads. Releases are created in the GitHub web UI.
- [ ] Python 3.12 and the project's dev dependencies, to run tests locally.
- [ ] **Linux build machine**: Ubuntu 22.04 x86_64 (**glibc 2.35**; a VM or container is fine) with Python exactly **3.12.16** and the packaging tools. Check: `ldd --version | head -1` → ends in `2.35`.
- [ ] **Windows build machine**: Windows 10 22H2 x86_64 with PowerShell, Python exactly **3.12.10** and PyInstaller.
- [ ] Linux tools: `sha256sum`, `file`, `objdump` (package `binutils`), `unzip`.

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
- [ ] **Where failure records are kept**: choose one place (suggested: the GitHub Release description if a release exists, otherwise a dedicated GitHub issue per tag) and always use it. A failure before the Release exists (a failed build or smoke test after the tag) has no Release, so it goes in the issue.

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

*Goal: a clean, reviewed, fully validated commit on `main`, with the RC version written in the two version files. Everything in this phase happens before any tag exists.*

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

- [ ] **1.2 Set the RC version in both files.** -> **Automation:** `./developers/verify_versions.sh X.Y.Z-rc.N` (exits with 0 if correct)
  - [ ] `redoubt/__init__.py`: `__version__ = "X.Y.Z-rc.N"`
  - [ ] `pyproject.toml`: `version = "X.Y.Z-rc.N"` under `[project]`
  - [ ] They are identical. Check: `grep -n "__version__" redoubt/__init__.py` and `grep -n "^version" pyproject.toml`.
  - [ ] No other file keeps its own project version. Check by searching for the *previous* version string: `git grep -n "<previous version>"`. Packaging scripts, AppImage metadata, PyInstaller configuration and Windows version resources must read the version from project metadata.
  - Why: the workflow compares both files with the tag and with the Release title, and fails if they differ.

- [ ] **1.3 Make sure the work is complete and reviewed.**
  - [ ] The candidate comes from `main`.
  - [ ] The intended implementation is finished.
  - [ ] You reviewed all source and configuration changes (`git diff`, `git log`). Never release an unreviewed working tree.
  - [ ] Temporary files and debugging code are removed.
  - [ ] Unintended generated files and build artifacts are removed.
  - [ ] Dependency declarations are correct.
  - [ ] Build and packaging configuration is correct, and exact versions of build tools and dependencies are pinned in a committed lock or constraints file (or equivalent version-controlled build config) for both Linux and Windows.
  - Why: the build is made from the repository only; anything missing there cannot be rebuilt.

- [ ] **1.4 Commit cleanly.**
  - [ ] One logically distinct change per commit; the message states the purpose.
  - [ ] No unrelated changes mixed without a clear reason.
  - [ ] No generated files, caches, build directories or local configuration committed.
  - [ ] Published commits are never rewritten or amended.
  - [ ] Stage files explicitly:
    ```bash
    git status
    git add <specific-files>
    git diff --cached
    git commit -m "Describe the change"
    git push origin main
    ```
  - [ ] Check the state before tagging:
    ```bash
    git status --short
    git log -1 --oneline
    git ls-remote origin refs/heads/main
    ```
    - Expect: `git status --short` prints nothing (clean tree); the hash of `git log -1` equals the hash on the `refs/heads/main` line.
    - If not: commit or discard the differences, push, and repeat.

- [ ] **1.5 Run the full tests locally.**
  - [ ] From the repository root:
    ```bash
    PYTHONPATH=. python -m pytest -v -ra tests/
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
  - Heading `# Redoubt vX.Y.Z`; use only sections that apply:
    ```md
    ## Security
    ## Improvements
    ## Bug Fixes
    ## Compatibility
    ```
  - [ ] Describe changes since the **previous stable release** (not since the last RC).
  - [ ] Security entries state, when known: nature of the vulnerability, impact, affected versions, version containing the fix.
  - [ ] Do not call a normal bug a vulnerability. Do not say a vulnerability is fixed unless the fix is in this release.
  - [ ] Compatibility changes are listed.
  - (The RC's own release notes may also describe candidate state and known limitations.)

## Phase 2 — Tag the RC  **[YOU]**

*Goal: a permanent, annotated tag on exactly the intended commit.*

- [ ] **2.1 Confirm the commit.** `git rev-parse HEAD` is the commit you validated in phase 1 and it is on remote `main`.
- [ ] **2.2 Create the annotated tag and push it.**
  ```bash
  git tag -a vX.Y.Z-rc.N -m "Release candidate vX.Y.Z-rc.N"
  git push origin vX.Y.Z-rc.N
  ```
  - Why `-a`: lightweight tags are not allowed.
  - Pushing the tag does **not** start the CI (see 0.4).
  - Mistake before the `push`? Delete the local tag (`git tag -d vX.Y.Z-rc.N`) and redo. **After** the push it is permanent.
- [ ] **2.3 Verify the remote tag (Procedure P6).** -> **Automation:** `./developers/p6_verify_tag.sh vX.Y.Z-rc.N <commit-sha>` (exits `0` if the tag is annotated, the remote is consistent, and the peeled commit is the expected one).
  ```bash
  git ls-remote origin refs/tags/vX.Y.Z-rc.N 'refs/tags/vX.Y.Z-rc.N^{}'
  INTENDED=$(git rev-parse HEAD)
  PEELED=$(git ls-remote origin 'refs/tags/vX.Y.Z-rc.N^{}' | cut -f1)
  [ "$INTENDED" = "$PEELED" ] && echo MATCH || echo MISMATCH
  ```
  - Expect two lines from `ls-remote`: first = tag object, second (`^{}`) = commit. And `MATCH`.
  - If `MISMATCH`: **stop**. The tag cannot be fixed. Abandon this RC (F1) and create the next `rc.N`.
- [ ] **2.4 From now on the tag is immutable.** Never delete, move or force-push it.

## Phase 3 — Build, check and smoke-test the candidate  **[YOU]**

*Goal: the two candidate artifacts and `SHA256SUMS`, built from the exact tagged commit and fully checked, before anything is published. Nothing here is public yet.*

- [ ] **3.1 Run Procedure P7** with version `X.Y.Z-rc.N` and tag `vX.Y.Z-rc.N`. It covers: clean checkout of the tag, Linux build, Windows build, static checks, `SHA256SUMS`, smoke tests, build record.
  - Candidate artifacts: `Redoubt-X.Y.Z-rc.N-x86_64.AppImage`, `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`, `SHA256SUMS`.
  - They carry `-rc.N` in file names **and** embedded version metadata.
- [ ] **3.2** Any check of P7 failed or could not be completed → the tag is already pushed → **F1**. No Release is created.
- [ ] **3.3** Keep the three files and the build record untouched until phase 4. The checksums you computed now are the reference for phase 6.

## Phase 4 — Create and publish the Pre-release  **[YOU]**

*Goal: the candidate Pre-release exists publicly with its three assets attached. Publishing it starts the CI.*

- [ ] **4.1 Confirm that every check of phase 3 passed.** Never publish with an open failure.
- [ ] **4.2 Create the Pre-release.** GitHub web UI → Releases → *Draft a new release*:
  - [ ] **Choose the existing tag** `vX.Y.Z-rc.N` from the list. Never type a new tag name.
  - [ ] Title: exactly `vX.Y.Z-rc.N`.
  - [ ] Description: candidate release notes (state, known limitations) and the **build record** from P7.
  - [ ] **Attach exactly three assets in the form, before publishing**: the AppImage, the ZIP, `SHA256SUMS`. No other file.
  - [ ] **Set as a pre-release** is ticked.
  - [ ] It is **not** a draft (a draft does not start the CI).
  - [ ] Click **Publish release**. This starts the workflow.
  - Why: the workflow runs only on publication, and it needs the assets already there. After this click nobody adds, replaces or removes an asset.
  - Expect: a workflow run appears within a minute (`gh run list --limit 5`). If none appears, the Release was probably saved as a draft: check it. Do not upload or re-upload assets.

## Phase 5 — CI verification of the candidate  **[CI]**, you check

*Goal: an independent automated check of the Release and of the attached files. The CI builds nothing and uploads nothing.*

Publishing the Pre-release starts the release workflow. Watch it: `gh run list --limit 10`, then `gh run view <workflow-run-id>` (read-only). Note the run id.

- [ ] The run is for **your exact tag and commit** (check the tag name and commit hash in the run header).
- [ ] **Stage 1 — validation gate.** The workflow validated, in this order:
  - [ ] The Release is consistent with the tag: title equals the tag; flagged **pre-release**; not a draft.
  - [ ] Exactly the three expected assets are attached, with the expected names (`Redoubt-X.Y.Z-rc.N-x86_64.AppImage`, `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`, `SHA256SUMS`).
  - [ ] The tag format is correct (`vA.B.C-rc.N`) and the tag is **annotated**.
  - [ ] Both version declarations equal the tag version (it fails if they differ).
  - [ ] Required Python dependencies installed.
  - [ ] The environment was recorded: Python version, OS, architecture, dependency versions.
  - [ ] The complete test suite ran on the tagged commit (same command as phase 1, nothing excluded).
  - [ ] The test result was inspected and the job fails if an acceptance criterion is not met (same criteria as step 1.5).
- [ ] **Stage 2 — asset verification.** Runs only if Stage 1 passed. It checks the files attached to the Release:
  - [ ] File names and embedded project versions are correct (`-rc.N` present).
  - [ ] The commit stated in the embedded build info equals the commit of the tag (proposed in P7; skip this line until build info exists).
  - [ ] Architecture is correct (x86_64).
  - [ ] AppImage/ZIP structure is as expected; the ZIP contains `redoubt/Redoubt.exe` and `redoubt/_internal/...`.
  - [ ] Prohibited content is absent: `__pycache__/`, `*.pyc`, `.pytest_cache/`, temporary build files, local configuration files, development-only dependencies, unintended logs, debugging artifacts (unless the app explicitly needs them).
  - [ ] All required runtime files are present.
  - [ ] Linux: ELF architecture and required `GLIBC_*` versions checked on the executable and bundled native libraries.
  - [ ] Windows: executable format checked; `Redoubt.exe` is x86_64.
  - [ ] `SHA256SUMS` has one entry per distributable binary asset, none for itself, and every listed checksum matches the attached file.
- [ ] **Traceability** of the verification was recorded by the workflow: tag, commit hash, workflow run id, asset file names and SHA-256. It does **not** prove how, where or with which tools the files were built: that rests on your build record.
- [ ] You opened the test report in the run log and checked it yourself (exit code alone is not enough).
- If any mandatory job failed: the assets are already public. Go to **F1**.

## Phase 6 — Verify the published candidate files  **[YOU]**

*Goal: prove that what users can download works and is what you built. Local build output is not enough: use the published assets.*

- [ ] **6.1 Download** the Linux asset, the Windows asset and `SHA256SUMS` from the Pre-release into one empty folder (browser, or `gh release download vX.Y.Z-rc.N --dir ./dl`).
- [ ] **6.2 Run Procedure P1** (checksums). Must pass **before** you launch anything. -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z-rc.N-x86_64.AppImage Redoubt-X.Y.Z-rc.N-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **6.3** The three published checksums are **identical** to the ones you computed in phase 3. A difference means the files changed between your build and the download: failed check.
- [ ] **6.4 Run Procedure P2** (static checks on the AppImage) and **P3** (run it on glibc 2.35 and record the result). -> **Automation P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-rc.N-x86_64.AppImage [MAX_GLIBC]` (checks x86_64 arch, hygiene, and that the highest `GLIBC_*` symbol is ≤ `MAX_GLIBC`, default `2.35`; exits `0` if OK).
- [ ] **6.5 Run Procedure P4** (static checks on the Windows ZIP) and **P5** (run it on Windows).
- [ ] **6.6** Asset names and versions are right; the assets are the ones the CI checked.
- [ ] **6.7** Any check failed or could not be completed → **F1**.
- Why again after phase 3: identical checksums prove the files did not change; they do not replace running the checks on what users actually download.

## Phase 7 — Declare VALIDATED and freeze  **[YOU]**

*Goal: officially record that this RC passed everything, and lock it.*

- [ ] **7.1 Confirm all conditions are true:**
  - [ ] Phase 3 checks (P7) passed before publication.
  - [ ] CI Stage 1 passed.
  - [ ] CI Stage 2 passed.
  - [ ] The Pre-release contains exactly the three required assets, attached by you at creation and unchanged since.
  - [ ] Published checksums match the published `SHA256SUMS` and your phase 3 checksums.
  - [ ] You completed every check of phase 6 on Linux and Windows.
  - [ ] The workflow run belongs to the exact candidate tag and commit.
  - [ ] No unresolved mandatory failure.
  - Why: you may only write the record when all of this is true. Never write it early or "provisionally".

- [ ] **7.2 Collect the values** for the record:

  | Field | How to get it |
  |---|---|
  | `Candidate-Commit` | `git rev-parse 'vX.Y.Z-rc.N^{commit}'` (full 40-character hash) |
  | `Validation-Workflow-Run` | The run id from phase 5 |
  | `Linux-Artifact-SHA256` | `grep AppImage SHA256SUMS` (first column) |
  | `Windows-Artifact-SHA256` | `grep windows SHA256SUMS` (first column) |
  | `SHA256SUMS-SHA256` | `sha256sum SHA256SUMS` (first column) |
  | `Validated-At-UTC` | `date -u +%Y-%m-%dT%H:%M:%SZ` |

- [ ] **7.3 Add the record to the candidate Pre-release description** (GitHub web UI: Release → Edit → description; do not touch assets or the tag; editing does not restart the CI). Replace **every** placeholder with a real value:
  ```text
  <!-- REDOUBT-VALIDATION-RECORD -->
  Validation-Status: VALIDATED
  Candidate-Tag: vX.Y.Z-rc.N
  Candidate-Commit: <full-commit-sha>
  Validation-Workflow-Run: <workflow-run-id>
  Linux-Artifact-SHA256: <sha256>
  Windows-Artifact-SHA256: <sha256>
  SHA256SUMS-SHA256: <sha256>
  Validated-At-UTC: <YYYY-MM-DDTHH:MM:SSZ>
  <!-- END-REDOUBT-VALIDATION-RECORD -->
  ```
  - Why: the stable workflow reads this record and refuses to continue if any field is missing or wrong. It is the official declaration of VALIDATED.
  - [ ] The commit is the exact candidate commit; the run is the one that verified these assets.
  - [ ] The checksums equal those of the assets attached to the Pre-release.
  - [ ] Only maintainers can edit candidate release descriptions (repository permissions). If anyone changes the record later, it is invalid until you redo the checks and restore a correct one.

- [ ] **7.4 Freeze.** The candidate commit, tag and assets are now unchangeable. The only allowed change before the stable tag is the single commit of phase 8. Nothing else may be merged to `main` in between.

## F1 — RC failure  **[YOU]**

*Use when: a P7 check or smoke test failed after the tag; a mandatory CI job failed; you found a defect; the version, configuration or an asset is wrong; a required result cannot be established; the published candidate failed verification; the tag points to the wrong commit.*

- [ ] The RC is **ABANDONED**. It is never promoted to stable.
- [ ] Record the failure (template 1.3): job or procedure, run id (if any), tag, commit, result, cause if known. Where it goes: the Pre-release description if one exists, otherwise the GitHub issue for the tag.
- [ ] Leave the RC tag untouched. Leave published RC assets untouched (no replacing, no deleting).
- [ ] If a Pre-release exists, mark it as abandoned in its description with the reason.
- [ ] If no Pre-release was created (failure in phase 3), do **not** create one now.
- [ ] Investigate the original failure and document its resolution. Retrying is allowed **for investigation only**; a retry never turns a failed RC into VALIDATED, even when you suspect a timing, network or resource cause.
- [ ] Fix on `main`: implement, commit, push.
- [ ] Create a new RC with the next number (a new cycle if the intended `X.Y.Z` changed) and **restart at phase 1**.
- Example history: `v2.3.0-rc.1 ABANDONED — smoke test failed after build, no Release` / `v2.3.0-rc.2 ABANDONED — CI Stage 1 test failure` / `v2.3.0-rc.3 VALIDATED`.
- You do not need to complete stages that had not started when the failure occurred.

---

# PART B — STABLE RELEASE

*Starts only when an RC for the same `X.Y.Z` is VALIDATED and frozen.*

## Phase 8 — Prepare the stable commit  **[YOU]**

*Goal: exactly one commit between the validated RC and the stable tag. It changes only the version numbers and the release notes, so the stable code is the validated code.*

**Automation (phase 8 and steps 9.1 to 9.4 in one run):** `./developers/promote_rc_to_stable.sh vX.Y.Z-rc.N` is a dry run with read-only checks (record, run, checksums, tag, one-commit rule). Adding `--execute` (and `--notes FILE` if `RELEASE_NOTES.md` still needs its final text) does steps 8.2 to 9.4: edit, one commit, diff check, full tests, annotated tag with trailer, a typed confirmation, atomic push of `main` and the tag, and P6 on the remote. Any failure before the push rolls the local repository back. You still choose the RC explicitly, read the test summary before confirming, and then do the build (phase 10) and create the Release (phase 11) yourself. The script lives in the repository, so it must be part of the validated RC commit: changing it afterwards breaks the one-commit rule.

- [ ] **8.1 Identify the validated candidate.**
  - [ ] Same `X.Y.Z` as the stable you are preparing.
  - [ ] Its state is `VALIDATED` (no other state is acceptable).
  - [ ] The validation record in its Pre-release matches the candidate tag, commit, workflow run and the checksums of the published assets.
  - [ ] The Pre-release exists, is a pre-release (not a draft), and its tag and assets are unchanged.
  - [ ] You choose this candidate **explicitly**. It is never picked automatically as "the highest rc".
- [ ] **8.2 Create one dedicated commit on `main`** (the stable tag must not point to the candidate commit, because the version files must change):
  - [ ] Its **parent is the validated RC commit**. Nothing else was committed in between.
  - [ ] `__version__` in `redoubt/__init__.py`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `project.version` in `pyproject.toml`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `RELEASE_NOTES.md` is the final stable version, covering all changes since the **previous stable release** (not just since the RC).
  - [ ] No pre-release suffix remains in the version declarations.
  - [ ] **Nothing else changes**: no source, tests, dependencies, build or packaging configuration, CI/CD configuration, or other documentation.
  - If another change is needed: **stop**. Abandon the promotion and start a new candidate cycle.
- [ ] **8.3 Verify the commit and the diff** (replace the examples with real values):
  ```bash
  git merge-base --is-ancestor vX.Y.Z-rc.N <stable-commit>
  [ "$(git rev-list --count vX.Y.Z-rc.N..<stable-commit>)" = 1 ] && echo ONE-COMMIT || echo NOT-ONE-COMMIT
  [ "$(git rev-parse <stable-commit>^)" = "$(git rev-parse 'vX.Y.Z-rc.N^{commit}')" ] && echo PARENT-OK || echo PARENT-WRONG
  git diff --stat vX.Y.Z-rc.N <stable-commit>
  git diff vX.Y.Z-rc.N <stable-commit> -- . ':!RELEASE_NOTES.md'
  ```
  - Expect: the first command prints nothing and succeeds (stable commit descends from the candidate); `ONE-COMMIT`; `PARENT-OK`; `--stat` lists `redoubt/__init__.py`, `pyproject.toml` and, if changed, `RELEASE_NOTES.md`; the last command shows only the two version-line changes.
  - If not: stop, as above.
- [ ] **8.4 Run the full local test suite** (as in step 1.5). No unexpected failures, errors or `XPASS`. Do this before pushing the commit.
- [ ] **8.5 Publish the commit.** Working tree clean (`git status --short` empty); commit pushed to `main`; remote `main` contains it (`git ls-remote origin refs/heads/main`).

## Phase 9 — Tag the stable release  **[YOU]**

- [ ] **9.1** `vX.Y.Z` has never been pushed before (`git ls-remote --tags origin 'vX.Y.Z'` prints nothing).
- [ ] **9.2 Create and push the annotated tag with the validated-RC trailer:**
  ```bash
  git tag -a vX.Y.Z -m "Release vX.Y.Z (Validated-RC: vX.Y.Z-rc.N)"
  git push origin vX.Y.Z
  ```
  - Why the trailer: the stable workflow reads it to find which RC you validated. It must name the candidate from step 8.1, never an abandoned or unverified one.
  - Pushing the tag does **not** start the CI.
  - Mistake before the `push`? Delete the local tag and redo. After the push, see F2.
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
  - [ ] `git cat-file -t` prints `tag` (annotated).
  - [ ] The tag message contains `Validated-RC: vX.Y.Z-rc.N` with the right RC.
  - [ ] The tag points to the stable preparation commit.
  - [ ] Both version files in the tag contain `X.Y.Z`.
  - [ ] The diff stat is the permitted files only.
- [ ] **9.4 Verify remotely** (Procedure P6 applied to the stable tag): `git ls-remote origin refs/tags/vX.Y.Z 'refs/tags/vX.Y.Z^{}'` returns a tag-object hash and a peeled commit hash **equal** to the local ones. If either differs: **stop**, build nothing (F2.5).
- [ ] **9.5 From now on:** the tag and its tree are immutable; the identifier `X.Y.Z` is **consumed** forever. Do not push any product/source, test, dependency, build, packaging, CI/CD or release-tooling change for this version. The only exception is the optional post-tag non-core commit in phase 14, and it is forbidden until phase 13 has recorded `VERIFIED`.

## Phase 10 — Build, check and smoke-test the stable  **[YOU]**

*Goal: the two stable artifacts and `SHA256SUMS`, built from the stable tag's commit and fully checked, before anything is published. This is a new build: it never reuses or relabels candidate files.*

- [ ] **10.1 Run Procedure P7** with version `X.Y.Z` and tag `vX.Y.Z`.
  - Stable artifacts: `Redoubt-X.Y.Z-x86_64.AppImage`, `Redoubt-X.Y.Z-windows-x86_64.zip`, `SHA256SUMS`.
  - **No `-rc` anywhere**: file names, embedded metadata, About screen.
  - The checkout is the stable tag, not the RC tag.
- [ ] **10.2** Any check of P7 failed or could not be completed → **F2**. No Release is created.
- [ ] **10.3** Keep the three files and the build record untouched until phase 11. The checksums you computed now are the reference for phase 13.

## Phase 11 — Create and publish the stable Release  **[YOU]**

*Goal: the stable Release exists publicly with its three assets attached. Publishing it starts the CI.*

- [ ] **11.1 Confirm that every check of phase 10 passed.** Never publish with an open failure.
- [ ] **11.2 Create the Release.** GitHub web UI → Releases → *Draft a new release*:
  - [ ] **Choose the existing tag** `vX.Y.Z`. Never type a new tag name.
  - [ ] Title: exactly `vX.Y.Z`.
  - [ ] Description: the final `RELEASE_NOTES.md` content and the **build record** from P7.
  - [ ] **Attach exactly three assets in the form, before publishing**: AppImage, ZIP, `SHA256SUMS`.
  - [ ] **Not** marked as pre-release. **Not** a draft.
  - [ ] **"Set as the latest release" is unticked.** It is ticked only after VERIFIED (step 13.7).
  - [ ] Click **Publish release**. This starts the workflow.
  - Why: the stable Release is public the moment you publish it, before the CI has checked anything. The "latest" flag stays off so that tools following the latest release do not announce an unverified version.
  - Expect: a workflow run appears within a minute. If none appears, the Release was probably saved as a draft: check it. Do not upload or re-upload assets.

## Phase 12 — CI verification of the stable  **[CI]**, you check

*The stable workflow verifies independently. It never reuses candidate files and builds nothing.*

- [ ] The run belongs to your stable tag and commit (note the run id).
- [ ] The Release is consistent with the tag: title equals the tag; **not** a pre-release; not a draft; exactly the three expected assets with the expected names.
- [ ] Tag format valid and tag **annotated**; both version files equal `X.Y.Z`.
- [ ] **The workflow verified the associated candidate** (it fails if any item cannot be established; a green run or a published candidate alone proves nothing):
  - [ ] It read the `Validated-RC` trailer.
  - [ ] The candidate tag exists, is annotated, and has the same `X.Y.Z`.
  - [ ] The candidate has a successful release workflow run.
  - [ ] The candidate GitHub Pre-release exists, is a pre-release, not a draft.
  - [ ] It read the **current** validation record and checked every field (no cached result).
  - [ ] The recorded commit equals the peeled candidate tag commit.
  - [ ] The recorded workflow run belongs to the candidate tag and commit and succeeded.
  - [ ] It checked the candidate assets' checksums against the record and `SHA256SUMS`.
  - [ ] **The stable commit is the direct child of the candidate commit** (exactly one commit apart).
  - [ ] The diff contains only the permitted files.
- [ ] The complete automated test suite passed on the stable tag's commit.
- [ ] **Asset verification** passed on the attached stable files: all checks of phase 5 Stage 2, with **no `-rc`** in file names or embedded metadata.
- [ ] Traceability of the verification recorded (as in phase 5).
- [ ] No mandatory job failed or was skipped unexpectedly.
- If any mandatory job failed: **F2**. The Release is already public.

## Phase 13 — Verify the published stable release  **[YOU]**

*The final proof. The stable Release has been public since phase 11; nothing it contains is VERIFIED until this phase passes.*

- [ ] **13.1** The Release shows the right tag, title, final release notes, and all expected assets with correct names and versions. No candidate assets, no unintended files.
- [ ] **13.2** Download the **published** AppImage, ZIP and `SHA256SUMS` into a fresh empty folder.
- [ ] **13.3 Run P1.** -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z-x86_64.AppImage Redoubt-X.Y.Z-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **13.4** The three published checksums are **identical** to the ones you computed in phase 10 (no asset replaced or modified).
- [ ] **13.5** Asset names and versions are correct (no `-rc`); the assets correspond to the stable tag and the workflow run.
- [ ] **13.6 Run P2, P3, P4, P5** on the published files. P3 must use glibc 2.35 (or the oldest supported environment with equal or older glibc); record the distribution and glibc version. The About screen shows `X.Y.Z`.
  - [ ] **Automation for P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-x86_64.AppImage` (checks x86_64 arch, hygiene, and glibc ceiling ≤ 2.35; exits `0` if OK).
  - Pre-publication checks (phase 10) never substitute these post-publication checks.
- [ ] **13.7 Verdict.**
  - [ ] **All passed → record `VERIFIED`**, only if every condition holds: stable tag valid and immutable; the Release was created by you from that tag with the three assets attached at creation; the stable workflow passed; you downloaded the exact published assets; checksums match `SHA256SUMS` and your phase 10 checksums; post-publication checks passed; no unresolved mandatory failure.
  - Never call it VERIFIED before this step is completed.
  - [ ] **Even one mandatory check failed → F2 immediately.**
  - [ ] After VERIFIED: tick "Set as the latest release" (web UI: Release → Edit). Do not touch tag, assets or title.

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

- [ ] Push the compliant `main` history using the repository's normal branch-protection process. Do not force-push or rewrite published history.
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

*Use when: a P7 check or smoke test failed after the stable tag; any mandatory stable workflow job failed; a check of phase 13 failed; the tag or Release was created wrongly.*

### F2.1. Decide what kind of failure it is

Use evidence, not impressions. A log containing only the words `timeout`, `network` or `runner` is **not** evidence. Record: failed job or procedure, run id (if any), relevant logs, why you classified it this way.

| Kind | Definition |
|---|---|
| **Infrastructure failure** | A job or build step could not run or finish because an external service, runner, network or package registry was unavailable, **independently** of the source, tests, configuration or artifact |
| **Release defect** | A test, validation, build, packaging, checksum, compatibility, runtime or other mandatory check failed because of the source, configuration, build process or artifact |

A failed test, or a failed source/config/build/packaging/checksum/compatibility/artifact check, is **never** an infrastructure failure. When unsure, you have no evidence for infrastructure: treat it as a release defect.

### F2.2. If it is a release defect (or a failed verification)

- [ ] Classify the stable tag as **BROKEN**. Record the failure (template 1.3).
- [ ] **If no Release exists yet** (failure in phase 10): do **not** create one. The record goes in the GitHub issue for the tag.
- [ ] **If the Release exists** (failure in phases 12 or 13), immediately:
  - [ ] Mark the Release **BROKEN**.
  - [ ] Change it to a **pre-release**.
  - [ ] Make sure it is **not** marked as latest.
  - [ ] Add a clear warning to the description naming the affected artifact and the observed failure.
  - [ ] Leave the tag and published assets unchanged. Never replace or silently edit an asset.
  - [ ] Do **not** retry the check to avoid or reverse the verdict. Later investigation may explain the cause but can never silently restore VERIFIED.
  - [ ] It is not presented as a successful stable release.
- [ ] The version `X.Y.Z` stays consumed. The fix uses a **new version identifier** and a **new RC cycle**: restart at phase 1.

### F2.3. If it is a confirmed infrastructure failure

- [ ] **In the build (phase 10), before the Release is published:** you may repeat the build **once** immediately on the same tag and a clean checkout. If the same failure persists, stop, wait until the service is available, then do one new attempt. A retry never skips or weakens a check of P7.
- [ ] **In the CI (phase 12), after publication:** you may do **one** immediate re-run of the same workflow run (same tag, same Release, same assets; nothing is re-uploaded). If the same infrastructure failure persists, stop, wait, then one new re-run.
- [ ] While waiting, state in the Release description that verification is pending. Keep it not marked as latest.
- [ ] The tag and version stay consumed. If the retry exposes a real failure, go to F2.2.

### F2.4. If publication itself went wrong

- [ ] Wrong or missing asset, extra file, or wrong flags noticed after publishing: the assets cannot be fixed (rule 4). Go to F2.2: mark BROKEN, pre-release, not latest, warning listing the assets that exist.
- [ ] Tag and attached assets stay unchanged; the failure is recorded.
- [ ] It is not described as complete or VERIFIED. A corrected release = new version + new RC cycle.

### F2.5. If the tag or the Release was created wrongly

- [ ] The tag points to the wrong commit, carries a wrong `Validated-RC`, or was created lightweight (for example because a new tag name was typed in the Release form): this is a confirmed configuration defect → F2.2.
- [ ] The Release was created with the wrong title or flags: F2.2 as well. Do not correct it silently.

---

# PROCEDURES (referenced above)

These are defined once so the phases do not repeat them. The commands are suggested tools; any equivalent method that gives the same evidence is acceptable. Run P1 to P6 on the **exact files downloaded from the release**, in an empty working folder; P7 runs on your build machines before publication.

**Automation:** repeatable checks are also available as scripts in `developers/` (alternative to manual commands, same logic, exits `0` if all OK): `verify_versions.sh` (phase 1.2), `p6_verify_tag.sh` (P6), `p1_checksums.sh` (P1), `p2_appimage.sh` (P2), `promote_rc_to_stable.sh` (phase 8 and steps 9.1 to 9.4).

## P1 — Verify checksums (always before launching anything)

- [ ] Put the AppImage, the ZIP and `SHA256SUMS` in the same folder, with their original names.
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
- [ ] Where the process requires it (phase 7, stable workflow), the `SHA256SUMS` file itself is checked against the checksum in the record (`sha256sum SHA256SUMS`). A manifest cannot contain its own checksum.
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
  find squashfs-root \( -name '__pycache__' -o -name '*.pyc' -o -name '.pytest_cache' \)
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
- [ ] Record the tested distribution and glibc version in the release record.
- [ ] The AppImage is never declared compatible with an environment whose glibc is lower than the verified minimum.

## P4 — Static checks on the Windows ZIP

- [ ] Extract the ZIP.
- [ ] Structure: `redoubt/Redoubt.exe` exists and `redoubt/_internal/` exists with the bundled runtime.
- [ ] Name and version are correct.
- [ ] **Hygiene**, from Linux: `unzip -l Redoubt-*.zip | grep -E '__pycache__|\.pyc|\.pytest_cache'` → no output. Also check for local configuration files, development-only dependencies, logs, debugging artifacts.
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

- [ ] `git ls-remote origin refs/tags/<TAG> 'refs/tags/<TAG>^{}'` prints two lines: tag object and peeled commit.
- [ ] The peeled commit equals the commit you intended (`git rev-parse HEAD` before tagging, or `git rev-parse '<TAG>^{commit}'` locally).
- [ ] For the stable tag, both hashes also equal the local ones.
- [ ] Any mismatch: **stop** and follow F1 (candidate) or F2 (stable).

## P7 — Build, check and smoke-test (before publication)  **[YOU]**

*Inputs: the tag `<TAG>` and its version `<VER>` (`X.Y.Z-rc.N` for a candidate, `X.Y.Z` for stable). Run on your build machines. Nothing is published until all of this passes.*

- [ ] **P7.1 Clean checkout of the tag**, on each build machine:
  ```bash
  git clone --branch <TAG> --depth 1 https://github.com/FreyFlyy/Redoubt.git build-<TAG>
  cd build-<TAG> && git rev-parse HEAD && git status --short
  ```
  - [ ] `git rev-parse HEAD` equals the peeled commit of `<TAG>` (`git ls-remote origin 'refs/tags/<TAG>^{}'`).
  - [ ] `git status --short` is empty before building. Never build from a development working tree.
- [ ] **P7.2 Linux build** (Ubuntu 22.04, glibc 2.35, x86_64, Python exactly 3.12.16): run the project's packaging script (`packaging/build-appimage.sh`) with the pinned dependencies. Output: `Redoubt-<VER>-x86_64.AppImage`.
  - [ ] Exact versions of build tools and dependencies are recorded (step P7.7).
- [ ] **P7.3 Windows build** (Windows 10 22H2, x86_64, Python exactly 3.12.10, PyInstaller `--onedir`, pinned dependencies). Output: `Redoubt-<VER>-windows-x86_64.zip` containing `redoubt/Redoubt.exe` and `redoubt/_internal/...`.
  - [ ] Exact versions of PyInstaller, other tools and dependencies are recorded.
- [ ] **P7.4 Embedded build info** *(proposed; requires adding it to the packaging scripts)*: each artifact contains a small file stating the version, the commit hash from P7.1, the OS, the architecture, the Python version and the tool versions. It is generated at build time and is **not** committed. Why: it lets the CI check that the files come from the tagged commit. It is self-declared and does not prove the build. Until it exists, CI Stage 2 skips that one check and your build record is the only provenance.
- [ ] **P7.5 Static checks on the built files**: run **P2** on the AppImage (`./developers/p2_appimage.sh <file>`) and **P4** on the ZIP. They also cover: file names and embedded versions, no prohibited content, all runtime files present, ELF/`GLIBC_*`, PE x86_64.
- [ ] **P7.6 `SHA256SUMS`**:
  - [ ] Bring both artifacts into one folder with their final names. The Windows ZIP is transferred between machines: compute its hash on the Windows machine (`Get-FileHash`) and again after the transfer, and compare. A difference = failed transfer: repeat the transfer; if it persists, failed check.
  - [ ] Generate: `sha256sum Redoubt-<VER>-x86_64.AppImage Redoubt-<VER>-windows-x86_64.zip > SHA256SUMS`. One entry per distributable binary asset, none for itself.
  - [ ] Verify before upload: `sha256sum -c SHA256SUMS` → every line `OK`. Write down the three checksums (AppImage, ZIP, `SHA256SUMS`): they are the reference for phases 6 and 13.
- [ ] **P7.7 Smoke tests on the built files**: **P3** on the AppImage (glibc 2.35) and **P5** on the Windows build (S1–S7). The About screen shows `<VER>`.
- [ ] **P7.8 Build record**, to paste in the Release description:
  ```text
  Built-By: <maintainer>
  Built-At-UTC: <YYYY-MM-DDTHH:MM:SSZ>
  Tag: <TAG>
  Commit: <full-commit-sha>
  Linux-Build: <OS and glibc>, x86_64, Python 3.12.16, <tool and dependency versions>
  Windows-Build: Windows 10 22H2, x86_64, Python 3.12.10, PyInstaller <version>, <dependency versions>
  Smoke-Test-Linux: <distribution, glibc, S1-S7 result>
  Smoke-Test-Windows: <S1-S7 result>
  ```
  - [ ] Every placeholder replaced with a real value.
- [ ] **P7.9** Any check failed or could not be completed → the tag is already pushed → **F1** (candidate) or **F2** (stable). No Release is created. A failed check is not repeated until it passes (rule 2); the only retry allowed is the infrastructure retry of F2.3.

---

# WORKED EXAMPLE

Releasing `2.3.0`:

1. `rc.1`: phases 1–2 done (local validation, tag pushed). Phase 3: the Linux smoke test fails → **F1**. `v2.3.0-rc.1` = ABANDONED, recorded in a GitHub issue; no Release was created. The tag stays forever. You fix it on `main`.
2. `rc.2`: set both files to `2.3.0-rc.2`, validate locally, tag `v2.3.0-rc.2`, build, checks and smoke tests pass, create the Pre-release with the three assets, publish. CI Stage 1 fails on a test → **F1**. `rc.2` = ABANDONED, marked in its Pre-release description. Fix the cause.
3. `rc.3`: everything passes, including phase 6 on the downloaded files. You write the validation record (phase 7). `rc.3` = VALIDATED, frozen.
4. Phase 8: the stable preparation commit changes `2.3.0-rc.3` → `2.3.0` in the two version files (and finalizes `RELEASE_NOTES.md` if needed); its parent is the `rc.3` commit; the diff shows only the permitted files.
5. Phase 9: `git tag -a v2.3.0 -m "Release v2.3.0 (Validated-RC: v2.3.0-rc.3)"`, push, verify.
6. Phase 10: you build Linux and Windows from `v2.3.0`, run the checks and smoke tests, write `SHA256SUMS` and the build record.
7. Phase 11: you create the stable Release `v2.3.0` from that tag with the three assets attached, not latest, and publish.
8. Phase 12: CI verifies `rc.3`'s record, the one-commit rule, the tests and the attached files.
9. Phase 13: you download the published files, checksums equal your phase 10 ones, smoke tests pass → `VERIFIED`. You then set the Release as latest.
10. After `VERIFIED`, optional documentation/non-core updates may be made in one or more commits under phase 14. The tag and published assets remain unchanged.
10. Optional phase 14: after `VERIFIED`, one documentation-only commit may be created with `v2.3.0`'s tagged commit as its direct parent. It does not change or rebuild the `v2.3.0` artifacts.

---

# "WHAT IF…?" — QUICK ANSWERS

| Situation | What to do |
|---|---|
| I typed the wrong tag name **before** pushing | `git tag -d <tag>` and recreate |
| I pushed an RC tag on the wrong commit | Tag is permanent. Do not build. Record it, abandon that RC (F1), create the next `rc.N` on the right commit |
| I pushed the stable tag with a wrong commit or wrong `Validated-RC` | Tag is permanent and `X.Y.Z` is consumed. Do not build or publish. Treat it as a confirmed configuration defect → BROKEN (F2.5, F2.2); fix under a **new** version with a new RC cycle |
| The build or a smoke test failed after the tag, before any Release | The tag is permanent. RC → F1 (next `rc.N`). Stable → F2.2 (BROKEN, new version). No Release is created; record it in the issue |
| The build failed because a package registry was down | Needs evidence (F2.1). For a stable: one immediate repeat of the build (F2.3). For an RC: still F1 |
| The Windows ZIP has a different hash after I moved it to the Linux machine | Repeat the transfer and compare again. If it persists, failed check (F1 or F2) |
| I forgot to attach an asset and already published | Assets cannot be added or replaced after publication (rule 4). Failed check: F1 for an RC, F2.2 for a stable |
| I typed a new tag name in the Release form, so GitHub created a lightweight tag | The workflow rejects it. RC → F1. Stable → F2.5. Never delete or retag |
| I pushed the tag but no workflow started | Expected: tags do not start it. Build, then create the Release (phase 4 or 11) |
| I created the Release but no workflow started | Check whether it was saved as a draft. Drafts do not start the workflow. Do not upload or re-upload assets |
| A test failed but passes when I re-run | The RC is still abandoned (F1). You may investigate with the retry, but the same RC can never become VALIDATED. Fix the cause, tag the next `rc.N` |
| CI failed on a stable and the log says "network error" | Not enough evidence by itself. Find proof the external service was down (F2.1). If proven: one re-run of the same workflow run (F2.3). If not proven: release defect (F2.2) |
| CI Stage 2 failed but the files look fine on my machine | The check failed: not waived. RC → F1. Stable → F2.2 |
| I need to change a non-core documentation file after stable `VERIFIED` | It may be committed under phase 14 if its path is allowlisted; one or more commits are permitted. Product, test, build, packaging or CI changes require a new RC/stable release cycle |
| Someone merged another change into `main` between the RC and my stable commit | The stable commit will not be the direct child of the RC commit. Stop; start a new RC cycle |
| The checksum of a published stable asset does not match | Failed mandatory check: F2.2 immediately (BROKEN, pre-release, warning). Never re-upload the asset |
| I forgot a step and already published | A skipped mandatory check cannot be assumed passed: run it now on the published files; if it cannot be completed or fails → F1 or F2.2 |
| The validation record has a typo | The stable workflow will reject it. Correct the record in the Pre-release description **only if** all checks really passed and the values match the facts; never to hide a failure |
| I can't tell whether a check passed | Golden rule 3: a result you cannot establish is a failure |
| Can I run the workflow by hand to test? | Only as a diagnostic: it must not create or edit a release or touch assets. A manual run on `main` does not validate a release tag |
