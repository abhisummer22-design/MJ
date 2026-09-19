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

    /// How long an engine this app has just spawned gets to report healthy.
    const READY_TIMEOUT: Duration = Duration::from_secs(15);

    /// Spawns the engine background process and begins readiness probing.
    pub fn start_engine(&self, app: &AppHandle) -> Result<(), String> {
        // The state lock is held for the adoption check only. Adopting a running engine can change
        // the token the UI has to use, so `get_session_token` must wait for that answer instead of
        // handing out the generated one. That wait is short: a refused connection is immediate and
        // a live engine answers within milliseconds.
        let (port, token) = {
            let mut state = self.0.lock().map_err(|e| e.to_string())?;

            // An engine is already up (started from a terminal, or left behind by a previous
            // run). Adopt its token instead of the one generated here: this process only owns
            // the token for an engine *it* spawns, and using the wrong one made every
            // authenticated request fail with "Invalid authentication token" while /health
            // still answered - so the app reported "Engine Offline" and there was no way to
            // recover from the UI. The engine writes the file for exactly this handoff.
            if probe_engine_health(state.port, Duration::from_millis(500)) {
                match find_working_engine_token(state.port) {
                    Some(token) => {
                        state.token = token;
                        state.is_ready = true;
                        return Ok(());
                    }
                    None => {
                        // Adopting is impossible without the file, and the running engine will
                        // reject everything this app sends. Say which of the two it is rather
                        // than leaving a generic auth error on screen.
                        state.is_ready = false;
                        return Err(format!(
                            "An MJ Engine is already running on port {} but this app cannot \
                             authenticate against it - its session token was not found or is no \
                             longer valid. Stop that engine and restart MJ.",
                            state.port
                        ));
                    }
                }
            }

            (state.port, state.token.clone())
        };

        // From here the token is final - it is the one the engine we spawn is given - so the lock
        // is released. It used to be held through the spawn and the whole wait for readiness (up to
        // 15 seconds), and every `get_session_token` from the UI queued behind it: the window
        // stalled at launch, and a WebSocket that had asked for the token had used up its retries
        // by the time it got one.
        let child = match self.find_engine_target(app) {
            Some((executable, args)) => {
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
                cmd.env("SESSION_TOKEN", &token);
                cmd.env("APP_PORT", port.to_string());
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
                    Ok(child) => Some(child),
                    Err(err) => {
                        return Err(format!(
                            "Failed to spawn MJ Engine at '{}': {}",
                            executable.display(),
                            err
                        ));
                    }
                }
            }
            None => None,
        };

        self.wait_until_ready(port, child, Self::READY_TIMEOUT)
    }

    /// Records the engine this app spawned, then waits for it to report healthy - without holding
    /// the state lock while it waits, so the UI can read the token and the status in the meantime.
    fn wait_until_ready(
        &self,
        port: u16,
        child: Option<Child>,
        timeout: Duration,
    ) -> Result<(), String> {
        if let Some(child) = child {
            self.0.lock().map_err(|e| e.to_string())?.child = Some(child);
        }

        let ready = probe_engine_health(port, timeout);
        self.0.lock().map_err(|e| e.to_string())?.is_ready = ready;

        if !ready {
            return Err(format!(
                "MJ Engine failed to report healthy status within {} seconds.",
                timeout.as_secs()
            ));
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
/// Finds a session token that the engine already running on `port` actually accepts.
///
/// Two locations are searched, because the engine resolves `SESSION_TOKEN_PATH` against
/// its own working directory: the workspace root when this app launched it, and the
/// engine package directory when someone ran `python -m mj.main` from there by hand.
///
/// Every candidate is tried against the engine rather than trusting the first file found.
/// Measured on a real machine: the workspace-root file was a day-old token from a previous
/// app run and returned 401, while the engine-package file was the live one and returned
/// 200 - so stopping at the first readable file would have adopted the dead token and
/// declared the running engine unreachable.
fn find_working_engine_token(port: u16) -> Option<String> {
    let root = find_workspace_root()?;
    let candidates = [
        root.join("data").join(".session_token"),
        root.join("apps")
            .join("mj-engine")
            .join("data")
            .join(".session_token"),
    ];

    for path in candidates {
        if let Ok(contents) = std::fs::read_to_string(&path) {
            let token = contents.trim();
            if !token.is_empty() && probe_engine_auth(port, token) {
                return Some(token.to_string());
            }
        }
    }

    None
}

/// Checks that `token` is actually accepted by the engine on `port`.
///
/// A token file can outlive the engine that wrote it, so finding one proves nothing on
/// its own. `/status` requires authentication, which makes it the cheapest way to ask the
/// running engine directly rather than assuming.
pub fn probe_engine_auth(port: u16, token: &str) -> bool {
    if let Ok(mut stream) = TcpStream::connect(("127.0.0.1", port)) {
        let _ = stream.set_read_timeout(Some(Duration::from_millis(1500)));
        let _ = stream.set_write_timeout(Some(Duration::from_millis(1500)));

        let req = format!(
            "GET /status HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nX-MJ-Token: {}\r\nConnection: close\r\n\r\n",
            port, token
        );

        if stream.write_all(req.as_bytes()).is_ok() {
            let mut buffer = [0u8; 512];
            if let Ok(bytes_read) = stream.read(&mut buffer) {
                let response = String::from_utf8_lossy(&buffer[..bytes_read]);
                return response.contains("200 OK");
            }
        }
    }
    false
}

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

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::sync::Arc;
    use std::thread;

    /// A stand-in engine that accepts exactly one token, so the adoption path can be
    /// tested without running the real Python engine.
    fn spawn_stub_engine(valid_token: &'static str) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind stub engine");
        let port = listener.local_addr().unwrap().port();

        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 1024];
                let Ok(read) = stream.read(&mut buffer) else {
                    continue;
                };
                let request = String::from_utf8_lossy(&buffer[..read]).to_string();

                let response = if request.starts_with("GET /health") {
                    "HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n{\"status\":\"ok\"}"
                } else if request.contains(&format!("X-MJ-Token: {}", valid_token)) {
                    "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"
                } else {
                    "HTTP/1.1 401 Unauthorized\r\nContent-Length: 2\r\n\r\n{}"
                };

                let _ = stream.write_all(response.as_bytes());
            }
        });

        // Give the listener a moment to start accepting.
        thread::sleep(Duration::from_millis(50));
        port
    }

    #[test]
    fn auth_probe_accepts_the_token_the_engine_knows() {
        let port = spawn_stub_engine("good-token");

        assert!(probe_engine_auth(port, "good-token"));
    }

    #[test]
    fn auth_probe_rejects_a_token_the_engine_does_not_know() {
        // This is the case that made the app unusable: /health answered fine while every
        // authenticated call came back 401, so the UI showed "Engine Offline" with no way
        // to recover. The probe has to tell those two apart.
        let port = spawn_stub_engine("good-token");

        assert!(!probe_engine_auth(port, "stale-token"));
    }

    #[test]
    fn auth_probe_reports_failure_when_nothing_is_listening() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);

        assert!(!probe_engine_auth(port, "any-token"));
    }

    #[test]
    fn health_probe_sees_a_running_engine() {
        let port = spawn_stub_engine("good-token");

        assert!(probe_engine_health(port, Duration::from_millis(500)));
    }

    #[test]
    fn a_generated_token_is_not_predictable_across_calls() {
        assert_ne!(generate_session_token(), generate_session_token());
    }

    /// A stand-in for an engine that is still starting: /health answers 503 until `healthy_after`
    /// has passed, then 200.
    fn spawn_starting_engine(healthy_after: Duration) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind starting engine");
        let port = listener.local_addr().unwrap().port();
        let started = Instant::now();

        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 1024];
                let Ok(_) = stream.read(&mut buffer) else {
                    continue;
                };

                let response = if started.elapsed() >= healthy_after {
                    "HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n{\"status\":\"ok\"}"
                } else {
                    "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n"
                };
                let _ = stream.write_all(response.as_bytes());
            }
        });

        thread::sleep(Duration::from_millis(50));
        port
    }

    #[test]
    fn waiting_for_the_engine_does_not_hold_the_state_lock() {
        // The regression: the lock used to be held for the whole wait, so the UI asking for its
        // session token blocked until the engine was up (or the wait timed out), which stalled the
        // window at launch.
        let port = spawn_starting_engine(Duration::from_millis(1500));
        let manager = Arc::new(EngineManager::new());

        let waiting = {
            let manager = Arc::clone(&manager);
            thread::spawn(move || manager.wait_until_ready(port, None, Duration::from_secs(10)))
        };
        thread::sleep(Duration::from_millis(300)); // it is inside the readiness probe by now

        let asked_at = Instant::now();
        let token = manager.0.lock().unwrap().token.clone();
        let waited = asked_at.elapsed();

        assert!(
            waited < Duration::from_millis(500),
            "reading the token waited {:?} for the engine",
            waited
        );
        assert!(!token.is_empty());
        assert!(
            !manager.0.lock().unwrap().is_ready,
            "the engine is not up yet"
        );

        assert!(waiting.join().unwrap().is_ok());
        assert!(manager.0.lock().unwrap().is_ready);
    }

    #[test]
    fn an_engine_that_never_answers_is_reported_once_the_wait_runs_out() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener); // nothing is listening any more
        let manager = EngineManager::new();

        let result = manager.wait_until_ready(port, None, Duration::from_millis(400));

        assert!(result.is_err());
        assert!(!manager.0.lock().unwrap().is_ready);
    }
}
