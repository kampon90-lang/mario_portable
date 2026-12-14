use std::{
    env,
    ffi::OsString,
    fs,
    path::{Path, PathBuf},
    process::Command,
};

const CONFIG_SCHEMA_VERSION: &str = "3";

const DEFAULT_MARIMO_TOML: &str = r#"# Isolated config managed by marimo-portable-launcher (schema v3 - pyrefly)
# ไม่ยุ่งกับ ~/.marimo.toml หรือ Environment ของเครื่องหลัก

[display]
theme = "dark"

[formatting]
line_length = 100

[completion]
activate_on_typing = true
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

pub(crate) struct IsolatedDirs {
    pub(crate) config_home: PathBuf,
    pub(crate) state_home: PathBuf,
    pub(crate) cache_home: PathBuf,
    pub(crate) mpl_dir: PathBuf,
    pub(crate) ruff_cache: PathBuf,
    pub(crate) jedi_cache: PathBuf,
    pub(crate) ipython_dir: PathBuf,
}

pub(crate) fn ensure_isolated_dirs(cache_root: &Path, reset_config: bool) -> Result<IsolatedDirs, String> {
    let env_root = cache_root.join("isolated_env");
    let config_home = env_root.join("config");
    let state_home = env_root.join("state");
    let cache_home = env_root.join("cache");
    let mpl_dir = cache_home.join("matplotlib");
    let ruff_cache = cache_home.join("ruff");
    let jedi_cache = cache_home.join("jedi");
    let ipython_dir = config_home.join("ipython");
    let marimo_cfg_dir = config_home.join("marimo");

    for dir in [
        &config_home,
        &state_home,
        &cache_home,
        &mpl_dir,
        &ruff_cache,
        &jedi_cache,
        &ipython_dir,
        &marimo_cfg_dir,
    ] {
        fs::create_dir_all(dir)
            .map_err(|e| format!("สร้างโฟลเดอร์สภาพแวดล้อมแยก {} ไม่สำเร็จ: {e}", dir.display()))?;
    }

    let marimo_toml = marimo_cfg_dir.join("marimo.toml");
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

    Ok(IsolatedDirs {
        config_home,
        state_home,
        cache_home,
        mpl_dir,
        ruff_cache,
        jedi_cache,
        ipython_dir,
    })
}

/// ตรวจว่า path ของ host น่าจะเป็นโฟลเดอร์ Python/Conda/Venv ภายนอกหรือไม่ เพื่อตัดออกจาก PATH
fn is_host_python_env_path(path: &Path) -> bool {
    let lower = path.to_string_lossy().to_ascii_lowercase();
    let env_markers = [
        "conda",
        "miniconda",
        "anaconda",
        "mambaforge",
        "miniforge",
        "pyenv",
        "poetry",
        "pipenv",
        "virtualenvs",
        "\\.venv",
        "/.venv",
        "\\venv\\",
        "/venv/",
        "\\python3",
        "\\python2",
        "\\programs\\python",
    ];
    if env_markers.iter().any(|m| lower.contains(m)) {
        return true;
    }
    false
}

/// สร้าง PATH แบบแยกขาด: นำโฟลเดอร์ Python/Scripts และ Node.js ที่ฝังไว้ขึ้นหน้าสุด
/// และกรอง Python/Conda ของเครื่องหลักออก
pub(crate) fn build_isolated_path(runtime_dir: &Path, existing_path: Option<&OsString>) -> OsString {
    let python_root = runtime_dir.join("python");
    let mut entries: Vec<PathBuf> = Vec::new();

    #[cfg(windows)]
    {
        entries.push(python_root.join("Scripts"));
        entries.push(
            python_root
                .join("Lib")
                .join("site-packages")
                .join("nodejs_wheel"),
        );
        entries.push(python_root.join("Library").join("bin"));
        entries.push(python_root);
    }

    #[cfg(not(windows))]
    {
        entries.push(python_root.join("bin"));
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
    }

    if let Some(raw_path) = existing_path {
        for p in env::split_paths(raw_path) {
            if !p.as_os_str().is_empty() && !is_host_python_env_path(&p) {
                entries.push(p);
            }
        }
    }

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
];

pub(crate) fn apply_strict_isolation(cmd: &mut Command, runtime_dir: &Path, dirs: &IsolatedDirs) {
    for key in HOST_ENV_VARS_TO_STRIP {
        cmd.env_remove(key);
    }

    let existing_path = env::var_os("PATH");
    let isolated_path = build_isolated_path(runtime_dir, existing_path.as_ref());
    let python_root = runtime_dir.join("python");

    cmd.env("PATH", isolated_path)
        .env("VIRTUAL_ENV", &python_root)
        .env("PYTHONNOUSERSITE", "1")
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .env("XDG_CONFIG_HOME", &dirs.config_home)
        .env("XDG_STATE_HOME", &dirs.state_home)
        .env("XDG_CACHE_HOME", &dirs.cache_home)
        .env("MPLCONFIGDIR", &dirs.mpl_dir)
        .env("RUFF_CACHE_DIR", &dirs.ruff_cache)
        .env("JEDI_CACHE_DIR", &dirs.jedi_cache)
        .env("IPYTHONDIR", &dirs.ipython_dir);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn host_python_env_filter_catches_conda_and_venv() {
        assert!(is_host_python_env_path(Path::new(r"C:\Users\me\miniconda3\Scripts")));
        assert!(is_host_python_env_path(Path::new(r"C:\Users\me\AppData\Local\Programs\Python\Python312")));
        assert!(is_host_python_env_path(Path::new("/home/user/proj/.venv/bin")));
        assert!(!is_host_python_env_path(Path::new(r"C:\Windows\System32")));
        assert!(!is_host_python_env_path(Path::new("/usr/bin")));
    }

    #[test]
    fn isolated_path_prepends_embedded_runtime() {
        let rt = Path::new("/tmp/fake_rt");
        let joined = env::join_paths([
            PathBuf::from("/usr/bin"),
            PathBuf::from("/opt/anaconda3/bin"),
        ])
        .unwrap();
        let res = build_isolated_path(rt, Some(&joined));
        let list: Vec<PathBuf> = env::split_paths(&res).collect();
        assert!(list[0].starts_with(rt));
        assert!(!list.iter().any(|p| p.to_string_lossy().contains("anaconda3")));
    }

    #[test]
    fn default_config_uses_pyrefly_and_smooth_autosave() {
        assert!(DEFAULT_MARIMO_TOML.contains("theme = \"dark\""));
        assert!(DEFAULT_MARIMO_TOML.contains("line_length = 100"));
        assert!(DEFAULT_MARIMO_TOML.contains("autosave_delay = 3000"));
        assert!(DEFAULT_MARIMO_TOML.contains("format_on_save = false"));
        assert!(DEFAULT_MARIMO_TOML.contains("\"cell.format\" = \"Alt-f\""));
        assert!(DEFAULT_MARIMO_TOML.contains("[diagnostics]"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.pyrefly]\nenabled = true"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.pylsp]\nenabled = false"));
        assert!(DEFAULT_MARIMO_TOML.contains("[language_servers.ty]\nenabled = false"));
    }
}
