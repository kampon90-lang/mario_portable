param(
    [switch]$ForceRuntime
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$WorkDir = Join-Path $RootDir ".runtime_build"
$AssetsDir = Join-Path $RootDir "assets"
$ReqFile = Join-Path $PSScriptRoot "requirements.txt"
$HelperFile = Join-Path $RootDir "helpers\etl_helpers.py"

if (-not (Test-Path -LiteralPath $ReqFile)) {
    throw "Missing $ReqFile - please create scripts/requirements.txt first"
}

New-Item -ItemType Directory -Force -Path $AssetsDir | Out-Null

$OutputZst = Join-Path $AssetsDir "runtime.tar.zst"
$OutputHash = Join-Path $AssetsDir "runtime.sha256"

if ((-not $ForceRuntime) -and (Test-Path -LiteralPath $OutputZst) -and (Test-Path -LiteralPath $OutputHash)) {
    Write-Host "=== Existing assets/runtime.tar.zst found! Skipping Python rebuild (pass -ForceRuntime to rebuild) ==="
    exit 0
}

Write-Host "=== [1/6] Checking OS and CPU Architecture ==="
$Arch = $env:PROCESSOR_ARCHITECTURE
if ($env:PROCESSOR_ARCHITEW6432) {
    $Arch = $env:PROCESSOR_ARCHITEW6432
}
if ($Arch -ne "AMD64") {
    throw "Unsupported architecture: $Arch (only x86_64 / AMD64 is supported on Windows)"
}
$Target = "x86_64-pc-windows-msvc"
Write-Host "Target Triple: $Target"

if (Test-Path -LiteralPath $WorkDir) {
    Remove-Item -LiteralPath $WorkDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null

Write-Host "=== [2/6] Fetching latest Python 3.12 (install_only) from GitHub ==="
$Headers = @{
    "Accept"     = "application/vnd.github+json"
    "User-Agent" = "marimo-portable-launcher-builder"
}
if ($env:GITHUB_TOKEN) {
    $Headers["Authorization"] = "Bearer $($env:GITHUB_TOKEN)"
}

$Release = Invoke-RestMethod -Uri "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest" -Headers $Headers
$Pattern = "^cpython-3\.12\.\d+\+\d+-$Target(?:-shared)?-install_only\.tar\.gz$"
$Asset = $null

for ($Page = 1; $Page -le 15; $Page++) {
    $AssetsUrl = "https://api.github.com/repos/astral-sh/python-build-standalone/releases/$($Release.id)/assets?per_page=100&page=$Page"
    $PageAssets = Invoke-RestMethod -Uri $AssetsUrl -Headers $Headers
    if (-not $PageAssets -or $PageAssets.Count -eq 0) {
        break
    }
    $Asset = $PageAssets | Where-Object { $_.name -match $Pattern } | Select-Object -First 1
    if ($Asset) {
        break
    }
}

if (-not $Asset) {
    throw "Could not find Python 3.12 ($Target) asset in release $($Release.tag_name)"
}

$ArchivePath = Join-Path $WorkDir "python-runtime.tar.gz"
Write-Host "Downloading: $($Asset.name)"
& curl.exe -fL --retry 3 -o "$ArchivePath" "$($Asset.browser_download_url)"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to download Python runtime archive"
}

Write-Host "Extracting Python runtime..."
& tar.exe -xzf "$ArchivePath" -C "$WorkDir"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to extract .tar.gz archive"
}
Remove-Item -LiteralPath $ArchivePath -Force

$PythonDir = Join-Path $WorkDir "python"
$PythonBin = Join-Path $PythonDir "python.exe"
$SitePackages = Join-Path $PythonDir "Lib\site-packages"

Write-Host "=== [3/6] Installing Marimo + Polars + DuckDB + GIS + ML (Isolated) ==="
$OldPythonPath = $env:PYTHONPATH
$OldPythonHome = $env:PYTHONHOME
$OldVenv = $env:VIRTUAL_ENV
try {
    Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
    Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONNOUSERSITE = "1"

    & "$PythonBin" -I -m pip install --no-cache-dir --disable-pip-version-check -r "$ReqFile"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install Python packages from $ReqFile"
    }

    # Install optional etl_helpers.py into site-packages (imported manually by user, never autoloaded)
    if (Test-Path -LiteralPath $HelperFile) {
        Copy-Item -LiteralPath $HelperFile -Destination (Join-Path $SitePackages "etl_helpers.py") -Force
        $VendorDir = Join-Path $SitePackages "_etl_vendor"
        New-Item -ItemType Directory -Force -Path $VendorDir | Out-Null
        $LeafletAssets = @(
            @{ name = "leaflet.js"; url = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js" },
            @{ name = "leaflet.css"; url = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" },
            @{ name = "leaflet-heat.js"; url = "https://cdn.jsdelivr.net/npm/leaflet.heat@0.2.0/dist/leaflet-heat.js" }
        )
        foreach ($item in $LeafletAssets) {
            & curl.exe -fsSL --retry 3 -o (Join-Path $VendorDir $item.name) $item.url
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "Could not bundle offline $($item.name); plot_map will fall back to online CDN"
            }
        }
    }

    $BuildToolsDir = Join-Path $WorkDir "build_tools"
    & "$PythonBin" -I -m pip install --no-cache-dir --disable-pip-version-check --target "$BuildToolsDir" zstandard
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install zstandard build helper"
    }

    # Patch Marimo backend & frontend for fast hybrid LSP + live kernel + Polars/Thai column completion
    $PatchCompletionScript = Join-Path $PSScriptRoot "patch_marimo_completion.py"
    & "$PythonBin" -I -B -X utf8 "$PatchCompletionScript" "$PythonDir"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to patch Marimo completion engine"
    }

    Write-Host "=== [4/6] Pruning unnecessary stdlib, tests, build artifacts, and caches (Round 2) ==="
    $PruneScript = Join-Path $PSScriptRoot "prune_runtime.py"
    & "$PythonBin" -I -B -X utf8 "$PruneScript" "$PythonDir"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to prune runtime files"
    }

    Write-Host "=== [5/6] Verifying full runtime (Marimo, Polars, DuckDB, GIS, ML, Node/Pyrefly, Ruff, uv, tests) ==="
    $OldPath = $env:PATH
    $OldPyNoBytecode = $env:PYTHONDONTWRITEBYTECODE
    try {
        $env:PATH = "$(Join-Path $SitePackages 'nodejs_wheel');$(Join-Path $PythonDir 'Scripts');$PythonDir;$env:SystemRoot\System32"
        $env:PYTHONDONTWRITEBYTECODE = "1"
        $VerifyScript = Join-Path $PSScriptRoot "verify_runtime.py"
        & "$PythonBin" -I -B -X utf8 "$VerifyScript" "$RootDir"
        if ($LASTEXITCODE -ne 0) {
            throw "Runtime verification failed"
        }
    }
    finally {
        $env:PATH = $OldPath
        if ($null -ne $OldPyNoBytecode) { $env:PYTHONDONTWRITEBYTECODE = $OldPyNoBytecode } else { Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue }
    }

    Write-Host "=== [6/6] Compressing runtime to assets/runtime.tar.zst (zstd level 19 + LDM) ==="
    $PackScript = Join-Path $PSScriptRoot "compress_runtime.py"
    & "$PythonBin" -I -B -X utf8 "$PackScript" "$PythonDir" "$OutputZst" "$OutputHash" "$BuildToolsDir"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to compress runtime.tar.zst"
    }
}
finally {
    if ($null -ne $OldPythonPath) { $env:PYTHONPATH = $OldPythonPath } else { Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue }
    if ($null -ne $OldPythonHome) { $env:PYTHONHOME = $OldPythonHome } else { Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue }
    if ($null -ne $OldVenv) { $env:VIRTUAL_ENV = $OldVenv } else { Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue }
}

Remove-Item -LiteralPath $WorkDir -Recurse -Force
Write-Host "=== Runtime ready! Next: cargo build --release && .\scripts\pack_binary.ps1 ==="
