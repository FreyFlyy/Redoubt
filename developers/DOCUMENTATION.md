# Redoubt — Developer Release Scripts

Documentation for every script in `developers/`.

All scripts are intended to be run from the repository root, for example:

```bash
./developers/verify_versions.sh 2.3.2-rc.7
```

Common exit codes:

- `0`: all checks passed;
- `1`: a check failed or a required condition was not met;
- `2`: usage error or missing required tool.

---

## `verify_versions.sh`

Verifies that the two project version declarations are equal, and optionally that they equal an expected version.

### Usage

```bash
./developers/verify_versions.sh
./developers/verify_versions.sh 2.3.2-rc.7
./developers/verify_versions.sh 2.3.2
```

### What it checks

- reads `__version__` from `redoubt/__init__.py`;
- reads `[project].version` from `pyproject.toml`;
- checks that both values are identical;
- if `EXPECTED_VERSION` is passed, checks that the declared version equals it.

### Examples

```bash
# Only compare the two files
./developers/verify_versions.sh

# Compare the files and require version 2.3.2-rc.7
./developers/verify_versions.sh 2.3.2-rc.7
```

---

## `p6_verify_tag.sh`

Procedure P6: verifies that a release tag is annotated, SSH-signed with the release signing key, exists on the remote `origin`, and points to the intended commit.

### Usage

```bash
./developers/p6_verify_tag.sh TAG [EXPECTED_COMMIT]
```

- `TAG`: tag name, e.g. `v2.3.2-rc.7` or `v2.3.2`.
- `EXPECTED_COMMIT`: full expected commit SHA. Defaults to `git rev-parse HEAD`.
- `REDOUBT_P6_LOCAL_ONLY=1`: verify only the local annotated tag, signature and target commit (skip remote `origin` checks); used by `promote_rc_to_stable.sh` before pushing.

### What it checks

1. `refs/tags/TAG` exists locally and is an annotated tag (`git cat-file -t` returns `tag`);
2. the tag has a valid SSH signature verified against the release signing key pinned in the script (public copy: `docs/release-signing-key.pub`; principal `francesco.scolz@gmail.com`; override with `REDOUBT_SIGNING_KEY` / `REDOUBT_SIGNING_PRINCIPAL` for key rotation or tests);
3. `origin` has the tag (both the tag object and the peeled commit);
4. the remote peeled commit equals the local peeled commit;
5. the peeled commit equals `EXPECTED_COMMIT` (or `HEAD` by default).

### Example

```bash
./developers/p6_verify_tag.sh v2.3.2-rc.7 "$(git rev-parse HEAD)"
```

---

## `p1_checksums.sh`

Procedure P1: verifies SHA-256 checksums of release assets against a `SHA256SUMS` manifest.

### Usage

```bash
./developers/p1_checksums.sh [SUMS_FILE] [FILE ...]
```

- `SUMS_FILE`: checksum manifest, default `SHA256SUMS`;
- `FILE ...`: optional explicit list of assets to verify.

If explicit files are given:

- each file must exist;
- each file must have an entry in the manifest;
- only those entries are verified.

If no files are given, every entry listed in the manifest is verified.

### What it checks

- the manifest must not list itself;
- every requested file is present and covered by the manifest;
- SHA-256 hashes match the actual files.

### Examples

```bash
# Verify every entry in SHA256SUMS
./developers/p1_checksums.sh

# Verify only the two release assets
./developers/p1_checksums.sh SHA256SUMS \
  Redoubt-2.3.2-x86_64.AppImage \
  Redoubt-2.3.2-windows-x86_64.zip
```

---

## `p2_appimage.sh`

Procedure P2: static checks on a Linux AppImage.

### Usage

```bash
./developers/p2_appimage.sh APPIMAGE [MAX_GLIBC]
```

- `APPIMAGE`: path to the `.AppImage` file (relative or absolute);
- `MAX_GLIBC`: highest allowed `GLIBC_*` symbol version, default `2.35`.

### What it checks

1. the file exists and is executable;
2. `file` reports `x86-64` architecture;
3. the filename matches the pattern `Redoubt-*-x86_64.AppImage` (the script does not validate the version string itself);
4. `--appimage-extract` succeeds and the extracted tree contains:
   - `AppRun` (executable);
   - `usr/bin/Redoubt` (executable);
5. hygiene: no `__pycache__/`, `*.pyc`, `*.pyo`, `.pytest_cache`;
6. glibc ceiling: highest `GLIBC_*` symbol across all ELF files is `<= MAX_GLIBC`.

The script resolves a relative `APPIMAGE` path to an absolute path before changing into its temporary extraction directory.

### Example

```bash
./developers/p2_appimage.sh Redoubt-2.3.2-x86_64.AppImage 2.35
```

---

## `release_checks.sh`

Orchestrator for common bundles of read-only release verification steps.

### Usage

```bash
./developers/release_checks.sh preflight TAG
./developers/release_checks.sh postflight APPIMAGE [SUMS]
./developers/release_checks.sh full TAG APPIMAGE [SUMS]
```

### Commands

| Command | Steps executed |
|---|---|
| `preflight TAG` | `verify_versions.sh TAG` (accepts `vX.Y.Z` or `X.Y.Z`) + `p6_verify_tag.sh TAG` |
| `postflight APPIMAGE [SUMS]` | `p1_checksums.sh SUMS APPIMAGE` + `p2_appimage.sh APPIMAGE` |
| `full TAG APPIMAGE [SUMS]` | `preflight` + `postflight` |

### Examples

```bash
./developers/release_checks.sh preflight v2.3.2-rc.7
./developers/release_checks.sh postflight Redoubt-2.3.2-x86_64.AppImage
./developers/release_checks.sh full v2.3.2-rc.7 Redoubt-2.3.2-rc.7-x86_64.AppImage
```

---

## `PR_a_release.sh`

Commits the release files, pushes the `prepare/` branch and opens the release PR (candidate or stable) with the `release` label. It does not run tests, merge or tag.

### Usage

```bash
./developers/PR_a_release.sh 2.3.2-rc.7
./developers/PR_a_release.sh 2.3.2
```

### Expected state before running

- tests already passed;
- the current branch is `prepare/vX.Y.Z[-rc.N]` and is not behind `origin/main`;
- only `RELEASE_NOTES.md`, `pyproject.toml` and `redoubt/__init__.py` differ from `origin/main`, and all three are updated;
- the `RELEASE_NOTES.md` heading is `# Redoubt vX.Y.Z[-rc.N]`;
- the tag does not exist on `origin`; the `release` label exists;
- for a stable version, `origin/main` is at an RC tag of the same version.

If the files are already committed, the script continues only when the last commit is `Prepare vX.Y.Z[-rc.N]` (rerun after a failed push or PR creation).

---

## `promote_rc_to_stable.sh`

Tags the stable release after its PR has been merged with **Squash and merge**. It does not commit or push `main`. Pushing the tag triggers the release workflow.

### Usage

```bash
git switch main && git pull --ff-only origin main
./developers/promote_rc_to_stable.sh v2.3.2-rc.7
```

The argument is mandatory and names the `VALIDATED` candidate.

### What it checks

- the current branch is `main`, clean and equal to `origin/main`;
- `HEAD` is a single commit on top of the RC commit;
- only the three release files changed, with one changed line in each version file;
- both version declarations equal `X.Y.Z` and the notes heading is `# Redoubt vX.Y.Z`;
- the tag `vX.Y.Z` does not exist on `origin`.

It requires `gpg.format=ssh`, creates the SSH-signed annotated tag `vX.Y.Z` with message `Release vX.Y.Z (Validated-RC: vX.Y.Z-rc.N)` (`git tag -s`), verifies the local tag signature against the pinned key before pushing (removing the local tag and aborting on failure so no unsigned/wrongly signed tag is pushed), then pushes it and verifies signature, remote and commit with `p6_verify_tag.sh`.
