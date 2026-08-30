mod engine;

use engine::EngineManager;
use tauri::{Manager, State};

#[tauri::command]
fn get_session_token(state: State<EngineManager>) -> Result<String, String> {
    let s = state.0.lock().map_err(|e| e.to_string())?;
    Ok(s.token.clone())
}

#[tauri::command]
fn get_engine_status(state: State<EngineManager>) -> Result<serde_json::Value, String> {
    let s = state.0.lock().map_err(|e| e.to_string())?;
    Ok(serde_json::json!({
        "port": s.port,
        "is_ready": s.is_ready,
        "is_sidecar": s.child.is_some(),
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
