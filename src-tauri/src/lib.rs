use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use tokio::sync::watch;

struct BackendState {
    port_rx: watch::Receiver<Option<u16>>,
    child: Arc<Mutex<Option<CommandChild>>>,
}

impl Drop for BackendState {
    fn drop(&mut self) {
        kill_sidecar(&self.child);
    }
}

#[tauri::command]
async fn get_backend_port(state: tauri::State<'_, BackendState>) -> Result<u16, String> {
    let mut rx = state.port_rx.clone();
    if let Some(port) = *rx.borrow() {
        return Ok(port);
    }

    tokio::time::timeout(Duration::from_secs(30), rx.wait_for(|port| port.is_some()))
        .await
        .map_err(|_| "Timed out waiting for Python sidecar to report its port".to_string())?
        .map_err(|_| "Python sidecar exited before reporting its port".to_string())?;

    let port = *rx.borrow();
    port.ok_or_else(|| "Python sidecar port unavailable".to_string())
}

fn kill_sidecar(child_state: &Arc<Mutex<Option<CommandChild>>>) {
    if let Ok(mut guard) = child_state.lock() {
        if let Some(child) = guard.take() {
            let _ = child.kill();
        }
    }
}

#[tauri::command]
fn exit_app(app: tauri::AppHandle, state: tauri::State<'_, BackendState>) {
    kill_sidecar(&state.child);
    app.exit(0);
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let (port_tx, port_rx) = watch::channel::<Option<u16>>(None);
    let child_state = Arc::new(Mutex::new(None));
    let setup_child_state = child_state.clone();
    let exit_child_state = child_state.clone();

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .manage(BackendState {
            port_rx,
            child: child_state,
        })
        .invoke_handler(tauri::generate_handler![get_backend_port, exit_app])
        .setup(move |app| {
            let sidecar_cmd = app
                .shell()
                .sidecar("backend")?
                .set_process_group(true)
                .kill_on_drop(true);
            let (mut rx, child) = sidecar_cmd.spawn()?;

            if let Ok(mut guard) = setup_child_state.lock() {
                *guard = Some(child);
            }

            tauri::async_runtime::spawn(async move {
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(line) => {
                            let text = String::from_utf8_lossy(&line);
                            for segment in text.lines() {
                                if let Some(port_str) = segment.trim().strip_prefix("PORT:") {
                                    if let Ok(port) = port_str.trim().parse::<u16>() {
                                        let _ = port_tx.send(Some(port));
                                    }
                                }
                            }
                        }
                        CommandEvent::Stderr(line) => {
                            let text = String::from_utf8_lossy(&line);
                            eprintln!("[backend stderr] {}", text.trim_end());
                        }
                        CommandEvent::Error(err) => {
                            eprintln!("[backend error] {err}");
                        }
                        CommandEvent::Terminated(payload) => {
                            eprintln!(
                                "[backend terminated] code={:?} signal={:?}",
                                payload.code, payload.signal
                            );
                            break;
                        }
                        _ => {}
                    }
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(move |_app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            kill_sidecar(&exit_child_state);
        }
    });
}
