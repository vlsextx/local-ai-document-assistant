//! Desktop shell: the network client of the core (ADR-0004).
//! The frontend never calls the core directly; it calls these commands over IPC.

use serde::{Deserialize, Serialize};

/// Address of the local core. Plain HTTP on loopback until TLS and
/// authentication are added (ADR-0005).
const CORE_URL: &str = "http://127.0.0.1:8765";

#[derive(Debug, Deserialize, Serialize)]
struct Health {
    status: String,
}

#[tauri::command]
async fn core_health() -> Result<Health, String> {
    let response = reqwest::get(format!("{CORE_URL}/health"))
        .await
        .and_then(reqwest::Response::error_for_status)
        .map_err(|error| error.to_string())?;
    response.json().await.map_err(|error| error.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![core_health])
        .run(tauri::generate_context!())
        .expect("error while running the Tauri application");
}
