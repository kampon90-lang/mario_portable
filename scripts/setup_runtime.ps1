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

    Write-Host "=== [4/6] Pruning unnecessary stdlib and cache files ==="
    $PruneScript = Join-Path $WorkDir "prune_runtime.py"
    $PrunePyCode = @'
import os
import pathlib
import shutil
import sys

python_dir = pathlib.Path(sys.argv[1])
lib_dir = python_dir / "Lib"

for folder in ("test", "tests", "tkinter", "idlelib", "turtledemo", "ensurepip"):
    target = lib_dir / folder
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)

for root, dirs, files in os.walk(python_dir, topdown=True):
    root_path = pathlib.Path(root)
    for d in list(dirs):
        if d == "__pycache__":
            shutil.rmtree(root_path / d, ignore_errors=True)
            dirs.remove(d)
    for f in files:
        if f.endswith((".pyc", ".pyo", ".pdb")):
            try:
                (root_path / f).unlink()
            except OSError:
                pass
'@
    [System.IO.File]::WriteAllText($PruneScript, $PrunePyCode, [System.Text.UTF8Encoding]::new($false))
    & "$PythonBin" -I -B -X utf8 "$PruneScript" "$PythonDir"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to prune runtime files"
    }

    Write-Host "=== [5/6] Verifying Marimo + DuckDB + Polars + Node.js + Pyrefly LSP + Ruff + etl_helpers ==="
    $OldPath = $env:PATH
    try {
        $env:PATH = "$(Join-Path $PythonDir 'Scripts');$(Join-Path $SitePackages 'nodejs_wheel');$PythonDir;$env:SystemRoot\System32"
        & "$PythonBin" -I -B -X utf8 -c "import shutil, subprocess, marimo, duckdb, polars as pl, pyarrow, geopandas, jedi, etl_helpers; node = shutil.which('node'); pf = shutil.which('pyrefly'); ruff = shutil.which('ruff'); assert node, 'node binary missing on PATH'; assert pf, 'pyrefly binary missing on PATH'; assert ruff, 'ruff binary missing on PATH'; nv = subprocess.check_output([node, '--version'], text=True).strip(); pfv = subprocess.check_output([pf, '--version'], text=True).strip(); rv = subprocess.check_output([ruff, '--version'], text=True).strip(); c = etl_helpers.cols(pl.DataFrame({'a': [1]})); assert 'a' in dir(c); print('Verified Marimo:', marimo.__version__, '| Polars:', pl.__version__, '| DuckDB:', duckdb.__version__, '| Node:', nv, '|', pfv, '|', rv)"
        if ($LASTEXITCODE -ne 0) {
            throw "Runtime verification failed"
        }
    }
    finally {
        $env:PATH = $OldPath
    }

    Write-Host "=== [6/6] Compressing runtime to assets/runtime.tar.zst ==="
    $PackScript = Join-Path $WorkDir "pack_runtime.py"
    $PackPyCode = @'
import hashlib
import pathlib
import sys
import tarfile

sys.path.insert(0, sys.argv[4])
import zstandard as zstd

python_dir = pathlib.Path(sys.argv[1])
out_zst = pathlib.Path(sys.argv[2])
out_hash = pathlib.Path(sys.argv[3])

cctx = zstd.ZstdCompressor(level=10, threads=-1)
with open(out_zst, "wb") as raw_fh:
    with cctx.stream_writer(raw_fh) as zst_writer:
        with tarfile.open(mode="w|", fileobj=zst_writer) as tar:
            tar.add(python_dir, arcname="python")

h = hashlib.sha256()
with open(out_zst, "rb") as fh:
    while True:
        chunk = fh.read(1024 * 1024)
        if not chunk:
            break
        h.update(chunk)
digest = h.hexdigest()
out_hash.write_text(digest, encoding="ascii")
size_mb = out_zst.stat().st_size / (1024 * 1024)
print(f"Created {out_zst} ({size_mb:.1f} MB, SHA-256: {digest[:16]}...)")
'@
    [System.IO.File]::WriteAllText($PackScript, $PackPyCode, [System.Text.UTF8Encoding]::new($false))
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
