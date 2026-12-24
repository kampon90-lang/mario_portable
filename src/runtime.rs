use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File},
    io::{self, Read, Seek, SeekFrom},
    path::{Path, PathBuf},
};

const TRAILER_MAGIC: &[u8; 8] = b"MRMORT01";
const TRAILER_LEN: u64 = 48; // 8 bytes payload_size (u64 LE) + 32 bytes sha256 + 8 bytes magic

// ======================== SHA-256 (RustCrypto sha2 + CPU SHA-NI) ========================

pub(crate) fn bytes_to_hex(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut s, "{b:02x}");
    }
    s
}

#[cfg(test)]
pub(crate) fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    bytes_to_hex(&hasher.finalize())
}

fn is_valid_sha256_hex(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit())
}

struct HashingReader<R: Read> {
    inner: R,
    hasher: Sha256,
    total: u64,
    seen: u64,
    last_pct: u64,
}

impl<R: Read> HashingReader<R> {
    #[cfg(test)]
    fn new(inner: R) -> Self {
        Self::with_progress(inner, 0)
    }

    /// `total` = ขนาดข้อมูลบีบอัดทั้งหมด (0 = ไม่แสดงความคืบหน้า)
    fn with_progress(inner: R, total: u64) -> Self {
        Self {
            inner,
            hasher: Sha256::new(),
            total,
            seen: 0,
            last_pct: 0,
        }
    }

    fn report(&mut self, n: usize) {
        if self.total == 0 {
            return;
        }
        self.seen += n as u64;
        let pct = (self.seen.saturating_mul(100) / self.total).min(100);
        if pct >= self.last_pct + 5 || (pct == 100 && self.last_pct != 100) {
            self.last_pct = pct;
            eprint!("\r  กำลังแตกไฟล์ Runtime... {pct}%");
            if pct == 100 {
                eprintln!();
            }
        }
    }

    fn finish_hex(mut self) -> io::Result<String> {
        let mut drain = [0u8; 16 * 1024];
        loop {
            let n = self.inner.read(&mut drain)?;
            if n == 0 {
                break;
            }
            self.hasher.update(&drain[..n]);
        }
        Ok(bytes_to_hex(&self.hasher.finalize()))
    }
}

impl<R: Read> Read for HashingReader<R> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let n = self.inner.read(buf)?;
        if n > 0 {
            self.hasher.update(&buf[..n]);
            self.report(n);
        }
        Ok(n)
    }
}

// ======================== RUNTIME DISCOVERY & UNPACK ========================

/// ตัวเลือกตำแหน่งเก็บ Runtime ที่แตกแล้ว (Cache) — สำหรับเครื่องที่ล็อกนโยบาย (AppLocker ฯลฯ)
#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub(crate) struct CacheOpts {
    /// `--cache-dir <path>`
    pub(crate) dir: Option<PathBuf>,
    /// `--portable`: เก็บไว้ในโฟลเดอร์ `marimo-portable-data` ข้างไฟล์ exe
    pub(crate) portable: bool,
}

const PORTABLE_DIR_NAME: &str = "marimo-portable-data";

fn exe_dir() -> Option<PathBuf> {
    env::current_exe().ok()?.parent().map(Path::to_path_buf)
}

/// ลองสร้างโฟลเดอร์และไฟล์ทดสอบเพื่อตรวจว่าเขียนได้จริง (นโยบายเครื่องอาจห้ามเขียนทั้งที่ path มีอยู่)
fn dir_is_writable(dir: &Path) -> bool {
    if fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(format!(".write-test-{}", std::process::id()));
    let ok = fs::write(&probe, b"x").is_ok();
    let _ = fs::remove_file(&probe);
    ok
}

/// ลำดับความสำคัญ: --cache-dir > MARIMO_PORTABLE_HOME > โฟลเดอร์ `marimo-portable-data`
/// ข้างไฟล์ exe (ถ้าเขียนได้) > ค่าเริ่มต้นของ OS
///
/// ค่าเริ่มต้นคือเก็บข้าง exe เพื่อไม่เขียนลงไดรฟ์ C: บนเครื่องที่ล็อกนโยบาย
/// ถ้าข้าง exe เขียนไม่ได้ (เช่น Program Files) จะถอยไปใช้ตำแหน่งของ OS
pub(crate) fn resolve_cache_root(opts: &CacheOpts) -> Result<PathBuf, String> {
    if let Some(dir) = &opts.dir {
        return Ok(dir.clone());
    }
    if let Some(dir) = env::var_os("MARIMO_PORTABLE_HOME").filter(|v| !v.is_empty()) {
        return Ok(PathBuf::from(dir));
    }
    if let Some(dir) = exe_dir() {
        let side = dir.join(PORTABLE_DIR_NAME);
        if dir_is_writable(&side) {
            return Ok(side);
        }
        if opts.portable {
            return Err(format!(
                "--portable: เขียนลง {} ไม่ได้ — ย้าย exe ไปโฟลเดอร์ที่เขียนได้ หรือใช้ --cache-dir",
                side.display()
            ));
        }
    } else if opts.portable {
        return Err("หาตำแหน่งไฟล์ exe ไม่พบ จึงใช้ --portable ไม่ได้".to_string());
    }
    app_cache_root()
}

/// ลบ Runtime ที่แตกแล้ว, Config แยก และแพ็กเกจที่ผู้ใช้ติดตั้งเพิ่มทั้งหมด
/// (ลบเฉพาะโฟลเดอร์ที่ launcher สร้างเอง)
pub(crate) fn remove_cache(cache_root: &Path) -> Result<(), String> {
    for name in ["runtimes", "isolated_env", "user_site"] {
        remove_subdir(cache_root, name)?;
    }
    let _ = fs::remove_dir(cache_root); // ลบโฟลเดอร์หลักเฉพาะเมื่อว่างเปล่า
    Ok(())
}

/// ลบเฉพาะแพ็กเกจที่ผู้ใช้ติดตั้งเพิ่ม (กลับไปเหลือเฉพาะที่มากับ Runtime)
pub(crate) fn remove_user_packages(cache_root: &Path) -> Result<(), String> {
    remove_subdir(cache_root, "user_site")
}

fn remove_subdir(cache_root: &Path, name: &str) -> Result<(), String> {
    let p = cache_root.join(name);
    if p.exists() {
        fs::remove_dir_all(&p).map_err(|e| format!("ลบ {} ไม่สำเร็จ: {e}", p.display()))?;
        println!("ลบแล้ว: {}", p.display());
    }
    Ok(())
}

pub(crate) fn app_cache_root() -> Result<PathBuf, String> {
    #[cfg(windows)]
    {
        if let Some(local_app_data) = env::var_os("LOCALAPPDATA") {
            return Ok(PathBuf::from(local_app_data).join("marimo-portable-launcher"));
        }
        if let Some(user_profile) = env::var_os("USERPROFILE") {
            return Ok(PathBuf::from(user_profile)
                .join("AppData")
                .join("Local")
                .join("marimo-portable-launcher"));
        }
        Err("ไม่พบตัวแปรแวดล้อม LOCALAPPDATA หรือ USERPROFILE".to_string())
    }

    #[cfg(not(windows))]
    {
        if let Some(xdg_cache) = env::var_os("XDG_CACHE_HOME") {
            return Ok(PathBuf::from(xdg_cache).join("marimo-portable-launcher"));
        }
        if let Some(home) = env::var_os("HOME") {
            return Ok(PathBuf::from(home)
                .join(".cache")
                .join("marimo-portable-launcher"));
        }
        Err("ไม่พบตัวแปรแวดล้อม HOME สำหรับสร้างโฟลเดอร์ Cache".to_string())
    }
}

pub(crate) fn python_binary_path(runtime_dir: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        runtime_dir.join("python").join("python.exe")
    }
    #[cfg(not(windows))]
    {
        runtime_dir.join("python").join("bin").join("python3")
    }
}

#[cfg(unix)]
fn chmod_dir_executables(dir: &Path) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;

    if !dir.exists() {
        return Ok(());
    }
    let entries =
        fs::read_dir(dir).map_err(|e| format!("อ่านโฟลเดอร์ {} ไม่สำเร็จ: {e}", dir.display()))?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_file() {
            if let Ok(meta) = fs::metadata(&path) {
                let mut perms = meta.permissions();
                perms.set_mode(0o755);
                let _ = fs::set_permissions(&path, perms);
            }
        }
    }
    Ok(())
}

#[cfg(unix)]
fn ensure_unix_executable_permissions(runtime_dir: &Path) -> Result<(), String> {
    let python_root = runtime_dir.join("python");
    chmod_dir_executables(&python_root.join("bin"))?;

    let lib_dir = python_root.join("lib");
    if let Ok(entries) = fs::read_dir(&lib_dir) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.file_name()
                .and_then(|n| n.to_str())
                .map(|n| n.starts_with("python"))
                .unwrap_or(false)
            {
                let node_bin = p.join("site-packages").join("nodejs_wheel").join("bin");
                let _ = chmod_dir_executables(&node_bin);
            }
        }
    }
    Ok(())
}

enum RuntimeSource {
    /// โหมด Single Binary (ต่อท้าย binary ด้วย pack_binary)
    AppendedTrailer {
        exe_path: PathBuf,
        payload_offset: u64,
        payload_size: u64,
        hash: String,
    },
    /// โหมด Dev (`cargo run`) หรือ macOS Sidecar (`assets/runtime.tar.zst` ข้างไฟล์)
    ExternalArchive { zst_path: PathBuf, hash: String },
    /// โฟลเดอร์ runtime/python ที่แตกไว้แล้วข้างไฟล์
    PreUnpackedDir { runtime_dir: PathBuf },
}

pub(crate) fn describe_runtime_source() -> Result<String, String> {
    match detect_runtime_source()? {
        RuntimeSource::AppendedTrailer {
            exe_path,
            payload_size,
            hash,
            ..
        } => Ok(format!(
            "Single Binary Trailer ({}, {:.1} MB, sha256={}...)",
            exe_path.display(),
            payload_size as f64 / (1024.0 * 1024.0),
            &hash[..hash.len().min(16)]
        )),
        RuntimeSource::ExternalArchive { zst_path, hash } => Ok(format!(
            "External Archive ({}, sha256={}...)",
            zst_path.display(),
            &hash[..hash.len().min(16)]
        )),
        RuntimeSource::PreUnpackedDir { runtime_dir } => {
            Ok(format!("Pre-unpacked Dir ({})", runtime_dir.display()))
        }
    }
}

fn detect_runtime_source() -> Result<RuntimeSource, String> {
    if let Ok(exe_path) = env::current_exe()
        && let Ok(mut fh) = File::open(&exe_path)
        && let Ok(meta) = fh.metadata()
    {
        let file_len = meta.len();
        if file_len > TRAILER_LEN && fh.seek(SeekFrom::End(-(TRAILER_LEN as i64))).is_ok() {
            let mut trailer = [0u8; TRAILER_LEN as usize];
            if fh.read_exact(&mut trailer).is_ok() && &trailer[40..48] == TRAILER_MAGIC {
                let payload_size = u64::from_le_bytes(trailer[0..8].try_into().unwrap());
                let hash = bytes_to_hex(&trailer[8..40]);
                if payload_size > 0 && file_len >= TRAILER_LEN + payload_size {
                    let payload_offset = file_len - TRAILER_LEN - payload_size;
                    return Ok(RuntimeSource::AppendedTrailer {
                        exe_path,
                        payload_offset,
                        payload_size,
                        hash,
                    });
                }
            }
        }
    }

    let mut search_roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe_path) = env::current_exe()
        && let Some(dir) = exe_path.parent()
    {
        search_roots.push(dir.to_path_buf());
    }
    if let Ok(cwd) = env::current_dir() {
        search_roots.push(cwd);
    }
    if let Some(manifest) = option_env!("CARGO_MANIFEST_DIR") {
        search_roots.push(PathBuf::from(manifest));
    }

    for root in &search_roots {
        let zst_path = root.join("assets").join("runtime.tar.zst");
        if zst_path.is_file() {
            let sha_path = root.join("assets").join("runtime.sha256");
            let hash = fs::read_to_string(&sha_path)
                .ok()
                .map(|s| s.trim().to_string())
                .filter(|s| s.len() >= 16)
                .unwrap_or_else(|| {
                    let size = fs::metadata(&zst_path).map(|m| m.len()).unwrap_or(0);
                    format!("dev_runtime_{size:016x}")
                });
            return Ok(RuntimeSource::ExternalArchive { zst_path, hash });
        }
    }

    for root in &search_roots {
        let runtime_dir = root.join("runtime");
        if python_binary_path(&runtime_dir).is_file() {
            return Ok(RuntimeSource::PreUnpackedDir { runtime_dir });
        }
    }

    Err(
        "ไม่พบ Python Runtime ทั้งแบบฝังท้าย Binary และแบบ assets/runtime.tar.zst — กรุณารัน scripts/setup_runtime และ scripts/pack_binary ก่อนครับ"
            .to_string(),
    )
}

fn unpack_zstd_stream<R: Read>(
    reader: R,
    total: u64,
    runtime_dir: &Path,
    hash: &str,
) -> Result<(), String> {
    if runtime_dir.exists() {
        fs::remove_dir_all(runtime_dir).map_err(|e| format!("ล้างโฟลเดอร์ชั่วคราวเดิมล้มเหลว: {e}"))?;
    }
    fs::create_dir_all(runtime_dir).map_err(|e| {
        format!(
            "สร้างโฟลเดอร์ Cache ไม่สำเร็จ ({}): {e}\n  ถ้านโยบายเครื่องไม่อนุญาต ให้ใช้ --cache-dir <โฟลเดอร์ที่อนุญาต> หรือ --portable",
            runtime_dir.display()
        )
    })?;

    let hashing_reader = HashingReader::with_progress(reader, total);
    let decoder = zstd::stream::read::Decoder::new(hashing_reader)
        .map_err(|e| format!("สร้างตัวถอดรหัส zstd ไม่สำเร็จ: {e}"))?;
    let mut archive = tar::Archive::new(decoder);
    archive
        .unpack(runtime_dir)
        .map_err(|e| format!("แตกไฟล์ runtime.tar.zst ไม่สำเร็จ: {e}"))?;

    let decoder = archive.into_inner();
    let hashing_reader = decoder.finish().into_inner();
    let actual_hash = hashing_reader
        .finish_hex()
        .map_err(|e| format!("ตรวจสอบ SHA-256 ของ Runtime ไม่สำเร็จ: {e}"))?;

    if is_valid_sha256_hex(hash) && !actual_hash.eq_ignore_ascii_case(hash) {
        let _ = fs::remove_dir_all(runtime_dir);
        return Err(format!(
            "ตรวจพบค่า SHA-256 ของ Runtime ไม่ตรงกัน! (คาดหวัง: {}, ได้รับ: {}) — ไฟล์อาจเสียหายหรือถูกแก้ไข",
            &hash[..16],
            &actual_hash[..16]
        ));
    }

    #[cfg(unix)]
    ensure_unix_executable_permissions(runtime_dir)?;

    let ready_marker = runtime_dir.join(".ready");
    fs::write(&ready_marker, hash).map_err(|e| format!("บันทึกไฟล์สถานะ .ready ไม่สำเร็จ: {e}"))?;
    Ok(())
}

/// แตกลงโฟลเดอร์ชั่วคราวข้างปลายทาง ตรวจ SHA-256 แล้วค่อย rename เป็นชื่อจริง
/// ทำให้การแตกที่ถูกขัดจังหวะหรือรันสองโปรเซสพร้อมกันไม่ทำให้ Cache เสีย
fn install_runtime<R: Read>(
    reader: R,
    total: u64,
    runtime_dir: &Path,
    hash: &str,
) -> Result<(), String> {
    let parent = runtime_dir
        .parent()
        .ok_or_else(|| "ตำแหน่ง Cache ไม่ถูกต้อง".to_string())?;
    fs::create_dir_all(parent).map_err(|e| {
        format!(
            "สร้างโฟลเดอร์ Cache ไม่สำเร็จ ({}): {e}\n  ถ้านโยบายเครื่องไม่อนุญาต ให้ใช้ --cache-dir <โฟลเดอร์ที่อนุญาต> หรือ --portable",
            parent.display()
        )
    })?;

    let name = runtime_dir
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "runtime".to_string());
    let tmp_dir = parent.join(format!("{name}.tmp-{}", std::process::id()));

    let result = unpack_zstd_stream(reader, total, &tmp_dir, hash);
    eprintln!();
    if let Err(e) = result {
        let _ = fs::remove_dir_all(&tmp_dir);
        return Err(e);
    }

    if is_runtime_ready(runtime_dir) {
        // มีโปรเซสอื่นแตกเสร็จก่อนแล้ว
        let _ = fs::remove_dir_all(&tmp_dir);
        return Ok(());
    }
    if runtime_dir.exists() {
        let _ = fs::remove_dir_all(runtime_dir); // ซากจากการแตกที่ไม่สมบูรณ์
    }
    if let Err(e) = fs::rename(&tmp_dir, runtime_dir) {
        if is_runtime_ready(runtime_dir) {
            let _ = fs::remove_dir_all(&tmp_dir);
            return Ok(());
        }
        let _ = fs::remove_dir_all(&tmp_dir);
        return Err(format!("ย้าย Runtime เข้าตำแหน่งสุดท้ายไม่สำเร็จ: {e}"));
    }
    Ok(())
}

fn is_runtime_ready(runtime_dir: &Path) -> bool {
    runtime_dir.join(".ready").is_file() && python_binary_path(runtime_dir).is_file()
}

/// ลบโฟลเดอร์ Runtime เวอร์ชันเก่า (hash อื่น) ใน `<cache_root>/runtimes/` อัตโนมัติหลังอัปเดต
/// เพื่อไม่ให้กินพื้นที่ดิสก์สะสม ~945 MB ต่อเวอร์ชัน (ถ้าเวอร์ชันเก่าถูกเปิดใช้อยู่จะข้ามอย่างปลอดภัย)
fn prune_old_runtimes(runtimes_root: &Path, keep_name: &str) -> usize {
    let Ok(entries) = fs::read_dir(runtimes_root) else {
        return 0;
    };
    let active_tmp_prefix = format!("{keep_name}.tmp-");
    let mut removed = 0usize;
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name == keep_name || name.starts_with(&active_tmp_prefix) {
            continue;
        }
        let path = entry.path();
        let ok = if path.is_dir() {
            fs::remove_dir_all(&path).is_ok()
        } else {
            fs::remove_file(&path).is_ok()
        };
        if ok {
            removed += 1;
        }
    }
    removed
}

pub(crate) fn prepare_embedded_runtime(
    cache_opts: &CacheOpts,
) -> Result<(PathBuf, PathBuf, PathBuf), String> {
    let cache_root = resolve_cache_root(cache_opts)?;
    let source = detect_runtime_source()?;

    let (runtime_dir, python_bin) = match source {
        RuntimeSource::PreUnpackedDir { runtime_dir } => {
            let py = python_binary_path(&runtime_dir);
            println!("ใช้โฟลเดอร์ Python Runtime ตรงจาก: {}", runtime_dir.display());
            (runtime_dir, py)
        }
        RuntimeSource::AppendedTrailer {
            exe_path,
            payload_offset,
            payload_size,
            hash,
        } => {
            let short_hash = &hash[..hash.len().min(16)];
            let runtimes_root = cache_root.join("runtimes");
            let runtime_dir = runtimes_root.join(short_hash);
            let python_bin = python_binary_path(&runtime_dir);

            if !is_runtime_ready(&runtime_dir) {
                println!(
                    "กำลังแตกและตรวจสอบ SHA-256 ของ Marimo + Polars + DuckDB Runtime ครั้งแรกไปยัง: {}",
                    runtime_dir.display()
                );
                let mut fh = File::open(&exe_path)
                    .map_err(|e| format!("เปิดไฟล์ binary เพื่อแตก runtime ไม่สำเร็จ: {e}"))?;
                fh.seek(SeekFrom::Start(payload_offset))
                    .map_err(|e| format!("เลื่อนตำแหน่งไฟล์ไปที่ payload ไม่สำเร็จ: {e}"))?;
                let limited = fh.take(payload_size);
                install_runtime(limited, payload_size, &runtime_dir, &hash)?;
                println!("แตกไฟล์และยืนยัน SHA-256 ของ Runtime เสร็จสมบูรณ์!");
                let cleaned = prune_old_runtimes(&runtimes_root, short_hash);
                if cleaned > 0 {
                    println!(
                        "ลบ Runtime เวอร์ชันเก่าออกอัตโนมัติ {cleaned} ชุด (แพ็กเกจใน user_site ยังอยู่ครบ)"
                    );
                }
            } else {
                println!(
                    "พบ Marimo Runtime ใน Cache พร้อมใช้งานทันที: {}",
                    runtime_dir.display()
                );
            }
            (runtime_dir, python_bin)
        }
        RuntimeSource::ExternalArchive { zst_path, hash } => {
            let short_hash = &hash[..hash.len().min(16)];
            let runtimes_root = cache_root.join("runtimes");
            let runtime_dir = runtimes_root.join(short_hash);
            let python_bin = python_binary_path(&runtime_dir);

            if !is_runtime_ready(&runtime_dir) {
                println!(
                    "กำลังแตกและตรวจสอบ SHA-256 ของ Runtime จาก {} ไปยัง: {}",
                    zst_path.display(),
                    runtime_dir.display()
                );
                let fh = File::open(&zst_path)
                    .map_err(|e| format!("เปิดไฟล์ {} ไม่สำเร็จ: {e}", zst_path.display()))?;
                let total = fh.metadata().map(|m| m.len()).unwrap_or(0);
                install_runtime(fh, total, &runtime_dir, &hash)?;
                println!("แตกไฟล์และยืนยัน SHA-256 ของ Runtime เสร็จสมบูรณ์!");
                let cleaned = prune_old_runtimes(&runtimes_root, short_hash);
                if cleaned > 0 {
                    println!(
                        "ลบ Runtime เวอร์ชันเก่าออกอัตโนมัติ {cleaned} ชุด (แพ็กเกจใน user_site ยังอยู่ครบ)"
                    );
                }
            } else {
                println!(
                    "พบ Marimo Runtime ใน Cache พร้อมใช้งานทันที: {}",
                    runtime_dir.display()
                );
            }
            (runtime_dir, python_bin)
        }
    };

    Ok((cache_root, runtime_dir, python_bin))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn sha256_matches_nist_vectors() {
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn hashing_reader_matches_direct_sha256() {
        let data = b"marimo-portable-launcher-integrity".to_vec();
        let mut hr = HashingReader::new(Cursor::new(data.clone()));
        let mut chunk = [0u8; 8];
        let _ = hr.read(&mut chunk).unwrap();
        assert_eq!(hr.finish_hex().unwrap(), sha256_hex(&data));
    }

    #[test]
    fn prune_old_runtimes_keeps_active_and_removes_stale() {
        let tmp = env::temp_dir().join(format!("mpl_gc_test_{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(tmp.join("aaaa1111")).unwrap();
        fs::create_dir_all(tmp.join("bbbb2222")).unwrap();
        fs::create_dir_all(tmp.join("cccc3333.tmp-99")).unwrap();
        fs::create_dir_all(tmp.join("aaaa1111.tmp-12")).unwrap();

        let removed = prune_old_runtimes(&tmp, "aaaa1111");
        assert_eq!(removed, 2);
        assert!(tmp.join("aaaa1111").is_dir());
        assert!(tmp.join("aaaa1111.tmp-12").is_dir());
        assert!(!tmp.join("bbbb2222").exists());
        assert!(!tmp.join("cccc3333.tmp-99").exists());

        let _ = fs::remove_dir_all(&tmp);
    }
}
