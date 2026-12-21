<#
.SYNOPSIS
    One-command build script for marimo-portable-launcher (Windows x86_64).
.DESCRIPTION
    Runs Rust unit tests, prepares the Python runtime (if missing or -ForceRuntime),
    compiles the release binary, packs the single-file .exe, and runs an end-to-end
    smoke test on the packed binary.
.EXAMPLE
    .\build.ps1
    .\build.ps1 -ForceRuntime
    .\build.ps1 -ForceRuntime -ZstdLevel 10
    .\build.ps1 -SkipSmokeTest
#>
[CmdletBinding()]
param(
    [switch]$ForceRuntime,
    [switch]$SkipTests,
    [switch]$SkipSmokeTest,
    [ValidateRange(1, 22)]
    [int]$ZstdLevel = 19,
    [switch]$Help
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if ($Help) {
    Write-Host @"
Marimo Portable Launcher — Windows Build Script

วิธีใช้งาน:
  .\build.ps1                        Build ครบทุกขั้นตอน (ข้าม setup_runtime ถ้ามี assets/runtime.tar.zst อยู่แล้ว)
  .\build.ps1 -ForceRuntime          บังคับดาวน์โหลด/ติดตั้งและบีบอัด Python Runtime ใหม่ทั้งหมด
  .\build.ps1 -ZstdLevel 10          ปรับระดับบีบอัด zstd (1-22, ค่าเริ่มต้น 19; ใช้ 10 เพื่อให้บีบอัดเร็วขึ้นตอน dev)
  .\build.ps1 -SkipSmokeTest         ข้ามการแตกไฟล์ทดสอบตัว Single Binary ตอนท้าย (ยังรัน cargo test)
  .\build.ps1 -SkipTests             ข้ามทั้ง cargo test และ smoke test
  .\build.ps1 -Help                  แสดงคำแนะนำนี้
"@
    exit 0
}

$RootDir = $PSScriptRoot
Push-Location -LiteralPath $RootDir
$OldZstdLevel = $env:ZSTD_LEVEL

try {
    $TotalSw = [System.Diagnostics.Stopwatch]::StartNew()

    # 1) Check prerequisites
    if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
        throw "ไม่พบคำสั่ง 'cargo' — กรุณาติดตั้ง Rust toolchain (https://rustup.rs) ก่อนครับ"
    }

    # 2) Rust unit tests
    if (-not $SkipTests) {
        Write-Host "`n=== [1/5] Running Rust unit tests (cargo test) ===" -ForegroundColor Cyan
        & cargo test
        if ($LASTEXITCODE -ne 0) { throw "cargo test failed (exit $LASTEXITCODE)" }
    } else {
        Write-Host "`n=== [1/5] Skipping Rust unit tests (-SkipTests) ===" -ForegroundColor Yellow
    }

    # 3) Prepare Python runtime -> assets/runtime.tar.zst
    Write-Host "`n=== [2/5] Preparing Python + Marimo runtime ===" -ForegroundColor Cyan
    $env:ZSTD_LEVEL = "$ZstdLevel"
    $SetupScript = Join-Path $RootDir "scripts\setup_runtime.ps1"
    $SetupArgs = @("-ExecutionPolicy", "Bypass", "-File", $SetupScript)
    if ($ForceRuntime) {
        $SetupArgs += "-ForceRuntime"
    }
    & powershell @SetupArgs
    if ($LASTEXITCODE -ne 0) { throw "setup_runtime.ps1 failed (exit $LASTEXITCODE)" }

    # 4) Build Rust release binary
    Write-Host "`n=== [3/5] Building Rust release binary (cargo build --release) ===" -ForegroundColor Cyan
    & cargo build --release
    if ($LASTEXITCODE -ne 0) { throw "cargo build --release failed (exit $LASTEXITCODE)" }

    # 5) Pack single binary -> dist/marimo-portable-launcher.exe
    Write-Host "`n=== [4/5] Packing single binary (scripts/pack_binary.ps1) ===" -ForegroundColor Cyan
    $PackScript = Join-Path $RootDir "scripts\pack_binary.ps1"
    & powershell -ExecutionPolicy Bypass -File $PackScript
    if ($LASTEXITCODE -ne 0) { throw "pack_binary.ps1 failed (exit $LASTEXITCODE)" }

    $OutExe = Join-Path $RootDir "dist\marimo-portable-launcher.exe"
    if (-not (Test-Path -LiteralPath $OutExe)) {
        throw "Expected output binary not found: $OutExe"
    }

    # 6) End-to-end smoke test of packed single binary
    if (-not $SkipTests -and -not $SkipSmokeTest) {
        Write-Host "`n=== [5/5] Smoke-testing packed single binary ===" -ForegroundColor Cyan
        $SmokeCache = Join-Path $RootDir "target\build_smoke_cache"
        if (Test-Path -LiteralPath $SmokeCache) {
            Remove-Item -LiteralPath $SmokeCache -Recurse -Force
        }
        try {
            $VerifyScript = Join-Path $RootDir "scripts\verify_runtime.py"
            & $OutExe --cache-dir $SmokeCache python -B $VerifyScript $RootDir
            if ($LASTEXITCODE -ne 0) { throw "Packed binary verify_runtime.py failed (exit $LASTEXITCODE)" }

            & $OutExe --cache-dir $SmokeCache doctor
            if ($LASTEXITCODE -ne 0) { throw "Packed binary doctor failed (exit $LASTEXITCODE)" }

            & $OutExe --cache-dir $SmokeCache pip --version
            if ($LASTEXITCODE -ne 0) { throw "Packed binary pip --version failed (exit $LASTEXITCODE)" }

            & $OutExe --cache-dir $SmokeCache uv --version
            if ($LASTEXITCODE -ne 0) { throw "Packed binary uv --version failed (exit $LASTEXITCODE)" }
        }
        finally {
            & $OutExe --cache-dir $SmokeCache --uninstall | Out-Null
            if (Test-Path -LiteralPath $SmokeCache) {
                Remove-Item -LiteralPath $SmokeCache -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    } else {
        Write-Host "`n=== [5/5] Skipping packed binary smoke test ===" -ForegroundColor Yellow
    }

    $TotalSw.Stop()
    $SizeMB = [math]::Round((Get-Item -LiteralPath $OutExe).Length / 1MB, 2)
    $ExeHash = (Get-FileHash -LiteralPath $OutExe -Algorithm SHA256).Hash.ToLowerInvariant()

    Write-Host "`n======================================================" -ForegroundColor Green
    Write-Host "Build เสร็จสมบูรณ์! (ใช้เวลา $([math]::Round($TotalSw.Elapsed.TotalSeconds, 1)) วินาที)" -ForegroundColor Green
    Write-Host "Output : $OutExe"
    Write-Host "Size   : $SizeMB MB"
    Write-Host "SHA256 : $ExeHash"
    Write-Host "======================================================" -ForegroundColor Green
}
finally {
    if ($null -ne $OldZstdLevel) {
        $env:ZSTD_LEVEL = $OldZstdLevel
    } else {
        Remove-Item Env:ZSTD_LEVEL -ErrorAction SilentlyContinue
    }
    Pop-Location
}
