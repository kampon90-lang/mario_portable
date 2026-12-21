mod config;
mod runtime;

use std::{
    env, fs,
    net::{Ipv4Addr, SocketAddr, TcpListener},
    path::PathBuf,
    process::{Child, Command, ExitStatus, Stdio},
};

use crate::{
    config::{IsolatedDirs, apply_strict_isolation, ensure_isolated_dirs},
    runtime::{
        CacheOpts, describe_runtime_source, prepare_embedded_runtime, remove_cache,
        remove_user_packages, resolve_cache_root,
    },
};

#[cfg(windows)]
mod ctrl_guard {
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn SetConsoleCtrlHandler(
            handler_routine: Option<unsafe extern "system" fn(u32) -> i32>,
            add: i32,
        ) -> i32;
    }

    unsafe extern "system" fn ignore_ctrl_c(_ctrl_type: u32) -> i32 {
        1
    }

    pub(crate) fn install() {
        unsafe {
            let _ = SetConsoleCtrlHandler(Some(ignore_ctrl_c), 1);
        }
    }
}

#[cfg(unix)]
mod ctrl_guard {
    const SIGINT: i32 = 2;

    unsafe extern "C" {
        fn signal(sig: i32, handler: usize) -> usize;
    }

    extern "C" fn noop_sigint(_sig: i32) {}

    pub(crate) fn install() {
        unsafe {
            let _ = signal(SIGINT, noop_sigint as *const () as usize);
        }
    }
}

/// ผูกโปรเซสลูกเข้ากับวงจรชีวิตของ Launcher:
/// - Windows: ใช้ Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) เพื่อให้เมื่อผู้ใช้ปิดหน้าต่าง
///   Console หรือฆ่า Launcher แล้วโปรเซสลูกทั้งหมด (python / marimo / node / pyrefly) ปิดตามทันที
/// - Linux: ใช้ `prctl(PR_SET_PDEATHSIG, SIGTERM)`
#[cfg(windows)]
mod child_guard {
    use std::{
        ffi::c_void,
        mem,
        os::windows::io::AsRawHandle,
        process::{Child, Command},
        ptr,
    };

    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: u32 = 9;
    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x0000_2000;

    #[repr(C)]
    #[derive(Default)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: u32,
        affinity: usize,
        priority_class: u32,
        scheduling_class: u32,
    }

    #[repr(C)]
    #[derive(Default)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    #[derive(Default)]
    pub(super) struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn CreateJobObjectW(lp_job_attributes: *mut c_void, lp_name: *const u16) -> *mut c_void;
        fn SetInformationJobObject(
            h_job: *mut c_void,
            job_object_information_class: u32,
            lp_job_object_information: *const c_void,
            cb_job_object_information_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: *mut c_void, h_process: *mut c_void) -> i32;
        fn CloseHandle(h_object: *mut c_void) -> i32;
    }

    pub(crate) struct ChildGuard {
        handle: *mut c_void,
    }

    impl ChildGuard {
        pub(crate) fn configure(_cmd: &mut Command) {}

        pub(crate) fn create() -> Option<Self> {
            unsafe {
                let job = CreateJobObjectW(ptr::null_mut(), ptr::null());
                if job.is_null() {
                    return None;
                }
                let mut info = JobObjectExtendedLimitInformation::default();
                info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let ok = SetInformationJobObject(
                    job,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    (&info as *const JobObjectExtendedLimitInformation).cast::<c_void>(),
                    mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
                );
                if ok == 0 {
                    let _ = CloseHandle(job);
                    return None;
                }
                Some(Self { handle: job })
            }
        }

        pub(crate) fn attach(child: &Child) -> Option<Self> {
            let guard = Self::create()?;
            unsafe {
                let _ = AssignProcessToJobObject(guard.handle, child.as_raw_handle());
            }
            Some(guard)
        }
    }

    impl Drop for ChildGuard {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe {
                    let _ = CloseHandle(self.handle);
                }
            }
        }
    }
}

#[cfg(target_os = "linux")]
mod child_guard {
    use std::{
        os::unix::process::CommandExt,
        process::{Child, Command},
    };

    const PR_SET_PDEATHSIG: i32 = 1;
    const SIGTERM: usize = 15;

    unsafe extern "C" {
        fn prctl(option: i32, arg2: usize, arg3: usize, arg4: usize, arg5: usize) -> i32;
    }

    pub(crate) struct ChildGuard;

    impl ChildGuard {
        pub(crate) fn configure(cmd: &mut Command) {
            unsafe {
                cmd.pre_exec(|| {
                    let _ = prctl(PR_SET_PDEATHSIG, SIGTERM, 0, 0, 0);
                    Ok(())
                });
            }
        }

        pub(crate) fn attach(_child: &Child) -> Option<Self> {
            Some(Self)
        }
    }
}

#[cfg(all(unix, not(target_os = "linux")))]
mod child_guard {
    use std::process::{Child, Command};

    pub(crate) struct ChildGuard;

    impl ChildGuard {
        pub(crate) fn configure(_cmd: &mut Command) {}
        pub(crate) fn attach(_child: &Child) -> Option<Self> {
            None
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
enum LaunchAction {
    Help,
    Version,
    Doctor,
    Python(Vec<String>),
    /// `uv <args>` — `uv pip install` จะถูกเติม `--target <user site>` ให้ติดตั้งลงที่ถาวร
    Uv(Vec<String>),
    Marimo {
        subcommand: String,
        rest: Vec<String>,
        requested_port: Option<u16>,
        no_browser: bool,
        reset_config: bool,
    },
    /// อาร์กิวเมนต์ไม่ถูกต้อง — แจ้งข้อความแล้วออกด้วยรหัส 2
    Invalid(String),
}

const MARIMO_SUBCOMMANDS: &[&str] = &[
    "edit",
    "run",
    "new",
    "export",
    "convert",
    "tutorial",
    "check",
    "config",
    "env",
    "development",
];

/// ตัวเลือกของ Launcher เอง (ไม่ใช่ของ Marimo) ที่ต้องแยกออกก่อน parse
#[derive(Debug, Default, PartialEq, Eq)]
struct GlobalOpts {
    cache: CacheOpts,
    uninstall: bool,
    reset_packages: bool,
}

/// ดึง `--cache-dir <p>` / `--cache-dir=<p>` / `--portable` / `--uninstall` ออกจากอาร์กิวเมนต์
/// หยุดสแกนเมื่อเจอ `python` หรือ `--` (ส่วนที่เหลือเป็นของ Python/Marimo ทั้งหมด)
fn extract_global_opts(args: &[String]) -> Result<(GlobalOpts, Vec<String>), String> {
    let mut opts = GlobalOpts::default();
    let mut out: Vec<String> = Vec::new();
    if let Some(first) = args.first() {
        out.push(first.clone());
    }
    let mut i = 1;
    while i < args.len() {
        let a = args[i].as_str();
        if a == "python" || a == "pip" || a == "uv" || a == "--" {
            out.extend(args[i..].iter().cloned());
            break;
        }
        if a == "--portable" {
            opts.cache.portable = true;
        } else if a == "--reset-packages" {
            opts.reset_packages = true;
        } else if a == "--uninstall" {
            opts.uninstall = true;
        } else if a == "--cache-dir" {
            match args.get(i + 1) {
                Some(v) if !v.is_empty() => {
                    opts.cache.dir = Some(PathBuf::from(v));
                    i += 1;
                }
                _ => return Err("--cache-dir ต้องตามด้วยพาธโฟลเดอร์".to_string()),
            }
        } else if let Some(v) = a.strip_prefix("--cache-dir=") {
            if v.is_empty() {
                return Err("--cache-dir ต้องตามด้วยพาธโฟลเดอร์".to_string());
            }
            opts.cache.dir = Some(PathBuf::from(v));
        } else {
            out.push(args[i].clone());
        }
        i += 1;
    }
    Ok((opts, out))
}

fn parse_port(value: &str) -> Result<u16, String> {
    value
        .parse::<u16>()
        .map_err(|_| format!("ค่าพอร์ตไม่ถูกต้อง: '{value}' (ต้องเป็นตัวเลข 0-65535)"))
}

fn parse_args(args: &[String]) -> LaunchAction {
    let env_port = env::var("PORT").ok().and_then(|s| s.parse::<u16>().ok());

    if args.len() <= 1 {
        return LaunchAction::Marimo {
            subcommand: "edit".to_string(),
            rest: Vec::new(),
            requested_port: env_port,
            no_browser: false,
            reset_config: false,
        };
    }

    match args[1].as_str() {
        "-h" | "--help" => return LaunchAction::Help,
        "-V" | "--version" => return LaunchAction::Version,
        "doctor" => return LaunchAction::Doctor,
        "python" => return LaunchAction::Python(args[2..].to_vec()),
        "pip" => {
            let mut v = vec!["-m".to_string(), "pip".to_string()];
            v.extend(args[2..].iter().cloned());
            return LaunchAction::Python(v);
        }
        "uv" => return LaunchAction::Uv(args[2..].to_vec()),
        _ => {}
    }

    let mut subcommand = "edit".to_string();
    let mut start_idx = 1;
    if MARIMO_SUBCOMMANDS.contains(&args[1].as_str()) {
        subcommand = args[1].clone();
        start_idx = 2;
    }

    let mut requested_port = env_port;
    let mut no_browser = false;
    let mut reset_config = false;
    let mut rest = Vec::new();

    let mut i = start_idx;
    while i < args.len() {
        let a = args[i].as_str();
        match a {
            "--" => {
                // ส่งที่เหลือให้ Marimo ตรง ๆ (เช่น อาร์กิวเมนต์ของ notebook)
                rest.extend(args[i..].iter().cloned());
                break;
            }
            "--no-browser" => no_browser = true,
            "--reset-config" => reset_config = true,
            "-p" | "--port" => match args.get(i + 1) {
                Some(v) => match parse_port(v) {
                    Ok(p) => {
                        requested_port = Some(p);
                        i += 1;
                    }
                    Err(e) => return LaunchAction::Invalid(e),
                },
                None => return LaunchAction::Invalid(format!("{a} ต้องตามด้วยเลขพอร์ต")),
            },
            _ => {
                if let Some(v) = a.strip_prefix("--port=") {
                    match parse_port(v) {
                        Ok(p) => requested_port = Some(p),
                        Err(e) => return LaunchAction::Invalid(e),
                    }
                } else {
                    rest.push(args[i].clone());
                }
            }
        }
        i += 1;
    }

    LaunchAction::Marimo {
        subcommand,
        rest,
        requested_port,
        no_browser,
        reset_config,
    }
}

fn should_run_headless(no_browser_flag: bool) -> bool {
    let base = no_browser_flag || env::var_os("CI").is_some();
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        base || (env::var_os("DISPLAY").is_none() && env::var_os("WAYLAND_DISPLAY").is_none())
    }
    #[cfg(not(all(unix, not(target_os = "macos"))))]
    {
        base
    }
}

fn pick_available_port(requested: Option<u16>) -> Result<u16, String> {
    if let Some(p) = requested {
        let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, p));
        let listener = TcpListener::bind(addr)
            .map_err(|e| format!("พอร์ต 127.0.0.1:{p} ไม่ว่างหรือไม่สามารถใช้งานได้: {e}"))?;
        let port = listener.local_addr().map(|a| a.port()).unwrap_or(p);
        drop(listener);
        return Ok(port);
    }

    let default_addr = SocketAddr::from((Ipv4Addr::LOCALHOST, 8765));
    if let Ok(listener) = TcpListener::bind(default_addr) {
        drop(listener);
        return Ok(8765);
    }

    let fallback = SocketAddr::from((Ipv4Addr::LOCALHOST, 0));
    let listener = TcpListener::bind(fallback)
        .map_err(|e| format!("ไม่สามารถหาพอร์ตว่างบน 127.0.0.1 ได้: {e}"))?;
    let port = listener
        .local_addr()
        .map(|a| a.port())
        .map_err(|e| format!("อ่านเลขพอร์ตไม่สำเร็จ: {e}"))?;
    drop(listener);
    Ok(port)
}

fn print_help() {
    println!(
        "Marimo Portable Launcher v{}\n\
สภาพแวดล้อม Python + Marimo (SQL/LSP) + Polars + DuckDB + GIS แบบพกพา ออฟไลน์ 100%\n\
แยกขาดจาก Python, Library, PATH และ Config ของเครื่องหลัก (ไม่ autoload ไลบรารี — เรียก import เองใน Cell)\n\
\n\
วิธีใช้งาน:\n\
  marimo-portable-launcher                       เปิด Marimo Editor (พอร์ต 8765 หรือพอร์ตว่าง)\n\
  marimo-portable-launcher <file.py>             เปิดไฟล์ Notebook ที่ระบุ\n\
  marimo-portable-launcher run <file.py>         เปิดโหมด App (ซ่อนโค้ดสำหรับผู้ใช้งานทั่วไป)\n\
  marimo-portable-launcher export html <in> -o <out.html>\n\
  marimo-portable-launcher convert <old.ipynb> -o <new.py>\n\
  marimo-portable-launcher python <script.py>    รันสคริปต์ Python ด้วย Runtime พกพา\n\
  marimo-portable-launcher doctor                ตรวจสอบสภาพแวดล้อม, พาธแยก, แพ็กเกจ และ proxy\n\
\n\
ตัวเลือกเพิ่มเติม:\n\
  -p, --port <PORT>     กำหนดพอร์ต localhost (ค่าเริ่มต้น 8765) รองรับ --port=PORT\n\
      --no-browser      ไม่เปิดเว็บเบราว์เซอร์อัตโนมัติ (ส่ง --headless ให้ Marimo)\n\
      --reset-config    รีเซ็ตไฟล์ marimo.toml ในสภาพแวดล้อมแยกกลับเป็นค่าเริ่มต้น\n\
      --                ส่งอาร์กิวเมนต์ที่เหลือให้ Marimo ตรง ๆ\n\
  -h, --help            แสดงคำแนะนำนี้\n\
  -V, --version         แสดงเวอร์ชันโปรแกรม\n\
\n\
สำหรับเครื่องที่ล็อกนโยบาย (AppLocker ฯลฯ):\n\
      --cache-dir <DIR> แตก Runtime และเก็บ Config ในโฟลเดอร์ที่อนุญาต (หรือตั้ง MARIMO_PORTABLE_HOME)\n\
      --portable        บังคับเก็บในโฟลเดอร์ marimo-portable-data ข้างไฟล์ exe (ค่าเริ่มต้นอยู่แล้ว\n\
                        ถ้าเขียนได้) — Runtime, Config, แคช, TEMP และแพ็กเกจที่ pip/uv ติดตั้ง\n\
                        จะอยู่ในที่นี้ทั้งหมด ไม่เขียนลง C:\n\
\n\
ติดตั้งไลบรารีเพิ่ม (ต้องมีอินเทอร์เน็ต/proxy ขององค์กร):\n\
  marimo-portable-launcher pip install <package>                  (= python -m pip; ลงที่ถาวร)\n\
  marimo-portable-launcher uv pip install <package>               (ลงที่ถาวรเช่นกัน)\n\
      --reset-packages  ลบแพ็กเกจที่ติดตั้งเพิ่มทั้งหมด (เหลือเฉพาะที่มากับ Runtime)\n\
  แพ็กเกจที่ติดตั้งเพิ่มอยู่ใน marimo-portable-data/user_site และไม่หายเมื่ออัปเดตเวอร์ชัน\n\
  ตัวแปร proxy / PIP_INDEX_URL / SSL_CERT_FILE ของเครื่องจะถูกส่งต่อให้ pip และ uv\n\
      --uninstall       ลบ Runtime ที่แตกแล้วและ Config แยกทั้งหมด (ไม่ลบไฟล์ของคุณ)",
        env!("CARGO_PKG_VERSION")
    );
}

fn die(msg: impl std::fmt::Display) -> ! {
    eprintln!("{msg}");
    std::process::exit(1);
}

/// `uv pip install ...` → เติม `--target <user site>` (ถ้าผู้ใช้ไม่ได้ระบุเอง) เพื่อให้แพ็กเกจ
/// ไปอยู่ที่เดียวกับ `pip --user` และไม่หายเมื่ออัปเดตเวอร์ชัน (uv ไม่มี env สำหรับ --user)
fn uv_install_args(mut args: Vec<String>, user_site: &std::path::Path) -> Vec<String> {
    let is_pip_install = args.first().map(String::as_str) == Some("pip")
        && args.get(1).map(String::as_str) == Some("install");
    let has_target = args.iter().any(|a| {
        a == "--target"
            || a == "-t"
            || a.starts_with("--target=")
            || a == "--system"
            || a == "--python"
            || a == "-p"
    });
    if is_pip_install && !has_target {
        args.insert(2, "--target".to_string());
        args.insert(3, user_site.display().to_string());
    }
    args
}

/// รหัสออกของโปรเซสลูก — ถ้าถูกฆ่าด้วย signal จะไม่รายงานว่าสำเร็จ
fn exit_code_of(status: ExitStatus) -> i32 {
    if let Some(code) = status.code() {
        return code;
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;
        if let Some(sig) = status.signal() {
            return 128 + sig;
        }
    }
    1
}

fn start_runtime(
    cache: &CacheOpts,
    reset_config: bool,
) -> (std::path::PathBuf, std::path::PathBuf, IsolatedDirs) {
    let (cache_root, runtime_dir, python_bin) = match prepare_embedded_runtime(cache) {
        Ok(v) => v,
        Err(err) => die(format!("เกิดข้อผิดพลาดในการเตรียม Runtime: {err}")),
    };
    let iso_dirs = match ensure_isolated_dirs(&cache_root, reset_config) {
        Ok(d) => d,
        Err(err) => die(format!("เกิดข้อผิดพลาดในการเตรียม Config แยก: {err}")),
    };
    (runtime_dir, python_bin, iso_dirs)
}

fn run_child(
    python_bin: &std::path::Path,
    args: &[String],
    runtime_dir: &std::path::Path,
    iso_dirs: &IsolatedDirs,
) -> ! {
    ctrl_guard::install();
    let mut cmd = Command::new(python_bin);
    cmd.args(args);
    apply_strict_isolation(&mut cmd, runtime_dir, iso_dirs);
    child_guard::ChildGuard::configure(&mut cmd);
    cmd.stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit());

    let mut child: Child = match cmd.spawn() {
        Ok(c) => c,
        Err(err) => die(format!("ไม่สามารถเปิดโปรเซส Python Runtime ได้: {err}")),
    };
    let _job_guard = child_guard::ChildGuard::attach(&child);
    match child.wait() {
        Ok(status) => std::process::exit(exit_code_of(status)),
        Err(err) => die(format!("เกิดข้อผิดพลาดขณะรอโปรเซสปิดตัว: {err}")),
    }
}

const DOCTOR_PY_SCRIPT: &str = r#"
import importlib, os, pathlib, shutil, subprocess, sys, tempfile

print(f"Python       : {sys.version.split()[0]} ({sys.executable})")
print(f"CWD          : {os.getcwd()}")
print(f"TEMP         : {tempfile.gettempdir()}")
print(f"HOME         : {os.path.expanduser('~')}")
print(f"LOCALAPPDATA : {os.environ.get('LOCALAPPDATA', '(unset)')}")
print(f"USER_SITE    : {os.environ.get('MARIMO_USER_SITE', '(unset)')}")
print("PATH         :")
for p in os.environ.get("PATH", "").split(os.pathsep):
    if p:
        print(f"  - {p}")
print("sys.path     :")
for p in sys.path:
    print(f"  - {p or '(cwd)'}")

ok = True
print("\n[Libraries]")
for mod in ("marimo", "polars", "duckdb", "pyarrow", "geopandas", "scipy", "sklearn", "statsmodels", "altair", "matplotlib", "jedi", "truststore", "pip", "etl_helpers"):
    try:
        m = importlib.import_module(mod)
        ver = getattr(m, "__version__", "ok")
        print(f"  OK   {mod:<13} {ver}")
    except Exception as exc:
        ok = False
        print(f"  FAIL {mod:<13} {exc}")

print("\n[CLI Tools]")
for tool in ("node", "pyrefly", "ruff", "uv"):
    exe = shutil.which(tool)
    if not exe:
        ok = False
        print(f"  FAIL {tool:<10} missing on PATH")
        continue
    try:
        ver = subprocess.check_output([exe, "--version"], text=True, stderr=subprocess.STDOUT).strip()
        print(f"  OK   {tool:<10} {ver} ({exe})")
    except Exception as exc:
        ok = False
        print(f"  FAIL {tool:<10} {exc}")

print("\n[Smart Completion Patch]")
try:
    import marimo
    from marimo._runtime import complete as mo_complete
    marimo_root = pathlib.Path(marimo.__file__).resolve().parent
    be_ok = hasattr(mo_complete, "_mp_fast_file_path_completions") and hasattr(mo_complete, "_mp_fast_key_or_column_completions")
    bundles = list((marimo_root / "_static" / "assets").glob("cells-*.js"))
    fe_ok = bool(bundles) and "MARIMO_PORTABLE_SMART_COMPLETION_V2" in bundles[0].read_text(encoding="utf-8")
    print(f"  Backend (complete.py) : {'OK (V2)' if be_ok else 'MISSING'}")
    print(f"  Frontend (cells-*.js) : {'OK (V2)' if fe_ok else 'MISSING'}")
    if not (be_ok and fe_ok):
        ok = False
except Exception as exc:
    ok = False
    print(f"  FAIL {exc}")

sys.exit(0 if ok else 1)
"#;

fn run_doctor(cache: &CacheOpts) -> ! {
    println!("======================================================");
    println!(
        "Marimo Portable Launcher Doctor v{} ({}/{})",
        env!("CARGO_PKG_VERSION"),
        env::consts::OS,
        env::consts::ARCH
    );
    println!("======================================================");
    if let Ok(exe) = env::current_exe() {
        println!("Executable   : {}", exe.display());
    }
    match describe_runtime_source() {
        Ok(src) => println!("Source       : {src}"),
        Err(e) => println!("Source       : ERROR ({e})"),
    }
    match resolve_cache_root(cache) {
        Ok(root) => println!("Cache Root   : {}", root.display()),
        Err(e) => die(format!("Cache Root   : ERROR ({e})")),
    }

    let (runtime_dir, python_bin, iso_dirs) = start_runtime(cache, false);
    let marimo_toml = iso_dirs.config_home.join("marimo").join("marimo.toml");
    let schema_ver = fs::read_to_string(
        iso_dirs
            .config_home
            .join("marimo")
            .join(".launcher_config_version"),
    )
    .map(|s| s.trim().to_string())
    .unwrap_or_else(|_| "unknown".to_string());
    println!("Runtime Dir  : {}", runtime_dir.display());
    println!(
        "Marimo TOML  : {} (schema v{schema_ver})",
        marimo_toml.display()
    );
    println!("User Site    : {}", iso_dirs.user_site.display());

    println!("\n[Network / Proxy / SSL Env (inherited from host)]");
    let mut any_net = false;
    for key in [
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "PIP_INDEX_URL",
        "SSL_CERT_FILE",
        "REQUESTS_CA_BUNDLE",
    ] {
        if let Ok(val) = env::var(key)
            && !val.is_empty()
        {
            println!("  {key} = {val}");
            any_net = true;
        }
    }
    if !any_net {
        println!("  (none — direct internet / OS default certificates)");
    }

    println!("\n[Embedded Isolated Python Check]");
    let args = vec![
        "-B".to_string(),
        "-X".to_string(),
        "utf8".to_string(),
        "-c".to_string(),
        DOCTOR_PY_SCRIPT.to_string(),
    ];
    run_child(&python_bin, &args, &runtime_dir, &iso_dirs);
}

fn main() {
    let raw_args: Vec<String> = env::args().collect();
    let (global, args) = match extract_global_opts(&raw_args) {
        Ok(v) => v,
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2);
        }
    };

    if global.reset_packages {
        match resolve_cache_root(&global.cache).and_then(|root| remove_user_packages(&root)) {
            Ok(()) => {
                println!("ล้างแพ็กเกจที่ติดตั้งเพิ่มเรียบร้อย (เหลือเฉพาะที่มากับ Runtime)");
                return;
            }
            Err(e) => die(e),
        }
    }

    if global.uninstall {
        match resolve_cache_root(&global.cache).and_then(|root| remove_cache(&root)) {
            Ok(()) => {
                println!("ถอนการติดตั้งข้อมูลที่แตกไว้เรียบร้อย");
                return;
            }
            Err(e) => die(e),
        }
    }

    match parse_args(&args) {
        LaunchAction::Help => print_help(),
        LaunchAction::Version => println!("marimo-portable-launcher {}", env!("CARGO_PKG_VERSION")),
        LaunchAction::Doctor => run_doctor(&global.cache),
        LaunchAction::Invalid(msg) => {
            eprintln!("{msg}");
            std::process::exit(2);
        }
        LaunchAction::Python(py_args) => {
            let (runtime_dir, python_bin, iso_dirs) = start_runtime(&global.cache, false);
            let mut full: Vec<String> = ["-X", "utf8"].iter().map(|s| s.to_string()).collect();
            full.extend(py_args);
            run_child(&python_bin, &full, &runtime_dir, &iso_dirs);
        }
        LaunchAction::Uv(uv_args) => {
            let (runtime_dir, python_bin, iso_dirs) = start_runtime(&global.cache, false);
            let mut full: Vec<String> = ["-X", "utf8", "-m", "uv"]
                .iter()
                .map(|s| s.to_string())
                .collect();
            full.extend(uv_install_args(uv_args, &iso_dirs.user_site));
            run_child(&python_bin, &full, &runtime_dir, &iso_dirs);
        }
        LaunchAction::Marimo {
            subcommand,
            rest,
            requested_port,
            no_browser,
            reset_config,
        } => {
            let (runtime_dir, python_bin, iso_dirs) = start_runtime(&global.cache, reset_config);

            let is_server_cmd = matches!(subcommand.as_str(), "edit" | "run" | "new" | "tutorial");
            let mut marimo_args: Vec<String> = ["-X", "utf8", "-m", "marimo"]
                .iter()
                .map(|s| s.to_string())
                .collect();
            marimo_args.push(subcommand.clone());

            // ตัวเลือกของ Launcher ต้องมาก่อน "--" (ถ้ามี) ไม่เช่นนั้น Marimo จะมองเป็นอาร์กิวเมนต์ notebook
            let split = rest.iter().position(|a| a == "--").unwrap_or(rest.len());
            let (opts_part, tail_part) = rest.split_at(split);

            if is_server_cmd {
                let has_host = opts_part
                    .iter()
                    .any(|a| a == "--host" || a.starts_with("--host="));
                if !has_host {
                    marimo_args.push("--host".to_string());
                    marimo_args.push("127.0.0.1".to_string());
                }

                let port = match pick_available_port(requested_port) {
                    Ok(p) => p,
                    Err(err) => die(err),
                };
                marimo_args.push("--port".to_string());
                marimo_args.push(port.to_string());

                let has_headless = opts_part.iter().any(|a| a == "--headless");
                if should_run_headless(no_browser) && !has_headless {
                    marimo_args.push("--headless".to_string());
                }

                println!("======================================================");
                println!("Marimo Portable Launcher (Isolated Runtime — No Host Env)");
                println!("โหมด: marimo {subcommand} | ที่อยู่: http://127.0.0.1:{port}");
                println!("Config แยกที่: {}", iso_dirs.config_home.display());
                println!("(กด Ctrl + C เพื่อปิดเซิร์ฟเวอร์อย่างปลอดภัย)");
                println!("======================================================");
            }

            marimo_args.extend(opts_part.iter().cloned());
            marimo_args.extend(tail_part.iter().cloned());

            run_child(&python_bin, &marimo_args, &runtime_dir, &iso_dirs);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn v(items: &[&str]) -> Vec<String> {
        items.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn parse_default_args_starts_marimo_edit() {
        let args = v(&["marimo-portable-launcher"]);
        match parse_args(&args) {
            LaunchAction::Marimo {
                subcommand,
                rest,
                no_browser,
                ..
            } => {
                assert_eq!(subcommand, "edit");
                assert!(rest.is_empty());
                assert!(!no_browser);
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn parse_file_arg_defaults_to_edit_with_file() {
        let args = v(&[
            "marimo-portable-launcher",
            "analysis.py",
            "--port",
            "9123",
            "--no-browser",
        ]);
        match parse_args(&args) {
            LaunchAction::Marimo {
                subcommand,
                rest,
                requested_port,
                no_browser,
                ..
            } => {
                assert_eq!(subcommand, "edit");
                assert_eq!(rest, vec!["analysis.py"]);
                assert_eq!(requested_port, Some(9123));
                assert!(no_browser);
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn pip_and_uv_subcommands() {
        assert_eq!(
            parse_args(&v(&["bin", "pip", "install", "tqdm"])),
            LaunchAction::Python(v(&["-m", "pip", "install", "tqdm"]))
        );
        assert_eq!(
            parse_args(&v(&["bin", "uv", "pip", "install", "tqdm"])),
            LaunchAction::Uv(v(&["pip", "install", "tqdm"]))
        );
        // `--cache-dir` ของ pip ต้องไม่ถูก launcher ดึงไปใช้
        let (g, rest) =
            extract_global_opts(&v(&["bin", "pip", "install", "--cache-dir", "x"])).unwrap();
        assert!(g.cache.dir.is_none());
        assert_eq!(rest, v(&["bin", "pip", "install", "--cache-dir", "x"]));
    }

    #[test]
    fn uv_install_gets_persistent_target() {
        let site = std::path::Path::new("/data/user_site/site-packages");
        let out = uv_install_args(v(&["pip", "install", "tqdm"]), site);
        assert_eq!(
            out,
            v(&[
                "pip",
                "install",
                "--target",
                "/data/user_site/site-packages",
                "tqdm"
            ])
        );
        // ผู้ใช้ระบุ --target เอง หรือคำสั่งอื่น → ไม่แตะ
        let own = v(&["pip", "install", "--target", "x", "tqdm"]);
        assert_eq!(uv_install_args(own.clone(), site), own);
        let list = v(&["pip", "list"]);
        assert_eq!(uv_install_args(list.clone(), site), list);
    }

    #[test]
    fn parse_run_and_python_subcommands() {
        let run_args = v(&["bin", "run", "app.py"]);
        match parse_args(&run_args) {
            LaunchAction::Marimo {
                subcommand, rest, ..
            } => {
                assert_eq!(subcommand, "run");
                assert_eq!(rest, vec!["app.py"]);
            }
            other => panic!("unexpected: {other:?}"),
        }

        let py_args = v(&["bin", "python", "-c", "print(1)"]);
        assert_eq!(
            parse_args(&py_args),
            LaunchAction::Python(vec!["-c".to_string(), "print(1)".to_string()])
        );
    }

    #[test]
    fn parse_port_equals_form() {
        match parse_args(&v(&["bin", "a.py", "--port=9001"])) {
            LaunchAction::Marimo {
                rest,
                requested_port,
                ..
            } => {
                assert_eq!(requested_port, Some(9001));
                assert_eq!(rest, vec!["a.py"]);
            }
            other => panic!("unexpected: {other:?}"),
        }
    }

    #[test]
    fn invalid_port_is_rejected() {
        assert!(matches!(
            parse_args(&v(&["bin", "-p", "abc"])),
            LaunchAction::Invalid(_)
        ));
        assert!(matches!(
            parse_args(&v(&["bin", "--port=99999"])),
            LaunchAction::Invalid(_)
        ));
        assert!(matches!(
            parse_args(&v(&["bin", "--port"])),
            LaunchAction::Invalid(_)
        ));
    }

    #[test]
    fn double_dash_passes_rest_through() {
        match parse_args(&v(&[
            "bin",
            "run",
            "app.py",
            "--",
            "--port",
            "x",
            "--no-browser",
        ])) {
            LaunchAction::Marimo {
                rest, no_browser, ..
            } => {
                assert_eq!(rest, v(&["app.py", "--", "--port", "x", "--no-browser"]));
                assert!(!no_browser);
            }
            other => panic!("unexpected: {other:?}"),
        }
    }

    #[test]
    fn global_opts_are_extracted() {
        let (g, rest) = extract_global_opts(&v(&[
            "bin",
            "--cache-dir",
            "D:\\allowed",
            "app.py",
            "--portable",
        ]))
        .unwrap();
        assert_eq!(g.cache.dir, Some(PathBuf::from("D:\\allowed")));
        assert!(g.cache.portable);
        assert!(!g.uninstall);
        assert_eq!(rest, v(&["bin", "app.py"]));

        let (g, rest) = extract_global_opts(&v(&["bin", "--cache-dir=/x", "--uninstall"])).unwrap();
        assert_eq!(g.cache.dir, Some(PathBuf::from("/x")));
        assert!(g.uninstall);
        assert_eq!(rest, v(&["bin"]));
    }

    #[test]
    fn global_opts_stop_at_python_and_double_dash() {
        let (g, rest) = extract_global_opts(&v(&["bin", "python", "--portable", "x.py"])).unwrap();
        assert!(!g.cache.portable);
        assert_eq!(rest, v(&["bin", "python", "--portable", "x.py"]));

        let (g, rest) =
            extract_global_opts(&v(&["bin", "run", "a.py", "--", "--uninstall"])).unwrap();
        assert!(!g.uninstall);
        assert_eq!(rest, v(&["bin", "run", "a.py", "--", "--uninstall"]));
    }

    #[test]
    fn cache_dir_requires_value() {
        assert!(extract_global_opts(&v(&["bin", "--cache-dir"])).is_err());
        assert!(extract_global_opts(&v(&["bin", "--cache-dir="])).is_err());
    }

    #[test]
    fn parse_doctor_subcommand() {
        assert_eq!(parse_args(&v(&["bin", "doctor"])), LaunchAction::Doctor);
    }

    #[cfg(windows)]
    #[test]
    fn windows_job_object_creates_with_kill_on_close() {
        #[cfg(target_pointer_width = "64")]
        assert_eq!(
            std::mem::size_of::<child_guard::JobObjectExtendedLimitInformation>(),
            144
        );
        let guard = child_guard::ChildGuard::create();
        assert!(
            guard.is_some(),
            "CreateJobObjectW / SetInformationJobObject failed"
        );
    }
}
