// Oculiz desktop shell.
//
// This binary does not implement the router, the model clients, or the UI —
// those live in the Python backend (frozen into the `oculiz-backend`
// sidecar) and the static frontend/ page. This Rust code:
//   1. Spawns oculiz-backend as a child process on a known local port.
//   2. Waits for it to come up, then opens a window pointed at it.
//   3. Runs the on-screen companion (companion.rs) and keeps Oculiz alive
//      in the system tray when the window is closed, so "Hey Oculiz" (a
//      local wake word the backend listens for, switchable in Settings),
//      Ctrl+O and the floating orb keep working; optionally starts with
//      login (Windows: --background; macOS: a login item; either way it
//      starts straight into the tray / menu bar).
// Per the Engineering Spec (Section 7.3): "Tauri (Rust) spawns the Python
// backend as a child process on startup."

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(windows)]
mod companion;
// macOS: the same companion, built on Quartz event taps and Tauri overlays.
#[cfg(target_os = "macos")]
#[path = "companion_mac.rs"]
mod companion;

mod capture_hide; // bug 151: Oculiz's own windows stay out of its pictures
mod shell_socket;
mod nav_guard; // F75: each window shows only its own page
mod capabilities_check; // T7: tests only
mod autostart; // F28: start at login (macOS login item, Windows Run entry)

use std::io::Write;
use std::net::{SocketAddr, TcpStream};
use std::sync::OnceLock;
use std::time::Duration;

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

const BACKEND_URL: &str = "http://127.0.0.1:7842";
const BACKEND_ADDR: &str = "127.0.0.1:7842";
const NORMAL_SIZE: (f64, f64) = (720.0, 780.0);
// A compact status/control widget (ring, live indicator, tool+model
// selectors, quick composer) — not a shrunk copy of the full chat window,
// matching the reference mockup's small always-on-top card.
const WIDGET_SIZE: (f64, f64) = (360.0, 190.0);
// After "Stop sharing" the widget grows to show the exchange + the shared
// screenshot (still small, still bottom-right, just taller).
const WIDGET_REVIEW_SIZE: (f64, f64) = (380.0, 470.0);
// The visible pill is ~520x50 (matches overlay.html's #bar margin) — the
// window itself is a bit bigger than that so the bar's drop-shadow has
// room to fully fade out before hitting the window's hard rectangular
// edge instead of being clipped into a visible box around the pill. Extra
// margin below matches the shadow's downward offset in the CSS.
const OVERLAY_SIZE: (f64, f64) = (556.0, 94.0);
// Fixed window size for the quick-access panel — the collapsed "just a
// glowing logo" state and the expanded composer/voice/tool-picker state are
// both drawn within this same footprint via CSS, not by resizing the OS
// window (that round-trips through Rust on every hover, which is laggy).
const QUICKPANEL_SIZE: (f64, f64) = (420.0, 360.0);
// Must use the same code-spec spelling code_from_spec() parses ("KeyO", not
// bare "O") — a mismatch here means parse_shortcut(DEFAULT_HOTKEY) fails on
// every fresh install (nothing saved yet, so this is what's actually
// registered), which used to take the whole process down at startup via
// the .expect() that assumed the default always parses.
// Windows: hold it to talk to the on-screen companion, tap it for the quick
// panel (companion.rs reads it through a keyboard hook, not RegisterHotKey).
#[cfg(any(windows, target_os = "macos"))]
const DEFAULT_HOTKEY: &str = "Ctrl+KeyO";
#[cfg(not(any(windows, target_os = "macos")))]
const DEFAULT_HOTKEY: &str = "Ctrl+Shift+KeyO";

fn backend_url() -> &'static str {
    BACKEND_URL
}

/// Dev only: OCULIZ_EXTERNAL_BACKEND=1 uses a backend you already started
/// from source (`python -m uvicorn backend.main:app --port 7842`) instead of
/// spawning the frozen sidecar, and skips the single-instance check that
/// would otherwise see that backend's port and exit.
fn external_backend() -> bool {
    std::env::var("OCULIZ_EXTERNAL_BACKEND").map(|v| v == "1").unwrap_or(false)
}

static LOG_PATH: OnceLock<std::path::PathBuf> = OnceLock::new();
static DATA_DIR: OnceLock<std::path::PathBuf> = OnceLock::new();
/// T1: this launch's token for the local API. The sidecar gets it in
/// OCULIZ_API_TOKEN, every webview as window.__OCULIZ_TOKEN__. Running from
/// source (OCULIZ_EXTERNAL_BACKEND=1) it is read from the backend's
/// `api-token` file in the app data folder instead.
static API_TOKEN: OnceLock<String> = OnceLock::new();
/// Phase 8: the Settings window's key for the backend's Settings-only routes
/// (pack switches, "What Oculiz did", emptying Oculiz's trash). The sidecar
/// gets it in OCULIZ_SETTINGS_KEY; only the main window may ask for it
/// (settings_key, allowed in capabilities/default.json alone). From source it
/// is read from the backend's `settings-key` file.
static SETTINGS_KEY: OnceLock<String> = OnceLock::new();

/// The Settings window's key (the main window's capability only).
#[tauri::command]
fn settings_key() -> String {
    SETTINGS_KEY.get().cloned().unwrap_or_default()
}

fn make_token() -> String {
    let mut bytes = [0u8; 32];
    if getrandom::getrandom(&mut bytes).is_err() {
        log_line("  ERROR: no randomness for the API token");
    }
    bytes.iter().map(|b| format!("{:02x}", b)).collect()
}

/// The backend's token, when it runs from source (it writes the file at start).
fn read_token_file(data_dir: &std::path::Path) -> String {
    let path = data_dir.join("api-token");
    for _ in 0..100 {
        if let Ok(t) = std::fs::read_to_string(&path) {
            let t = t.trim().to_string();
            if !t.is_empty() {
                return t;
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    log_line("  ERROR: OCULIZ_EXTERNAL_BACKEND=1 but no api-token file from the backend (start it with run.sh)");
    String::new()
}

/// Where the shell socket lives (T2): the backend gets it in OCULIZ_SHELL_SOCKET.
fn shell_endpoint(data_dir: &std::path::Path) -> String {
    #[cfg(windows)]
    {
        let _ = data_dir;
        shell_socket::pipe_name()
    }
    #[cfg(not(windows))]
    {
        data_dir.join("shell.sock").to_string_lossy().to_string()
    }
}

/// What the backend may ask the shell to do over the socket.
fn shell_dispatch(op: &str, req: &serde_json::Value) -> bool {
    match op {
        "click" => {
            let x = req.get("x").and_then(|v| v.as_f64());
            let y = req.get("y").and_then(|v| v.as_f64());
            let (Some(x), Some(y)) = (x, y) else { return false };
            #[cfg(any(windows, target_os = "macos"))]
            {
                // with "pid": only while that app is in front; else nothing is pressed, and the reply says so
                let pid = req.get("pid").and_then(|v| v.as_i64()).unwrap_or(0);
                if pid > 0 && companion::front_pid() != pid {
                    shell_socket::set_click_receipt(shell_socket::not_posted());
                    return false;
                }
                companion::click_at(x.round() as i32, y.round() as i32);
                true
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = (x, y);
                false
            }
        }
        // Bug 151: around each picture the backend takes; answered once the windows are really out of view.
        "capture" => {
            let Some(hidden) = req.get("hidden").and_then(|v| v.as_bool()) else { return false };
            #[cfg(any(windows, target_os = "macos"))]
            {
                companion::set_capture_hidden(capture_hide::By::Picture, hidden);
                !hidden || companion::capture_hidden_applied()
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = hidden;
                false
            }
        }
        // Phase 5's keyboard way: the backend has checked focus is on the target first.
        "key" => {
            let Some(key) = shell_socket::allowed_key(req) else { return false };
            #[cfg(any(windows, target_os = "macos"))]
            {
                companion::press_key(key)
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = key;
                false
            }
        }
        // PR B (uix/own-browser): the browser driver's key, scroll and back, only into the browser in front, never
        // while a secure input field is active; logged by op name only.
        "browser_input" => {
            let Some((pid, input)) = shell_socket::browser_input(req) else { return false };
            log_line("  shell: browser_input");
            #[cfg(any(windows, target_os = "macos"))]
            {
                if companion::front_pid() != pid || companion::secure_input_active() {
                    return false;
                }
                companion::browser_input(pid, &input)
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = (pid, input);
                false
            }
        }
        // Freefall parity: the engine's pointer commands (Drive mode), only into the app in front; logged by op only.
        "pointer" => {
            let Some((pid, input)) = shell_socket::pointer_input(req) else { return false };
            log_line("  shell: pointer");
            #[cfg(any(windows, target_os = "macos"))]
            {
                if companion::front_pid() != pid {
                    return false;
                }
                companion::pointer(&input)
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = (pid, input);
                false
            }
        }
        "type" => {
            let Some(text) = shell_socket::type_text(req) else { return false };
            // 23 Dec: "keys": true types real key presses, so the clipboard (a screenshot waiting to be pasted) is
            // never touched
            #[cfg(any(windows, target_os = "macos"))]
            {
                if req.get("keys").and_then(|v| v.as_bool()).unwrap_or(false) {
                    #[cfg(target_os = "macos")]
                    return companion::type_keys(&text, req.get("pid").and_then(|v| v.as_i64()).unwrap_or(0));
                    #[cfg(windows)]
                    return companion::type_keys(&text);
                }
            }
            #[cfg(any(windows, target_os = "macos"))]
            {
                companion::paste(text).is_ok()
            }
            #[cfg(not(any(windows, target_os = "macos")))]
            {
                let _ = text;
                false
            }
        }
        _ => false,
    }
}

/// Starts the shell socket, and the focus poll that feeds its watchers.
fn start_shell_socket(endpoint: String, token: String) {
    if token.is_empty() {
        log_line("  shell socket not started: no token");
        return;
    }
    #[cfg(windows)]
    match shell_socket::listen(endpoint.clone(), token, shell_dispatch) {
        Ok(sddl) => log_line(&format!("  shell pipe {} (ACL {})", endpoint, sddl)),
        Err(e) => log_line(&format!("  ERROR: shell pipe {}: {}", endpoint, e)),
    }
    #[cfg(unix)]
    match shell_socket::listen(std::path::PathBuf::from(&endpoint), token, shell_dispatch) {
        Ok(()) => log_line(&format!("  shell socket {} (0600)", endpoint)),
        Err(e) => log_line(&format!("  ERROR: shell socket {}: {}", endpoint, e)),
    }
    #[cfg(any(windows, target_os = "macos"))]
    std::thread::spawn(|| {
        let mut last = -1i64;
        loop {
            std::thread::sleep(Duration::from_millis(300));
            if !shell_socket::watching() {
                last = -1;
                continue;
            }
            let pid = companion::front_pid();
            if pid > 0 && pid != last {
                if last >= 0 {
                    shell_socket::publish(shell_socket::focus_event(pid));
                }
                last = pid;
            }
        }
    });
}

/// The script every webview runs first: the token for token.js.
pub fn token_script() -> String {
    let t = API_TOKEN.get().cloned().unwrap_or_default();
    format!("window.__OCULIZ_TOKEN__ = {};", serde_json::to_string(&t).unwrap_or_else(|_| "\"\"".into()))
}
// The currently-registered global hotkey, so set_global_hotkey can
// unregister it before registering the user's new choice — the plugin has
// no "replace" operation, only register/unregister of a specific Shortcut.
static CURRENT_HOTKEY: OnceLock<std::sync::Mutex<Option<Shortcut>>> = OnceLock::new();
// The same binding as CURRENT_HOTKEY, kept as its original string (e.g.
// "Ctrl+Shift+KeyO") purely for the Settings UI to display — a Shortcut
// itself doesn't remember the string it was parsed from.
static CURRENT_HOTKEY_STR: OnceLock<std::sync::Mutex<String>> = OnceLock::new();
// The backend sidecar's own OS process outlives the Tauri window/event-loop
// shutdown unless explicitly killed — the "overlay" window stays alive
// (hidden, never closed) even after the user closes "main", so Tauri's
// default "quit when all windows are closed" never fires, and the orphaned
// backend keeps the port bound. A later launch then finds the port taken,
// assumes an existing instance, and tries to focus its (already-destroyed)
// window — doing nothing visible. See the CloseRequested handler below.
static SIDECAR_CHILD: OnceLock<std::sync::Mutex<Option<std::process::Child>>> = OnceLock::new();

/// The main window's geometry from just before it shrank into the floating
/// widget, so leaving widget mode puts it back where the user had it —
/// including macOS fullscreen. Restoring a fixed "normal" size instead
/// (what this did before) squeezed the webview to 780px tall inside a
/// still-fullscreen window, and threw away any manual resize.
struct SavedFrame {
    size: tauri::PhysicalSize<u32>,
    position: tauri::PhysicalPosition<i32>,
    fullscreen: bool,
}
static SAVED_FRAME: OnceLock<std::sync::Mutex<Option<SavedFrame>>> = OnceLock::new();

/// Appends a line to a plain-text log file next to the app's data dir —
/// readable after the fact with no console, no devtools, no debugger
/// attached. Exists specifically because release builds have no window
/// subsystem console and DevTools access has proven unreliable to get to
/// in testing; this is the one channel that reliably survives to be read
/// afterward, in either a debug or release build.
fn log_line(msg: &str) {
    if let Some(path) = LOG_PATH.get() {
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(f, "{msg}");
        }
    }
}

/// Same settings.json the Python backend reads/writes (backend/settings.py)
/// — Rust only ever touches the single "hotkey" key in it, via a
/// read-merge-write so the backend's own keys (voice_id, voice_rate, ...)
/// are never disturbed. Kept entirely on the Rust side (no Python
/// involvement) since the hotkey has to be registered before the backend
/// is even known to be up yet.
fn settings_path() -> Option<std::path::PathBuf> {
    DATA_DIR.get().map(|d| d.join("settings.json"))
}

fn read_saved_hotkey() -> Option<String> {
    let path = settings_path()?;
    let text = std::fs::read_to_string(path).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    value.get("hotkey")?.as_str().map(String::from)
}

fn write_saved_hotkey(binding: &str) -> Result<(), String> {
    let path = settings_path().ok_or("no data dir known")?;
    let mut value: serde_json::Value = std::fs::read_to_string(&path)
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_else(|| serde_json::json!({}));
    if !value.is_object() {
        value = serde_json::json!({});
    }
    value["hotkey"] = serde_json::Value::String(binding.to_string());
    let text = serde_json::to_string_pretty(&value).map_err(|e| e.to_string())?;
    std::fs::create_dir_all(path.parent().unwrap_or(&path)).ok();
    std::fs::write(&path, text).map_err(|e| e.to_string())
}

fn read_setting_bool(key: &str, default: bool) -> bool {
    settings_path()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .and_then(|v| v.get(key).and_then(|b| b.as_bool()))
        .unwrap_or(default)
}

/// F28: apply "Start at login" (start_at_login) to the OS's login items, on
/// both platforms. Dev builds and OCULIZ_EXTERNAL_BACKEND=1 never register.
fn apply_autostart(enabled: bool) -> Result<autostart::Status, String> {
    let mut items = autostart::platform();
    let (action, status) = autostart::apply(items.as_mut(), enabled, cfg!(debug_assertions), external_backend())?;
    log_line(&format!("  start at login: {enabled} -> {action:?}, now {status:?}"));
    Ok(status)
}

#[tauri::command]
fn set_autostart(enabled: bool) -> Result<(), String> {
    log_line(&format!("set_autostart({enabled})"));
    apply_autostart(enabled).map(|_| ())
}

/// For the Settings note: dev_build, enabled, requires_approval (macOS:
/// switched off in System Settings › Login Items), not_registered,
/// not_found, unknown (Windows) or unsupported (macOS 12).
#[tauri::command]
fn autostart_status() -> serde_json::Value {
    let status = autostart::platform().status();
    serde_json::json!({
        "state": autostart::status_name(cfg!(debug_assertions), external_backend(), status),
        "platform": if cfg!(target_os = "macos") { "macos" } else if cfg!(windows) { "windows" } else { "other" },
    })
}

/// macOS: started at login there is no Dock icon until a window is opened.
fn show_in_dock(app: &tauri::AppHandle) {
    #[cfg(target_os = "macos")]
    let _ = app.set_activation_policy(tauri::ActivationPolicy::Regular);
    #[cfg(not(target_os = "macos"))]
    let _ = app;
}

fn show_main(app: &tauri::AppHandle) {
    show_in_dock(app);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn build_tray(app: &tauri::App) -> tauri::Result<()> {
    use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
    use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};

    let open = MenuItem::with_id(app, "open", "Open Oculiz", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let quit = MenuItem::with_id(app, "quit", "Quit Oculiz", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &sep, &quit])?;
    let mut builder = TrayIconBuilder::with_id("oculiz")
        .tooltip("Oculiz \u{2014} say \u{201c}Hey Oculiz\u{201d} or hold Ctrl+O")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => show_main(app),
            "quit" => {
                stop_sidecar();
                app.exit(0);
            }
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                show_main(tray.app_handle());
            }
        });
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder.build(app)?;
    Ok(())
}

/// Maps a single token to a `Code` variant using the exact same spelling as
/// the DOM's `KeyboardEvent.code` (the W3C UI Events "code" values,
/// e.g. "KeyO", "Digit5", "F5", "Space") — the frontend's hotkey-capture
/// control sends `event.code` verbatim, so there is no separate mapping to
/// keep in sync on the JS side. Deliberately a constrained set (letters,
/// digits, function keys, a handful of named keys) rather than exhaustive:
/// covers every realistic hotkey choice without a hundred-line match arm
/// for punctuation keys nobody will bind a global shortcut to.
fn code_from_spec(s: &str) -> Result<Code, String> {
    use Code::*;
    Ok(match s {
        "KeyA" => KeyA, "KeyB" => KeyB, "KeyC" => KeyC, "KeyD" => KeyD, "KeyE" => KeyE,
        "KeyF" => KeyF, "KeyG" => KeyG, "KeyH" => KeyH, "KeyI" => KeyI, "KeyJ" => KeyJ,
        "KeyK" => KeyK, "KeyL" => KeyL, "KeyM" => KeyM, "KeyN" => KeyN, "KeyO" => KeyO,
        "KeyP" => KeyP, "KeyQ" => KeyQ, "KeyR" => KeyR, "KeyS" => KeyS, "KeyT" => KeyT,
        "KeyU" => KeyU, "KeyV" => KeyV, "KeyW" => KeyW, "KeyX" => KeyX, "KeyY" => KeyY,
        "KeyZ" => KeyZ,
        "Digit0" => Digit0, "Digit1" => Digit1, "Digit2" => Digit2, "Digit3" => Digit3,
        "Digit4" => Digit4, "Digit5" => Digit5, "Digit6" => Digit6, "Digit7" => Digit7,
        "Digit8" => Digit8, "Digit9" => Digit9,
        "F1" => F1, "F2" => F2, "F3" => F3, "F4" => F4, "F5" => F5, "F6" => F6,
        "F7" => F7, "F8" => F8, "F9" => F9, "F10" => F10, "F11" => F11, "F12" => F12,
        "Space" => Space,
        "Tab" => Tab,
        "Escape" => Escape,
        other => return Err(format!("unsupported key: {other}")),
    })
}

/// Parses a stored binding like "Ctrl+Shift+KeyO" (modifier names, in any
/// order, then one code-spec token) into a registerable Shortcut.
fn parse_shortcut(binding: &str) -> Result<Shortcut, String> {
    let mut mods = Modifiers::empty();
    let mut code_str: Option<&str> = None;
    for part in binding.split('+') {
        let part = part.trim();
        match part {
            "Ctrl" => mods |= Modifiers::CONTROL,
            "Shift" => mods |= Modifiers::SHIFT,
            "Alt" => mods |= Modifiers::ALT,
            "Meta" => mods |= Modifiers::SUPER,
            "" => {}
            other => code_str = Some(other),
        }
    }
    let code_str = code_str.ok_or_else(|| "no key in binding".to_string())?;
    let code = code_from_spec(code_str)?;
    Ok(Shortcut::new(if mods.is_empty() { None } else { Some(mods) }, code))
}

/// Shared by the set_quickpanel_visible command and the global-hotkey
/// handler, so both toggle paths behave identically. Centers the panel on
/// whichever monitor the main window currently sits on, a little above
/// vertical center — a "spotlight" position, not docked like the overlay
/// bar. Same current_monitor()-based reasoning as set_float_mode: the OS's
/// "primary monitor" isn't necessarily the one the user is looking at.
/// Smooth (the user, 18 Dec): a hidden window still animates and polls unless its page is told. Tells the page in
/// `w` whether it is on screen (.oc-shown on <html>, and window.__ocShown if the page has it). Windows and macOS.
fn tell_shown(w: &tauri::WebviewWindow, on: bool) {
    let _ = w.eval(&format!(
        "document.documentElement.classList.toggle('oc-shown',{on});window.__ocShown&&window.__ocShown({on});"
    ));
}

fn apply_quickpanel_visibility(app: &tauri::AppHandle, visible: bool) -> Result<(), String> {
    let Some(panel) = app.get_webview_window("quickpanel") else {
        return Err("quickpanel window not found".into());
    };
    if visible {
        let reference_monitor = app
            .get_webview_window("main")
            .and_then(|w| w.current_monitor().ok().flatten())
            .or_else(|| panel.current_monitor().ok().flatten());
        if let Some(monitor) = reference_monitor {
            let scale = monitor.scale_factor();
            let size = monitor.size();
            let pos = monitor.position();
            let logical_w = size.width as f64 / scale;
            let logical_h = size.height as f64 / scale;
            let origin_x = pos.x as f64 / scale;
            let origin_y = pos.y as f64 / scale;
            panel
                .set_position(tauri::Position::Logical(tauri::LogicalPosition {
                    x: origin_x + (logical_w - QUICKPANEL_SIZE.0) / 2.0,
                    y: origin_y + logical_h * 0.22,
                }))
                .map_err(|e| e.to_string())?;
        }
        panel.show().map_err(|e| e.to_string())?;
        tell_shown(&panel, true);
        // Same Windows activation quirk as the overlay bar and floating
        // widget: an inactive always-on-top window eats its first click
        // just becoming active, so focus it the moment it appears.
        let _ = panel.set_focus();
    } else {
        tell_shown(&panel, false);
        panel.hide().map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// Shows, hides, or (most commonly) toggles the quick-access panel. Called
/// from the frontend via invoke("set_quickpanel_visible", {visible}).
#[tauri::command]
fn set_quickpanel_visible(app: tauri::AppHandle, visible: bool) -> Result<(), String> {
    apply_quickpanel_visibility(&app, visible)
}

/// Rebinds the global hotkey that toggles the quick-access panel to the
/// user's chosen combination, persists it, and unregisters the previous
/// one — called from Settings via
/// invoke("set_global_hotkey", {binding: "Ctrl+Shift+KeyO"}).
#[tauri::command]
fn set_global_hotkey(app: tauri::AppHandle, binding: String) -> Result<(), String> {
    #[cfg(any(windows, target_os = "macos"))]
    {
        // Windows: the keyboard hook owns this key (hold = talk, tap = panel).
        let _ = &app;
        let chord = companion::parse_chord(&binding)?;
        companion::set_talk_chord(chord);
        write_saved_hotkey(&binding)?;
        *CURRENT_HOTKEY_STR
            .get_or_init(|| std::sync::Mutex::new(String::new()))
            .lock()
            .map_err(|_| "hotkey lock poisoned".to_string())? = binding;
        return Ok(());
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    set_global_hotkey_registered(app, binding)
}

#[cfg(not(any(windows, target_os = "macos")))]
fn set_global_hotkey_registered(app: tauri::AppHandle, binding: String) -> Result<(), String> {
    let new_shortcut = parse_shortcut(&binding)?;
    let gs = app.global_shortcut();
    let lock = CURRENT_HOTKEY.get_or_init(|| std::sync::Mutex::new(None));
    let mut current = lock.lock().map_err(|_| "hotkey lock poisoned".to_string())?;
    if let Some(old) = current.as_ref() {
        let _ = gs.unregister(*old);
    }
    gs.register(new_shortcut)
        .map_err(|e| format!("couldn't register that combination: {e}"))?;
    *current = Some(new_shortcut);
    write_saved_hotkey(&binding)?;
    *CURRENT_HOTKEY_STR
        .get_or_init(|| std::sync::Mutex::new(String::new()))
        .lock()
        .map_err(|_| "hotkey lock poisoned".to_string())? = binding;
    Ok(())
}

/// Returns the currently-registered hotkey binding string, for the
/// Settings UI to display (e.g. "Ctrl+Shift+KeyO").
#[tauri::command]
fn get_global_hotkey() -> String {
    CURRENT_HOTKEY_STR
        .get_or_init(|| std::sync::Mutex::new(DEFAULT_HOTKEY.to_string()))
        .lock()
        .map(|s| s.clone())
        .unwrap_or_else(|_| DEFAULT_HOTKEY.to_string())
}

// ---- On-screen companion (Windows; no-ops elsewhere) ----------------------

/// The companion page's clickable controls (CSS px within its window), so
/// the otherwise click-through overlay accepts clicks only over them.
#[tauri::command]
fn companion_regions(window: tauri::WebviewWindow, rects: Vec<[f64; 4]>) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_regions(&window, rects);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = (window, rects);
}

/// While the companion has something on screen: Esc stops it, and clicks
/// and scrolls are reported (to advance a guided step / clear an answer).
#[tauri::command]
fn companion_busy(busy: bool) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_busy(busy);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = busy;
}

/// Teaching a skill: report clicks (never swallowing keys) until it ends.
#[tauri::command]
fn companion_teach(on: bool) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_teaching(on);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = on;
}

/// "Do it for me" in a guided step: click the highlighted control.
#[tauri::command]
fn companion_click(x: i32, y: i32) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::click_at(x, y);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = (x, y);
}

/// The companion is on (set up and enabled) or off: off = inert shell.
#[tauri::command]
fn companion_set_active(active: bool) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_active(active);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = active;
}

/// Give (or take back) keyboard focus for the companion's type box.
#[tauri::command]
fn companion_focus(window: tauri::WebviewWindow, focus: bool) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_focus(&window, focus);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = (window, focus);
}

/// Hide the overlays from screen capture while Oculiz takes its own
/// screenshot (they're visible to the user's screenshots otherwise).
#[tauri::command]
fn companion_capture_hidden(hidden: bool) {
    #[cfg(any(windows, target_os = "macos"))]
    companion::set_capture_hidden(capture_hide::By::Page, hidden);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = hidden;
}

/// Type dictated text into the app the user is in.
#[tauri::command]
async fn paste_text(text: String) -> Result<(), String> {
    #[cfg(any(windows, target_os = "macos"))]
    return tauri::async_runtime::spawn_blocking(move || companion::paste(text))
        .await
        .map_err(|e| e.to_string())?;
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        let _ = text;
        Err("dictation typing isn't available on this platform yet".into())
    }
}

#[tauri::command]
fn companion_ready(window: tauri::WebviewWindow, index: usize) {
    let _ = index;
    #[cfg(any(windows, target_os = "macos"))]
    companion::ready(&window);
    #[cfg(not(any(windows, target_os = "macos")))]
    let _ = window;
}

/// Brings the main window to the front — used by the quick panel's
/// "Open Oculiz" button, called from a different window than "main" itself
/// (unlike set_float_mode/resize_widget, which act on whichever window
/// invoked them), so it has to name "main" explicitly rather than relying
/// on the calling window being the target.
#[tauri::command]
fn show_main_window(app: tauri::AppHandle) -> Result<(), String> {
    show_in_dock(&app);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
    Ok(())
}

#[cfg(windows)]
#[link(name = "dwmapi")]
extern "system" {
    fn DwmSetWindowAttribute(hwnd: isize, attr: u32, value: *const u32, size: u32) -> i32;
}

/// The window's title bar in Oculiz's own colours (Windows 11): it blends
/// into the app instead of a grey system strip, and follows dark/light.
fn paint_titlebar(window: &tauri::WebviewWindow, dark: bool) {
    // The same logo, in the theme's material: glowing on dark, graphite on light.
    let icon_bytes: &[u8] = if dark { include_bytes!("../icons/window-dark.png") } else { include_bytes!("../icons/window-light.png") };
    if let Ok(img) = tauri::image::Image::from_bytes(icon_bytes) {
        let _ = window.set_icon(img);
    }
    #[cfg(windows)]
    {
        if let Ok(h) = window.hwnd() {
            let hwnd = h.0 as isize;
            // COLORREF is 0x00BBGGRR.
            let rgb = |r: u32, g: u32, b: u32| -> u32 { r | (g << 8) | (b << 16) };
            let immersive: u32 = if dark { 1 } else { 0 };
            let caption = if dark { rgb(0x05, 0x07, 0x0a) } else { rgb(0xF5, 0xF8, 0xF6) };
            let text = if dark { rgb(0x86, 0x95, 0x90) } else { rgb(0x5A, 0x6A, 0x65) };
            let border = if dark { rgb(0x12, 0x18, 0x17) } else { rgb(0xDC, 0xE5, 0xE1) };
            unsafe {
                DwmSetWindowAttribute(hwnd, 20, &immersive, 4);
                DwmSetWindowAttribute(hwnd, 35, &caption, 4);
                DwmSetWindowAttribute(hwnd, 36, &text, 4);
                DwmSetWindowAttribute(hwnd, 34, &border, 4);
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (window, dark);
    }
}

/// Whether Oculiz starts dark: the saved appearance, or Windows' own app
/// theme when it's set to follow the system.
fn starts_dark() -> bool {
    let pref = settings_path()
        .and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .and_then(|v| v.get("theme").and_then(|b| b.as_str().map(String::from)))
        .unwrap_or_else(|| "dark".into());
    match pref.as_str() {
        "light" => false,
        "system" => {
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                let out = std::process::Command::new("reg")
                    .args(["query", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "/v", "AppsUseLightTheme"])
                    .creation_flags(0x08000000)
                    .output();
                match out {
                    Ok(o) => !String::from_utf8_lossy(&o.stdout).contains("0x1"),
                    Err(_) => true,
                }
            }
            #[cfg(not(windows))]
            {
                true
            }
        }
        _ => true,
    }
}

#[tauri::command]
fn set_titlebar(window: tauri::WebviewWindow, dark: bool) {
    paint_titlebar(&window, dark);
}

/// Hides the main window (it keeps running in the tray) — used when the user
/// starts presenting their screen to the companion from the chat composer.
#[tauri::command]
fn hide_main_window(app: tauri::AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
    }
    Ok(())
}

/// Toggles Oculiz between a normal window and a small always-on-top
/// floating widget parked near the screen's bottom-right corner — the
/// piece that lets it stay visible while you work in another app (Fusion
/// 360, Excel, ...), matching the reference mockups. Called from the
/// frontend via `window.__TAURI__.core.invoke("set_float_mode", {enabled})`.
#[tauri::command]
fn set_float_mode(window: tauri::WebviewWindow, enabled: bool) -> Result<(), String> {
    log_line(&format!("set_float_mode({enabled}) called"));

    let result = (|| -> Result<(), String> {
        let saved = SAVED_FRAME.get_or_init(|| std::sync::Mutex::new(None));

        if !enabled {
            window.set_always_on_top(false).map_err(|e| e.to_string())?;
            // Only touch geometry if we were the ones who changed it. The
            // frontend also calls this on paths that never entered widget
            // mode (e.g. a refused live-share start) — leave the window as
            // the user has it in that case.
            let Some(frame) = saved.lock().unwrap().take() else {
                log_line("  set_float_mode(false): no saved frame — leaving window geometry alone");
                return Ok(());
            };
            window
                .set_size(tauri::Size::Physical(frame.size))
                .map_err(|e| e.to_string())?;
            window
                .set_position(tauri::Position::Physical(frame.position))
                .map_err(|e| e.to_string())?;
            if frame.fullscreen {
                window.set_fullscreen(true).map_err(|e| e.to_string())?;
            }
            log_line(&format!(
                "  restored frame {}x{} at ({},{}) fullscreen={}",
                frame.size.width, frame.size.height, frame.position.x, frame.position.y, frame.fullscreen
            ));
            return Ok(());
        }

        let was_fullscreen = window.is_fullscreen().unwrap_or(false);
        {
            let mut slot = saved.lock().unwrap();
            if slot.is_none() {
                *slot = Some(SavedFrame {
                    size: window.inner_size().map_err(|e| e.to_string())?,
                    position: window.outer_position().map_err(|e| e.to_string())?,
                    fullscreen: was_fullscreen,
                });
            }
        }
        if was_fullscreen {
            // A fullscreen NSWindow can't be shrunk; leave fullscreen first.
            window.set_fullscreen(false).map_err(|e| e.to_string())?;
        }
        window.set_always_on_top(true).map_err(|e| e.to_string())?;

        let monitor = window
            .current_monitor()
            .map_err(|e| e.to_string())?
            .ok_or_else(|| "no current monitor detected".to_string())?;
        let scale = monitor.scale_factor();
        let size = monitor.size();
        let pos = monitor.position();
        let logical_w = size.width as f64 / scale;
        let logical_h = size.height as f64 / scale;
        let origin_x = pos.x as f64 / scale;
        let origin_y = pos.y as f64 / scale;
        log_line(&format!(
            "  current_monitor size={logical_w}x{logical_h} origin=({origin_x},{origin_y}) scale={scale}"
        ));
        let widget_pos = tauri::LogicalPosition {
            x: origin_x + logical_w - WIDGET_SIZE.0 - 24.0,
            y: origin_y + logical_h - WIDGET_SIZE.1 - 48.0,
        };
        let apply = move |w: &tauri::WebviewWindow| -> Result<(), String> {
            w.set_size(tauri::Size::Logical(tauri::LogicalSize { width: WIDGET_SIZE.0, height: WIDGET_SIZE.1 }))
                .map_err(|e| e.to_string())?;
            w.set_position(tauri::Position::Logical(widget_pos)).map_err(|e| e.to_string())?;
            Ok(())
        };
        apply(&window)?;
        if was_fullscreen {
            // Leaving fullscreen is animated on macOS and the window's
            // pre-fullscreen frame lands after the animation, on top of the
            // widget size set above — so apply the widget geometry once more
            // after it settles.
            let w = window.clone();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(900));
                let _ = apply(&w);
                let _ = w.set_focus();
            });
        }
        let _ = window.set_focus();
        Ok(())
    })();

    match &result {
        Ok(()) => log_line("  set_float_mode: OK"),
        Err(e) => log_line(&format!("  set_float_mode: ERROR: {e}")),
    }
    result
}

/// Resizes the floating widget between its small "live" size and the taller
/// "review" size (shown after Stop sharing), keeping it parked bottom-right.
#[tauri::command]
fn resize_widget(window: tauri::WebviewWindow, tall: bool) -> Result<(), String> {
    let target = if tall { WIDGET_REVIEW_SIZE } else { WIDGET_SIZE };
    window
        .set_size(tauri::Size::Logical(tauri::LogicalSize { width: target.0, height: target.1 }))
        .map_err(|e| e.to_string())?;
    if let Ok(Some(monitor)) = window.current_monitor() {
        let scale = monitor.scale_factor();
        let size = monitor.size();
        let pos = monitor.position();
        let logical_w = size.width as f64 / scale;
        let logical_h = size.height as f64 / scale;
        let origin_x = pos.x as f64 / scale;
        let origin_y = pos.y as f64 / scale;
        let _ = window.set_position(tauri::Position::Logical(tauri::LogicalPosition {
            x: origin_x + logical_w - target.0 - 24.0,
            y: origin_y + logical_h - target.1 - 48.0,
        }));
    }
    // Growing into the review widget (after "Stop sharing") still needs its
    // own Exit/X button and Send button to work on the very first click —
    // same always-on-top activation issue as set_float_mode/set_overlay_visible.
    let _ = window.set_focus();
    Ok(())
}

/// Shows or hides the ambient "Oculiz is listening and watching your
/// screen" bar docked to the top of the primary monitor — the piece from
/// the Fusion 360 mockup that pairs with the floating widget so Oculiz
/// visibly stays present while you work in another app. A separate
/// always-on-top window (not a child of "main") because it needs to sit
/// above whatever app has focus. It does take focus for itself once shown
/// (see the set_focus() call below) — without that, its own buttons need
/// two clicks to register, since the first click on an inactive window
/// just activates it on Windows.
#[tauri::command]
fn set_overlay_visible(app: tauri::AppHandle, visible: bool) -> Result<(), String> {
    log_line(&format!("set_overlay_visible({visible}) called"));

    let result = (|| -> Result<(), String> {
        let Some(overlay) = app.get_webview_window("overlay") else {
            return Err("overlay window not found".into());
        };
        // Position relative to whichever monitor the MAIN window is
        // currently on (not the overlay's own — it starts at a fixed 0,0
        // and has never been shown yet, so its own "current monitor" isn't
        // meaningful) — same multi-monitor reasoning as set_float_mode.
        let reference_monitor = app
            .get_webview_window("main")
            .and_then(|w| w.current_monitor().ok().flatten());
        if visible {
            if let Some(monitor) = reference_monitor {
                let scale = monitor.scale_factor();
                let size = monitor.size();
                let pos = monitor.position();
                let logical_w = size.width as f64 / scale;
                let origin_x = pos.x as f64 / scale;
                let origin_y = pos.y as f64 / scale;
                log_line(&format!(
                    "  reference monitor width={logical_w} origin=({origin_x},{origin_y}) scale={scale}"
                ));
                overlay
                    .set_size(tauri::Size::Logical(tauri::LogicalSize {
                        width: OVERLAY_SIZE.0,
                        height: OVERLAY_SIZE.1,
                    }))
                    .map_err(|e| e.to_string())?;
                overlay
                    .set_position(tauri::Position::Logical(tauri::LogicalPosition {
                        x: origin_x + (logical_w - OVERLAY_SIZE.0) / 2.0,
                        y: origin_y + 8.0,
                    }))
                    .map_err(|e| e.to_string())?;
            } else {
                log_line("  WARNING: no reference monitor found, showing overlay at its default position");
            }
            overlay.show().map_err(|e| e.to_string())?;
            tell_shown(&overlay, true);
            // On Windows, a click on a window that isn't already the active
            // one is often consumed just activating it — the click doesn't
            // also reach the control underneath, so "Stop sharing" needs a
            // *second* click to actually register. Since this overlay only
            // ever appears while some other app has focus (that's the whole
            // point of it), every first click would silently do nothing.
            // Focusing it the moment it appears means it's already active
            // by the time the user goes to click it.
            let _ = overlay.set_focus();
        } else {
            tell_shown(&overlay, false);
            overlay.hide().map_err(|e| e.to_string())?;
        }
        Ok(())
    })();

    match &result {
        Ok(()) => log_line("  set_overlay_visible: OK"),
        Err(e) => log_line(&format!("  set_overlay_visible: ERROR: {e}")),
    }
    result
}

/// Bring an already-running Oculiz's main window to the front (called when a
/// second launch is detected). Raw user32 FFI so it needs no extra crate —
/// the plugin-based single-instance path pulled in native deps that tripped
/// this machine's Application Control policy at build time.
#[cfg(windows)]
fn focus_existing_window() {
    use std::os::windows::ffi::OsStrExt;

    #[link(name = "user32")]
    extern "system" {
        fn FindWindowW(class_name: *const u16, window_name: *const u16) -> isize;
        fn ShowWindow(hwnd: isize, cmd: i32) -> i32;
        fn SetForegroundWindow(hwnd: isize) -> i32;
    }

    let title: Vec<u16> = std::ffi::OsStr::new("Oculiz")
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();
    unsafe {
        let hwnd = FindWindowW(std::ptr::null(), title.as_ptr());
        if hwnd != 0 {
            const SW_RESTORE: i32 = 9;
            ShowWindow(hwnd, SW_RESTORE);
            SetForegroundWindow(hwnd);
        }
    }
}

fn main() {
    // Single-instance guard, dependency-free. Oculiz spawns a Python backend
    // that binds port 7842; if a second copy launches (a stray earlier
    // instance still running, a double-click, or an orphaned backend left by
    // a past crash) its sidecar can't bind the port and the app appears to
    // crash / show a dead window. Detect an already-running instance by the
    // port being live, bring its window to the front, and exit — instead of
    // starting a doomed second one.
    // An OS lock first: instant, even while the first copy is still starting
    // (its backend loads speech models before it opens its port).
    #[cfg(windows)]
    if !external_backend() {
        #[link(name = "kernel32")]
        extern "system" {
            fn CreateMutexW(attrs: *const u8, initial_owner: i32, name: *const u16) -> isize;
            fn GetLastError() -> u32;
        }
        let name: Vec<u16> = "OculizDesktopSingleInstance".encode_utf16().chain(std::iter::once(0)).collect();
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, name.as_ptr()) };
        const ERROR_ALREADY_EXISTS: u32 = 183;
        if handle != 0 && unsafe { GetLastError() } == ERROR_ALREADY_EXISTS {
            focus_existing_window();
            return;
        }
        // Held (never closed) for the life of this process.
        std::mem::forget(handle);
    }
    if let Ok(addr) = BACKEND_ADDR.parse::<SocketAddr>() {
        if !external_backend() && TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok() {
            #[cfg(windows)]
            focus_existing_window();
            return;
        }
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![
            set_titlebar,
            set_float_mode,
            set_overlay_visible,
            resize_widget,
            set_quickpanel_visible,
            set_global_hotkey,
            get_global_hotkey,
            show_main_window,
            hide_main_window,
            companion_regions,
            companion_busy,
            companion_set_active,
            companion_click,
            companion_teach,
            companion_focus,
            paste_text,
            companion_ready,
            companion_capture_hidden,
            set_autostart,
            autostart_status,
            settings_key
        ])
        .setup(|app| {
            let resource_dir = app.path().resource_dir().expect("no resource dir");
            let data_dir = app.path().app_data_dir().expect("no app data dir");
            std::fs::create_dir_all(&data_dir).ok();
            let _ = LOG_PATH.set(data_dir.join("oculiz-shell.log"));
            let _ = DATA_DIR.set(data_dir.clone());
            log_line("=== Oculiz shell starting ===");

            let frontend_dir = resource_dir.join("frontend");

            if external_backend() {
                log_line("  OCULIZ_EXTERNAL_BACKEND=1: using the backend already running on 7842");
            } else {
                // The backend ships as a folder (backend-bin/): starting it is
                // instant, where a single-file build unpacked ~170 MB first.
                // Versions before 0.10.7 shipped the backend as one big exe
                // beside oculiz.exe; it's unused now, so tidy it away.
                if resource_dir.join("backend-bin").is_dir() {
                    let old = resource_dir.join(if cfg!(windows) { "oculiz-backend.exe" } else { "oculiz-backend" });
                    if old.is_file() && std::fs::remove_file(&old).is_ok() {
                        log_line("  removed the old single-file backend");
                    }
                }
                let exe = resource_dir
                    .join("backend-bin")
                    .join(if cfg!(windows) { "oculiz-backend.exe" } else { "oculiz-backend" });
                if let Some(child) = spawn_backend(&exe, &frontend_dir, &data_dir) {
                    SIDECAR_CHILD
                        .get_or_init(|| std::sync::Mutex::new(None))
                        .lock()
                        .unwrap()
                        .replace(child);
                    watch_backend(exe, frontend_dir.clone(), data_dir.clone());
                }
            }

            // Block (main setup thread) until the backend's port accepts
            // connections, so the window doesn't flash a connection-refused
            // error on first paint. Up to 60s: the onefile sidecar unpacks
            // ~100MB and imports the ML stack on every launch, which measured
            // ~20s cold on an 8GB M-series Mac — the loop exits the instant
            // the port opens, so the ceiling only matters on slow starts.
            let addr: SocketAddr = BACKEND_ADDR.parse().unwrap();
            for _ in 0..600 {
                if TcpStream::connect_timeout(&addr, Duration::from_millis(100)).is_ok() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(100));
            }
            if external_backend() {
                let t = read_token_file(&data_dir);
                let _ = API_TOKEN.set(t);
                let k = std::fs::read_to_string(data_dir.join("settings-key")).unwrap_or_default();
                let _ = SETTINGS_KEY.set(k.trim().to_string());
            }
            start_shell_socket(shell_endpoint(&data_dir), API_TOKEN.get().cloned().unwrap_or_default());

            // Cache-busting nonce per launch. WebView2 aggressively caches
            // http responses (including the root index.html, which has no
            // query string of its own to bust), so after a rebuild the
            // window could keep running the PREVIOUS build's HTML/JS — the
            // cause of more than one "I clicked it and nothing changed"
            // report. A fresh nonce makes every launch a new URL, forcing a
            // fresh fetch of index.html (and thus the ?v= app.js/style.css).
            let nonce = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let main_url = format!("{}/?_={}", BACKEND_URL, nonce);

            // min_inner_size is set BELOW the float-mode widget size on
            // purpose — set_float_mode()/resize_widget() only ever call
            // set_size(), so the constraint from here must already be small
            // enough for every size they reach or the OS refuses the resize.
            // Started at login: straight into the tray / menu bar (F28).
            // Windows' Run entry passes --background; macOS's login item is
            // told by its open-application Apple event (logged, so a signed
            // build at a real login shows what macOS sent).
            #[cfg(target_os = "macos")]
            let mac_login = {
                let (ev, prop) = autostart::mac::current_apple_event();
                let at_login = autostart::launched_at_login(ev, prop);
                log_line(&format!("  login launch: {at_login} (apple event {ev:08x?}, prop {prop:08x?})"));
                at_login
            };
            #[cfg(not(target_os = "macos"))]
            let mac_login = false;
            let start_hidden = autostart::start_hidden(std::env::args().any(|a| a == "--background"), mac_login);
            #[cfg(target_os = "macos")]
            if start_hidden {
                // No Dock icon until the user opens a window (show_in_dock).
                app.set_activation_policy(tauri::ActivationPolicy::Accessory);
            }
            let dark = starts_dark();
            let main_window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(main_url.parse().unwrap()))
                .on_navigation(nav_guard::handler("main".into()))
                .initialization_script(&token_script())
                .title("Oculiz")
                .inner_size(NORMAL_SIZE.0, NORMAL_SIZE.1)
                .min_inner_size(WIDGET_SIZE.0, WIDGET_SIZE.1)
                .background_color(if dark { tauri::window::Color(5, 7, 10, 255) } else { tauri::window::Color(245, 248, 246, 255) })
                .visible(!start_hidden)
                .build()?;
            paint_titlebar(&main_window, dark);

            if let Err(e) = build_tray(app) {
                log_line(&format!("WARNING: tray icon failed: {e}"));
            }
            // Applied on every launch, on both platforms (F28).
            if let Err(e) = apply_autostart(read_setting_bool("start_at_login", true)) {
                log_line(&format!("WARNING: start at login not updated: {e}"));
            }

            // Ambient top-of-screen status bar (hidden until float mode is
            // turned on from the frontend). Undecorated, transparent, and
            // click-through so it never gets in the way of whatever app is
            // underneath it — purely a "still here, still watching" signal.
            let overlay_url = format!("{}/overlay.html?_={}", BACKEND_URL, nonce);
            // Deliberately NOT click-through (no set_ignore_cursor_events):
            // it carries a real "Stop sharing" button per the reference
            // mockup. Sized to just the small pill itself rather than the
            // full monitor width, so the only screen area it can ever
            // intercept clicks over is the small centered strip it actually
            // occupies — not spanning past it into space the app underneath
            // still needs to be clickable.
            WebviewWindowBuilder::new(app, "overlay", WebviewUrl::External(overlay_url.parse().unwrap()))
                .on_navigation(nav_guard::handler("overlay".into()))
                .initialization_script(&token_script())
                .title("Oculiz Overlay")
                .decorations(false)
                .transparent(true)
                // window.transparent(true) alone isn't enough on Windows —
                // WebView2 itself still paints an opaque white background
                // by default underneath the page content, showing up as a
                // white rectangle around the overlay's actual rounded pill
                // shape. This makes the WebView2 surface itself transparent
                // too, so only the CSS-drawn #bar pill is visible.
                .background_color(tauri::webview::Color(0, 0, 0, 0))
                // Windows' DWM draws its own drop shadow around undecorated
                // windows by default — on a fully transparent window this
                // renders as a hard-edged white/grey rectangle hugging the
                // window bounds, completely unrelated to the CSS box-shadow
                // #bar already draws itself. Disabling it here leaves only
                // the real, soft, rounded shadow the CSS produces.
                .shadow(false)
                .always_on_top(true)
                .skip_taskbar(true)
                .resizable(false)
                .visible(false)
                .inner_size(OVERLAY_SIZE.0, OVERLAY_SIZE.1)
                .position(0.0, 0.0)
                .build()?;

            // Quick-access panel: a small always-on-top "spotlight" window
            // the global hotkey below toggles — type, converse, or switch
            // tool/model without opening the full app. Same transparency +
            // no-DWM-shadow treatment as the overlay bar, for the same
            // reasons (a solid rectangle would otherwise show around the
            // panel's own rounded card / the collapsed glowing-logo state).
            let quickpanel_url = format!("{}/quickpanel.html?_={}", BACKEND_URL, nonce);
            WebviewWindowBuilder::new(app, "quickpanel", WebviewUrl::External(quickpanel_url.parse().unwrap()))
                .on_navigation(nav_guard::handler("quickpanel".into()))
                .initialization_script(&token_script())
                .title("Oculiz Quick Panel")
                .decorations(false)
                .transparent(true)
                .background_color(tauri::webview::Color(0, 0, 0, 0))
                .shadow(false)
                .always_on_top(true)
                .skip_taskbar(true)
                .resizable(false)
                .visible(false)
                .inner_size(QUICKPANEL_SIZE.0, QUICKPANEL_SIZE.1)
                .position(0.0, 0.0)
                .build()?;
            log_line("  quickpanel window built OK");

            // Global hotkey (customizable in Settings, "Ctrl+Shift+O" by
            // default) toggles the quick-access panel. Only one global
            // shortcut is ever registered for this purpose, so the handler
            // doesn't need to check which Shortcut fired — set_global_hotkey
            // swaps out the registration itself when the user rebinds it,
            // and this same handler keeps working unchanged either way.
            let saved_hotkey = read_saved_hotkey().unwrap_or_else(|| DEFAULT_HOTKEY.to_string());
            let (initial_shortcut, saved_hotkey) = match parse_shortcut(&saved_hotkey) {
                Ok(s) => (s, saved_hotkey),
                // Corrupted/unparseable saved value — fall back to the
                // default rather than failing to register any hotkey at
                // all, and make sure the string we display matches what
                // actually got registered. Never panic here (this runs on
                // every startup, before any window exists) — if even the
                // default somehow fails to parse, fall back further to a
                // Shortcut built directly with no string parsing at all.
                Err(_) => (
                    parse_shortcut(DEFAULT_HOTKEY)
                        .unwrap_or_else(|_| Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::KeyO)),
                    DEFAULT_HOTKEY.to_string(),
                ),
            };
            // Windows: the on-screen companion. Its keyboard hook owns the
            // binding (hold = talk, tap = quick panel), so nothing is
            // registered with the global-shortcut plugin there.
            #[cfg(any(windows, target_os = "macos"))]
            {
                companion::start(app.handle(), &saved_hotkey);
                CURRENT_HOTKEY_STR
                    .get_or_init(|| std::sync::Mutex::new(String::new()))
                    .lock()
                    .unwrap()
                    .clone_from(&saved_hotkey);
                let _ = &initial_shortcut;
                log_line("=== setup() complete ===");
                return Ok(());
            }

            #[allow(unreachable_code)]
            app.handle().plugin(
                tauri_plugin_global_shortcut::Builder::new()
                    .with_handler(move |app, _shortcut, event| {
                        if event.state() != ShortcutState::Pressed {
                            return;
                        }
                        let Some(panel) = app.get_webview_window("quickpanel") else { return; };
                        let currently_visible = panel.is_visible().unwrap_or(false);
                        let _ = apply_quickpanel_visibility(app, !currently_visible);
                    })
                    .build(),
            )?;
            // Not a startup-fatal `?`: another app can legitimately already
            // own this exact combination (a real possibility, not just a
            // theoretical one — the whole point of this feature is a
            // *user-chosen* key, and there's no way to know in advance
            // whether it collides with something else already running).
            // Losing the hotkey is recoverable from Settings; the app
            // failing to start at all over it is not.
            match app.global_shortcut().register(initial_shortcut) {
                Ok(()) => {
                    CURRENT_HOTKEY
                        .get_or_init(|| std::sync::Mutex::new(None))
                        .lock()
                        .unwrap()
                        .replace(initial_shortcut);
                    CURRENT_HOTKEY_STR
                        .get_or_init(|| std::sync::Mutex::new(String::new()))
                        .lock()
                        .unwrap()
                        .clone_from(&saved_hotkey);
                }
                Err(e) => {
                    log_line(&format!(
                        "WARNING: couldn't register global hotkey '{saved_hotkey}' at startup: {e} \
                         (probably already bound by another app) — rebind it from Settings > Shortcuts"
                    ));
                }
            }

            log_line("=== setup() complete ===");
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Oculiz")
        .run(|app_handle, event| match event {
            // The "overlay" window is created hidden and never closed (only
            // shown/hidden), so Tauri's default "quit when all windows are
            // closed" never fires when the user closes "main" — the process
            // (and the backend sidecar it spawned) would otherwise linger
            // forever, silently blocking the next launch. Force a real exit,
            // and take the sidecar down with it instead of orphaning it.
            //
            // Unless "Keep Oculiz running when I close the window" is on (the
            // default): then the window just hides and Oculiz stays in the
            // tray, so "Hey Oculiz", Ctrl+O and the orb keep working.
            tauri::RunEvent::WindowEvent {
                label,
                event: tauri::WindowEvent::CloseRequested { api, .. },
                ..
            } if label == "main" => {
                if read_setting_bool("run_in_background", true) {
                    api.prevent_close();
                    if let Some(w) = app_handle.get_webview_window("main") {
                        let _ = w.hide();
                    }
                    let _ = tauri::Emitter::emit(app_handle, "oc:hidden-to-tray", serde_json::json!({}));
                    log_line("main window closed: still running in the tray");
                } else {
                    stop_sidecar();
                    app_handle.exit(0);
                }
            }
            // Cmd+Q on macOS (and any other app-level quit) never goes
            // through the window's close button, so it never hit the arm
            // above — measured: the backend (both bootloader and its child)
            // outlived the shell and kept port 7842 bound, which made the
            // next launch trip the single-instance guard and exit silently.
            tauri::RunEvent::Exit => stop_sidecar(),
            _ => {}
        });
}

fn spawn_backend(
    exe: &std::path::Path,
    frontend_dir: &std::path::Path,
    data_dir: &std::path::Path,
) -> Option<std::process::Child> {
    // The same token on a restart: the open webviews keep the one they have.
    let token = API_TOKEN.get_or_init(make_token).clone();
    let settings = SETTINGS_KEY.get_or_init(make_token).clone();
    let mut cmd = std::process::Command::new(exe);
    cmd.current_dir(exe.parent().unwrap_or(frontend_dir))
        .env("OCULIZ_API_TOKEN", token)
        .env("OCULIZ_SETTINGS_KEY", settings)
        .env("OCULIZ_SHELL_SOCKET", shell_endpoint(data_dir))
        .env("OCULIZ_FRONTEND_DIR", frontend_dir.to_string_lossy().to_string())
        .env("OCULIZ_DATA_DIR", data_dir.to_string_lossy().to_string())
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    match cmd.spawn() {
        Ok(child) => {
            log_line(&format!("  backend started (pid {})", child.id()));
            Some(child)
        }
        Err(e) => {
            log_line(&format!("  ERROR: couldn't start the backend at {}: {}", exe.display(), e));
            None
        }
    }
}

/// The window, orb and shortcuts outlive the backend, so a crashed backend
/// looks like a frozen app. Start it again, but give up if it keeps dying.
/// Ends when `stop_sidecar` has taken the child (the app is quitting).
fn watch_backend(exe: std::path::PathBuf, frontend_dir: std::path::PathBuf, data_dir: std::path::PathBuf) {
    const MAX_RESTARTS: usize = 5;
    const WINDOW: Duration = Duration::from_secs(600);
    std::thread::spawn(move || {
        let mut restarts: Vec<std::time::Instant> = Vec::new();
        loop {
            std::thread::sleep(Duration::from_secs(2));
            let Some(slot) = SIDECAR_CHILD.get() else { return };
            // Held across the restart, so quitting can't miss the new child.
            let mut guard = slot.lock().unwrap();
            let Some(child) = guard.as_mut() else { return };
            let status = match child.try_wait() {
                Ok(Some(status)) => status,
                _ => continue,
            };
            log_line(&format!("WARNING: the backend stopped on its own ({status})"));
            restarts.retain(|t| t.elapsed() < WINDOW);
            if restarts.len() >= MAX_RESTARTS {
                log_line("  it keeps stopping; not restarting it again");
                return;
            }
            restarts.push(std::time::Instant::now());
            match spawn_backend(&exe, &frontend_dir, &data_dir) {
                Some(new_child) => *guard = Some(new_child),
                None => return,
            }
        }
    });
}

/// Tears down the backend sidecar completely. Idempotent — safe to call from
/// both the main-window close path and the process-exit path.
fn stop_sidecar() {
    if let Some(child) = SIDECAR_CHILD
        .get_or_init(|| std::sync::Mutex::new(None))
        .lock()
        .unwrap()
        .take()
    {
        let mut child = child;
        let _ = child.kill();
        let _ = child.wait();
    }
    // PyInstaller's --onefile bootloader (the direct child .kill() above
    // reaches) unpacks itself and then execs the REAL Python process as its
    // own grandchild — a process Tauri's handle to the sidecar never sees,
    // so it survives the kill above and keeps port 7842 bound forever.
    // Since this is a single-instance app, any oculiz-backend running is
    // unambiguously ours; taskkill's /T tree-kills the bootloader + that
    // grandchild together regardless of the exact parent/child
    // relationship between them.
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        let _ = std::process::Command::new("taskkill")
            .args(["/F", "/IM", "oculiz-backend.exe", "/T"])
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }
    // Same grandchild problem on macOS/Linux; pkill by exact process name
    // is the unix equivalent of taskkill /IM. SIGKILL (-9), matching
    // taskkill's /F: a plain SIGTERM lets uvicorn do a graceful shutdown
    // that measured several seconds on Cmd+Q, during which port 7842 stays
    // bound — long enough for an immediate relaunch to trip the
    // single-instance guard above and exit silently. The backend keeps no
    // state that needs a graceful stop (conversations/log/settings are all
    // written through on each request).
    #[cfg(not(windows))]
    {
        let _ = std::process::Command::new("pkill")
            .args(["-9", "-x", "oculiz-backend"])
            .status();
    }
}
