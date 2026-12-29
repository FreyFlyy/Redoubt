# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# Build Redoubt for Windows with PyInstaller --onedir and package it as
# Redoubt-<version>-windows-x86_64.zip containing:
#   redoubt/Redoubt.exe
#   redoubt/_internal/...
#
# The project version is read from pyproject.toml (single source of truth).
# Dependency versions and hashes are pinned by packaging/constraints-windows.txt.
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

$Requirements = Join-Path $Root "packaging\constraints-windows.txt"
if (-not (Test-Path $Requirements -PathType Leaf)) {
    throw "Requirements file not found: $Requirements"
}

$Version = (& python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) {
    throw "Could not read the project version from pyproject.toml"
}
Write-Host "Building Redoubt $Version (Windows x86_64)"

$Venv = Join-Path $Root ".build-venv-win"
if (Test-Path $Venv) {
    Remove-Item $Venv -Recurse -Force
}
& python -m venv $Venv
if ($LASTEXITCODE -ne 0) { throw "Failed to create the build virtualenv" }

$Py = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $Py -PathType Leaf)) {
    throw "Python not found in build virtualenv: $Py"
}

& $Py -m pip install --require-hashes -r $Requirements
if ($LASTEXITCODE -ne 0) { throw "Failed to install pinned build dependencies" }

# Install the project itself after the hashed dependencies. Build dependencies
# (setuptools, wheel) and runtime dependencies are already installed above.
& $Py -m pip install --no-deps --no-build-isolation .
if ($LASTEXITCODE -ne 0) { throw "Failed to install the project" }

Write-Host "Installed dependency versions:"
& $Py -m pip freeze
if ($LASTEXITCODE -ne 0) { throw "pip freeze failed" }

Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue

# Reproducible builds: fixed timestamps and hash ordering
if (-not $env:SOURCE_DATE_EPOCH) {
    $env:SOURCE_DATE_EPOCH = (& git log -1 --format=%ct)
    if ($LASTEXITCODE -ne 0) { throw "Could not read the commit timestamp" }
}
$env:PYTHONHASHSEED = "0"

& $Py -m PyInstaller --clean --noconfirm `
    --name Redoubt `
    --console `
    --onedir `
    --collect-all sqlcipher3 `
    --collect-all textual `
    launcher.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$DistDir = Join-Path $Root "dist\Redoubt"
$Exe = Join-Path $DistDir "Redoubt.exe"
$Internal = Join-Path $DistDir "_internal"
if (-not (Test-Path $Exe -PathType Leaf)) {
    throw "Redoubt.exe not found in PyInstaller output: $Exe"
}
if (-not (Test-Path $Internal -PathType Container)) {
    throw "_internal directory not found in PyInstaller output: $Internal"
}

# Hygiene: remove generated caches before packaging and refuse if anything remains.
# Files first, then directories: removing a .pyc after its __pycache__ directory
# is already gone would throw under $ErrorActionPreference = "Stop".
$Prohibited = Get-ChildItem -Path $DistDir -Recurse -Force | Where-Object {
    $_.Name -in @("__pycache__", ".pytest_cache") -or
    ((-not $_.PSIsContainer) -and $_.Extension -in @(".pyc", ".pyo"))
} | Sort-Object { $_.PSIsContainer }
foreach ($Item in $Prohibited) {
    if (Test-Path -LiteralPath $Item.FullName) {
        Remove-Item -LiteralPath $Item.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }
}
$Remaining = Get-ChildItem -Path $DistDir -Recurse -Force | Where-Object {
    $_.Name -in @("__pycache__", ".pytest_cache") -or
    ((-not $_.PSIsContainer) -and $_.Extension -in @(".pyc", ".pyo"))
}
if ($Remaining) {
    $Remaining | ForEach-Object { Write-Error "Prohibited content remains: $($_.FullName)" }
    throw "Build output contains prohibited cache files"
}

$Zip = Join-Path $Root "Redoubt-$Version-windows-x86_64.zip"
Remove-Item $Zip -Force -ErrorAction SilentlyContinue

$ZipScript = @'
import os
import pathlib
import sys
import time
import zipfile

src = pathlib.Path("dist") / "Redoubt"
out = pathlib.Path(sys.argv[1])
date_time = time.gmtime(int(os.environ["SOURCE_DATE_EPOCH"]))[:6]

with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for path in sorted(src.rglob("*")):
        if path.is_file():
            rel = path.relative_to(src).as_posix()
            info = zipfile.ZipInfo("redoubt/" + rel, date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o100755 if path.suffix.lower() == ".exe" else 0o100644
            info.create_system = 3 # Unix: without it the mode bits are ignored (Windows default is 0)
            info.external_attr = mode << 16
            zf.writestr(info, path.read_bytes(), compresslevel=9)

with zipfile.ZipFile(out) as zf:
    names = zf.namelist()
    if "redoubt/Redoubt.exe" not in names:
        raise SystemExit("redoubt/Redoubt.exe missing from ZIP")
    if not any(name.startswith("redoubt/_internal/") for name in names):
        raise SystemExit("redoubt/_internal/ missing from ZIP")
    bad = [
        name for name in names
        if "__pycache__" in name or ".pytest_cache" in name
        or name.endswith((".pyc", ".pyo"))
    ]
    if bad:
        raise SystemExit("Prohibited content in ZIP: " + ", ".join(bad[:10]))

print(f"Created {out} ({out.stat().st_size} bytes, {len(names)} entries)")
'@

$ZipScript | & $Py - $Zip
if ($LASTEXITCODE -ne 0) { throw "Failed to create or validate the ZIP archive" }

Write-Host "Build completed: $Zip"
