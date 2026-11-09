// Oculiz desktop shell.
//
// This binary does not implement the router, the model clients, or the UI —
// those live in the Python backend (frozen into the `oculiz-backend`
// sidecar) and the static frontend/ page. This Rust code:
//   1. Spawns oculiz-backend as a child process on a known local port.
//   2. Waits for it to come up, then opens a window pointed at it.
//   3. Registers a global hotkey (Ctrl+Shift+O) that brings the window to
//      the front and tells the frontend to start a push-to-talk voice
//      turn — no wake word, no background listening; this only fires on
//      an explicit key press (Engineering Spec Decision 03 / PRD 11.4).
// Per the Engineering Spec (Section 7.3): "Tauri (Rust) spawns the Python
// backend as a child process on startup."

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::Write;
use std::net::{SocketAddr, TcpStream};
use std::sync::OnceLock;
use std::time::Duration;

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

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
const DEFAULT_HOTKEY: &str = "Ctrl+Shift+KeyO";

static LOG_PATH: OnceLock<std::path::PathBuf> = OnceLock::new();
static DATA_DIR: OnceLock<std::path::PathBuf> = OnceLock::new();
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
static SIDECAR_CHILD: OnceLock<std::sync::Mutex<Option<CommandChild>>> = OnceLock::new();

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
        // Same Windows activation quirk as the overlay bar and floating
        // widget: an inactive always-on-top window eats its first click
        // just becoming active, so focus it the moment it appears.
        let _ = panel.set_focus();
    } else {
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

/// Brings the main window to the front — used by the quick panel's
/// "Open Oculiz" button, called from a different window than "main" itself
/// (unlike set_float_mode/resize_widget, which act on whichever window
/// invoked them), so it has to name "main" explicitly rather than relying
/// on the calling window being the target.
#[tauri::command]
fn show_main_window(app: tauri::AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
    Ok(())
}

/// Windows hidden by the last `hide_for_capture(true)`, so `false` restores
/// exactly those (never pops up a window that was already hidden).
static HIDDEN_FOR_CAPTURE: std::sync::Mutex<Vec<String>> = std::sync::Mutex::new(Vec::new());

/// Guide mode: hides Oculiz's own visible windows (the floating widget and
/// the overlay bar) for the instant a screenshot is taken, then brings back
/// exactly those — so the widget never covers what the user is asking about.
/// Hide/restore rather than OS content protection: content protection isn't
/// reliably honoured by every macOS capture path, and while on it would also
/// blank Oculiz out of the user's own Zoom/Meet screen shares.
#[tauri::command]
fn hide_for_capture(app: tauri::AppHandle, hidden: bool) -> Result<(), String> {
    let mut list = HIDDEN_FOR_CAPTURE.lock().map_err(|e| e.to_string())?;
    if hidden {
        list.clear();
        for label in ["overlay", "main"] {
            if let Some(w) = app.get_webview_window(label) {
                if w.is_visible().unwrap_or(false) {
                    w.hide().map_err(|e| e.to_string())?;
                    list.push(label.to_string());
                }
            }
        }
    } else {
        for label in list.drain(..) {
            if let Some(w) = app.get_webview_window(&label) {
                let _ = w.show();
            }
        }
        // Keep typing in the widget for the next step without a click.
        if let Some(main) = app.get_webview_window("main") {
            let _ = main.set_focus();
        }
    }
    Ok(())
}

/// Toggles Oculiz between a normal window and a small always-on-top
/// floating widget parked near the screen's bottom-right corner — the
/// piece that lets it stay visible while you work in another app (Fusion
/// 360, Excel, ...), matching the reference mockups. Called from the
/// frontend via `window.__TAURI__.core.invoke("set_float_mode", {enabled})`.
/// Keeps a floating Oculiz window (the widget, the top bar) on screen while
/// the user moves around: on every desktop/Space, and over full-screen apps.
/// Always-on-top alone only covers windows on the current Space, so switching
/// desktops or into a full-screen app left the widget behind and it looked
/// minimized. Tauri's visible_on_all_workspaces covers Spaces; full-screen
/// apps also need AppKit's FullScreenAuxiliary flag, set directly here.
fn keep_on_every_space(window: &tauri::WebviewWindow, enabled: bool) {
    let _ = window.set_visible_on_all_workspaces(enabled);
    #[cfg(target_os = "macos")]
    {
        let w = window.clone();
        let _ = window.run_on_main_thread(move || {
            use objc2_app_kit::{NSWindow, NSWindowCollectionBehavior};
            let Ok(ptr) = w.ns_window() else { return };
            // SAFETY: Tauri hands back this window's live NSWindow, and we're
            // on the main thread, where AppKit requires these calls.
            let ns_window: &NSWindow = unsafe { &*(ptr as *const NSWindow) };
            let flags = NSWindowCollectionBehavior::CanJoinAllSpaces
                | NSWindowCollectionBehavior::FullScreenAuxiliary;
            let mut behavior = ns_window.collectionBehavior();
            if enabled {
                behavior |= flags;
            } else {
                behavior &= !flags;
            }
            ns_window.setCollectionBehavior(behavior);
        });
    }
}

#[tauri::command]
fn set_float_mode(window: tauri::WebviewWindow, enabled: bool) -> Result<(), String> {
    log_line(&format!("set_float_mode({enabled}) called"));

    let result = (|| -> Result<(), String> {
        let saved = SAVED_FRAME.get_or_init(|| std::sync::Mutex::new(None));

        if !enabled {
            window.set_always_on_top(false).map_err(|e| e.to_string())?;
            keep_on_every_space(&window, false);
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
        keep_on_every_space(&window, true);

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
            keep_on_every_space(&overlay, true);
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

/// The bundle identifier was "com.oculiz.app" until it changed to
/// "com.oculiz.desktop" (an identifier ending in ".app" clashes with the
/// macOS bundle extension). The app data dir is named after the identifier,
/// so without this an update would look like a fresh install: no chat
/// history, settings or account. Copies — never moves — the old dir the
/// first time the new one is missing, so the old one stays as a backup.
/// Returns whether anything was copied.
const LEGACY_IDENTIFIER: &str = "com.oculiz.app";

fn migrate_legacy_data_dir(new: &std::path::Path, old: &std::path::Path) -> std::io::Result<bool> {
    if new.exists() || !old.is_dir() {
        return Ok(false);
    }
    fn copy_dir(from: &std::path::Path, to: &std::path::Path) -> std::io::Result<()> {
        std::fs::create_dir_all(to)?;
        for entry in std::fs::read_dir(from)? {
            let entry = entry?;
            let target = to.join(entry.file_name());
            if entry.file_type()?.is_dir() {
                copy_dir(&entry.path(), &target)?;
            } else {
                std::fs::copy(entry.path(), &target)?;
            }
        }
        Ok(())
    }
    // Copy into a sibling temp dir, then rename into place, so a failure
    // half-way never leaves a partial new dir that blocks a later retry.
    let staging = new.with_extension("migrating");
    let _ = std::fs::remove_dir_all(&staging);
    copy_dir(old, &staging)?;
    std::fs::rename(&staging, new)?;
    Ok(true)
}

fn main() {
    // Single-instance guard, dependency-free. Oculiz spawns a Python backend
    // that binds port 7842; if a second copy launches (a stray earlier
    // instance still running, a double-click, or an orphaned backend left by
    // a past crash) its sidecar can't bind the port and the app appears to
    // crash / show a dead window. Detect an already-running instance by the
    // port being live, bring its window to the front, and exit — instead of
    // starting a doomed second one.
    if let Ok(addr) = BACKEND_ADDR.parse::<SocketAddr>() {
        if TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok() {
            #[cfg(windows)]
            focus_existing_window();
            return;
        }
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![
            set_float_mode,
            set_overlay_visible,
            resize_widget,
            set_quickpanel_visible,
            set_global_hotkey,
            get_global_hotkey,
            show_main_window,
            hide_for_capture
        ])
        .setup(|app| {
            let resource_dir = app.path().resource_dir().expect("no resource dir");
            let data_dir = app.path().app_data_dir().expect("no app data dir");
            let legacy_data_dir = data_dir.with_file_name(LEGACY_IDENTIFIER);
            let migrated_data = migrate_legacy_data_dir(&data_dir, &legacy_data_dir);
            std::fs::create_dir_all(&data_dir).ok();
            let _ = LOG_PATH.set(data_dir.join("oculiz-shell.log"));
            let _ = DATA_DIR.set(data_dir.clone());
            log_line("=== Oculiz shell starting ===");
            match &migrated_data {
                Ok(true) => log_line(&format!("  copied app data from {}", legacy_data_dir.display())),
                Ok(false) => {}
                Err(e) => log_line(&format!("  WARNING: couldn't copy app data from {}: {e}", legacy_data_dir.display())),
            }

            let frontend_dir = resource_dir.join("frontend");

            let sidecar_command = app
                .shell()
                .sidecar("oculiz-backend")
                .expect("failed to locate oculiz-backend sidecar")
                .env("OCULIZ_FRONTEND_DIR", frontend_dir.to_string_lossy().to_string())
                .env("OCULIZ_DATA_DIR", data_dir.to_string_lossy().to_string());

            let (mut rx, child) = sidecar_command
                .spawn()
                .expect("failed to spawn oculiz-backend");
            SIDECAR_CHILD
                .get_or_init(|| std::sync::Mutex::new(None))
                .lock()
                .unwrap()
                .replace(child);

            tauri::async_runtime::spawn(async move {
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(line) => {
                            println!("[backend] {}", String::from_utf8_lossy(&line));
                        }
                        CommandEvent::Stderr(line) => {
                            eprintln!("[backend] {}", String::from_utf8_lossy(&line));
                        }
                        _ => {}
                    }
                }
            });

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
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(main_url.parse().unwrap()))
                .title("Oculiz")
                .inner_size(NORMAL_SIZE.0, NORMAL_SIZE.1)
                .min_inner_size(WIDGET_SIZE.0, WIDGET_SIZE.1)
                .build()?;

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
            tauri::RunEvent::WindowEvent {
                label,
                event: tauri::WindowEvent::CloseRequested { .. },
                ..
            } if label == "main" => {
                stop_sidecar();
                app_handle.exit(0);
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

/// Tears down the backend sidecar completely. Idempotent — safe to call from
/// both the main-window close path and the process-exit path.
fn stop_sidecar() {
    if let Some(child) = SIDECAR_CHILD
        .get_or_init(|| std::sync::Mutex::new(None))
        .lock()
        .unwrap()
        .take()
    {
        let _ = child.kill();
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

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("oculiz-test-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn copies_the_old_data_dir_when_the_new_one_is_missing() {
        let root = tmp("copy");
        let old = root.join("com.oculiz.app");
        std::fs::create_dir_all(old.join("conversations")).unwrap();
        std::fs::write(old.join("settings.json"), "{\"hotkey\":\"x\"}").unwrap();
        std::fs::write(old.join("conversations").join("a.json"), "{}").unwrap();
        let new = root.join("com.oculiz.desktop");

        assert!(migrate_legacy_data_dir(&new, &old).unwrap());

        assert_eq!(std::fs::read_to_string(new.join("settings.json")).unwrap(), "{\"hotkey\":\"x\"}");
        assert!(new.join("conversations").join("a.json").exists());
        assert!(old.join("settings.json").exists(), "old dir is kept as a backup");
    }

    #[test]
    fn never_touches_an_existing_new_data_dir() {
        let root = tmp("keep");
        let old = root.join("com.oculiz.app");
        let new = root.join("com.oculiz.desktop");
        std::fs::create_dir_all(&old).unwrap();
        std::fs::create_dir_all(&new).unwrap();
        std::fs::write(old.join("settings.json"), "old").unwrap();
        std::fs::write(new.join("settings.json"), "new").unwrap();

        assert!(!migrate_legacy_data_dir(&new, &old).unwrap());
        assert_eq!(std::fs::read_to_string(new.join("settings.json")).unwrap(), "new");
    }

    #[test]
    fn does_nothing_on_a_fresh_install() {
        let root = tmp("fresh");
        let new = root.join("com.oculiz.desktop");

        assert!(!migrate_legacy_data_dir(&new, &root.join("com.oculiz.app")).unwrap());
        assert!(!new.exists());
    }
}
