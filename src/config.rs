use std::{
    env,
    ffi::OsString,
    fs,
    path::{Path, PathBuf},
    process::Command,
};

const CONFIG_SCHEMA_VERSION: &str = "7";

const CUSTOM_CSS_FILENAME: &str = "marimo_custom.css";

const DEFAULT_MARIMO_TOML: &str = r#"# Isolated config managed by marimo-portable-launcher (schema v7 - 20px Thai/DataFrame output)
# ไม่ยุ่งกับ ~/.marimo.toml หรือ Environment ของเครื่องหลัก

[display]
theme = "dark"
custom_css = ["~/marimo_custom.css"]

[formatting]
line_length = 100

[completion]
activate_on_typing = true
signature_hint_on_typing = true
copilot = false

[diagnostics]
enabled = true
sql_linter = true

[language_servers.pylsp]
enabled = false

[language_servers.ty]
enabled = false

[language_servers.pyrefly]
enabled = true

[runtime]
auto_instantiate = true
auto_reload = "off"
on_cell_change = "autorun"
watcher_on_save = "lazy"

[save]
autosave = "after_delay"
autosave_delay = 3000
format_on_save = false

[keymap]
preset = "default"

[keymap.overrides]
"cell.format" = "Alt-f"

[package_management]
manager = "pip"
"#;

const DEFAULT_CUSTOM_CSS: &str = r#"/* Isolated custom output styles managed by marimo-portable-launcher (schema v7 - 20px Output)
 * ปรับขนาดฟอนต์ได้ทันทีโดยแก้ตัวแปรใน :root ด้านล่างแล้วกด Refresh หน้าเว็บ (ไม่ต้อง Build ใหม่)
 * หรือรีเซ็ตกลับค่าเริ่มต้นด้วย: marimo-portable-launcher --reset-config
 */

:root {
  --mpl-output-font-size: 20px;    /* ขนาดฟอนต์หลักของตาราง DataFrame และ Output */
  --mpl-toolbar-font-size: 16.5px; /* ขนาดฟอนต์แถบเครื่องมือตาราง, ชนิดข้อมูล (str/i64), Footer และแถบ SQL */
}

/* 1. ตาราง DataFrame (<marimo-table>): ขยายฟอนต์ 20px และความสูงแถวไม่ให้สระภาษาไทยเบียด */
marimo-table {
  --text-xs: var(--mpl-toolbar-font-size, 16.5px);
  --text-xs--line-height: 1.5;
  --text-sm: 17.5px;
  --text-sm--line-height: 1.55;
}

marimo-table input[aria-label="Search table"] {
  height: auto;
  min-height: 2.25rem;
  font-size: var(--mpl-toolbar-font-size, 16.5px);
  line-height: 1.5;
  padding-top: 0.25rem;
  padding-bottom: 0.25rem;
}

marimo-table [part="table-wrapper"] button.text-xs {
  height: auto;
  min-height: 2.1rem;
  padding-top: 0.25rem;
  padding-bottom: 0.25rem;
}

marimo-table [part="table-wrapper"] table {
  font-size: var(--mpl-output-font-size, 20px);
}

marimo-table [part="table-wrapper"] thead th {
  font-size: var(--mpl-output-font-size, 20px);
  line-height: 1.5;
  padding-top: 0.6rem;
  padding-bottom: 0.6rem;
}

marimo-table [part="table-wrapper"] thead th .text-muted-foreground {
  font-size: var(--mpl-toolbar-font-size, 16.5px);
  line-height: 1.4;
}

marimo-table [part="table-wrapper"] tbody tr:not([data-virtual-spacer]) {
  height: auto;
  min-height: 2.85rem;
}

marimo-table [part="table-wrapper"] tbody td {
  font-size: var(--mpl-output-font-size, 20px);
  line-height: 1.6;
  padding-top: 0.55rem;
  padding-bottom: 0.55rem;
  padding-left: 0.8rem;
  padding-right: 0.8rem;
  max-width: 460px;
}

marimo-table [part="table-footer"] {
  font-size: var(--mpl-toolbar-font-size, 16.5px);
  padding-top: 0.6rem;
  padding-bottom: 0.45rem;
}

/* 2. พื้นที่แสดง Output ทั่วไป (Markdown, print/stdout, JSON, etl.cols(), ตาราง HTML) */
.output-area {
  font-size: var(--mpl-output-font-size, 20px);
  line-height: 1.65;
}

.output-area .markdown,
.output-area p,
.output-area li,
.output-area pre,
.output-area code,
.console-output-area,
.console-output-area pre {
  font-size: var(--mpl-output-font-size, 20px);
  line-height: 1.65;
}

.output-area table.dataframe,
.output-area .markdown table {
  font-size: var(--mpl-output-font-size, 20px);
  line-height: 1.6;
}

.output-area table.dataframe th,
.output-area table.dataframe td,
.output-area .markdown table th,
.output-area .markdown table td {
  padding: 0.55rem 0.8rem;
}

/* 3. แถบล่างของเซลล์ SQL (Output variable, DuckDB engine, Hide output) */
.marimo-cell .cm-panel-bottom {
  --text-xs: var(--mpl-toolbar-font-size, 16.5px);
  --text-xs--line-height: 1.5;
  font-size: var(--mpl-toolbar-font-size, 16.5px);
}
"#;

pub(crate) struct IsolatedDirs {
    pub(crate) config_home: PathBuf,
    pub(crate) state_home: PathBuf,
    pub(crate) cache_home: PathBuf,
    pub(crate) mpl_dir: PathBuf,
    pub(crate) ruff_cache: PathBuf,
    pub(crate) jedi_cache: PathBuf,
    pub(crate) ipython_dir: PathBuf,
    /// HOME / USERPROFILE / APPDATA ปลอม เพื่อไม่ให้โปรแกรมใดเขียนลงโปรไฟล์ผู้ใช้บน C:
    pub(crate) home: PathBuf,
    pub(crate) app_data: PathBuf,
    pub(crate) local_app_data: PathBuf,
    /// TEMP / TMP แยก (ปกติอยู่บน C:)
    pub(crate) tmp_dir: PathBuf,
    pub(crate) pip_cache: PathBuf,
    pub(crate) uv_cache: PathBuf,
    /// แพ็กเกจที่ผู้ใช้ติดตั้งเพิ่ม — อยู่นอก runtimes/<hash> จึงไม่หายเมื่ออัปเดตเวอร์ชัน
    pub(crate) user_base: PathBuf,
    pub(crate) user_site: PathBuf,
}

/// Python ที่ฝังไว้ล็อกเวอร์ชัน 3.12 (user site ใช้โครงสร้างโฟลเดอร์ตามเวอร์ชันนี้)
#[cfg(windows)]
const USER_SITE_REL: &[&str] = &["Python312", "site-packages"];
#[cfg(not(windows))]
const USER_SITE_REL: &[&str] = &["lib", "python3.12", "site-packages"];

fn user_site_dir(user_base: &Path) -> PathBuf {
    USER_SITE_REL
        .iter()
        .fold(user_base.to_path_buf(), |p, s| p.join(s))
}

/// บน Windows ถ้าพาธของโฟลเดอร์ cache/temp ยาวเกิน 80 ตัวอักษร แปลงเป็น 8.3 short path
/// (ถ้าไดรฟ์รองรับ) เพื่อกันไลบรารีอย่าง Jedi/Parso ชนขีดจำกัด MAX_PATH (260 ตัวอักษร)
#[cfg(windows)]
fn maybe_short_path(path: &Path) -> PathBuf {
    use std::os::windows::ffi::{OsStrExt, OsStringExt};

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetShortPathNameW(
            lpsz_short_path: *const u16,
            lpsz_long_path: *mut u16,
            cch_buffer: u32,
        ) -> u32;
    }

    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    if wide.len() <= 81 {
        return path.to_path_buf();
    }
    let needed = unsafe { GetShortPathNameW(wide.as_ptr(), std::ptr::null_mut(), 0) };
    if needed == 0 {
        return path.to_path_buf();
    }
    let mut buf = vec![0u16; needed as usize];
    let written = unsafe { GetShortPathNameW(wide.as_ptr(), buf.as_mut_ptr(), needed) };
    if written == 0 || written >= needed {
        return path.to_path_buf();
    }
    PathBuf::from(OsString::from_wide(&buf[..written as usize]))
}

#[cfg(not(windows))]
fn maybe_short_path(path: &Path) -> PathBuf {
    path.to_path_buf()
}

pub(crate) fn ensure_isolated_dirs(
    cache_root: &Path,
    reset_config: bool,
) -> Result<IsolatedDirs, String> {
    let env_root = cache_root.join("isolated_env");
    let config_home = env_root.join("config");
    let state_home = env_root.join("state");
    let cache_home = env_root.join("cache");
    let mpl_dir = cache_home.join("matplotlib");
    let ruff_cache = cache_home.join("ruff");
    let jedi_cache = cache_home.join("jedi");
    let ipython_dir = config_home.join("ipython");
    let marimo_cfg_dir = config_home.join("marimo");
    // ใช้ชื่อโฟลเดอร์สั้น (h/r/l/t) เพื่อลดความยาวพาธบน Windows (กันชน MAX_PATH 260 ตัวอักษร)
    let home = env_root.join("h");
    let app_data = env_root.join("r");
    let local_app_data = env_root.join("l");
    let tmp_dir = env_root.join("t");
    let pip_cache = cache_home.join("pip");
    let uv_cache = cache_home.join("uv");
    let user_base = cache_root.join("user_site");
    let user_site = user_site_dir(&user_base);

    for dir in [
        &user_site,
        &config_home,
        &state_home,
        &cache_home,
        &mpl_dir,
        &ruff_cache,
        &jedi_cache,
        &ipython_dir,
        &marimo_cfg_dir,
        &home,
        &app_data,
        &local_app_data,
        &tmp_dir,
        &pip_cache,
        &uv_cache,
    ] {
        fs::create_dir_all(dir)
            .map_err(|e| format!("สร้างโฟลเดอร์สภาพแวดล้อมแยก {} ไม่สำเร็จ: {e}", dir.display()))?;
    }

    let marimo_toml = marimo_cfg_dir.join("marimo.toml");
    let custom_css_path = home.join(CUSTOM_CSS_FILENAME);
    let version_marker = marimo_cfg_dir.join(".launcher_config_version");
    let current_ver = fs::read_to_string(&version_marker)
        .ok()
        .map(|s| s.trim().to_string());
    let needs_upgrade = current_ver.as_deref() != Some(CONFIG_SCHEMA_VERSION);

    if reset_config || !marimo_toml.is_file() || needs_upgrade {
        if marimo_toml.is_file() && !reset_config && needs_upgrade {
            let backup = marimo_cfg_dir.join("marimo.toml.bak");
            let _ = fs::copy(&marimo_toml, &backup);
        }
        fs::write(&marimo_toml, DEFAULT_MARIMO_TOML.as_bytes())
            .map_err(|e| format!("เขียนไฟล์คอนฟิก {} ไม่สำเร็จ: {e}", marimo_toml.display()))?;
        let _ = fs::write(&version_marker, CONFIG_SCHEMA_VERSION.as_bytes());
    }

    if reset_config || !custom_css_path.is_file() || needs_upgrade {
        if custom_css_path.is_file() && !reset_config && needs_upgrade {
            let backup = home.join(format!("{CUSTOM_CSS_FILENAME}.bak"));
            let _ = fs::copy(&custom_css_path, &backup);
        }
        fs::write(&custom_css_path, DEFAULT_CUSTOM_CSS.as_bytes())
            .map_err(|e| format!("เขียนไฟล์สไตล์ {} ไม่สำเร็จ: {e}", custom_css_path.display()))?;
    }

    let home = maybe_short_path(&home);
    let app_data = maybe_short_path(&app_data);
    let local_app_data = maybe_short_path(&local_app_data);
    let tmp_dir = maybe_short_path(&tmp_dir);

    Ok(IsolatedDirs {
        config_home,
        state_home,
        cache_home,
        mpl_dir,
        ruff_cache,
        jedi_cache,
        ipython_dir,
        home,
        app_data,
        local_app_data,
        tmp_dir,
        pip_cache,
        uv_cache,
        user_base,
        user_site,
    })
}

/// โฟลเดอร์ระบบปฏิบัติการขั้นต่ำ (cmd.exe / sh) — ไม่ใช่ Python/Library ของเครื่องหลัก
fn minimal_system_dirs() -> Vec<PathBuf> {
    #[cfg(windows)]
    {
        let root = env::var_os("SystemRoot")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from(r"C:\Windows"));
        vec![root.join("System32"), root]
    }
    #[cfg(not(windows))]
    {
        vec![PathBuf::from("/usr/bin"), PathBuf::from("/bin")]
    }
}

/// สร้าง PATH แบบแยกขาด: โฟลเดอร์ Runtime ที่ฝังไว้ + โฟลเดอร์ระบบขั้นต่ำเท่านั้น
/// (ไม่รับ PATH เดิมของเครื่องหลักเลย)
pub(crate) fn build_isolated_path(runtime_dir: &Path, user_base: &Path) -> OsString {
    let python_root = runtime_dir.join("python");
    let mut entries: Vec<PathBuf> = Vec::new();

    #[cfg(windows)]
    {
        // นำ nodejs_wheel ขึ้นก่อน Scripts เพื่อใช้ node.exe แท้ แทน pip wrapper ที่มี shebang ผูกพาธเครื่อง build
        entries.push(
            python_root
                .join("Lib")
                .join("site-packages")
                .join("nodejs_wheel"),
        );
        entries.push(python_root.join("Scripts"));
        entries.push(user_base.join("Python312").join("Scripts"));
        entries.push(python_root.join("Library").join("bin"));
        entries.push(python_root);
    }

    #[cfg(not(windows))]
    {
        // นำ nodejs_wheel/bin ขึ้นก่อน python/bin เพื่อใช้ไบนารี node แท้ แทนสคริปต์ wrapper ที่ผูก shebang
        let lib_dir = python_root.join("lib");
        if let Ok(read_dir) = fs::read_dir(&lib_dir) {
            for entry in read_dir.flatten() {
                let p = entry.path();
                if p.file_name()
                    .and_then(|n| n.to_str())
                    .map(|n| n.starts_with("python"))
                    .unwrap_or(false)
                {
                    let node_bin = p.join("site-packages").join("nodejs_wheel").join("bin");
                    if node_bin.is_dir() {
                        entries.push(node_bin);
                    }
                }
            }
        }
        entries.push(python_root.join("bin"));
        entries.push(user_base.join("bin"));
    }

    entries.extend(minimal_system_dirs());
    env::join_paths(entries).unwrap_or_else(|_| OsString::new())
}

const HOST_ENV_VARS_TO_STRIP: &[&str] = &[
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "PYTHONUSERBASE",
    "PYTHONEXECUTABLE",
    "VIRTUAL_ENV",
    "CONDA_PREFIX",
    "CONDA_DEFAULT_ENV",
    "CONDA_SHLVL",
    "CONDA_PYTHON_EXE",
    "CONDA_EXE",
    "CONDA_PROMPT_MODIFIER",
    "UV_PROJECT_ENVIRONMENT",
    "UV_PYTHON",
    "PIP_REQUIRE_VIRTUALENV",
    "PIP_USER",
    "PIP_CONFIG_FILE",
    "JUPYTER_PATH",
    "JUPYTER_CONFIG_DIR",
    "MARIMO_CONFIG_PATH",
    "PYTHONSAFEPATH",
    "PYTHONPYCACHEPREFIX",
    "PIP_NO_INDEX",
    "PIP_TARGET",
    "PIP_PREFIX",
    "PIP_CACHE_DIR",
    "UV_CACHE_DIR",
    "UV_SYSTEM_PYTHON",
    "UV_NO_CACHE",
    "UV_OFFLINE",
];

/// มี `truststore` ใน runtime หรือไม่ (ให้ pip ใช้ certificate store ของ Windows/องค์กร)
fn runtime_has_truststore(runtime_dir: &Path) -> bool {
    let python_root = runtime_dir.join("python");
    if python_root
        .join("Lib")
        .join("site-packages")
        .join("truststore")
        .is_dir()
    {
        return true;
    }
    fs::read_dir(python_root.join("lib"))
        .map(|rd| {
            rd.flatten()
                .any(|e| e.path().join("site-packages").join("truststore").is_dir())
        })
        .unwrap_or(false)
}

/// หมายเหตุ: proxy (HTTP(S)_PROXY ฯลฯ), PIP_INDEX_URL, SSL_CERT_FILE, REQUESTS_CA_BUNDLE
/// ถูกส่งต่อจากเครื่องหลักโดยตั้งใจ เพื่อให้ `pip` / `uv` ติดตั้งแพ็กเกจผ่านเน็ตองค์กรได้
/// ทุกอย่างที่ติดตั้ง/แคช/ไฟล์ชั่วคราว ถูกชี้ไปที่โฟลเดอร์ข้าง exe (ไม่เขียนลง C:)
pub(crate) fn apply_strict_isolation(cmd: &mut Command, runtime_dir: &Path, dirs: &IsolatedDirs) {
    for key in HOST_ENV_VARS_TO_STRIP {
        cmd.env_remove(key);
    }

    let isolated_path = build_isolated_path(runtime_dir, &dirs.user_base);
    let python_bin = crate::runtime::python_binary_path(runtime_dir);

    cmd.env("PATH", isolated_path)
        // pip ติดตั้งลง user site ใน <cache>/user_site (คงอยู่ข้ามเวอร์ชัน) ไม่ใช่ใน runtimes/<hash>
        .env("PYTHONUSERBASE", &dirs.user_base)
        .env("PIP_USER", "1")
        .env("MARIMO_USER_SITE", &dirs.user_site)
        .env("DO_NOT_TRACK", "1")
        .env("MARIMO_NO_TELEMETRY", "1")
        .env("PIP_DISABLE_PIP_VERSION_CHECK", "1")
        .env("PIP_CACHE_DIR", &dirs.pip_cache)
        // uv: ติดตั้งลง Python ที่ฝังไว้เท่านั้น ไม่ดาวน์โหลด Python เพิ่ม
        .env("UV_CACHE_DIR", &dirs.uv_cache)
        .env("UV_PYTHON", &python_bin)
        .env("UV_SYSTEM_PYTHON", "1")
        .env("UV_PYTHON_DOWNLOADS", "never")
        .env("UV_TLS_CA_STORE", "system")
        .env("UV_LINK_MODE", "copy")
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("XDG_CONFIG_HOME", &dirs.config_home)
        .env("XDG_STATE_HOME", &dirs.state_home)
        .env("XDG_CACHE_HOME", &dirs.cache_home)
        .env("MPLCONFIGDIR", &dirs.mpl_dir)
        .env("RUFF_CACHE_DIR", &dirs.ruff_cache)
        .env("JEDI_CACHE_DIR", &dirs.jedi_cache)
        .env("IPYTHONDIR", &dirs.ipython_dir)
        .env("HOME", &dirs.home)
        .env("USERPROFILE", &dirs.home)
        .env("APPDATA", &dirs.app_data)
        .env("LOCALAPPDATA", &dirs.local_app_data)
        .env("TMPDIR", &dirs.tmp_dir)
        .env("TEMP", &dirs.tmp_dir)
        .env("TMP", &dirs.tmp_dir);

    if runtime_has_truststore(runtime_dir) {
        cmd.env("PIP_USE_FEATURE", "truststore");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn isolated_path_has_only_runtime_and_system_dirs() {
        let rt = Path::new("/tmp/fake_rt");
        let res = build_isolated_path(rt, Path::new("/tmp/fake_user"));
        let list: Vec<PathBuf> = env::split_paths(&res).collect();
        assert!(list[0].starts_with(rt));
        let sys = minimal_system_dirs();
        assert!(
            list.iter()
                .all(|p| p.starts_with(rt) || p.starts_with("/tmp/fake_user") || sys.contains(p))
        );
        #[cfg(windows)]
        {
            let node_idx = list
                .iter()
                .position(|p| p.to_string_lossy().ends_with("nodejs_wheel"))
                .expect("nodejs_wheel missing from PATH");
            let scripts_idx = list
                .iter()
                .position(|p| p.to_string_lossy().ends_with("Scripts") && p.starts_with(rt))
                .expect("Scripts missing from PATH");
            assert!(
                node_idx < scripts_idx,
                "nodejs_wheel must precede Scripts on PATH"
            );
        }
    }

    #[test]
    fn strips_python_vars_but_keeps_network_settings() {
        for k in ["PYTHONPATH", "CONDA_PREFIX", "PIP_NO_INDEX", "UV_OFFLINE"] {
            assert!(HOST_ENV_VARS_TO_STRIP.contains(&k), "{k}");
        }
        // ต้องส่งต่อให้ pip/uv ออกเน็ตผ่าน proxy องค์กรได้
        for k in [
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "https_proxy",
            "PIP_INDEX_URL",
            "SSL_CERT_FILE",
        ] {
            assert!(!HOST_ENV_VARS_TO_STRIP.contains(&k), "{k}");
        }
    }

    #[test]
    fn default_config_uses_pyrefly_and_smooth_autosave() {
        assert!(DEFAULT_MARIMO_TOML.contains("theme = \"dark\""));
        assert!(DEFAULT_MARIMO_TOML.contains("custom_css = [\"~/marimo_custom.css\"]"));
        assert!(DEFAULT_MARIMO_TOML.contains("line_length = 100"));
        assert!(DEFAULT_MARIMO_TOML.contains("autosave_delay = 3000"));
        assert!(DEFAULT_MARIMO_TOML.contains("format_on_save = false"));
        assert!(DEFAULT_MARIMO_TOML.contains("\"cell.format\" = \"Alt-f\""));
        assert!(DEFAULT_MARIMO_TOML.contains("signature_hint_on_typing = true"));
        assert!(DEFAULT_MARIMO_TOML.contains("[diagnostics]"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.pyrefly]\nenabled = true"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.pylsp]\nenabled = false"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.ty]\nenabled = false"));
        assert!(DEFAULT_CUSTOM_CSS.contains("marimo-table"));
        assert!(DEFAULT_CUSTOM_CSS.contains(".output-area"));
        assert!(DEFAULT_CUSTOM_CSS.contains(":not([data-virtual-spacer])"));
    }

    #[test]
    fn ensure_isolated_dirs_writes_and_upgrades_custom_css() {
        let tmp = env::temp_dir().join(format!(
            "mpl-config-test-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        let _ = fs::remove_dir_all(&tmp);

        // จำลองโฟลเดอร์ schema v5 เดิม (ที่มีทั้ง marimo.toml และ marimo_custom.css เก่า)
        let cfg_dir = tmp.join("isolated_env").join("config").join("marimo");
        let home_dir = tmp.join("isolated_env").join("h");
        fs::create_dir_all(&cfg_dir).unwrap();
        fs::create_dir_all(&home_dir).unwrap();
        fs::write(cfg_dir.join("marimo.toml"), "[display]\ntheme = \"dark\"\n").unwrap();
        fs::write(home_dir.join(CUSTOM_CSS_FILENAME), "/* old v5 css */").unwrap();
        fs::write(cfg_dir.join(".launcher_config_version"), "5").unwrap();

        let dirs = ensure_isolated_dirs(&tmp, false).expect("upgrade to v6 failed");
        let css_path = dirs.home.join(CUSTOM_CSS_FILENAME);
        assert!(
            css_path.is_file(),
            "custom css must be created in isolated HOME"
        );
        assert!(
            cfg_dir.join("marimo.toml.bak").is_file(),
            "previous config should be backed up"
        );
        assert!(
            dirs.home
                .join(format!("{CUSTOM_CSS_FILENAME}.bak"))
                .is_file(),
            "previous custom css should be backed up"
        );
        assert!(
            fs::read_to_string(&css_path)
                .unwrap()
                .contains("--mpl-output-font-size: 20px;")
        );
        assert!(
            fs::read_to_string(cfg_dir.join("marimo.toml"))
                .unwrap()
                .contains("~/marimo_custom.css")
        );

        // แก้ไข CSS เองแล้วเปิดรอบถัดไปต้องไม่ถูกเขียนทับ
        fs::write(&css_path, "/* user custom */").unwrap();
        let _ = ensure_isolated_dirs(&tmp, false).expect("second run failed");
        assert_eq!(fs::read_to_string(&css_path).unwrap(), "/* user custom */");

        // เมื่อส่ง --reset-config ต้องคืนค่าเริ่มต้นทั้ง marimo.toml และ CSS
        let _ = ensure_isolated_dirs(&tmp, true).expect("reset_config failed");
        assert!(
            fs::read_to_string(&css_path)
                .unwrap()
                .contains("marimo-table")
        );

        let _ = fs::remove_dir_all(&tmp);
    }
}
