mod engine;

use engine::EngineManager;
use tauri::{Manager, State};

/// Why the session token cannot be handed out, or `None` when it can.
///
/// `last_error` is set only once startup has definitively failed, so a token that is
/// merely not ready *yet* - the normal launch path, since startup runs on its own thread -
/// is not reported as a failure.
fn unavailable_token(state: &EngineManager) -> Option<String> {
    let state = state.0.lock().ok()?;
    state.last_error.as_ref().map(|err| err.to_string())
}

#[tauri::command]
fn get_session_token(state: State<EngineManager>) -> Result<String, String> {
    // Refuse rather than hand out a credential that is guaranteed to be rejected. This
    // command has no ACL gate and no caller check, so it is the widest possible exit for
    // the token; a failed startup used to leave `state.token` pointing at the generated
    // value with nothing to distinguish it from a good one, and the user saw a generic
    // auth error with the actual reason discarded into stderr that release builds throw
    // away (`main.rs` sets `windows_subsystem`).
    if let Some(reason) = unavailable_token(&state) {
        return Err(reason);
    }
    let s = state.0.lock().map_err(|e| e.to_string())?;
    Ok(s.token.as_str().to_string())
}

#[tauri::command]
fn get_engine_status(state: State<EngineManager>) -> Result<serde_json::Value, String> {
    let s = state.0.lock().map_err(|e| e.to_string())?;
    Ok(serde_json::json!({
        "port": s.port,
        "is_ready": s.is_ready,
        "is_sidecar": s.child.is_some(),
        "last_error": s.last_error.as_ref().map(|e| e.to_string()),
    }))
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let engine_manager = EngineManager::new();

    tauri::Builder::default()
        .manage(engine_manager)
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            get_session_token,
            get_engine_status
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                let state = handle.state::<EngineManager>();
                if let Err(err) = state.start_engine(&handle) {
                    // Recorded so the reason reaches the UI through `get_session_token`
                    // and `get_engine_status` rather than only this stderr line.
                    eprintln!("Warning: Engine auto-start: {}", err);
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| {
            if let tauri::RunEvent::Exit = event {
                let state = app_handle.state::<EngineManager>();
                state.stop_engine();
            }
        });
}
