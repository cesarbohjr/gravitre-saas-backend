mod links;
mod secrets;

use std::sync::Mutex;

use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, WindowEvent,
};
use tauri_plugin_autostart::MacosLauncher;
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

/// Quick Ask from any app: Cmd+Shift+Space on macOS, Ctrl+Shift+Space elsewhere.
fn quick_ask_shortcut() -> Shortcut {
    #[cfg(target_os = "macos")]
    let modifier = Modifiers::SUPER;
    #[cfg(not(target_os = "macos"))]
    let modifier = Modifiers::CONTROL;
    Shortcut::new(Some(modifier | Modifiers::SHIFT), Code::Space)
}

/// Talk from any app: Option+Space / Alt+Space starts listening, pressing again sends.
fn talk_shortcut() -> Shortcut {
    Shortcut::new(Some(Modifiers::ALT), Code::Space)
}

fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// Brings the window forward, then tells the page what to open.
fn show_and_emit(app: &AppHandle, event: &str, payload: &str) {
    show_main(app);
    let _ = app.emit(event, payload.to_string());
}

fn log(line: &str) {
    eprintln!("[gravitre-desktop] {line}");
}

#[tauri::command]
fn open_web_deep_link(app: AppHandle, path: String) -> Result<(), String> {
    let base = links::app_base(std::env::var("GRAVITRE_APP_BASE").ok().as_deref());
    let Some(url) = links::resolve(&base, &path) else {
        log("refused to open a link that isn't a Gravitre path or a plain https URL");
        return Err("link refused".into());
    };
    tauri_plugin_shell::ShellExt::shell(&app)
        .open(url, None)
        .map_err(|e| e.to_string())
}

/// The OS credential store holds the session tokens (macOS Keychain, Windows Credential
/// Manager, Secret Service on Linux), under this app's own identity (see secrets.rs). Only known
/// names can be read or written from the page.
fn secret_entry(app: &AppHandle, name: &str) -> Result<keyring::Entry, String> {
    let identifier = app.config().identifier.clone();
    let (service, account) = secrets::secret_key(&identifier, name)?;
    keyring::Entry::new(service, account).map_err(|e| e.to_string())
}

/// `None` when nothing is stored. An error means the credential store itself is unavailable.
#[tauri::command]
fn secret_get(app: AppHandle, name: String) -> Result<Option<String>, String> {
    match secret_entry(&app, &name)?.get_password() {
        Ok(value) => Ok(Some(value)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(e) => Err(e.to_string()),
    }
}

#[tauri::command]
fn secret_set(app: AppHandle, name: String, value: String) -> Result<(), String> {
    secret_entry(&app, &name)?.set_password(&value).map_err(|e| e.to_string())
}

#[tauri::command]
fn secret_delete(app: AppHandle, name: String) -> Result<(), String> {
    match secret_entry(&app, &name)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(e) => Err(e.to_string()),
    }
}

/// Whether this identity was uninstalled and the restore boundary hasn't finished its cleanup yet
/// (see secrets::handle_removal_flag). Err when that can't be told; reading never removes the marker.
#[tauri::command]
fn uninstall_marker_state(app: AppHandle) -> Result<bool, String> {
    let identifier = app.config().identifier.clone();
    secrets::uninstall_marker_state(secrets::uninstall_marker_path(dirs::data_dir(), &identifier))
}

/// Removes the marker; the restore boundary calls this only after its cleanup succeeded.
#[tauri::command]
fn clear_uninstall_marker(app: AppHandle) -> Result<(), String> {
    let identifier = app.config().identifier.clone();
    secrets::clear_uninstall_marker(secrets::uninstall_marker_path(dirs::data_dir(), &identifier))
}

#[tauri::command]
fn show_companion_window(app: AppHandle) -> Result<(), String> {
    show_main(&app);
    Ok(())
}

/// The tray menu rows that change while the app runs.
struct TrayRows {
    approvals: MenuItem<tauri::Wry>,
    running: MenuItem<tauri::Wry>,
}

struct TrayState(Mutex<Option<TrayRows>>);

/// Keeps the tray menu's live rows ("3 approvals waiting", "Running: …") and its visibility in step with the app.
#[tauri::command]
fn set_tray_status(
    app: AppHandle,
    state: tauri::State<'_, TrayState>,
    approvals: u32,
    running: Option<String>,
    progress: Option<u32>,
    visible: bool,
) -> Result<(), String> {
    if let Some(rows) = state.0.lock().map_err(|e| e.to_string())?.as_ref() {
        let waiting = match approvals {
            0 => "No approvals waiting".to_string(),
            1 => "1 approval waiting".to_string(),
            n => format!("{n} approvals waiting"),
        };
        rows.approvals.set_text(waiting).map_err(|e| e.to_string())?;
        rows.approvals.set_enabled(approvals > 0).map_err(|e| e.to_string())?;
        let run = match (running, progress) {
            (Some(title), Some(pct)) => format!("Running: {title} · {pct}%"),
            (Some(title), None) => format!("Running: {title}"),
            (None, _) => "Nothing running".to_string(),
        };
        rows.running.set_text(run).map_err(|e| e.to_string())?;
    }
    if let Some(tray) = app.tray_by_id("main") {
        tray.set_visible(visible).map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let context = tauri::generate_context!();
    // `--remove-saved-credentials`: run by the Windows uninstaller (or by hand) to delete this app identity's saved
    // session from the OS credential store, then exit. No window, tray or single-instance hand-off starts.
    let identifier = context.config().identifier.clone();
    let marker = secrets::uninstall_marker_path(dirs::data_dir(), &identifier);
    if let Some((code, line)) = secrets::handle_removal_flag(std::env::args(), &identifier, || secrets::write_uninstall_marker(marker), |service, account| {
        match keyring::Entry::new(service, account)?.delete_credential() {
            Ok(()) => Ok(true),
            Err(keyring::Error::NoEntry) => Ok(false),
            Err(e) => Err(e),
        }
    }) {
        log(&line);
        std::process::exit(code);
    }
    let quick = quick_ask_shortcut();
    let talk = talk_shortcut();
    tauri::Builder::default()
        // Must be first: a second launch (or a gravitre:// link on Windows/Linux) focuses this one.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main(app);
        }))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, None))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(move |app, shortcut, event| {
                    if event.state() != ShortcutState::Pressed {
                        return;
                    }
                    if shortcut == &quick {
                        show_and_emit(app, "quick-ask", "");
                    } else if shortcut == &talk {
                        show_and_emit(app, "push-to-talk", "");
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![
            open_web_deep_link,
            show_companion_window,
            set_tray_status,
            secret_get,
            secret_set,
            secret_delete,
            uninstall_marker_state,
            clear_uninstall_marker
        ])
        .manage(TrayState(Mutex::new(None)))
        .on_window_event(|window, event| {
            // Closing the window keeps Gravitre in the tray so approval notifications still arrive.
            if let WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .setup(move |app| {
            let approvals_i = MenuItem::with_id(app, "approvals", "No approvals waiting", false, None::<&str>)?;
            let running_i = MenuItem::with_id(app, "running", "Nothing running", true, None::<&str>)?;
            let quick_i = MenuItem::with_id(app, "quick", "Quick Ask", true, None::<&str>)?;
            let talk_i = MenuItem::with_id(app, "talk", "Talk", true, None::<&str>)?;
            let show_i = MenuItem::with_id(app, "show", "Open Gravitre", true, None::<&str>)?;
            let pause_i = MenuItem::with_id(app, "pause", "Pause notifications for 1 hour", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "Quit Gravitre", true, None::<&str>)?;
            let sep_a = PredefinedMenuItem::separator(app)?;
            let sep_b = PredefinedMenuItem::separator(app)?;
            let menu = Menu::with_items(
                app,
                &[&approvals_i, &running_i, &sep_a, &quick_i, &talk_i, &show_i, &sep_b, &pause_i, &quit_i],
            )?;
            if let Ok(mut rows) = app.state::<TrayState>().0.lock() {
                *rows = Some(TrayRows {
                    approvals: approvals_i.clone(),
                    running: running_i.clone(),
                });
            }

            let _tray = TrayIconBuilder::with_id("main")
                .icon(app.default_window_icon().unwrap().clone())
                .menu(&menu)
                .show_menu_on_left_click(false)
                .tooltip("Gravitre")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main(app),
                    "quick" => show_and_emit(app, "quick-ask", ""),
                    "talk" => show_and_emit(app, "push-to-talk", ""),
                    "approvals" => show_and_emit(app, "open-view", "appr"),
                    "running" => show_and_emit(app, "open-view", "assign"),
                    "pause" => {
                        let _ = app.emit("pause-notifications", "");
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main(tray.app_handle());
                    }
                })
                .build(app)?;

            for (shortcut, name) in [(quick, "Quick Ask"), (talk, "Talk")] {
                if let Err(err) = app.global_shortcut().register(shortcut) {
                    log(&format!("{name} shortcut unavailable ({err}); the in-app buttons still work"));
                }
            }
            Ok(())
        })
        .run(context)
        .expect("error while running Gravitre desktop");
}
