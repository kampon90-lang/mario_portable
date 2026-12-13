mod config;
mod runtime;

use std::{
    env,
    net::{Ipv4Addr, SocketAddr, TcpListener},
    process::{Command, Stdio},
};

use crate::{
    config::{apply_strict_isolation, ensure_isolated_dirs},
    runtime::prepare_embedded_runtime,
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

#[derive(Debug, PartialEq, Eq)]
enum LaunchAction {
    Help,
    Version,
    Python(Vec<String>),
    Marimo {
        subcommand: String,
        rest: Vec<String>,
        requested_port: Option<u16>,
        no_browser: bool,
        reset_config: bool,
    },
}

const MARIMO_SUBCOMMANDS: &[&str] = &[
    "edit", "run", "new", "export", "convert", "tutorial", "check", "config", "env", "development",
];

fn parse_args(args: &[String]) -> LaunchAction {
    if args.len() <= 1 {
        return LaunchAction::Marimo {
            subcommand: "edit".to_string(),
            rest: Vec::new(),
            requested_port: env::var("PORT").ok().and_then(|s| s.parse::<u16>().ok()),
            no_browser: false,
            reset_config: false,
        };
    }

    match args[1].as_str() {
        "-h" | "--help" => return LaunchAction::Help,
        "-V" | "--version" => return LaunchAction::Version,
        "python" => return LaunchAction::Python(args[2..].to_vec()),
        _ => {}
    }

    let mut subcommand = "edit".to_string();
    let mut start_idx = 1;
    if MARIMO_SUBCOMMANDS.contains(&args[1].as_str()) {
        subcommand = args[1].clone();
        start_idx = 2;
    }

    let mut requested_port = env::var("PORT").ok().and_then(|s| s.parse::<u16>().ok());
    let mut no_browser = false;
    let mut reset_config = false;
    let mut rest = Vec::new();

    let mut i = start_idx;
    while i < args.len() {
        match args[i].as_str() {
            "--no-browser" => no_browser = true,
            "--reset-config" => reset_config = true,
            "-p" | "--port" => {
                if i + 1 < args.len() {
                    if let Ok(p) = args[i + 1].parse::<u16>() {
                        requested_port = Some(p);
                        i += 2;
                        continue;
                    }
                }
                rest.push(args[i].clone());
            }
            other => rest.push(other.to_string()),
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
    if no_browser_flag || env::var_os("CI").is_some() {
        return true;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        if env::var_os("DISPLAY").is_none() && env::var_os("WAYLAND_DISPLAY").is_none() {
            return true;
        }
    }
    false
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
แยกขาดจาก Python และ Config ของเครื่องหลัก (ไม่ autoload ไลบรารีอัตโนมัติ — เรียก import เองใน Cell)\n\
\n\
วิธีใช้งาน:\n\
  marimo-portable-launcher                       เปิด Marimo Editor (พอร์ต 8765 หรือพอร์ตว่าง)\n\
  marimo-portable-launcher <file.py>             เปิดไฟล์ Notebook ที่ระบุ\n\
  marimo-portable-launcher run <file.py>         เปิดโหมด App (ซ่อนโค้ดสำหรับผู้ใช้งานทั่วไป)\n\
  marimo-portable-launcher export html <in> -o <out.html>\n\
  marimo-portable-launcher convert <old.ipynb> -o <new.py>\n\
  marimo-portable-launcher python <script.py>    รันสคริปต์ Python ด้วย Runtime พกพา\n\
\n\
ตัวเลือกเพิ่มเติม:\n\
  -p, --port <PORT>     กำหนดพอร์ต localhost (ค่าเริ่มต้น 8765)\n\
      --no-browser      ไม่เปิดเว็บเบราว์เซอร์อัตโนมัติ (ส่ง --headless ให้ Marimo)\n\
      --reset-config    รีเซ็ตไฟล์ marimo.toml ในสภาพแวดล้อมแยกกลับเป็นค่าเริ่มต้น\n\
  -h, --help            แสดงคำแนะนำนี้\n\
  -V, --version         แสดงเวอร์ชันโปรแกรม",
        env!("CARGO_PKG_VERSION")
    );
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let action = parse_args(&args);

    match action {
        LaunchAction::Help => {
            print_help();
            return;
        }
        LaunchAction::Version => {
            println!("marimo-portable-launcher {}", env!("CARGO_PKG_VERSION"));
            return;
        }
        LaunchAction::Python(py_args) => {
            let (cache_root, runtime_dir, python_bin) = match prepare_embedded_runtime() {
                Ok(v) => v,
                Err(err) => {
                    eprintln!("เกิดข้อผิดพลาดในการเตรียม Runtime: {err}");
                    std::process::exit(1);
                }
            };
            let iso_dirs = match ensure_isolated_dirs(&cache_root, false) {
                Ok(d) => d,
                Err(err) => {
                    eprintln!("เกิดข้อผิดพลาดในการเตรียม Config แยก: {err}");
                    std::process::exit(1);
                }
            };

            ctrl_guard::install();
            let mut cmd = Command::new(&python_bin);
            cmd.arg("-s").arg("-X").arg("utf8").args(&py_args);
            apply_strict_isolation(&mut cmd, &runtime_dir, &iso_dirs);
            cmd.stdin(Stdio::inherit())
                .stdout(Stdio::inherit())
                .stderr(Stdio::inherit());

            match cmd.status() {
                Ok(status) => std::process::exit(status.code().unwrap_or(0)),
                Err(err) => {
                    eprintln!("ไม่สามารถเรียกใช้งาน Python Runtime ได้: {err}");
                    std::process::exit(1);
                }
            }
        }
        LaunchAction::Marimo {
            subcommand,
            rest,
            requested_port,
            no_browser,
            reset_config,
        } => {
            let (cache_root, runtime_dir, python_bin) = match prepare_embedded_runtime() {
                Ok(v) => v,
                Err(err) => {
                    eprintln!("เกิดข้อผิดพลาดในการเตรียม Runtime: {err}");
                    std::process::exit(1);
                }
            };
            let iso_dirs = match ensure_isolated_dirs(&cache_root, reset_config) {
                Ok(d) => d,
                Err(err) => {
                    eprintln!("เกิดข้อผิดพลาดในการเตรียม Config แยก: {err}");
                    std::process::exit(1);
                }
            };

            let is_server_cmd = matches!(subcommand.as_str(), "edit" | "run" | "new" | "tutorial");
            let mut marimo_args: Vec<String> = vec![
                "-s".to_string(),
                "-X".to_string(),
                "utf8".to_string(),
                "-m".to_string(),
                "marimo".to_string(),
                subcommand.clone(),
            ];

            if is_server_cmd {
                let has_host = rest.iter().any(|a| a == "--host" || a.starts_with("--host="));
                if !has_host {
                    marimo_args.push("--host".to_string());
                    marimo_args.push("127.0.0.1".to_string());
                }

                let port = match pick_available_port(requested_port) {
                    Ok(p) => p,
                    Err(err) => {
                        eprintln!("{err}");
                        std::process::exit(1);
                    }
                };
                marimo_args.push("--port".to_string());
                marimo_args.push(port.to_string());

                let has_headless = rest.iter().any(|a| a == "--headless");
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

            marimo_args.extend(rest);

            ctrl_guard::install();
            let mut cmd = Command::new(&python_bin);
            cmd.args(&marimo_args);
            apply_strict_isolation(&mut cmd, &runtime_dir, &iso_dirs);
            cmd.stdin(Stdio::inherit())
                .stdout(Stdio::inherit())
                .stderr(Stdio::inherit());

            let mut child = match cmd.spawn() {
                Ok(c) => c,
                Err(err) => {
                    eprintln!("ไม่สามารถเปิดโปรเซส Marimo ได้: {err}");
                    std::process::exit(1);
                }
            };

            match child.wait() {
                Ok(status) => std::process::exit(status.code().unwrap_or(0)),
                Err(err) => {
                    eprintln!("เกิดข้อผิดพลาดขณะรอโปรเซส Marimo ปิดตัว: {err}");
                    std::process::exit(1);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_default_args_starts_marimo_edit() {
        let args = vec!["marimo-portable-launcher".to_string()];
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
        let args: Vec<String> = vec![
            "marimo-portable-launcher",
            "analysis.py",
            "--port",
            "9123",
            "--no-browser",
        ]
        .into_iter()
        .map(String::from)
        .collect();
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
    fn parse_run_and_python_subcommands() {
        let run_args: Vec<String> = vec!["bin", "run", "app.py"]
            .into_iter()
            .map(String::from)
            .collect();
        match parse_args(&run_args) {
            LaunchAction::Marimo {
                subcommand, rest, ..
            } => {
                assert_eq!(subcommand, "run");
                assert_eq!(rest, vec!["app.py"]);
            }
            other => panic!("unexpected: {other:?}"),
        }

        let py_args: Vec<String> = vec!["bin", "python", "-c", "print(1)"]
            .into_iter()
            .map(String::from)
            .collect();
        assert_eq!(
            parse_args(&py_args),
            LaunchAction::Python(vec!["-c".to_string(), "print(1)".to_string()])
        );
    }
}
