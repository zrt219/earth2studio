# SPDX-FileCopyrightText: Copyright (c) 2024-2026 NVIDIA CORPORATION & AFFILIATES.
# SPDX-FileCopyrightText: All rights reserved.
# SPDX-License-Identifier: Apache-2.0

<#
.SYNOPSIS
    Deploy Barometric Uncle (hacksgiving_agent) to a Fly.io Sprite.

.DESCRIPTION
    Creates or selects the target Sprite, pushes hacksgiving_agent/, installs
    dependencies, launches start_on_sprite.sh on 0.0.0.0:8080, and creates a
    Sprite checkpoint.

.EXAMPLE
    .\hacksgiving_agent\scripts\deploy_sprite.ps1
    .\hacksgiving_agent\scripts\deploy_sprite.ps1 -SpriteName barometric-uncle -MockMode
#>

[CmdletBinding()]
param(
    [string]$SpriteName = "barometric-uncle",
    [string]$Org = "",
    [string]$RemoteDir = "/home/sprite/app",
    [switch]$MockMode,
    [switch]$SkipCheckpoint,
    [switch]$MakePublic = $true
)

$ErrorActionPreference = "Stop"

function Resolve-SpriteCli {
    $cmd = Get-Command sprite.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $cmd = Get-Command sprite -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $fallback = Join-Path $env:LOCALAPPDATA "Programs\Sprite\sprite.exe"
    if (Test-Path $fallback) { return $fallback }
    throw "sprite.exe not found on PATH or at $fallback. Install the Sprite CLI first."
}

$SpriteCli = Resolve-SpriteCli
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PackageDir = Split-Path -Parent $ScriptDir

$OrgArgs = @()
if ($Org -ne "") {
    $OrgArgs = @("-o", $Org)
}

Write-Host "[deploy] Using Sprite CLI: $SpriteCli" -ForegroundColor Cyan
Write-Host "[deploy] Target Sprite: $SpriteName" -ForegroundColor Cyan

# Check if sprite exists; create if missing
$existing = & $SpriteCli @OrgArgs list 2>&1 | Out-String
if ($existing -notmatch "(?m)\b$([regex]::Escape($SpriteName))\b") {
    Write-Host "[deploy] Creating sprite '$SpriteName'..." -ForegroundColor Yellow
    & $SpriteCli @OrgArgs create $SpriteName
    if ($LASTEXITCODE -ne 0) { throw "Failed to create sprite '$SpriteName'." }
} else {
    Write-Host "[deploy] Sprite '$SpriteName' already exists." -ForegroundColor Green
}

Write-Host "[deploy] Activating sprite '$SpriteName'..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs use $SpriteName
if ($LASTEXITCODE -ne 0) { throw "Failed to activate sprite '$SpriteName'." }

Write-Host "[deploy] Creating remote directory $RemoteDir..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs exec -s $SpriteName --no-stdin -- bash -lc "mkdir -p $RemoteDir/hacksgiving_agent"

Write-Host "[deploy] Pushing hacksgiving_agent/ to $RemoteDir/hacksgiving_agent..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs file push -s $SpriteName -r -p "$PackageDir" "$RemoteDir/hacksgiving_agent"
if ($LASTEXITCODE -ne 0) { throw "Failed to push hacksgiving_agent/ to sprite." }

# Normalize any Windows backslash filenames into Unix directory paths, normalize CRLF, and install
$prepCmd = "python3 $RemoteDir/hacksgiving_agent/scripts/normalize_paths.py $RemoteDir 2>/dev/null || true; sed -i 's/\r$//' $RemoteDir/hacksgiving_agent/scripts/start_on_sprite.sh && chmod +x $RemoteDir/hacksgiving_agent/scripts/start_on_sprite.sh && (uv pip install --system -e $RemoteDir/hacksgiving_agent || python3 -m pip install --no-cache-dir -e $RemoteDir/hacksgiving_agent)"
Write-Host "[deploy] Normalizing scripts and installing Python dependencies on sprite..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs exec -s $SpriteName --no-stdin --dir $RemoteDir -- bash -lc $prepCmd
if ($LASTEXITCODE -ne 0) { throw "Failed to install dependencies on sprite." }

# Launch server in background on 0.0.0.0:8080
$envPrefix = "HOST=0.0.0.0 PORT=8080"
if ($MockMode) {
    $envPrefix = "$envPrefix BAROMETRIC_MOCK_MODE=true"
}
$launchCmd = "pkill -f 'hacksgiving_agent.server' || true; nohup env $envPrefix $RemoteDir/hacksgiving_agent/scripts/start_on_sprite.sh > /tmp/barometric-uncle.log 2>&1 < /dev/null &"
Write-Host "[deploy] Starting Barometric Uncle server on 0.0.0.0:8080..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs exec -s $SpriteName --no-stdin --dir $RemoteDir -- bash -lc $launchCmd
if ($LASTEXITCODE -ne 0) { throw "Failed to start Barometric Uncle on sprite." }

Start-Sleep -Seconds 2
$healthCmd = "curl -fsS http://127.0.0.1:8080/api/status | head -c 400"
Write-Host "[deploy] Checking /api/status health..." -ForegroundColor Cyan
& $SpriteCli @OrgArgs exec -s $SpriteName --no-stdin -- bash -lc $healthCmd

if (-not $SkipCheckpoint) {
    Write-Host "[deploy] Creating Sprite checkpoint..." -ForegroundColor Cyan
    & $SpriteCli @OrgArgs checkpoint create -s $SpriteName --comment "Barometric Uncle deployed for Hacksgiving 2026"
    if ($LASTEXITCODE -ne 0) { throw "Failed to create checkpoint." }
}

if ($MakePublic) {
    Write-Host "[deploy] Setting URL authentication to public..." -ForegroundColor Cyan
    & $SpriteCli @OrgArgs config update -s $SpriteName --url-auth public
}

Write-Host "[deploy] Sprite URL & info:" -ForegroundColor Green
& $SpriteCli @OrgArgs info -s $SpriteName
Write-Host "[deploy] Done! Barometric Uncle is running on :8080." -ForegroundColor Green
