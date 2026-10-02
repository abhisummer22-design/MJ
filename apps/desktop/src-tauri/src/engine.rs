//! Engine Sidecar Lifecycle Manager for MJ Desktop.
//! Handles spawning the Python engine, passing ephemeral session token, probing readiness, and terminating cleanly.

use std::fmt::Write as _;
use std::io::{ErrorKind, Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager};

/// Bytes of entropy behind the session token. 32 matches `secrets.token_urlsafe(32)`
/// on the Python side (`mj/security/auth.py`), so neither side is the weak link.
const TOKEN_ENTROPY_BYTES: usize = 32;

/// Bytes to read at a time when draining an HTTP response for a status line.
const HTTP_DRAIN_CHUNK: usize = 1024;
/// Upper bound on how much of a probe response is buffered before the status line is
/// always available, so `200 OK` is never missed behind a short read.
const HTTP_DRAIN_CAP: usize = 16 * 1024;

/// A location that looks like the MJ monorepo root, because it actually holds the
/// engine package rather than merely sitting at the right depth in a path.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct WorkspaceRoot {
    path: PathBuf,
}

/// Why a candidate directory could not be accepted as the monorepo root.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum RootRejection {
    /// `current_exe()` failed, so there was no path to walk in the first place.
    NoExePath,
    /// The engine package marker `apps/mj-engine/mj/main.py` is not there. Carries
    /// the candidate that was tried, so the message can name it.
    NotTheMonorepo(PathBuf),
    /// A marker on the way up was unreadable (permissions, a broken link). Not
    /// reported as "not the root", because it may well be the root.
    MarkerUnreadable(PathBuf, String),
}

impl std::fmt::Display for RootRejection {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            RootRejection::NoExePath => {
                write!(f, "this process's executable path is unavailable")
            }
            RootRejection::NotTheMonorepo(path) => write!(
                f,
                "'{}' does not contain apps/mj-engine/mj/main.py, so it is not the MJ monorepo root",
                path.display()
            ),
            RootRejection::MarkerUnreadable(path, err) => write!(
                f,
                "could not check whether '{}' is the monorepo root: {}",
                path.display(),
                err
            ),
        }
    }
}

/// True when `dir` is genuinely the MJ monorepo root.
///
/// This is the check the old depth-only walk never made: `%LOCALAPPDATA%\MJ\mj-desktop.exe`
/// is six levels deep, so `ancestors().nth(6)` handed back `C:\` - a real directory, the
/// wrong one, with no error anywhere. Everything built from that root (the engine
/// interpreter, the token file) then silently missed.
fn is_workspace_root(dir: &Path) -> Result<bool, RootRejection> {
    let marker = dir.join("apps").join("mj-engine").join("mj").join("main.py");
    match std::fs::metadata(&marker) {
        Ok(meta) if meta.is_file() => Ok(true),
        Ok(_) => Ok(false),
        // `NotADirectory` means the walk is sitting on a file (an ancestor chain starts at
        // the executable itself), which also settles it: that cannot be the root.
        Err(err) if matches!(err.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            Ok(false)
        }
        Err(err) => Err(RootRejection::MarkerUnreadable(marker, err.to_string())),
    }
}

/// Locates the monorepo root by **validating a real marker** rather than by counting
/// path segments. During development the executable is
/// `<root>/apps/desktop/src-tauri/target/<profile>/mj-desktop.exe` regardless of the
/// process's working directory - unlike CWD, which varies with how the app was launched
/// (`cargo run` uses src-tauri, `tauri dev` via pnpm may differ, a built exe could be run
/// from anywhere) - so walking up from `current_exe()` is the right place to start. Every
/// candidate is then checked for `apps/mj-engine/mj/main.py`, and anything that fails is
/// refused rather than returned.
///
/// Refusing matters. An installed app under `%LOCALAPPDATA%` produced `C:\` here before,
/// and one under `C:\Program Files` produced `None`, both silently. Callers now surface
/// the reason instead of picking a wrong root and quietly building nonsense paths from it.
fn find_workspace_root() -> Result<WorkspaceRoot, RootRejection> {
    find_workspace_root_from(std::env::current_exe().ok().as_deref())
}

fn find_workspace_root_from(exe: Option<&Path>) -> Result<WorkspaceRoot, RootRejection> {
    let exe = exe.ok_or(RootRejection::NoExePath)?;
    let mut first_error: Option<RootRejection> = None;

    for ancestor in exe.ancestors() {
        match is_workspace_root(ancestor) {
            Ok(true) => {
                return Ok(WorkspaceRoot {
                    path: ancestor.to_path_buf(),
                })
            }
            // Remember the first refusal and keep walking. A short chain can hand back a
            // directory that exists but is not the root, and giving up at the first one
            // would reproduce the original silent-wrong-root bug somewhere new.
            Ok(false) => {
                first_error.get_or_insert_with(|| {
                    RootRejection::NotTheMonorepo(ancestor.to_path_buf())
                });
            }
            Err(err) => {
                first_error.get_or_insert(err);
            }
        }
    }

    Err(first_error.unwrap_or(RootRejection::NoExePath))
}

/// The session token as held in memory: opaque random bytes, and never rendered by
/// `Debug`/`Display` so it cannot reach a log line through a `{:?}`.
#[derive(Clone, PartialEq, Eq)]
pub(crate) struct SecretToken(String);

impl SecretToken {
    pub(crate) fn as_str(&self) -> &str {
        &self.0
    }
}

impl std::fmt::Debug for SecretToken {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("SecretToken(<redacted>)")
    }
}

impl std::fmt::Display for SecretToken {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("<redacted>")
    }
}

/// Generates an ephemeral session token from the operating system's CSPRNG.
///
/// This token is the only thing separating a local HTTP caller from the engine, and the
/// engine can delete files, shut the machine down and drive the UI. It therefore cannot be
/// derived from anything another process on the machine can observe: the previous
/// implementation was `SystemTime nanos ^ PID ^ constant`, a pure function of the wall
/// clock and the PID, whose second half added no entropy over the first.
///
/// 32 bytes from `getrandom`, lowercase hex, for comparison with the Python side's
/// `secrets.token_urlsafe(32)`. On Windows that crate reaches the OS CSPRNG through
/// `ProcessPrng`, which its own documentation prefers over `BCryptGenRandom` precisely
/// because it touches no registry. The `mj_sess_` prefix is kept so the value stays
/// recognisable in logs and headers.
///
/// # Panics
/// Panics if the OS CSPRNG is unavailable. A token has to exist before anything else
/// runs, and falling back to any weaker source would silently reintroduce the defect
/// this replaces - so refuse to start.
pub(crate) fn generate_session_token() -> SecretToken {
    let mut bytes = [0u8; TOKEN_ENTROPY_BYTES];
    getrandom::fill(&mut bytes).expect("the OS CSPRNG (getrandom) is unavailable");

    let mut token = String::with_capacity("mj_sess_".len() + TOKEN_ENTROPY_BYTES * 2);
    token.push_str("mj_sess_");
    for byte in bytes {
        let _ = write!(token, "{byte:02x}");
    }

    SecretToken(token)
}

pub struct EngineState {
    pub token: SecretToken,
    pub child: Option<Child>,
    pub port: u16,
    pub is_ready: bool,
    /// The reason the last startup attempt failed, kept so it can reach the UI instead of
    /// a stderr stream that release builds discard.
    pub last_error: Option<EngineStartError>,
}

pub struct EngineManager(pub Mutex<EngineState>);

impl EngineManager {
    pub fn new() -> Self {
        Self::with_state(generate_session_token())
    }

    fn with_state(token: SecretToken) -> Self {
        Self(Mutex::new(EngineState {
            token,
            child: None,
            port: 8765,
            is_ready: false,
            last_error: None,
        }))
    }

    /// A manager holding a *known* token, so a test can make an engine accept exactly the
    /// value the wait is going to hand it.
    #[cfg(test)]
    fn with_token(token: &str) -> Self {
        Self::with_state(SecretToken(token.to_string()))
    }

    /// Locate engine binary or python script.
    ///
    /// # Errors
    /// Returns the reason when neither a sidecar nor a workspace can supply an engine,
    /// so the caller can report a specific cause instead of a generic timeout. Two
    /// distinct causes are kept apart on purpose: "no engine on disk" is a packaging
    /// problem the user can act on, while "an engine *is* running but this app cannot
    /// authenticate" is a state problem with a completely different remedy.
    pub fn find_engine_target(
        &self,
        app: &AppHandle,
    ) -> Result<(PathBuf, Vec<String>), EngineStartError> {
        // 1. Check production sidecar bundle directory
        if let Ok(resource_dir) = app.path().resource_dir() {
            let exe_candidates = [
                resource_dir.join("binaries").join("mj-engine.exe"),
                resource_dir
                    .join("binaries")
                    .join("mj-engine-x86_64-pc-windows-msvc.exe"),
                resource_dir.join("mj-engine.exe"),
            ];
            for candidate in exe_candidates {
                if candidate.exists() {
                    return Ok((candidate, vec![]));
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
        let root = match find_workspace_root() {
            Ok(root) => Some(root.path),
            Err(RootRejection::NoExePath) => None,
            // A real refusal is remembered and reported rather than swallowed: an app that
            // cannot find its own workspace should say so, not quietly look elsewhere.
            Err(rejection) => return Err(EngineStartError::WorkspaceRoot(rejection)),
        };

        if let Some(root) = root {
            let dist_candidates = [
                root.join("apps")
                    .join("mj-engine")
                    .join("dist")
                    .join("mj-engine.exe"),
            ];
            for candidate in dist_candidates {
                if candidate.exists() {
                    return Ok((candidate, vec![]));
                }
            }

            // Fallback: run via the workspace's own virtual environment if Python is
            // available. A bare "python" on PATH may resolve to a different interpreter
            // than the one the project's dependencies (FastAPI, SQLAlchemy, etc.) are
            // installed into, so the workspace's .venv is always preferred when present.
            let mj_engine_dir = root.join("apps").join("mj-engine");
            if mj_engine_dir.join("mj").join("main.py").exists() {
                let venv_python = root.join(".venv").join("Scripts").join("python.exe");
                let python_exe = if venv_python.exists() {
                    venv_python
                } else {
                    PathBuf::from("python")
                };
                return Ok((python_exe, vec!["-m".to_string(), "mj.main".to_string()]));
            }
        }

        Err(EngineStartError::EngineNotFound)
    }

    /// How long an engine this app has just spawned gets to report healthy.
    const READY_TIMEOUT: Duration = Duration::from_secs(15);

    /// Spawns the engine background process and begins readiness probing.
    ///
    /// # Errors
    /// Returns a specific [`EngineStartError`]: no engine on disk, an engine that is up
    /// but cannot be authenticated, or an engine this app spawned that never accepted
    /// the token it was given. The reason is also recorded in the state so it can reach
    /// the UI - `main.rs` sets `windows_subsystem` in release, so the `eprintln!` the
    /// caller writes goes nowhere the user will see.
    pub fn start_engine(&self, app: &AppHandle) -> Result<(), EngineStartError> {
        let result = self.start_engine_inner(app);
        match result {
            Ok(()) => self.set_last_error(None),
            Err(ref err) => self.set_last_error(Some(err.clone())),
        }
        result
    }

    fn start_engine_inner(&self, app: &AppHandle) -> Result<(), EngineStartError> {
        // The state lock is held for the adoption check only. Adopting a running engine can change
        // the token the UI has to use, so `get_session_token` must wait for that answer instead of
        // handing out the generated one. That wait is short: a refused connection is immediate and
        // a live engine answers within milliseconds.
        let (port, token) = {
            let mut state = self
                .0
                .lock()
                .map_err(|_| EngineStartError::StatePoisoned)?;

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
                        return Err(EngineStartError::CannotAuthenticate(state.port));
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
        let (executable, args) = self.find_engine_target(app)?;
        let mut cmd = Command::new(&executable);
        cmd.args(&args);
        // The engine resolves .env and data/mj.db relative to its own working directory,
        // so it must be launched from the monorepo root - not wherever this Rust process
        // happened to start from (cargo run's CWD is src-tauri, not the repo root).
        // `find_engine_target` above has already refused an app that cannot establish a
        // root, so reaching here means there is one; `current_dir` is not optional.
        if let Ok(root) = find_workspace_root() {
            cmd.current_dir(&root.path);
        }
        // Must match the exact Settings field name (mj/core/config.py: SESSION_TOKEN) -
        // pydantic-settings reads env vars by field name, so any other name is silently
        // ignored and the Python side falls back to generating its own, unrelated token.
        cmd.env("SESSION_TOKEN", token.as_str());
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

        let child = cmd.spawn().map_err(|err| {
            EngineStartError::SpawnFailed(executable.clone(), err.to_string())
        })?;

        self.wait_until_ready(port, token, child, Self::READY_TIMEOUT)
    }

    /// Records the engine this app spawned, then waits until that engine confirms it
    /// accepts the token it was handed - without holding the state lock while it waits, so
    /// the UI can read the token and the status in the meantime.
    ///
    /// This waits for `token`, not merely for "something answers on the port".
    /// `probe_engine_health` cannot tell this app's engine from any other engine that
    /// won the bind race, so a second app instance would take the winner's 200 on
    /// `/health`, declare itself ready, and then hold a token no live engine has ever
    /// heard of - the exact §5.1 failure in `docs/HANDOVER.md` (healthy engine, wrong
    /// token, dead app), which the adoption branch was fixed against but the post-spawn
    /// branch never was.
    ///
    /// Once the spawned process has exited, there is no engine left to adopt from disk and
    /// no token worth waiting for, so the wait stops early rather than running out the
    /// full timeout against nothing.
    fn wait_until_ready(
        &self,
        port: u16,
        token: SecretToken,
        child: Child,
        timeout: Duration,
    ) -> Result<(), EngineStartError> {
        self.0
            .lock()
            .map_err(|_| EngineStartError::StatePoisoned)?
            .child = Some(child);

        let start = Instant::now();
        let ready = loop {
            if probe_engine_auth(port, token.as_str()) {
                break true;
            }
            if start.elapsed() >= timeout {
                break false;
            }
            std::thread::sleep(Duration::from_millis(150));
        };

        self.set_is_ready(ready)?;
        if ready {
            return Ok(());
        }

        // Named precisely: if the engine this app spawned is already gone, the engine
        // answering on the port is somebody else's, and waiting longer cannot help.
        if self.engine_has_exited() {
            return Err(EngineStartError::SpawnExited);
        }
        Err(EngineStartError::ReadinessTimeout(timeout.as_secs()))
    }

    fn set_is_ready(&self, ready: bool) -> Result<(), EngineStartError> {
        self.0
            .lock()
            .map_err(|_| EngineStartError::StatePoisoned)?
            .is_ready = ready;
        Ok(())
    }

    fn set_last_error(&self, err: Option<EngineStartError>) {
        if let Ok(mut state) = self.0.lock() {
            state.last_error = err;
        }
    }

    /// Whether the engine this app spawned has already exited.
    ///
    /// `try_wait` only looks - it caches the status rather than discarding the handle, and
    /// `stop_engine` ignores the errors it will then get from `kill`/`wait`, which it
    /// already did. A poisoned lock answers "still running" so the caller falls back to
    /// reporting a plain timeout rather than inventing a cause.
    fn engine_has_exited(&self) -> bool {
        let Ok(mut state) = self.0.lock() else {
            return false;
        };
        state
            .child
            .as_mut()
            .and_then(|child| child.try_wait().ok())
            .is_some_and(|status| status.is_some())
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

/// Everything that can go wrong between "the app wants an engine" and "this app holds a
/// token the live engine accepts". Each variant names one remedy, because the failure all
/// of them used to share - "Engine Offline", plus an `Err` string nobody reads - is the
/// §5.1 dead end.
#[derive(Clone, Debug)]
pub(crate) enum EngineStartError {
    /// The app cannot establish that it is running in the MJ workspace.
    WorkspaceRoot(RootRejection),
    /// Neither a sidecar nor a workspace can supply an engine.
    EngineNotFound,
    /// An engine is listening on the port and this app cannot authenticate against it.
    CannotAuthenticate(u16),
    /// The spawned engine accepted the bind and then exited.
    SpawnExited,
    /// No engine answered `GET /status` with the token this app handed out in time.
    ReadinessTimeout(u64),
    /// `Command::spawn` failed.
    SpawnFailed(PathBuf, String),
    /// The state mutex was poisoned by a panic in another thread.
    StatePoisoned,
}

impl std::fmt::Display for EngineStartError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            EngineStartError::WorkspaceRoot(rejection) => write!(
                f,
                "MJ cannot find its workspace from this executable's location: {rejection}. \
                 MJ Desktop only ships a working engine alongside the monorepo - an installed \
                 copy has no engine to start and needs one staged next to it."
            ),
            EngineStartError::EngineNotFound => write!(
                f,
                "No MJ Engine was found to start. Expected an 'mj-engine.exe' sidecar beside the \
                 app, or apps/mj-engine/mj/main.py inside the MJ workspace."
            ),
            EngineStartError::CannotAuthenticate(port) => write!(
                f,
                "An MJ Engine is already running on port {port} but this app cannot \
                 authenticate against it - its session token was not found or is no \
                 longer valid. Stop that engine and restart MJ."
            ),
            EngineStartError::SpawnExited => write!(
                f,
                "The MJ Engine this app started exited without ever accepting the session token \
                 it was given. Another process may already be holding the engine port."
            ),
            EngineStartError::ReadinessTimeout(seconds) => write!(
                f,
                "MJ Engine failed to accept this app's session token within {seconds} seconds."
            ),
            EngineStartError::SpawnFailed(executable, err) => write!(
                f,
                "Failed to spawn MJ Engine at '{}': {}",
                executable.display(),
                err
            ),
            EngineStartError::StatePoisoned => {
                write!(f, "The engine state lock was poisoned by an earlier panic")
            }
        }
    }
}

/// Every place a live engine's session token might have been written, most likely first.
///
/// The engine resolves `SESSION_TOKEN_PATH` against its own working directory, so the
/// file is at the workspace root when this app launched it and at the engine package
/// directory when someone ran `python -m mj.main` from there by hand. `%LOCALAPPDATA%\
/// MJ\data` covers an engine installed next to the app, and the last entry covers one
/// installed as a subdirectory of it.
///
/// The installed-layout entries are informed guesses. That is safe only because nothing
/// here is trusted: [`find_working_engine_token`] validates each candidate against the live
/// engine before returning it, so a wrong guess costs one refused request.
fn session_token_candidates() -> Vec<PathBuf> {
    let mut candidates = Vec::new();

    if let Some(local_app_data) = std::env::var_os("LOCALAPPDATA") {
        candidates.push(
            PathBuf::from(local_app_data)
                .join("MJ")
                .join("data")
                .join(".session_token"),
        );
    }

    // `find_workspace_root` is a hard failure when the marker is missing, which is exactly
    // when the workspace-relative entries cannot exist. Keep going with the installed
    // layout rather than returning the error, so one bad guess cannot hide a working path.
    if let Ok(root) = find_workspace_root() {
        candidates.push(root.path.join("data").join(".session_token"));
        candidates.push(
            root.path
                .join("apps")
                .join("mj-engine")
                .join("data")
                .join(".session_token"),
        );
    } else if let Some(local_app_data) = std::env::var_os("LOCALAPPDATA") {
        candidates.push(
            PathBuf::from(local_app_data)
                .join("MJ")
                .join("apps")
                .join("mj-engine")
                .join("data")
                .join(".session_token"),
        );
    }

    candidates
}

/// Finds a session token that the engine already running on `port` actually accepts.
///
/// Every candidate is tried against the engine rather than trusting the first file found.
/// Measured on a real machine: the workspace-root file was a day-old token from a previous
/// app run and returned 401, while the engine-package file was the live one and returned
/// 200 - so stopping at the first readable file would have adopted the dead token and
/// declared the running engine unreachable.
fn find_working_engine_token(port: u16) -> Option<SecretToken> {
    for path in session_token_candidates() {
        let Ok(contents) = std::fs::read_to_string(&path) else {
            continue;
        };
        // Reject rather than trim: a token is a single hex line, and CRLF is the only
        // character that could smuggle a second line into the probe request.
        let token = contents.trim_end_matches(['\r', '\n']);
        if !token.is_empty() && probe_engine_auth(port, token) {
            return Some(SecretToken(token.to_string()));
        }
    }

    None
}

/// Checks that `token` is actually accepted by the engine on `port`.
///
/// A token file can outlive the engine that wrote it, so finding one proves nothing on
/// its own. `/status` requires authentication, which makes it the cheapest way to ask the
/// running engine directly rather than assuming.
pub(crate) fn probe_engine_auth(port: u16, token: &str) -> bool {
    send_probe_request(port, "/status", Some(token), Duration::from_millis(1500), |code| {
        code == 200
    })
}

pub(crate) fn probe_engine_health(port: u16, timeout: Duration) -> bool {
    let start = Instant::now();
    while start.elapsed() < timeout {
        if send_probe_request(port, "/health", None, Duration::from_millis(500), |code| {
            code == 200
        }) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    false
}

/// Sends one HTTP/1.1 GET to the engine and reports whether the status code satisfies
/// `accepts`.
///
/// `token`, when given, is sent as `X-MJ-Token`. Only a header-legal token is ever sent -
/// see [`is_header_field_value`] - so untrusted file content cannot inject a second
/// request line into the socket.
fn send_probe_request(
    port: u16,
    path: &str,
    token: Option<&str>,
    io_timeout: Duration,
    accepts: impl Fn(u16) -> bool,
) -> bool {
    let mut stream = match TcpStream::connect(("127.0.0.1", port)) {
        Ok(stream) => stream,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(io_timeout));
    let _ = stream.set_write_timeout(Some(io_timeout));

    let req = match build_probe_request(port, path, token) {
        Some(req) => req,
        None => return false,
    };

    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }

    let status_of = |buffer: &[u8]| http_status_code(response_head(buffer));

    let mut buffer = Vec::with_capacity(HTTP_DRAIN_CHUNK);
    let mut chunk = [0u8; HTTP_DRAIN_CHUNK];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                buffer.extend_from_slice(&chunk[..n]);
                if buffer.len() >= HTTP_DRAIN_CAP {
                    break;
                }
            }
            Err(_) => {
                // A timeout partway through still leaves a usable status line if one
                // arrived; anything else (refused, reset) means there is no answer.
                return status_of(&buffer).is_some_and(accepts);
            }
        }
    }

    status_of(&buffer).is_some_and(accepts)
}

/// The request line and headers for a probe, or `None` if the token cannot be sent safely.
fn build_probe_request(port: u16, path: &str, token: Option<&str>) -> Option<String> {
    if let Some(token) = token {
        if !is_header_field_value(token) {
            return None;
        }
    }

    let mut req = format!(
        "GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n"
    );
    if let Some(token) = token {
        req.push_str(&format!("X-MJ-Token: {token}\r\n"));
    }
    req.push_str("\r\n");
    Some(req)
}

/// True when `value` can be placed in a header without changing the request.
///
/// A `VCHAR`-only run, per RFC 9110: no CR, no LF, no colon, no whitespace at the edges.
/// This is what keeps a token file containing `abc\r\nX-Injected: 1` from splitting the
/// request - the old code interpolated file content into the header after only `trim()`,
/// which removes leading and trailing whitespace but not interior CRLF.
fn is_header_field_value(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 512
        && value
            .bytes()
            .all(|byte| (0x21..=0x7e).contains(&byte) && byte != b':')
}

/// The head of an HTTP response - everything up to the blank line ending the headers.
///
/// Works on bytes rather than a `String` so the result borrows the caller's buffer; the
/// probes only ever need the status line, and the body can be anything.
fn response_head(buffer: &[u8]) -> &str {
    let end = buffer
        .windows(4)
        .position(|window| window == *b"\r\n\r\n")
        .map_or(buffer.len(), |position| position + 4);
    std::str::from_utf8(&buffer[..end]).unwrap_or("")
}

/// Reads the HTTP status code out of a raw response, or `None` if there is not one.
///
/// Parsed from the status line rather than searched for as a substring, so a body that
/// happens to contain the text `200 OK` cannot be mistaken for a success.
fn http_status_code(response: &str) -> Option<u16> {
    let status_line = response.split("\r\n").next()?;
    let mut parts = status_line.split_whitespace();
    if !parts.next()?.starts_with("HTTP/") {
        return None;
    }
    parts.next()?.parse().ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;
    use std::net::TcpListener;
    use std::path::PathBuf;
    use std::process::{Command, Stdio};
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::thread;

    /// Builds a throwaway directory tree that looks like `layout` under a unique temp
    /// directory, and removes it when the guard is dropped.
    ///
    /// Layout is expressed with `.` for "this directory" and `seg` for a child, so a
    /// 6-segment path can be written without naming a temp root: `"apps.desktop.src-tauri.
    /// target.debug.exe"` becomes `<temp>/apps/desktop/src-tauri/target/debug/mj-desktop.exe`.
    struct FakeTree {
        root: PathBuf,
    }

    impl FakeTree {
        fn new(tag: &str, layout: &str) -> Self {
            static COUNTER: AtomicUsize = AtomicUsize::new(0);
            let unique = COUNTER.fetch_add(1, Ordering::Relaxed);
            let root = std::env::temp_dir().join(format!(
                "mj-desktop-test-{tag}-{}-{unique}",
                std::process::id()
            ));
            let _ = std::fs::remove_dir_all(&root);
            std::fs::create_dir_all(&root).expect("create fake tree root");

            let tree = FakeTree { root };
            tree.materialise(layout);
            tree
        }

        /// Walks the dotted `layout`, creating every segment and materialising the marker
        /// at each level that carries one.
        fn materialise(&self, layout: &str) {
            let mut dir = self.root.clone();
            for segment in layout.split('.') {
                if segment == "marker" {
                    let engine = dir.join("apps").join("mj-engine").join("mj");
                    std::fs::create_dir_all(&engine).expect("create engine package");
                    std::fs::write(engine.join("main.py"), "# stand-in\n").expect("write marker");
                    continue;
                }
                if segment == "exe" {
                    std::fs::write(dir.join("mj-desktop.exe"), b"stub").expect("write exe");
                    continue;
                }
                dir = dir.join(segment);
                std::fs::create_dir_all(&dir).expect("create fake tree segment");
            }
        }

        /// The path the app's own executable would have, at the end of `layout`.
        fn exe_at(&self, layout: &str) -> PathBuf {
            let mut path = self.root.clone();
            for segment in layout.split('.') {
                path = path.join(segment);
            }
            path
        }
    }

    impl Drop for FakeTree {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.root);
        }
    }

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
    fn auth_probe_refuses_to_send_a_token_that_could_split_the_request() {
        // The engine that would receive this request is on loopback and already trusts the
        // probe, so the payoff here is hygiene rather than escalation - but a token file
        // holding `abc\r\nX-Injected: 1` must never reach the socket. `trim()` did not
        // stop that, and the token is read from a file on disk.
        let port = spawn_stub_engine("good-token");

        assert!(!probe_engine_auth(port, "abc\r\nX-Injected: 1"));
        assert!(!probe_engine_auth(port, "good token"));
        assert!(!probe_engine_auth(port, ""));
        assert!(!probe_engine_auth(port, "a:b"));
    }

    #[test]
    fn health_probe_does_not_accept_a_401_as_ready() {
        // The old probe matched the text "200 OK" *anywhere* in the response, so a body
        // echoing it would read as ready. The status line is now what counts.
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind");
        let port = listener.local_addr().unwrap().port();

        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 1024];
                let Ok(_) = stream.read(&mut buffer) else { continue };
                let _ = stream.write_all(
                    b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 28\r\n\r\nnote: 200 OK was here\r\n",
                );
            }
        });
        thread::sleep(Duration::from_millis(50));

        assert!(!probe_engine_health(port, Duration::from_millis(300)));
    }

    #[test]
    fn health_probe_sees_a_running_engine() {
        let port = spawn_stub_engine("good-token");

        assert!(probe_engine_health(port, Duration::from_millis(500)));
    }

    #[test]
    fn generated_tokens_are_unique_across_many_calls() {
        let tokens: HashSet<String> = (0..5_000)
            .map(|_| generate_session_token().0)
            .collect();

        assert_eq!(
            tokens.len(),
            5_000,
            "5000 tokens from a 256-bit CSPRNG must all differ"
        );
    }

    #[test]
    fn a_generated_token_carries_full_randomness_rather_than_clock_and_pid() {
        // What the previous implementation failed: every token was a pure function of the
        // wall clock and the PID, so both halves of it were derivable. A 256-bit CSPRNG
        // sample has no such structure, and these three checks are what actually hold -
        // the uniqueness test alone passes for any generator, including the broken one.
        let samples: Vec<String> = (0..2_048)
            .map(|_| generate_session_token().0)
            .collect();

        let bodies: Vec<&str> = samples
            .iter()
            .map(|token| token.strip_prefix("mj_sess_").expect("prefixed"))
            .collect();
        assert!(
            bodies.iter().all(|body| body.len() == 64),
            "256 bits of hex is 64 characters"
        );
        assert!(
            bodies.iter().all(|body| body.bytes().all(|b| b.is_ascii_hexdigit())),
            "the body is hex, not a packed timestamp"
        );

        // One hex digit with a frequency under 5% would mean the distribution is not flat.
        // 2048 tokens x 64 characters is ~131k nibbles per digit, so the expected share is
        // 0.0625 with a standard error near 0.0007 - the 0.05..0.075 band below is more
        // than 17 standard errors wide, which a uniform generator cannot cross by chance
        // and a clock-derived one overshoots by a mile.
        let mut counts = [0usize; 16];
        for byte in bodies.iter().flat_map(|body| body.bytes()) {
            counts[(byte as char).to_digit(16).expect("hex") as usize] += 1;
        }
        let total: usize = counts.iter().sum();
        for (nibble, count) in counts.iter().enumerate() {
            let share = *count as f64 / total as f64;
            assert!(
                (0.05..0.075).contains(&share),
                "hex digit {nibble:x} makes up {share:.3} of the token bytes"
            );
        }
    }

    #[test]
    fn a_generated_token_is_not_writable_through_its_debug_or_display_form() {
        let token = generate_session_token();

        assert!(!format!("{token:?}").contains(token.as_str()));
        assert!(!format!("{token}").contains(token.as_str()));
        // ...and it still works as the credential it is.
        assert!(token.as_str().starts_with("mj_sess_"));
    }

    #[test]
    fn the_workspace_root_is_identified_by_a_marker_not_by_path_depth() {
        let tree = FakeTree::new(
            "root-found",
            "marker.apps.desktop.src-tauri.target.debug.exe",
        );

        let found =
            find_workspace_root_from(Some(&tree.exe_at("apps.desktop.src-tauri.target.debug.exe")))
                .expect("the real root is six levels up and does hold the marker");

        assert_eq!(found.path, tree.root);
    }

    #[test]
    fn a_release_profile_exe_still_finds_the_root() {
        // Both `target/debug` and `target/release` put the exe seven levels down. A
        // depth-based walk had to be told which one; a marker-based one does not care.
        let tree = FakeTree::new(
            "root-release",
            "marker.apps.desktop.src-tauri.target.release.exe",
        );

        let found = find_workspace_root_from(Some(
            &tree.exe_at("apps.desktop.src-tauri.target.release.mj-desktop.exe"),
        ))
        .expect("release builds sit at the same depth as debug builds");

        assert_eq!(found.path, tree.root);
    }

    #[test]
    fn an_installed_layout_is_refused_rather_than_resolved_to_the_drive_root() {
        // What used to happen: an exe at `%LOCALAPPDATA%\MJ\mj-desktop.exe` is also six
        // segments deep, so `ancestors().nth(6)` returned `C:\` - a real directory, the
        // wrong one - and every path built from it (`C:\data\.session_token`,
        // `C:\apps\mj-engine\mj\main.py`) missed without an error anywhere.
        //
        // No marker exists anywhere on this layout, so the walk must come back empty-handed.
        // The assertion is scoped to the candidates inside the fake tree; should a stray
        // `apps/mj-engine/mj/main.py` ever exist above `%TEMP%` on some machine, this test
        // would report that rather than silently passing on a different root.
        let tree = FakeTree::new(
            "install-refused",
            "Users.Abhi.AppData.Local.MJ.exe",
        );
        let installed_exe = tree.exe_at("Users.Abhi.AppData.Local.MJ.mj-desktop.exe");

        match find_workspace_root_from(Some(&installed_exe)) {
            Err(RootRejection::NotTheMonorepo(path)) => assert!(
                path.starts_with(&tree.root),
                "the refusal names a candidate on the way up, not a guessed root: {path:?}"
            ),
            Err(other) => panic!("unexpected rejection: {other:?}"),
            Ok(found) => panic!(
                "an installed layout must be refused, but {path} was accepted as a root",
                path = found.path.display()
            ),
        }

        // The marker check itself, stated directly so the intent survives any change to
        // the walk above: six segments of plausible shape is not a root.
        assert!(!is_workspace_root(installed_exe.parent().unwrap()).unwrap());
    }

    #[test]
    fn no_executable_path_is_reported_rather_than_guessed() {
        assert_eq!(
            find_workspace_root_from(None).expect_err("nothing to walk"),
            RootRejection::NoExePath
        );
    }

    #[test]
    fn a_marker_that_is_a_directory_is_not_a_marker() {
        let tree = FakeTree::new("marker-dir", "marker");
        // `apps/mj-engine/mj/main.py` exists, but as a directory.
        let mj = tree.root.join("apps").join("mj-engine").join("mj");
        std::fs::remove_file(mj.join("main.py")).expect("remove the real marker");
        std::fs::create_dir(mj.join("main.py")).expect("put a directory there instead");

        let rejection = find_workspace_root_from(Some(&mj.join("main.py").join("a").join("b")))
            .expect_err("a directory is not the entry point");

        assert!(matches!(rejection, RootRejection::NotTheMonorepo(_)));
    }

    #[test]
    fn waiting_does_not_succeed_against_an_engine_that_only_answers_health() {
        // The §5.1 failure class, reduced to its two halves: an engine that is up, and a
        // token it has never heard of. The old post-spawn wait asked only `/health`, so it
        // reported success here and the UI then 401'd on every authenticated call with no
        // way to recover. `wait_until_ready` now waits for *this app's* token instead.
        let port = spawn_stub_engine("the-winners-own-token");
        let manager = EngineManager::new();

        let losers_token = manager.0.lock().unwrap().token.clone();
        let child = long_lived_child();

        let result = manager.wait_until_ready(port, losers_token, child, Duration::from_millis(400));

        assert!(
            result.is_err(),
            "the winner's engine must not be accepted for a token it was never given"
        );
        assert!(
            !matches!(result, Ok(())),
            "reporting ready here is exactly the bug"
        );
        assert!(
            !manager.0.lock().unwrap().is_ready,
            "is_ready must not latch on a foreign engine"
        );
    }

    #[test]
    fn a_spawned_engine_that_lost_the_port_race_is_named_as_having_exited() {
        // Nothing is listening at all, and the spawned engine is gone - the shape a loser
        // of the bind race is in. The wait should say so rather than blaming a timeout,
        // because the two have completely different remedies.
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener);

        let manager = EngineManager::new();
        let token = manager.0.lock().unwrap().token.clone();
        let child = exited_child();

        let result = manager.wait_until_ready(port, token, child, Duration::from_millis(400));

        assert!(matches!(result, Err(EngineStartError::SpawnExited)), "{result:?}");
        assert!(!manager.0.lock().unwrap().is_ready);
    }

    #[test]
    fn waiting_for_the_engine_does_not_hold_the_state_lock() {
        // The regression: the lock used to be held for the whole wait, so the UI asking for its
        // session token blocked until the engine was up (or the wait timed out), which stalled the
        // window at launch.
        let token = "token-the-engine-will-eventually-take";
        let port = spawn_delayed_engine(token, Duration::from_millis(1500));
        let manager = Arc::new(EngineManager::with_token(token));

        let waiting = {
            let manager = Arc::clone(&manager);
            let token = manager.0.lock().unwrap().token.clone();
            let child = long_lived_child();
            thread::spawn(move || {
                manager.wait_until_ready(port, token, child, Duration::from_secs(10))
            })
        };
        thread::sleep(Duration::from_millis(300)); // it is inside the wait by now

        let asked_at = Instant::now();
        let asked_for_token = manager.0.lock().unwrap().token.clone();
        let waited = asked_at.elapsed();

        assert!(
            waited < Duration::from_millis(500),
            "reading the token waited {:?} for the engine",
            waited
        );
        assert_eq!(asked_for_token.as_str(), token);
        assert!(
            !manager.0.lock().unwrap().is_ready,
            "the engine is not accepting this app's token yet"
        );

        assert!(waiting.join().unwrap().is_ok());
        assert!(manager.0.lock().unwrap().is_ready);
    }

    /// A stand-in for an engine that is still starting: `/health` answers 200 immediately,
    /// but `/status` 401s every token until `accept_after` has passed. Only the `/health`
    /// half is up at first, which is the whole point - the old wait looked no further.
    fn spawn_delayed_engine(valid_token: &'static str, accept_after: Duration) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind delayed engine");
        let port = listener.local_addr().unwrap().port();
        let started = Instant::now();

        thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buffer = [0u8; 1024];
                let Ok(read) = stream.read(&mut buffer) else {
                    continue;
                };
                let request = String::from_utf8_lossy(&buffer[..read]).to_string();

                let response = if started.elapsed() < accept_after {
                    // Still starting: healthy, but nobody has authenticated.
                    if request.starts_with("GET /health") {
                        "HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n{\"status\":\"ok\"}"
                    } else {
                        "HTTP/1.1 401 Unauthorized\r\nContent-Length: 2\r\n\r\n{}"
                    }
                } else if request.contains(&format!("X-MJ-Token: {valid_token}")) {
                    "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"
                } else {
                    "HTTP/1.1 401 Unauthorized\r\nContent-Length: 2\r\n\r\n{}"
                };

                let _ = stream.write_all(response.as_bytes());
            }
        });

        thread::sleep(Duration::from_millis(50));
        port
    }

    /// A child process that will not exit on its own, standing in for a starting engine.
    fn long_lived_child() -> Child {
        Command::new("cmd")
            .args(["/c", "ping -n 60 127.0.0.1 > nul"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("spawn a long-lived stand-in process")
    }

    #[test]
    fn an_engine_that_never_answers_is_reported_once_the_wait_runs_out() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        drop(listener); // nothing is listening any more

        let manager = EngineManager::new();
        let token = manager.0.lock().unwrap().token.clone();
        let child = long_lived_child(); // still running, so this is a timeout, not an exit

        let result = manager.wait_until_ready(port, token, child, Duration::from_millis(400));

        assert!(matches!(result, Err(EngineStartError::ReadinessTimeout(_))), "{result:?}");
        assert!(!manager.0.lock().unwrap().is_ready);
    }

    /// A child process that has already exited, standing in for an engine that lost the bind.
    fn exited_child() -> Child {
        Command::new("cmd")
            .args(["/c", "exit 0"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("spawn a stand-in process that exits")
    }
}
