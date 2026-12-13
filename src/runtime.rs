use std::{
    env,
    fs::{self, File},
    io::{self, Read, Seek, SeekFrom},
    path::{Path, PathBuf},
};

const TRAILER_MAGIC: &[u8; 8] = b"MRMORT01";
const TRAILER_LEN: u64 = 48; // 8 bytes payload_size (u64 LE) + 32 bytes sha256 + 8 bytes magic

// ======================== PURE-RUST SHA-256 (FIPS 180-4) ========================

const SHA256_K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

pub(crate) struct Sha256 {
    state: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total_bits: u64,
}

impl Sha256 {
    pub(crate) fn new() -> Self {
        Self {
            state: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
            ],
            buf: [0u8; 64],
            buf_len: 0,
            total_bits: 0,
        }
    }

    fn compress(state: &mut [u32; 8], block: &[u8; 64]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            let j = i * 4;
            w[i] = u32::from_be_bytes([block[j], block[j + 1], block[j + 2], block[j + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = *state;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(SHA256_K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }

        state[0] = state[0].wrapping_add(a);
        state[1] = state[1].wrapping_add(b);
        state[2] = state[2].wrapping_add(c);
        state[3] = state[3].wrapping_add(d);
        state[4] = state[4].wrapping_add(e);
        state[5] = state[5].wrapping_add(f);
        state[6] = state[6].wrapping_add(g);
        state[7] = state[7].wrapping_add(h);
    }

    pub(crate) fn update(&mut self, mut data: &[u8]) {
        self.total_bits = self.total_bits.wrapping_add((data.len() as u64) * 8);
        if self.buf_len > 0 {
            let need = 64 - self.buf_len;
            let take = need.min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let block = self.buf;
                Self::compress(&mut self.state, &block);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            let mut block = [0u8; 64];
            block.copy_from_slice(&data[..64]);
            Self::compress(&mut self.state, &block);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    pub(crate) fn finalize(mut self) -> [u8; 32] {
        self.buf[self.buf_len] = 0x80;
        self.buf_len += 1;
        if self.buf_len > 56 {
            for b in &mut self.buf[self.buf_len..64] {
                *b = 0;
            }
            let block = self.buf;
            Self::compress(&mut self.state, &block);
            self.buf_len = 0;
        }
        for b in &mut self.buf[self.buf_len..56] {
            *b = 0;
        }
        self.buf[56..64].copy_from_slice(&self.total_bits.to_be_bytes());
        let block = self.buf;
        Self::compress(&mut self.state, &block);

        let mut out = [0u8; 32];
        for (i, word) in self.state.iter().enumerate() {
            out[i * 4..(i + 1) * 4].copy_from_slice(&word.to_be_bytes());
        }
        out
    }
}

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
}

impl<R: Read> HashingReader<R> {
    fn new(inner: R) -> Self {
        Self {
            inner,
            hasher: Sha256::new(),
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
        }
        Ok(n)
    }
}

// ======================== RUNTIME DISCOVERY & UNPACK ========================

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
    let entries = fs::read_dir(dir)
        .map_err(|e| format!("อ่านโฟลเดอร์ {} ไม่สำเร็จ: {e}", dir.display()))?;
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

fn detect_runtime_source() -> Result<RuntimeSource, String> {
    if let Ok(exe_path) = env::current_exe() {
        if let Ok(mut fh) = File::open(&exe_path) {
            if let Ok(meta) = fh.metadata() {
                let file_len = meta.len();
                if file_len > TRAILER_LEN {
                    if fh.seek(SeekFrom::End(-(TRAILER_LEN as i64))).is_ok() {
                        let mut trailer = [0u8; TRAILER_LEN as usize];
                        if fh.read_exact(&mut trailer).is_ok() && &trailer[40..48] == TRAILER_MAGIC
                        {
                            let payload_size =
                                u64::from_le_bytes(trailer[0..8].try_into().unwrap());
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
            }
        }
    }

    let mut search_roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe_path) = env::current_exe() {
        if let Some(dir) = exe_path.parent() {
            search_roots.push(dir.to_path_buf());
        }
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

fn unpack_zstd_stream<R: Read>(reader: R, runtime_dir: &Path, hash: &str) -> Result<(), String> {
    if runtime_dir.exists() {
        fs::remove_dir_all(runtime_dir).map_err(|e| format!("ล้างโฟลเดอร์ Cache เดิมล้มเหลว: {e}"))?;
    }
    fs::create_dir_all(runtime_dir).map_err(|e| format!("สร้างโฟลเดอร์ Cache ไม่สำเร็จ: {e}"))?;

    let hashing_reader = HashingReader::new(reader);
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

pub(crate) fn prepare_embedded_runtime() -> Result<(PathBuf, PathBuf, PathBuf), String> {
    let cache_root = app_cache_root()?;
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
            let runtime_dir = cache_root.join("runtimes").join(short_hash);
            let ready_marker = runtime_dir.join(".ready");
            let python_bin = python_binary_path(&runtime_dir);

            if !ready_marker.exists() || !python_bin.exists() {
                println!(
                    "กำลังแตกและตรวจสอบ SHA-256 ของ Marimo + Polars + DuckDB Runtime ครั้งแรกไปยัง: {}",
                    runtime_dir.display()
                );
                let mut fh = File::open(&exe_path)
                    .map_err(|e| format!("เปิดไฟล์ binary เพื่อแตก runtime ไม่สำเร็จ: {e}"))?;
                fh.seek(SeekFrom::Start(payload_offset))
                    .map_err(|e| format!("เลื่อนตำแหน่งไฟล์ไปที่ payload ไม่สำเร็จ: {e}"))?;
                let limited = fh.take(payload_size);
                unpack_zstd_stream(limited, &runtime_dir, &hash)?;
                println!("แตกไฟล์และยืนยัน SHA-256 ของ Runtime เสร็จสมบูรณ์!");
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
            let runtime_dir = cache_root.join("runtimes").join(short_hash);
            let ready_marker = runtime_dir.join(".ready");
            let python_bin = python_binary_path(&runtime_dir);

            if !ready_marker.exists() || !python_bin.exists() {
                println!(
                    "กำลังแตกและตรวจสอบ SHA-256 ของ Runtime จาก {} ไปยัง: {}",
                    zst_path.display(),
                    runtime_dir.display()
                );
                let fh = File::open(&zst_path)
                    .map_err(|e| format!("เปิดไฟล์ {} ไม่สำเร็จ: {e}", zst_path.display()))?;
                unpack_zstd_stream(fh, &runtime_dir, &hash)?;
                println!("แตกไฟล์และยืนยัน SHA-256 ของ Runtime เสร็จสมบูรณ์!");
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
}
