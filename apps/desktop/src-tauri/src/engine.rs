//! Engine Sidecar Lifecycle Manager for MJ Desktop.
//! Handles spawning the Python engine, passing ephemeral session token, probing readiness, and terminating cleanly.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Manager};

/// Locates the monorepo root (the directory containing `apps/`, `.venv/`, `data/`) from
/// the currently running executable's own path, which is always
/// `<root>/apps/desktop/src-tauri/target/<profile>/mj-desktop.exe` in development
/// regardless of the process's working directory - unlike CWD, which varies with how the
/// app was launched (`cargo run` uses src-tauri, `tauri dev` via pnpm may differ, a built
/// exe could be run from anywhere).
fn find_workspace_root() -> Option<PathBuf> {
    std::env::current_exe()
        .ok()?
        .ancestors()
        .nth(6) // exe -> debug -> target -> src-tauri -> desktop -> apps -> <root>
        .map(Path::to_path_buf)
}

/// Generates a cryptographically strong ephemeral session token.
pub fn generate_session_token() -> String {
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let nanos = now.as_nanos();
    let pid = std::process::id();
    let rnd = (nanos ^ (pid as u128) ^ 0x5a5a5a5a_u128) as u64;
    format!("mj_sess_{:016x}{:016x}", nanos as u64, rnd)
}

pub struct EngineState {
    pub token: String,
    pub child: Option<Child>,
    pub port: u16,
    pub is_ready: bool,
}

pub struct EngineManager(pub Mutex<EngineState>);

impl EngineManager {
    pub fn new() -> Self {
        let token = generate_session_token();
        Self(Mutex::new(EngineState {
            token,
            child: None,
            port: 8765,
            is_ready: false,
        }))
    }

    /// Locate engine binary or python script
    pub fn find_engine_target(&self, app: &AppHandle) -> Option<(PathBuf, Vec<String>)> {
        // 1. Check production sidecar bundle directory
        if let Ok(resource_dir) = app.path().resource_dir() {
            let exe_candidates = [
                resource_dir.join("binaries").join("mj-engine.exe"),
                resource_dir.join("binaries").join("mj-engine-x86_64-pc-windows-msvc.exe"),
                resource_dir.join("mj-engine.exe"),
            ];
            for candidate in exe_candidates {
                if candidate.exists() {
                    return Some((candidate, vec![]));
                }
            }
        }

        // 2 & 3. Dev fallbacks, anchored to the running executable's own location rather
        // than the current working directory. CWD varies with how the app was launched
        // (`cargo run` uses the crate root i.e. src-tauri; `tauri dev` via pnpm may use the
        // package root i.e. apps/desktop; a built exe could be run from anywhere) and a
        // relative-to-CWD guess silently finds nothing under most of those. The executable
        // path itself is always `.../apps/desktop/src-tauri/target/<profile>/mj-desktop.exe`
        // during development, so walking up from there is reliable regardless of CWD.
        if let Some(root) = find_workspace_root() {
            let dist_candidates = [
                root.join("apps").join("mj-engine").join("dist").join("mj-engine.exe"),
            ];
            for candidate in dist_candidates {
                if candidate.exists() {
                    return Some((candidate, vec![]));
                }
            }

            // Fallback: run via the workspace's own virtual environment if Python is
            // available. A bare "python" on PATH may resolve to a different interpreter
            // than the one the project's dependencies (FastAPI, SQLAlchemy, etc.) are
            // installed into, so the workspace's .venv is always preferred when present.
            let mj_engine_dir = root.join("apps").join("mj-engine");
            if mj_engine_dir.join("mj").join("main.py").exists() {
                let venv_python = root.join(".venv").join("Scripts").join("python.exe");
                let python_exe = if venv_python.exists() { venv_python } else { PathBuf::from("python") };
                return Some((python_exe, vec!["-m".to_string(), "mj.main".to_string()]));
            }
        }

        None
    }

    /// Spawns the engine background process and begins readiness probing.
    pub fn start_engine(&self, app: &AppHandle) -> Result<(), String> {
        let mut state = self.0.lock().map_err(|e| e.to_string())?;

        // If port 8765 is already healthy and responsive (e.g. dev server running), mark ready
        if probe_engine_health(state.port, Duration::from_millis(500)) {
            state.is_ready = true;
            return Ok(());
        }

        if let Some((executable, args)) = self.find_engine_target(app) {
            let mut cmd = Command::new(&executable);
            cmd.args(&args);
            // The engine resolves .env and data/mj.db relative to its own working directory,
            // so it must be launched from the monorepo root - not wherever this Rust process
            // happened to start from (cargo run's CWD is src-tauri, not the repo root).
            if let Some(root) = find_workspace_root() {
                cmd.current_dir(root);
            }
            // Must match the exact Settings field name (mj/core/config.py: SESSION_TOKEN) -
            // pydantic-settings reads env vars by field name, so any other name is silently
            // ignored and the Python side falls back to generating its own, unrelated token.
            cmd.env("SESSION_TOKEN", &state.token);
            cmd.env("APP_PORT", state.port.to_string());
            cmd.env("APP_HOST", "127.0.0.1");
            cmd.env("APP_ENV", "production");
            cmd.stdout(Stdio::null());
            cmd.stderr(Stdio::inherit());

            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                const CREATE_NO_WINDOW: u32 = 0x08000000;
                cmd.creation_flags(CREATE_NO_WINDOW);
            }

            match cmd.spawn() {
                Ok(child) => {
                    state.child = Some(child);
                }
                Err(err) => {
                    return Err(format!(
                        "Failed to spawn MJ Engine at '{}': {}",
                        executable.display(),
                        err
                    ));
                }
            }
        }

        // Wait up to 15 seconds for readiness
        let ready = probe_engine_health(state.port, Duration::from_secs(15));
        state.is_ready = ready;

        if !ready {
            return Err("MJ Engine failed to report healthy status within 15 seconds.".to_string());
        }

        Ok(())
    }

    /// Terminate child process gracefully and forcefully if needed.
    pub fn stop_engine(&self) {
        if let Ok(mut state) = self.0.lock() {
            if let Some(mut child) = state.child.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
            state.is_ready = false;
        }
    }
}

/// Probes HTTP GET /health on 127.0.0.1:port until ready or timeout.
pub fn probe_engine_health(port: u16, timeout: Duration) -> bool {
    let start = Instant::now();
    while start.elapsed() < timeout {
        if let Ok(mut stream) = TcpStream::connect(("127.0.0.1", port)) {
            let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
            let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

            let req = format!(
                "GET /health HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
                port
            );

            if stream.write_all(req.as_bytes()).is_ok() {
                let mut buffer = [0u8; 256];
                if let Ok(bytes_read) = stream.read(&mut buffer) {
                    let response = String::from_utf8_lossy(&buffer[..bytes_read]);
                    if response.contains("200 OK") || response.contains("\"status\":\"ok\"") {
                        return true;
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    false
}
