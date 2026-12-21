#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

FORCE_RUNTIME=0
SKIP_TESTS=0
SKIP_SMOKE_TEST=0
ZSTD_LEVEL_ARG="${ZSTD_LEVEL:-19}"

print_help() {
  cat <<'EOF'
Marimo Portable Launcher — Linux / macOS Build Script

วิธีใช้งาน:
  ./build.sh                         Build ครบทุกขั้นตอน (ข้าม setup_runtime ถ้ามี assets/runtime.tar.zst อยู่แล้ว)
  ./build.sh --force-runtime         บังคับดาวน์โหลด/ติดตั้งและบีบอัด Python Runtime ใหม่ทั้งหมด
  ./build.sh --zstd-level <1-22>     ปรับระดับบีบอัด zstd (ค่าเริ่มต้น 19; ใช้ 10 เพื่อให้บีบอัดเร็วขึ้นตอน dev)
  ./build.sh --skip-smoke-test       ข้ามการแตกไฟล์ทดสอบตัว Binary ตอนท้าย (ยังรัน cargo test)
  ./build.sh --skip-tests            ข้ามทั้ง cargo test และ smoke test
  -h, --help                         แสดงคำแนะนำนี้
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force-runtime)
      FORCE_RUNTIME=1
      shift
      ;;
    --skip-tests)
      SKIP_TESTS=1
      shift
      ;;
    --skip-smoke-test)
      SKIP_SMOKE_TEST=1
      shift
      ;;
    --zstd-level)
      if [[ $# -lt 2 ]]; then
        echo "Error: --zstd-level requires a value (1-22)" >&2
        exit 2
      fi
      ZSTD_LEVEL_ARG="$2"
      shift 2
      ;;
    --zstd-level=*)
      ZSTD_LEVEL_ARG="${1#--zstd-level=}"
      shift
      ;;
    -h|--help)
      print_help
      exit 0
      ;;
    *)
      echo "Unknown option: $1 (use --help for usage)" >&2
      exit 2
      ;;
  esac
done

if ! [[ "${ZSTD_LEVEL_ARG}" =~ ^[0-9]+$ ]] || (( ZSTD_LEVEL_ARG < 1 || ZSTD_LEVEL_ARG > 22 )); then
  echo "Error: --zstd-level must be an integer between 1 and 22 (got: ${ZSTD_LEVEL_ARG})" >&2
  exit 2
fi

if ! command -v cargo >/dev/null 2>&1; then
  echo "ไม่พบคำสั่ง 'cargo' — กรุณาติดตั้ง Rust toolchain (https://rustup.rs) ก่อนครับ" >&2
  exit 1
fi

START_TS="$(date +%s)"

chmod +x "${ROOT_DIR}/scripts/setup_runtime.sh" "${ROOT_DIR}/scripts/pack_binary.sh"

# 1) Rust unit tests
if [[ "${SKIP_TESTS}" -eq 0 ]]; then
  echo ""
  echo "=== [1/5] Running Rust unit tests (cargo test) ==="
  cargo test
else
  echo ""
  echo "=== [1/5] Skipping Rust unit tests (--skip-tests) ==="
fi

# 2) Prepare Python runtime -> assets/runtime.tar.zst
echo ""
echo "=== [2/5] Preparing Python + Marimo runtime ==="
export ZSTD_LEVEL="${ZSTD_LEVEL_ARG}"
if [[ "${FORCE_RUNTIME}" -eq 1 ]]; then
  "${ROOT_DIR}/scripts/setup_runtime.sh" --force-runtime
else
  "${ROOT_DIR}/scripts/setup_runtime.sh"
fi

# 3) Build Rust release binary
echo ""
echo "=== [3/5] Building Rust release binary (cargo build --release) ==="
cargo build --release

# 4) Pack binary (Linux single binary / macOS Sidecar bundle)
echo ""
echo "=== [4/5] Packing deliverable (scripts/pack_binary.sh) ==="
"${ROOT_DIR}/scripts/pack_binary.sh"

OUT_BIN="${ROOT_DIR}/dist/marimo-portable-launcher"
if [[ ! -x "${OUT_BIN}" ]]; then
  echo "Expected output binary not found or not executable: ${OUT_BIN}" >&2
  exit 1
fi

# 5) End-to-end smoke test of packed binary
if [[ "${SKIP_TESTS}" -eq 0 && "${SKIP_SMOKE_TEST}" -eq 0 ]]; then
  echo ""
  echo "=== [5/5] Smoke-testing packed binary ==="
  SMOKE_CACHE="${ROOT_DIR}/target/build_smoke_cache"
  rm -rf "${SMOKE_CACHE}"
  cleanup_smoke() {
    "${OUT_BIN}" --cache-dir "${SMOKE_CACHE}" --uninstall >/dev/null 2>&1 || true
    rm -rf "${SMOKE_CACHE}" || true
  }
  trap cleanup_smoke EXIT

  "${OUT_BIN}" --cache-dir "${SMOKE_CACHE}" python -B "${ROOT_DIR}/scripts/verify_runtime.py" "${ROOT_DIR}"
  "${OUT_BIN}" --cache-dir "${SMOKE_CACHE}" doctor
  "${OUT_BIN}" --cache-dir "${SMOKE_CACHE}" pip --version
  "${OUT_BIN}" --cache-dir "${SMOKE_CACHE}" uv --version

  cleanup_smoke
  trap - EXIT
else
  echo ""
  echo "=== [5/5] Skipping packed binary smoke test ==="
fi

END_TS="$(date +%s)"
ELAPSED="$((END_TS - START_TS))"

if command -v sha256sum >/dev/null 2>&1; then
  BIN_SHA="$(sha256sum "${OUT_BIN}" | awk '{print $1}')"
else
  BIN_SHA="$(shasum -a 256 "${OUT_BIN}" | awk '{print $1}')"
fi

SIZE_BYTES="$(wc -c < "${OUT_BIN}" | tr -d ' ')"
SIZE_MB="$(awk -v b="${SIZE_BYTES}" 'BEGIN { printf "%.2f", b / (1024 * 1024) }')"

echo ""
echo "======================================================"
echo "Build เสร็จสมบูรณ์! (ใช้เวลา ${ELAPSED} วินาที)"
echo "Output : ${OUT_BIN}"
if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "Mode   : macOS Sidecar (dist/marimo-portable-launcher + dist/assets/runtime.tar.zst)"
fi
echo "Size   : ${SIZE_MB} MB"
echo "SHA256 : ${BIN_SHA}"
echo "======================================================"
