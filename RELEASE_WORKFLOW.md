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

1. **A pushed tag is permanent.** After `git push` of a release tag you can never delete it, move it, overwrite it, or reuse its version. (Before pushing, a *local* tag may still be deleted.)
2. **A failed check is never waived.** Not "it's flaky", not "it passed on retry". The failed release is abandoned and fixed in a *new* version.
3. **If you cannot establish a result, it counts as a failure.** Missing log, unreadable report, unverifiable checksum: stop and treat it as failed.
4. **Never change anything already published.** No replacing assets, no moving tags, no silent edits. Corrections always use a new version number.
5. **Verify the published files, not your local build.** What users download is what must be checked.

### 0.3. The whole process on one page

```
PART A — RELEASE CANDIDATE (RC).  Repeat with rc.1, rc.2, ... until one is VALIDATED
  1 Prepare  →  2 Tag RC  →  3 CI: tests  →  4 CI: build + checks  →  5 CI: Pre-release
              →  6 YOU verify published files  →  7 YOU write VALIDATED record + freeze
        any failure at 3–7  →  F1 abandon this RC, fix on main, go back to 1 with rc.(N+1)

PART B — STABLE.  Only from a VALIDATED RC
  8 Stable commit  →  9 Tag stable  →  10 CI: tests + build + DRAFT release
              →  11 YOU inspect draft  →  12 YOU publish  →  13 YOU verify published files
              →  VERIFIED
        any failure  →  F2 (BROKEN, or infrastructure retry)  →  new version, back to 1
```

Why two parts: the RC is the rehearsal. It proves a commit can be built, published and verified. The stable release is the same code with only the version number changed, so what you ship is what you validated.

### 0.4. Glossary

| Term | Plain meaning |
|---|---|
| **Tag** | A permanent label on one commit, e.g. `v2.3.0`. Releases are built from tags |
| **Annotated tag** | A tag that is a full Git object (has author, date, message). Created with `git tag -a`. A *lightweight* tag (no `-a`) is not allowed |
| **Tag object vs peeled commit** | For an annotated tag, Git has two hashes: the tag object itself, and the commit it points to (the *peeled* commit, written `refs/tags/NAME^{}`). You compare the peeled commit with the commit you intended |
| **RC (release candidate)** | `vX.Y.Z-rc.N`. A rehearsal build of version X.Y.Z. Never shipped as stable |
| **Stable** | `vX.Y.Z`. The real release |
| **Consumed version** | A stable version whose tag was ever pushed. Even if everything failed, that number can never be used again |
| **Workflow / CI** | The automated GitHub Actions pipeline that tests, builds and publishes when a tag is pushed |
| **Pre-release** | A GitHub Release flagged "pre-release". Used for candidates |
| **Draft release** | A GitHub Release visible only to maintainers, not yet public. Used for stable before publication |
| **Published** | Visible to users on GitHub Releases |
| **Asset** | A file attached to a GitHub Release (AppImage, ZIP, `SHA256SUMS`) |
| **SHA-256 checksum** | A fingerprint of a file. If one byte changes, the fingerprint changes |
| **`SHA256SUMS`** | A text file listing one SHA-256 per distributable binary asset. It never lists itself |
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

### 0.5. Placeholders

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
- [ ] GitHub CLI `gh`, logged in (`gh auth status`). Used only for **read-only** inspection and downloads.
- [ ] Python 3.12 and the project's dev dependencies, to run tests locally.
- [ ] A Linux machine with **glibc 2.35** (Ubuntu 22.04 is exactly that; a VM or container is fine). Check: `ldd --version | head -1` → ends in `2.35`.
- [ ] A **Windows 10 22H2** x86_64 machine or VM with PowerShell.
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
- [ ] **Where failure records are kept**: choose one place (suggested: the GitHub Release description if a release exists, otherwise a dedicated GitHub issue per tag) and always use it.

### 1.3. Failure record template (used in F1 and F2)

```text
Tag / commit:
Job or procedure that failed:
Workflow run id:
Result (what was observed):
Cause (if known):
Resolution (what was done, what new tag fixes it):
```

A later success never erases this record.

---

# PART A — RELEASE CANDIDATE

## Phase 1 — Prepare the RC  **[YOU]**

*Goal: a clean, reviewed, tested commit on `main`, with the RC version written in the two version files.*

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
  - Why: the workflow compares both files with the tag and fails if they differ.

- [ ] **1.3 Make sure the work is complete and reviewed.**
  - [ ] The candidate comes from `main`.
  - [ ] The intended implementation is finished.
  - [ ] You reviewed all source and configuration changes (`git diff`, `git log`). Never release an unreviewed working tree.
  - [ ] Temporary files and debugging code are removed.
  - [ ] Unintended generated files and build artifacts are removed.
  - [ ] Dependency declarations are correct.
  - [ ] Build and packaging configuration is correct, and exact versions of build tools and dependencies are pinned in a committed lock or constraints file (or equivalent version-controlled build config) for both Linux and Windows.
  - Why: the CI builds from the repository only; anything missing there cannot be rebuilt.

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
  - [ ] No failure is waived because "it is flaky". If it fails in CI later, the RC is abandoned (F1); documentation does not change that.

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

- [ ] **2.1 Confirm the commit.** `git rev-parse HEAD` is the commit you reviewed in phase 1 and it is on remote `main`.
- [ ] **2.2 Create the annotated tag and push it.**
  ```bash
  git tag -a vX.Y.Z-rc.N -m "Release candidate vX.Y.Z-rc.N"
  git push origin vX.Y.Z-rc.N
  ```
  - Why `-a`: lightweight tags are not allowed.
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

## Phase 3 — CI Stage 1: validation gate  **[CI]**, you check

*Goal: prove the tagged commit is consistent and its tests pass, before any build.*

Pushing the tag starts the release workflow. Watch it: `gh run list --limit 10`, then `gh run view <workflow-run-id>` (read-only). Note the run id.

- [ ] The run is for **your exact tag and commit** (check the tag name and commit hash in the run header).
- [ ] The workflow validated, in this order:
  - [ ] The tag format is correct (`vA.B.C-rc.N`).
  - [ ] The tag and repository state are valid.
  - [ ] Both version declarations equal the tag version (it fails if they differ).
  - [ ] Required Python dependencies installed.
  - [ ] The environment was recorded: Python version, OS, architecture, dependency versions.
  - [ ] The complete test suite ran (same command as phase 1, nothing excluded).
  - [ ] The test result was inspected and the job fails if an acceptance criterion is not met (same criteria as step 1.5).
- [ ] You opened the test report in the run log and checked it yourself (exit code alone is not enough).
- If any mandatory job failed: Stage 2 will not start. Go to **F1**.

## Phase 4 — CI Stage 2: build, checks, traceability  **[CI]**, you check

*Goal: build both artifacts from the exact tagged commit and prove they are sane. Runs only if Stage 1 passed. It builds from the tag's commit, never from the branch head.*

- [ ] **Linux artifact** `Redoubt-X.Y.Z-rc.N-x86_64.AppImage`
  - [ ] Built on Ubuntu 22.04, glibc baseline 2.35, architecture x86_64.
  - [ ] Python is exactly **3.12.16** (not another 3.12 patch).
  - [ ] Exact versions of build tools and dependencies were established and recorded; the workflow fails if it cannot.
- [ ] **Windows artifact** `Redoubt-X.Y.Z-rc.N-windows-x86_64.zip`
  - [ ] Built on Windows 10 22H2, x86_64, PyInstaller `--onedir`.
  - [ ] Python is exactly **3.12.10**.
  - [ ] Exact versions of PyInstaller, other tools and dependencies were established and recorded; the workflow fails if it cannot.
  - [ ] The ZIP contains `redoubt/Redoubt.exe` and `redoubt/_internal/...` with all runtime dependencies.
- [ ] Candidate artifacts carry `-rc.N` in file names **and** embedded version metadata.
- [ ] **Automated artifact checks** all passed *before* publication:
  - [ ] File names and embedded project versions are correct.
  - [ ] Architecture is correct.
  - [ ] AppImage/ZIP structure is as expected.
  - [ ] Prohibited content is absent: `__pycache__/`, `*.pyc`, `.pytest_cache/`, temporary build files, local configuration files, development-only dependencies, unintended logs, debugging artifacts (unless the app explicitly needs them). The artifact holds only what is needed to run.
  - [ ] All required runtime files are present.
  - [ ] Linux: ELF architecture and required `GLIBC_*` versions checked on the executable and bundled native libraries.
  - [ ] Windows: executable format checked; `Redoubt.exe` is x86_64.
  - [ ] `SHA256SUMS` was generated from the final files: one entry per distributable binary asset, none for itself.
  - [ ] Every listed checksum was verified before publication.
- [ ] **Traceability** was recorded: tag, commit hash, workflow run id, build OS, build architecture, Python version, build-tool versions, dependency versions, artifact file names, artifact SHA-256. Where supported, the build container is pinned by immutable image digest; otherwise the exact runner/image identifier and toolchain versions are recorded. (A traceable build is not necessarily reproducible; never claim reproducibility without an independent rebuild.)
- If any mandatory job failed: no Pre-release is published. Go to **F1**.

## Phase 5 — CI publishes the candidate Pre-release  **[CI]**, you check

*Goal: the candidate files exist publicly as a Pre-release, created only by the workflow.*

- [ ] The Pre-release was created **by the workflow**, after every Stage 1 and Stage 2 job passed. (Never create it by hand.)
- [ ] It references the candidate tag; its title contains the candidate version; it is marked **pre-release** (not draft, not stable).
- [ ] Attached: the Linux AppImage, the Windows ZIP, `SHA256SUMS`. Candidate release notes are present.
- [ ] The assets come from the intended tag, commit and workflow run.
- [ ] No duplicate release exists for this tag; no asset was overwritten.
- [ ] Optional read-only look: `gh release view vX.Y.Z-rc.N`.

## Phase 6 — Verify the published candidate files  **[YOU]**

*Goal: prove that what users can download works. Local build output is not enough: use the published assets.*

- [ ] **6.1 Download** the Linux asset, the Windows asset and `SHA256SUMS` from the Pre-release into one empty folder (browser, or `gh release download vX.Y.Z-rc.N --dir ./dl`).
- [ ] **6.2 Run Procedure P1** (checksums). Must pass **before** you launch anything. -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z-rc.N-x86_64.AppImage Redoubt-X.Y.Z-rc.N-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **6.3 Run Procedure P2** (static checks on the AppImage) and **P3** (run it on glibc 2.35 and record the result). -> **Automation P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-rc.N-x86_64.AppImage [MAX_GLIBC]` (checks x86_64 arch, hygiene, and that the highest `GLIBC_*` symbol is ≤ `MAX_GLIBC`, default `2.35`; exits `0` if OK).
- [ ] **6.4 Run Procedure P4** (static checks on the Windows ZIP) and **P5** (run it on Windows).
- [ ] **6.5** Asset names and versions are right; the assets are the same ones the CI checked.
- [ ] **6.6** Any check failed or could not be completed → **F1**.

## Phase 7 — Declare VALIDATED and freeze  **[YOU]**

*Goal: officially record that this RC passed everything, and lock it.*

- [ ] **7.1 Confirm all conditions are true:**
  - [ ] Stage 1 passed.
  - [ ] Stage 2 passed.
  - [ ] The Pre-release contains all required assets.
  - [ ] Published checksums match the published `SHA256SUMS`.
  - [ ] You completed every check of phase 6 on Linux and Windows.
  - [ ] The workflow run belongs to the exact candidate tag and commit.
  - [ ] No unresolved mandatory failure.
  - Why: you may only write the record when all of this is true. Never write it early or "provisionally".

- [ ] **7.2 Collect the values** for the record:

  | Field | How to get it |
  |---|---|
  | `Candidate-Commit` | `git rev-parse 'vX.Y.Z-rc.N^{commit}'` (full 40-character hash) |
  | `Validation-Workflow-Run` | The run id from phase 3 |
  | `Linux-Artifact-SHA256` | `grep AppImage SHA256SUMS` (first column) |
  | `Windows-Artifact-SHA256` | `grep windows SHA256SUMS` (first column) |
  | `SHA256SUMS-SHA256` | `sha256sum SHA256SUMS` (first column) |
  | `Validated-At-UTC` | `date -u +%Y-%m-%dT%H:%M:%SZ` |

- [ ] **7.3 Add the record to the candidate Pre-release description** (GitHub web UI: Release → Edit → description; do not touch assets or the tag). Replace **every** placeholder with a real value:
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
  - [ ] The commit is the exact candidate commit; the run is the one that built and checked these assets.
  - [ ] The checksums equal those of the assets attached to the Pre-release.
  - [ ] Only maintainers can edit candidate release descriptions (repository permissions). If anyone changes the record later, it is invalid until you redo the checks and restore a correct one.

- [ ] **7.4 Freeze.** The candidate commit, tag and assets are now unchangeable. The only allowed changes before the stable tag are the three in phase 8. Nothing else may be merged to `main` in between that alters other files.

## F1 — RC failure  **[YOU]**

*Use when: a mandatory CI job failed; an artifact check failed; you found a defect; the version, configuration or an asset is wrong; a required result cannot be established; the published candidate failed verification; the tag points to the wrong commit.*

- [ ] The RC is **ABANDONED**. It is never promoted to stable.
- [ ] Record the failure (template 1.3): job or procedure, run id, tag, commit, result, cause if known.
- [ ] Leave the RC tag untouched. Leave published RC assets untouched (no replacing, no deleting).
- [ ] If it was published, document the failure in its release description and mark the Pre-release as abandoned with the reason.
- [ ] Investigate the original failure and document its resolution. Retrying is allowed **for investigation only**; a retry never turns a failed RC into VALIDATED, even when you suspect a timing, network or resource cause.
- [ ] Fix on `main`: implement, commit, push.
- [ ] Create a new RC with the next number (a new cycle if the intended `X.Y.Z` changed) and **restart at phase 1**.
- Example history: `v2.3.0-rc.1 ABANDONED — Stage 1 test failure` / `v2.3.0-rc.2 ABANDONED — published artifact verification failed` / `v2.3.0-rc.3 VALIDATED`.
- You do not need to complete stages that had not started when the failure occurred.

---

# PART B — STABLE RELEASE

*Starts only when an RC for the same `X.Y.Z` is VALIDATED and frozen.*

## Phase 8 — Prepare the stable commit  **[YOU]**

*Goal: one commit that changes only the version number and the release notes, so the stable code is byte-for-byte the validated code.*

- [ ] **8.1 Identify the validated candidate.**
  - [ ] Same `X.Y.Z` as the stable you are preparing.
  - [ ] Its state is `VALIDATED` (no other state is acceptable).
  - [ ] The validation record in its Pre-release matches the candidate tag, commit, workflow run and the checksums of the published assets.
  - [ ] The Pre-release exists, is a pre-release (not a draft), and its tag and assets are unchanged.
  - [ ] You choose this candidate **explicitly**. It is never picked automatically as "the highest rc".
- [ ] **8.2 Create one dedicated commit on `main`** (the stable tag must not point to the candidate commit, because the version files must change):
  - [ ] `__version__` in `redoubt/__init__.py`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `project.version` in `pyproject.toml`: `X.Y.Z-rc.N` → `X.Y.Z`.
  - [ ] `RELEASE_NOTES.md` is the final stable version, covering all changes since the **previous stable release** (not just since the RC).
  - [ ] No pre-release suffix remains in the version declarations.
  - [ ] **Nothing else changes**: no source, tests, dependencies, build or packaging configuration, CI/CD configuration, or other documentation.
  - If another change is needed: **stop**. Abandon the promotion and start a new candidate cycle.
- [ ] **8.3 Verify the diff** (replace the examples with real values):
  ```bash
  git merge-base --is-ancestor vX.Y.Z-rc.N <stable-commit>
  git diff --stat vX.Y.Z-rc.N <stable-commit>
  git diff vX.Y.Z-rc.N <stable-commit> -- . ':!RELEASE_NOTES.md'
  ```
  - Expect: the first command prints nothing and succeeds (stable commit descends from the candidate). `--stat` lists exactly `redoubt/__init__.py`, `pyproject.toml`, `RELEASE_NOTES.md`. The last command shows only the two version-line changes.
  - If not: stop, as above.
- [ ] **8.4 Publish the commit.** Working tree clean (`git status --short` empty); commit pushed to `main`; remote `main` contains it (`git ls-remote origin refs/heads/main`).
- [ ] **8.5 Run the full local test suite** (as in step 1.5). No unexpected failures, errors or `XPASS`.

## Phase 9 — Tag the stable release  **[YOU]**

- [ ] **9.1** `vX.Y.Z` has never been pushed before (`git ls-remote --tags origin 'vX.Y.Z'` prints nothing).
- [ ] **9.2 Create and push the annotated tag with the validated-RC trailer:**
  ```bash
  git tag -a vX.Y.Z -m "Release vX.Y.Z (Validated-RC: vX.Y.Z-rc.N)"
  git push origin vX.Y.Z
  ```
  - Why the trailer: the stable workflow reads it to find which RC you validated. It must name the candidate from step 8.1, never an abandoned or unverified one.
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
  - [ ] The diff stat is the same three files.
- [ ] **9.4 Verify remotely** (Procedure P6 applied to the stable tag): `git ls-remote origin refs/tags/vX.Y.Z 'refs/tags/vX.Y.Z^{}'` returns a tag-object hash and a peeled commit hash **equal** to the local ones. If either differs: **stop**.
- [ ] **9.5 From now on:** the tag is immutable; the identifier `X.Y.Z` is **consumed** forever; do not push any source change.

## Phase 10 — CI: stable verification, build, draft  **[CI]**, you check

*The stable workflow does everything again, independently. It never reuses or relabels candidate files.*

- [ ] The run belongs to your stable tag and commit (note the run id).
- [ ] Tag format valid; both version files equal `X.Y.Z`.
- [ ] **The workflow verified the associated candidate** (it fails if any item cannot be established; a green run or a published candidate alone proves nothing):
  - [ ] It read the `Validated-RC` trailer.
  - [ ] The candidate tag exists, is annotated, and has the same `X.Y.Z`.
  - [ ] The candidate has a successful release workflow run.
  - [ ] The candidate GitHub Pre-release exists, is a pre-release, not a draft.
  - [ ] It read the **current** validation record and checked every field (no cached result).
  - [ ] The recorded commit equals the peeled candidate tag commit.
  - [ ] The recorded workflow run belongs to the candidate tag and commit and succeeded.
  - [ ] It checked the candidate assets' checksums against the record and `SHA256SUMS`.
  - [ ] The stable commit descends from the candidate commit.
  - [ ] The diff contains only the three permitted files.
- [ ] The complete automated test suite passed.
- [ ] **Linux** `Redoubt-X.Y.Z-x86_64.AppImage` built from the stable tag's commit (Ubuntu 22.04, glibc 2.35, Python 3.12.16, x86_64, pinned tools). **No `-rc` in file names or embedded metadata.**
- [ ] **Windows** `Redoubt-X.Y.Z-windows-x86_64.zip` built from the stable tag's commit (Windows 10 22H2, Python 3.12.10, x86_64, `--onedir`, pinned tools; `redoubt/Redoubt.exe` + `_internal/`). No `-rc`.
- [ ] Structure and hygiene checks passed; all automated artifact checks of phase 4 passed (names and versions, architecture, structure, prohibited files, runtime files, ELF/`GLIBC_*`, Windows PE x86_64).
- [ ] `SHA256SUMS` generated and verified (every distributable binary, no self-entry).
- [ ] Traceability and environment recorded (as in phase 4).
- [ ] No mandatory job failed or was skipped unexpectedly.
- [ ] **A GitHub Release was created as a DRAFT**, only because every job passed:
  - [ ] It references the stable tag; its title contains `X.Y.Z`.
  - [ ] Attached: Linux AppImage, Windows ZIP, `SHA256SUMS`, final stable release notes.
  - [ ] It is **still a draft** (unpublished).
- If any mandatory job failed: **F2**. Do not publish anything.

## Phase 11 — Inspect the draft  **[YOU]**

*Goal: prove the draft is correct before anyone can see it.*

- [ ] **11.1 Inspect the draft on GitHub:**
  - [ ] Correct tag and target commit.
  - [ ] Title and version are correct; release notes are complete and final.
  - [ ] All expected assets are present with correct names and versions.
  - [ ] No candidate assets or unintended files.
  - [ ] Status is draft.
  - Optional read-only: `gh release view vX.Y.Z`.
- [ ] **11.2 Download the draft assets** into an empty folder.
- [ ] **11.3 Run P1** (checksums). **Write down the three checksums** (AppImage, ZIP, `SHA256SUMS`): you will compare them in phase 13. -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z.AppImage Redoubt-X.Y.Z-windows-x86_64.zip` (exits `0` if all checksums match).
- [ ] **11.4 Run P2 and P3** (Linux), **P4 and P5** (Windows) on the draft assets. P3 must use glibc 2.35 (or the oldest supported environment with equal or older glibc); record the distribution and glibc version.
  - [ ] **Automation for P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-x86_64.AppImage` (checks x86_64 arch, hygiene, and glibc ceiling ≤ 2.35; exits `0` if OK). 
- [ ] **11.5 Build integrity:**
  - [ ] File names carry the stable version; embedded metadata is correct (the About screen shows `X.Y.Z`).
  - [ ] No unexpected files or directories.
  - [ ] Outputs correspond to the stable tag and workflow run.
- [ ] Any check failed → **F2**. Do not publish.

## Phase 12 — Publish  **[YOU]**

- [ ] **12.1 Final gate. All must be true:**
  - [ ] Every mandatory stable workflow job passed.
  - [ ] Pre-publication artifact checks (phase 11) passed.
  - [ ] The draft passed inspection and checksum verification.
  - [ ] No source change happened after the stable tag was created.
  - [ ] No unresolved mandatory failure.
- [ ] **12.2 Publish the draft** in the GitHub web UI (Release → Edit → *Publish release*). Do not change tag, assets or title. Make sure it is **not** marked as a pre-release.
  - Why only now: once public, users can download it; nothing is allowed to reach them before every check passed.

## Phase 13 — Verify the published stable release  **[YOU]**

*The final proof. The draft and the published release should be identical, but only a check proves it.*

- [ ] **13.1** The release is visible to users; required assets and release notes are present.
- [ ] **13.2** Download the **published** AppImage, ZIP and `SHA256SUMS` into a fresh empty folder.
- [ ] **13.3 Run P1.** Also confirm the three checksums equal those you wrote down in step 11.3 (no asset replaced or modified) -> **Automation:** `./developers/p1_checksums.sh SHA256SUMS Redoubt-X.Y.Z.AppImage Redoubt-X.Y.Z-windows-x86_64.zip` (exits `0` if all checksums match and equal those from phase 11).
- [ ] **13.4** Asset names and versions are correct; the assets correspond to the verified draft assets.
- [ ] **13.5 Run P2, P3, P4, P5** again on the published files. (Identical checksums do not replace this: pre-publication checks never substitute post-publication checks.)
  - [ ] **Automation for P2:** `./developers/p2_appimage.sh Redoubt-X.Y.Z-x86_64.AppImage` (checks x86_64 arch, hygiene, and glibc ceiling ≤ 2.35; exits `0` if OK).
- [ ] **13.6 Verdict.**
  - [ ] **All passed → record `VERIFIED`**, only if every condition holds: stable tag valid and immutable; stable workflow passed; the release was a draft before publication; the draft passed inspection; you published it; the release is visible with its assets and notes; you downloaded the exact published assets; checksums match `SHA256SUMS`; post-publication checks passed; no unresolved mandatory failure.
  - Never call it VERIFIED before this step is completed.
  - [ ] **Even one mandatory check failed → F2 immediately.**

## F2 — Stable failure  **[YOU]**

*Use when: any mandatory stable workflow job failed, a pre-publication check failed, publication partially failed, or any post-publication check failed.*

### F2.1. Decide what kind of failure it is

Use evidence, not impressions. A log containing only the words `timeout`, `network` or `runner` is **not** evidence. Record: failed job, run id, relevant logs, why you classified it this way.

| Kind | Definition |
|---|---|
| **Infrastructure failure** | The job could not run or finish because an external service, runner, network or package registry was unavailable, **independently** of the source, tests, configuration or artifact |
| **Release defect** | A test, validation, build, packaging, checksum, compatibility, runtime or other mandatory check failed because of the source, configuration, build process or artifact |

A failed test, or a failed source/config/build/packaging/checksum/compatibility/artifact check, is **never** an infrastructure failure. When unsure, you have no evidence for infrastructure: treat it as a release defect.

### F2.2. If it is a release defect (or a failed verification)

- [ ] Classify the stable tag as **BROKEN**. Record the failure (template 1.3).
- [ ] **Before publication:** the workflow does not publish; an existing draft **stays unpublished**; tag and attached assets stay unchanged.
- [ ] **After publication:** immediately:
  - [ ] Mark the release **BROKEN**.
  - [ ] Change it to a **pre-release**.
  - [ ] Add a clear warning to the description naming the affected artifact and the observed failure.
  - [ ] Leave the tag and published assets unchanged. Never replace or silently edit an asset.
  - [ ] Do **not** retry the check to avoid or reverse the verdict. Later investigation may explain the cause but can never silently restore VERIFIED.
  - [ ] It is not presented as a successful stable release.
- [ ] The version `X.Y.Z` stays consumed. The fix uses a **new version identifier** and a **new RC cycle**: restart at phase 1.

### F2.3. If it is a confirmed infrastructure failure, before stable publication only

- [ ] You may do **one** immediate retry (new run) on the same immutable stable tag.
- [ ] If the same infrastructure failure persists: stop retrying, wait until the service or runner is available, then start one new run on the same tag.
- [ ] The tag and version stay unchanged and consumed. A retry never skips or weakens a mandatory check.
- [ ] If the retry exposes a real failure, go to F2.2.

### F2.4. If publication itself failed after a release or assets were created

- [ ] Identify the release object and every asset already uploaded.
- [ ] Already published → mark BROKEN and change to pre-release.
- [ ] Still a draft → keep it unpublished. An incomplete set of assets is never published.
- [ ] If the release is visible to users, add a warning naming the publication failure and listing the assets that exist.
- [ ] Tag and uploaded assets stay unchanged; the failure is recorded.
- [ ] It is not described as complete or VERIFIED. A corrected release = new version + new RC cycle.

### F2.5. If the stable workflow failed before creating any release

- [ ] Confirmed code/config/build defect → tag is BROKEN; no release is published for it (F2.2).
- [ ] Confirmed infrastructure failure → F2.3.

---

# PROCEDURES (referenced above)

These are defined once so the phases do not repeat them. The commands are suggested tools; any equivalent method that gives the same evidence is acceptable. Run each on the **exact files downloaded from the release** (draft or published), in an empty working folder.

**Automation:** repeatable checks are also available as scripts in `developers/` (alternative to manual commands, same logic, exits `0` if all OK): `verify_versions.sh` (phase 1.2), `p6_verify_tag.sh` (P6), `p1_checksums.sh` (P1), `p2_appimage.sh` (P2).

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
- [ ] Where the process requires it (phase 7, stable workflow), the `SHA256SUMS` file itself is checked against the checksum in the record/build log (`sha256sum SHA256SUMS`). A manifest cannot contain its own checksum.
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
- [ ] Run the smoke test from section 1.2 (S1–S7) with the downloaded AppImage.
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

---

# WORKED EXAMPLE

Releasing `2.3.0`:

1. `rc.1`: phases 1–2 done. CI Stage 1: one test fails → **F1**. `v2.3.0-rc.1` = ABANDONED. Tag stays forever. You fix it on `main`.
2. `rc.2`: set both files to `2.3.0-rc.2`, tag `v2.3.0-rc.2`. CI passes, the Pre-release appears. In phase 6 the AppImage needs `GLIBC_2.36` → **F1**. `rc.2` = ABANDONED. Fix the build configuration.
3. `rc.3`: everything passes, phase 6 checks all pass. You write the validation record (phase 7). `rc.3` = VALIDATED, frozen.
4. Phase 8: one commit changes `2.3.0-rc.3` → `2.3.0` in the two files and finalizes `RELEASE_NOTES.md`; the diff shows exactly three files.
5. Phase 9: `git tag -a v2.3.0 -m "Release v2.3.0 (Validated-RC: v2.3.0-rc.3)"`, push, verify.
6. Phase 10: CI verifies `rc.3`'s record, rebuilds, creates a **draft**.
7. Phases 11–12: you inspect and test the draft, then publish it.
8. Phase 13: you download the published files, checksums match, smoke tests pass → `VERIFIED`.

---

# "WHAT IF…?" — QUICK ANSWERS

| Situation | What to do |
|---|---|
| I typed the wrong tag name **before** pushing | `git tag -d <tag>` and recreate |
| I pushed an RC tag on the wrong commit | Tag is permanent. Record it, abandon that RC (F1), create the next `rc.N` on the right commit |
| I pushed the stable tag with a wrong commit or wrong `Validated-RC` | Tag is permanent and `X.Y.Z` is consumed. Treat it as a confirmed configuration defect → BROKEN (F2.2); fix under a **new** version with a new RC cycle |
| A test failed but passes when I re-run | The RC is still abandoned (F1). You may investigate with the retry, but the same RC can never become VALIDATED. Fix the cause, tag the next `rc.N` |
| CI failed on a stable tag and the log says "network error" | Not enough evidence by itself. Find proof the external service was down (F2.1). If proven: one retry (F2.3). If not proven: release defect (F2.2) |
| I need to change one more file after the RC was validated | Not allowed in the stable commit. Abandon the promotion and start a new RC cycle (new `rc.N`, or new `X.Y.Z` if the version changes) |
| Someone merged another change into `main` between the RC and my stable commit | The stable diff will contain more than three files. Stop; start a new RC cycle |
| The checksum of a published stable asset does not match | Failed mandatory check: F2.2 immediately (BROKEN, pre-release, warning). Never re-upload the asset |
| I forgot a step and already published | A skipped mandatory check cannot be assumed passed: run it now on the published files; if it cannot be completed or fails → F2.2 |
| The validation record has a typo | The stable workflow will reject it. Correct the record in the Pre-release description **only if** all checks really passed and the values match the facts; never to hide a failure |
| I can't tell whether a check passed | Golden rule 3: a result you cannot establish is a failure |
| Can I run the workflow by hand to test? | Only as a diagnostic: it must not create, edit or publish a release or touch assets. A manual run on `main` does not validate a release tag |
