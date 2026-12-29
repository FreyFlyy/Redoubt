# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

$ErrorActionPreference = "Stop"

# ============================================================
# Configuration
# ============================================================

$AppName = "Redoubt"
$Repo = "FreyFlyy/Redoubt"

$InstallDir = Join-Path $env:USERPROFILE ".redoubt"

$ExePath = Join-Path $InstallDir "Redoubt.exe"
$IconIco = Join-Path $InstallDir "redoubt.ico"

$FontFiles = @(
    "MesloLGS NF Regular.ttf",
    "MesloLGS NF Bold.ttf",
    "MesloLGS NF Italic.ttf",
    "MesloLGS NF Bold Italic.ttf"
)

$UserFonts = Join-Path $env:LOCALAPPDATA "Microsoft\Windows\Fonts"
$FontRegistry = "HKCU:\Software\Microsoft\Windows NT\CurrentVersion\Fonts"

# ============================================================
# Header
# ============================================================

Write-Host ""
Write-Host "======================================" -ForegroundColor Cyan
Write-Host "          REDOUBT INSTALLER           " -ForegroundColor Cyan
Write-Host "======================================" -ForegroundColor Cyan
Write-Host ""

# ============================================================
# 1. Download latest Windows release
# ============================================================

Write-Host "[1/5] Downloading latest Redoubt release..." -ForegroundColor Cyan

# Resolve the latest release tag via the /releases/latest redirect: no unauthenticated API call,
# so no API rate limit (same approach as packaging/install.sh).
$LatestUrl = "https://github.com/$Repo/releases/latest"
$Response = $null
try {
    $Request = [System.Net.HttpWebRequest]::Create($LatestUrl)
    $Request.AllowAutoRedirect = $false
    $Request.UserAgent = "Redoubt-Installer"
    try {
        $Response = $Request.GetResponse()
    }
    catch [System.Net.WebException] {
        $Response = $_.Exception.Response
    }
    if ($null -ne $Response) {
        $Location = $Response.Headers["Location"]
        if ($Location) {
            $Tag = ($Location -split '/')[-1]
        }
    }
}
finally {
    if ($null -ne $Response) {
        $Response.Close()
    }
}

if (-not $Tag) {
    throw "Could not determine the latest Redoubt release tag."
}
if ($Tag -notmatch '^v[0-9][0-9A-Za-z.+-]*$') {
    throw "Unexpected release tag: '$Tag'"
}

$Version = $Tag -replace '^v', ''
$ExpectedAssetName = "Redoubt-$Version-windows-x86_64.zip"
$ReleaseBaseUrl = "https://github.com/$Repo/releases/download/$Tag"
$ZipUrl = "$ReleaseBaseUrl/$ExpectedAssetName"
$SumsUrl = "$ReleaseBaseUrl/SHA256SUMS"
# Auxiliary files come from the SAME tag as the binary, never from the moving main branch
$RawBaseUrl = "https://raw.githubusercontent.com/$Repo/$Tag"
$IconUrl = "$RawBaseUrl/packaging/redoubt.ico"
$FontBaseUrl = "$RawBaseUrl/packaging/fonts"

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

$TempZip = Join-Path $env:TEMP "$([guid]::NewGuid()).zip"
$TempExtract = Join-Path $env:TEMP "$([guid]::NewGuid())"
$TempSums = Join-Path $env:TEMP "$([guid]::NewGuid()).SHA256SUMS"

try {
    Invoke-WebRequest `
        -Uri $ZipUrl `
        -OutFile $TempZip

    if ((Get-Item $TempZip).Length -eq 0) {
        throw "Downloaded archive is empty."
    }

    # Verify the ZIP against the release SHA256SUMS before extracting anything
    try {
        Invoke-WebRequest `
            -Uri $SumsUrl `
            -OutFile $TempSums
    }
    catch {
        throw "Failed to download SHA256SUMS for release $Tag : refusing to install an unverified archive."
    }

    if (-not (Test-Path -LiteralPath $TempSums) -or (Get-Item $TempSums).Length -eq 0) {
        throw "Release $Tag has no usable SHA256SUMS manifest: refusing to install an unverified archive."
    }

    $ExpectedHash = $null
    foreach ($Line in Get-Content -LiteralPath $TempSums) {
        if ($Line -match '^\s*([0-9A-Fa-f]{64})\s+\*?(.+?)\s*$') {
            $HashName = $Matches[2].Trim()
            if ($HashName.StartsWith("./")) {
                $HashName = $HashName.Substring(2)
            }
            if ($HashName -eq $ExpectedAssetName) {
                $ExpectedHash = $Matches[1].ToLowerInvariant()
                break
            }
        }
    }
    if (-not $ExpectedHash) {
        throw "SHA256SUMS has no entry for $ExpectedAssetName."
    }

    $ActualHash = (Get-FileHash -LiteralPath $TempZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ActualHash -ne $ExpectedHash) {
        throw "SHA-256 mismatch for $ExpectedAssetName (expected $ExpectedHash, got $ActualHash): download discarded."
    }
    Write-Host "SHA-256 verified: $ActualHash" -ForegroundColor Green

    Expand-Archive `
        -Path $TempZip `
        -DestinationPath $TempExtract `
        -Force

    $SourceDir = Join-Path $TempExtract "redoubt"

    if (-not (Test-Path (Join-Path $SourceDir "Redoubt.exe"))) {
        throw "Redoubt.exe not found inside archive."
    }

    if (-not (Test-Path (Join-Path $SourceDir "_internal"))) {
        throw "_internal directory not found inside archive."
    }

    # Replace previous installation only after validation.
    # Update application files without deleting user data.
    $AppFiles = @(
        "Redoubt.exe",
        "_internal"
    )

    # Stage the new files next to the installation, then swap them in: a mid-install
    # failure leaves the previous working installation in place (or restores it).
    $StagingDir = Join-Path $InstallDir ".redoubt-install-$([guid]::NewGuid())"
    $BackupDir = Join-Path $InstallDir ".redoubt-backup-$([guid]::NewGuid())"

    New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null
    try {
        Copy-Item `
            -Path (Join-Path $SourceDir "*") `
            -Destination $StagingDir `
            -Recurse -Force

        foreach ($File in $AppFiles) {
            if (-not (Test-Path -LiteralPath (Join-Path $StagingDir $File))) {
                throw "Staged installation is incomplete: $File"
            }
        }

        New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
        try {
            foreach ($File in $AppFiles) {
                $Destination = Join-Path $InstallDir $File
                if (Test-Path -LiteralPath $Destination) {
                    Move-Item -LiteralPath $Destination -Destination (Join-Path $BackupDir $File) -Force
                }
            }
            foreach ($File in $AppFiles) {
                Move-Item -LiteralPath (Join-Path $StagingDir $File) -Destination (Join-Path $InstallDir $File) -Force
            }
        }
        catch {
            # Roll back to the previous installation, if any
            foreach ($File in $AppFiles) {
                $Destination = Join-Path $InstallDir $File
                if (Test-Path -LiteralPath $Destination) {
                    Remove-Item -LiteralPath $Destination -Recurse -Force -ErrorAction SilentlyContinue
                }
                $Saved = Join-Path $BackupDir $File
                if (Test-Path -LiteralPath $Saved) {
                    Move-Item -LiteralPath $Saved -Destination $Destination -Force
                }
            }
            throw
        }
    }
    finally {
        if (Test-Path -LiteralPath $StagingDir) {
            Remove-Item -LiteralPath $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path -LiteralPath $BackupDir) {
            Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    Write-Host "Installed version: $Tag" -ForegroundColor Green
}
finally {
    foreach ($TempFile in @($TempZip, $TempSums)) {
        if (Test-Path -LiteralPath $TempFile) {
            Remove-Item -LiteralPath $TempFile -Force -ErrorAction SilentlyContinue
        }
    }

    if (Test-Path -LiteralPath $TempExtract) {
        Remove-Item -LiteralPath $TempExtract -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ============================================================
# 2. Download icon and install fonts
# ============================================================

Write-Host ""
Write-Host "[2/5] Installing application resources..." -ForegroundColor Cyan

# Download Redoubt icon

Write-Host "Downloading Redoubt icon..."

Invoke-WebRequest `
    -Uri $IconUrl `
    -OutFile $IconIco

if (-not (Test-Path $IconIco) -or (Get-Item $IconIco).Length -eq 0) {
    throw "Failed to download Redoubt icon."
}

Write-Host "Redoubt icon installed." -ForegroundColor Green

# Install MesloLGS Nerd Font

Write-Host "Installing MesloLGS Nerd Font..."

New-Item -ItemType Directory -Force -Path $UserFonts | Out-Null
New-Item -Path $FontRegistry -Force | Out-Null

foreach ($FontFile in $FontFiles) {
    $Destination = Join-Path $UserFonts $FontFile
    $EncodedName = [uri]::EscapeDataString($FontFile)
    $Url = "$FontBaseUrl/$EncodedName"

    try {
        Invoke-WebRequest `
            -Uri $Url `
            -OutFile $Destination

        if ((Get-Item $Destination).Length -eq 0) {
            throw "Downloaded font is empty."
        }

        $RegistryName = "$([System.IO.Path]::GetFileNameWithoutExtension($FontFile)) (TrueType)"

        New-ItemProperty `
            -Path $FontRegistry `
            -Name $RegistryName `
            -Value $Destination `
            -PropertyType String `
            -Force | Out-Null

        Write-Host "  Installed: $FontFile" -ForegroundColor Green
    }
    catch {
        Write-Warning "Could not install $FontFile : $_"
    }
}

# ============================================================
# 3. Check / install Windows Terminal
# ============================================================

Write-Host ""
Write-Host "[3/5] Checking Windows Terminal..." -ForegroundColor Cyan

$WT = Get-Command "wt.exe" -ErrorAction SilentlyContinue

if (-not $WT) {
    $Winget = Get-Command "winget.exe" -ErrorAction SilentlyContinue

    if ($Winget) {
        Write-Host "Installing Windows Terminal..."

        try {
            & $Winget.Source install `
                --id Microsoft.WindowsTerminal `
                --exact `
                --source winget `
                --silent `
                --accept-package-agreements `
                --accept-source-agreements

            $WT = Get-Command "wt.exe" -ErrorAction SilentlyContinue
        }
        catch {
            Write-Warning "Windows Terminal installation failed: $_"
        }
    }
    else {
        Write-Warning "winget is not installed."

        Write-Host "Opening Microsoft Store - App Installer..."

        Start-Process "ms-windows-store://pdp/?ProductId=9NBLGGH4NNS1"

        Write-Warning "Install App Installer to enable winget."
    }
}

if ($WT) {
    Write-Host "Windows Terminal available." -ForegroundColor Green
}
else {
    Write-Warning "Windows Terminal unavailable. Shortcuts will use PowerShell."
}

# ============================================================
# 4. Create shortcuts
# ============================================================

Write-Host ""
Write-Host "[4/5] Creating shortcuts..." -ForegroundColor Cyan

$WshShell = New-Object -ComObject WScript.Shell

$Desktop = [Environment]::GetFolderPath("Desktop")

$StartMenu = Join-Path $env:APPDATA `
    "Microsoft\Windows\Start Menu\Programs\Redoubt"

New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null

$ShortcutPaths = @(
    (Join-Path $Desktop "Redoubt.lnk"),
    (Join-Path $StartMenu "Redoubt.lnk")
)

foreach ($ShortcutPath in $ShortcutPaths) {
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)

    if ($WT) {
        $Shortcut.TargetPath = $WT.Source
        $Shortcut.Arguments = "-w new powershell.exe -NoLogo -NoExit -Command `"& '$ExePath'`""
    }
    else {
        $Shortcut.TargetPath = "powershell.exe"
        $Shortcut.Arguments = "-NoLogo -NoExit -Command `"& '$ExePath'`""
    }

    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.IconLocation = "$IconIco,0"
    $Shortcut.Description = "A peer-to-peer messaging app with end-to-end message encryption and hardened client runtime"

    $Shortcut.Save()

    Write-Host "  Created: $ShortcutPath" -ForegroundColor Green
}

# ============================================================
# 5. Finish
# ============================================================

Write-Host ""
Write-Host "[5/5] Installation complete!" -ForegroundColor Green

Write-Host ""
Write-Host "Installation directory:"
Write-Host "  $InstallDir"

Write-Host ""
Write-Host "Installed files:"
Write-Host "  Redoubt.exe"
Write-Host "  _internal/"
Write-Host "  redoubt.ico"

Write-Host ""
Write-Host "Shortcuts:"
Write-Host "  Desktop"
Write-Host "  Start Menu"

Write-Host ""
Write-Host "Restart Windows Terminal to load the installed font."

Write-Host ""
Write-Host "======================================" -ForegroundColor Green
Write-Host "       REDOUBT INSTALLED SUCCESSFULLY  " -ForegroundColor Green
Write-Host "======================================" -ForegroundColor Green
Write-Host ""
