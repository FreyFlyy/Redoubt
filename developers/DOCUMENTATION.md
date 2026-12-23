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

Procedure P6: verifies that a release tag is annotated, exists on the remote `origin`, and points to the intended commit.

### Usage

```bash
./developers/p6_verify_tag.sh TAG [EXPECTED_COMMIT]
```

- `TAG`: tag name, e.g. `v2.3.2-rc.7` or `v2.3.2`.
- `EXPECTED_COMMIT`: full expected commit SHA. Defaults to `git rev-parse HEAD`.

### What it checks

1. `refs/tags/TAG` exists locally and is an annotated tag (`git cat-file -t` returns `tag`);
2. `origin` has the tag (both the tag object and the peeled commit);
3. the remote peeled commit equals the local peeled commit;
4. the peeled commit equals `EXPECTED_COMMIT` (or `HEAD` by default).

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

## `promote_rc_to_stable.sh`

Promotes a prepared stable version to a stable release by committing the prepared changes, pushing `main`, and creating/pushing the annotated stable tag. Pushing the tag triggers the release workflow that builds and publishes the stable assets.

### Usage

```bash
./developers/promote_rc_to_stable.sh
./developers/promote_rc_to_stable.sh v2.3.2
./developers/promote_rc_to_stable.sh v2.3.2-rc.7
```

- No argument: the target version is read from `pyproject.toml`.
- `vX.Y.Z`: requires the project version to be exactly `X.Y.Z`.
- `vX.Y.Z-rc.N`: promotes to `X.Y.Z` and records `Validated-RC: vX.Y.Z-rc.N` in the annotated tag message.

### Expected state before running

The working tree must already contain the stable preparation changes:

- `redoubt/__init__.py` and `pyproject.toml` both declare `X.Y.Z` (no `-rc.N` suffix);
- `RELEASE_NOTES.md` is final for `vX.Y.Z` and its first level-1 heading is exactly:
  ```md
  # Redoubt vX.Y.Z
  ```
- there are pending changes to commit;
- the current branch is `main`;
- the tag `vX.Y.Z` does not exist locally or on `origin`.

### What it does

1. validates the requested version/tag and ensures the target is `X.Y.Z` without `-rc.N`;
2. runs `developers/verify_versions.sh X.Y.Z`;
3. checks the `RELEASE_NOTES.md` heading;
4. checks branch and tag availability;
5. stages all pending changes with `git add .` and verifies staged versions/notes;
6. commits with message:
   ```text
   Prepare vX.Y.Z
   ```
7. pushes `main`:
   ```bash
   git push origin main
   ```
8. creates an annotated tag and pushes it:
   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```
   If `vX.Y.Z-rc.N` was passed, the message is:
   ```text
   Release vX.Y.Z (Validated-RC: vX.Y.Z-rc.N)
   ```
9. verifies the pushed tag with `developers/p6_verify_tag.sh`.

### Example

```bash
# After updating the version files to 2.3.2 and finalizing RELEASE_NOTES.md:
./developers/promote_rc_to_stable.sh v2.3.2-rc.7
```

The script refuses to run if the changes are not present, if versions differ or contain `-rc`, if the release notes heading is wrong, if the working branch is not `main`, or if the stable tag already exists.
