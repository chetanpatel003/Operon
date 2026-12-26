//! The shell's socket for the backend (T2): a Unix socket on macOS (in the
//! app data folder, user-only), a named pipe on Windows (ACL: the current
//! user only, no remote clients).
//!
//! Protocol: one JSON object per line. The first line is the hello,
//! `{"token": "<this launch's token>"}`; the shell answers `{"ok": true}`, or
//! `{"ok": false, "error": "token"}` and closes. Then requests:
//!
//!   {"id": 1, "op": "ping"}                 -> {"id": 1, "ok": true}
//!   {"id": 2, "op": "click", "x": .., "y": ..} -> {"id": 2, "ok": true}, on macOS with "click": what became of it
//!       (window numbers, process ids and yes or no only: companion_mac.rs `receipt`). With "pid": only while that
//!       app is in front, else {"ok": false, "click": {"posted": false}} and nothing is pressed
//!   {"id": 3, "op": "watch"}                -> {"id": 3, "ok": true}, then events
//!   {"id": 4, "op": "key", "key": "space"}  -> one key: space, return or tab only (phase 5)
//!   {"id": 5, "op": "type", "text": ".."}   -> types text into the focused field (at most TYPE_MAX chars)
//!   {"id": 6, "op": "capture", "hidden": true} -> Oculiz's own windows are out of screen captures (bug 151)
//!
//! Watch events are what the user did, never what they typed:
//!   {"event": "key_pressed", "mods": ["cmd", ...]}   (no key code, no character)
//!   {"event": "click", "x": .., "y": .., "button": 0, "mods": [...]}
//!   {"event": "focus_changed", "pid": 123}
//!
//! Synthetic input stays here in the shell (tagged OCULIZ_INJECTED).

use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Mutex, OnceLock};

/// Senders for each open watch connection.
static WATCHERS: OnceLock<Mutex<Vec<Sender<String>>>> = OnceLock::new();

fn watchers() -> &'static Mutex<Vec<Sender<String>>> {
    WATCHERS.get_or_init(|| Mutex::new(Vec::new()))
}

/// Anyone watching? (Hooks skip building events when nobody is.)
pub fn watching() -> bool {
    watchers().lock().map(|w| !w.is_empty()).unwrap_or(false)
}

/// Sends a watch event to every watching connection.
pub fn publish(ev: Value) {
    let line = ev.to_string();
    if let Ok(mut w) = watchers().lock() {
        w.retain(|tx| tx.send(line.clone()).is_ok());
    }
}

fn mods_list(ctrl: bool, shift: bool, alt: bool, cmd: bool) -> Vec<&'static str> {
    let mut m = Vec::new();
    if ctrl {
        m.push("ctrl");
    }
    if shift {
        m.push("shift");
    }
    if alt {
        m.push("alt");
    }
    if cmd {
        m.push("cmd");
    }
    m
}

/// "A key was pressed": the modifiers only. The key itself (its code or
/// character) is never sent: nothing typed leaves the shell.
pub fn key_event(ctrl: bool, shift: bool, alt: bool, cmd: bool) -> Value {
    json!({ "event": "key_pressed", "mods": mods_list(ctrl, shift, alt, cmd) })
}

pub fn click_event(x: i32, y: i32, button: u8, ctrl: bool, shift: bool, alt: bool, cmd: bool) -> Value {
    json!({ "event": "click", "x": x, "y": y, "button": button, "mods": mods_list(ctrl, shift, alt, cmd) })
}

pub fn focus_event(pid: i64) -> Value {
    json!({ "event": "focus_changed", "pid": pid })
}

thread_local! {
    /// What became of the click this connection's thread just sent, for its reply.
    static CLICK_RECEIPT: std::cell::RefCell<Option<Value>> = const { std::cell::RefCell::new(None) };
}

pub fn set_click_receipt(v: Value) {
    CLICK_RECEIPT.with(|c| *c.borrow_mut() = Some(v));
}

fn take_click_receipt() -> Option<Value> {
    CLICK_RECEIPT.with(|c| c.borrow_mut().take())
}

/// Constant-time comparison (the token).
fn same(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

/// What the shell does for a request (`click`, `key`, `type`); returns ok.
pub type Dispatch = fn(&str, &Value) -> bool;

/// The only keys the backend may send (phase 5's keyboard way). Never a
/// shortcut, never a modifier.
pub const KEYS: [&str; 3] = ["space", "return", "tab"];
/// The most characters one `type` request may carry.
pub const TYPE_MAX: usize = 2000;

/// PR B (uix/own-browser): the browser driver's own input op, with its own allowlist. Phase 5's "key" op stays
/// space, return and tab only. The shell refuses it unless the request's pid is the app in front and no secure
/// input field is active (main.rs).
// Fix 5 (Chetan, 15 Dec 2026): single letters a-z and digits 0-9 too (YouTube's "f", "k"), with the same checks:
// the request's pid in front, no secure input active (main.rs), and the backend's focus check (never into a text field).
pub const BROWSER_KEYS: [&str; 79] = [
    "enter", "tab", "space", "escape", "backspace", "up", "down", "left", "right", "pageup", "pagedown", "home", "end",
    "forwarddelete", // the Delete key (removes the character after the caret, or what is selected)
    "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    // Jarvis (17 Dec 2026): media and volume keys, for whatever is playing (an app or a browser player)
    "mediaplaypause", "medianext", "mediaprev", "volumeup", "volumedown", "volumemute",
    "[", "]", "=", "-", "/", "\\", ";", "'", ",", ".", "`",
    "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
];
pub const SCROLL_MAX: i64 = 10;
// Bug 106 (Chetan, 25 Dec 2026): any combination of real keys, by rule and not by a list; the backend judges what it
// does. Exactly backend platform/base.is_combo (a test runs both). Mac names; Windows maps cmd to ctrl.
const COMBO_MODS: [&str; 4] = ["cmd", "ctrl", "alt", "shift"];

/// A combination the shell sends: its modifiers, each once and in COMBO_MODS' order, then one key. Never force quit,
/// log out, lock, or Windows' security screen: those are the user's.
pub fn is_combo(name: &str) -> bool {
    let parts: Vec<&str> = name.split('+').collect();
    let (base, mods) = match parts.split_last() {
        Some((b, m)) if !m.is_empty() => (*b, m),
        _ => return false,
    };
    let in_order: Vec<&str> = COMBO_MODS.iter().copied().filter(|m| mods.contains(m)).collect();
    if in_order != mods {
        return false;
    }
    let real = base == "delete"
        || (BROWSER_KEYS.contains(&base) && base != "backspace" && !base.starts_with("media") && !base.starts_with("volume"));
    let has = |m: &str| mods.contains(&m);
    let users_own = (base == "q" && has("cmd") && (has("ctrl") || has("shift")))
        || (base == "escape" && has("cmd") && has("alt"))
        || ((base == "delete" || base == "forwarddelete") && has("alt") && (has("ctrl") || has("cmd")));
    real && !users_own
}

#[derive(Debug, PartialEq)]
pub enum BrowserInput {
    Key(String),
    Scroll(i32), // pages: positive scrolls down
    Back,
}

/// {"op": "browser_input", "what": "key" | "scroll" | "back", "key": .., "dy": .., "pid": ..} -> (pid, input).
pub fn browser_input(req: &Value) -> Option<(i64, BrowserInput)> {
    let pid = req.get("pid").and_then(|v| v.as_i64()).filter(|p| *p > 0)?;
    let input = match req.get("what").and_then(|v| v.as_str())? {
        "key" => {
            let k = req.get("key").and_then(|v| v.as_str())?;
            if !BROWSER_KEYS.contains(&k) && !is_combo(k) {
                return None;
            }
            BrowserInput::Key(k.to_string())
        }
        "scroll" => {
            let dy = req.get("dy").and_then(|v| v.as_i64()).filter(|d| *d != 0 && d.abs() <= SCROLL_MAX)?;
            BrowserInput::Scroll(dy as i32)
        }
        "back" => BrowserInput::Back,
        _ => return None,
    };
    Some((pid, input))
}

// Freefall parity (engine/freefall-parity): the engine's pointer commands in Drive mode, with their own allowlist.
// Like browser_input, main.rs refuses one unless the request's pid is the app in front. Points are physical pixels on
// Windows and points on macOS (the backend's platform layer converts).
pub const POINTER_SCROLL_MAX: i64 = 20;
pub const POINTER_MAX_CLICKS: i64 = 3;
pub const POINTER_COORD_MAX: f64 = 100_000.0;

#[derive(Debug, PartialEq, Clone, Copy)]
pub enum Button {
    Left,
    Right,
    Middle,
}

#[derive(Debug, PartialEq, Clone, Copy, Default)]
pub struct Mods {
    pub shift: bool,
    pub ctrl: bool, // cmd is ctrl on Windows
    pub alt: bool,
    pub cmd: bool,
}

#[derive(Debug, PartialEq)]
pub enum PointerInput {
    Click { x: i32, y: i32, button: Button, count: u32, mods: Mods },
    Drag { x: i32, y: i32, x2: i32, y2: i32, mods: Mods },
    Move { x: i32, y: i32 },
    // notches: positive dy scrolls down, positive dx scrolls right; a point moves the pointer there first
    Scroll { at: Option<(i32, i32)>, dx: i32, dy: i32 },
}

fn coord(req: &Value, key: &str) -> Option<i32> {
    let v = req.get(key).and_then(|v| v.as_f64())?;
    (v.is_finite() && v.abs() < POINTER_COORD_MAX).then(|| v.round() as i32)
}

fn mods_of(req: &Value) -> Option<Mods> {
    let mut m = Mods::default();
    let Some(list) = req.get("mods") else { return Some(m) };
    for v in list.as_array()? {
        match v.as_str()? {
            "shift" => m.shift = true,
            "ctrl" => m.ctrl = true,
            "alt" => m.alt = true,
            "cmd" => m.cmd = true,
            _ => return None,
        }
    }
    Some(m)
}

/// A click's receipt when nothing was pressed: another app than the one it names was in front.
pub fn not_posted() -> Value {
    json!({ "posted": false })
}

/// {"op": "pointer", "what": "click" | "drag" | "move" | "scroll", "pid": .., ...} -> (pid, input). Anything out of
/// the allowlist (a button, a count, a modifier, a point or a scroll amount) is None: nothing is sent.
pub fn pointer_input(req: &Value) -> Option<(i64, PointerInput)> {
    let pid = req.get("pid").and_then(|v| v.as_i64()).filter(|p| *p > 0)?;
    let input = match req.get("what").and_then(|v| v.as_str())? {
        "click" => {
            let button = match req.get("button").and_then(|v| v.as_str()).unwrap_or("left") {
                "left" => Button::Left,
                "right" => Button::Right,
                "middle" => Button::Middle,
                _ => return None,
            };
            let count = req.get("count").and_then(|v| v.as_i64()).unwrap_or(1);
            if !(1..=POINTER_MAX_CLICKS).contains(&count) {
                return None;
            }
            PointerInput::Click { x: coord(req, "x")?, y: coord(req, "y")?, button, count: count as u32, mods: mods_of(req)? }
        }
        "drag" => PointerInput::Drag {
            x: coord(req, "x")?,
            y: coord(req, "y")?,
            x2: coord(req, "x2")?,
            y2: coord(req, "y2")?,
            mods: mods_of(req)?,
        },
        "move" => PointerInput::Move { x: coord(req, "x")?, y: coord(req, "y")? },
        "scroll" => {
            let dx = req.get("dx").and_then(|v| v.as_i64()).unwrap_or(0);
            let dy = req.get("dy").and_then(|v| v.as_i64()).unwrap_or(0);
            if (dx == 0 && dy == 0) || dx.abs() > POINTER_SCROLL_MAX || dy.abs() > POINTER_SCROLL_MAX {
                return None;
            }
            let at = match (req.get("x"), req.get("y")) {
                (None, None) => None,
                _ => Some((coord(req, "x")?, coord(req, "y")?)),
            };
            PointerInput::Scroll { at, dx: dx as i32, dy: dy as i32 }
        }
        _ => return None,
    };
    Some((pid, input))
}

/// The allowed key a request names, or None.
pub fn allowed_key(req: &Value) -> Option<&'static str> {
    let k = req.get("key").and_then(|v| v.as_str())?;
    KEYS.iter().copied().find(|x| *x == k)
}

/// The text a `type` request carries, if it's non-empty and short enough.
pub fn type_text(req: &Value) -> Option<String> {
    let t = req.get("text").and_then(|v| v.as_str())?;
    (!t.is_empty() && t.chars().count() <= TYPE_MAX).then(|| t.to_string())
}

fn write_line<W: Write>(w: &mut W, v: &Value) -> bool {
    let mut s = v.to_string();
    s.push('\n');
    w.write_all(s.as_bytes()).is_ok() && w.flush().is_ok()
}

/// One connection, start to end. Pure apart from `dispatch` and the watch list.
pub fn serve<R: BufRead, W: Write>(mut reader: R, mut writer: W, token: &str, dispatch: Dispatch) {
    let mut line = String::new();
    if reader.read_line(&mut line).unwrap_or(0) == 0 {
        return;
    }
    let hello: Value = serde_json::from_str(line.trim()).unwrap_or(Value::Null);
    let given = hello.get("token").and_then(|t| t.as_str()).unwrap_or("");
    if token.is_empty() || !same(given.as_bytes(), token.as_bytes()) {
        let _ = write_line(&mut writer, &json!({ "ok": false, "error": "token" }));
        return;
    }
    if !write_line(&mut writer, &json!({ "ok": true })) {
        return;
    }
    loop {
        line.clear();
        if reader.read_line(&mut line).unwrap_or(0) == 0 {
            return;
        }
        let req: Value = serde_json::from_str(line.trim()).unwrap_or(Value::Null);
        let id = req.get("id").cloned().unwrap_or(Value::Null);
        let op = req.get("op").and_then(|o| o.as_str()).unwrap_or("");
        match op {
            "ping" => {
                if !write_line(&mut writer, &json!({ "id": id, "ok": true })) {
                    return;
                }
            }
            "watch" => {
                let (tx, rx): (Sender<String>, Receiver<String>) = channel();
                if let Ok(mut w) = watchers().lock() {
                    w.push(tx);
                }
                if !write_line(&mut writer, &json!({ "id": id, "ok": true })) {
                    return;
                }
                // From here this connection only carries events, until the backend closes it.
                for ev in rx {
                    let mut s = ev;
                    s.push('\n');
                    if writer.write_all(s.as_bytes()).is_err() || writer.flush().is_err() {
                        return;
                    }
                }
                return;
            }
            "" => {
                let _ = write_line(&mut writer, &json!({ "id": id, "ok": false, "error": "bad request" }));
            }
            other => {
                let _ = take_click_receipt();
                let ok = dispatch(other, &req);
                let mut reply = json!({ "id": id, "ok": ok });
                if let Some(r) = take_click_receipt() {
                    reply["click"] = r;
                }
                if !write_line(&mut writer, &reply) {
                    return;
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------- Unix socket (macOS)
#[cfg(unix)]
pub fn listen(path: std::path::PathBuf, token: String, dispatch: Dispatch) -> std::io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    use std::os::unix::net::UnixListener;

    let _ = std::fs::remove_file(&path); // a stale socket from an earlier run
    // Created user-only from the start (umask), and set again to be sure.
    let old = unsafe { libc_umask(0o177) };
    let bound = UnixListener::bind(&path);
    unsafe { libc_umask(old) };
    let listener = bound?;
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600))?;
    std::thread::Builder::new().name("oculiz-shell-socket".into()).spawn(move || {
        for stream in listener.incoming() {
            let Ok(stream) = stream else { continue };
            let token = token.clone();
            std::thread::spawn(move || {
                let Ok(read_half) = stream.try_clone() else { return };
                serve(BufReader::new(read_half), stream, &token, dispatch);
            });
        }
    })?;
    Ok(())
}

#[cfg(target_os = "macos")]
type ModeT = u16;
#[cfg(all(unix, not(target_os = "macos")))]
type ModeT = u32;

#[cfg(unix)]
extern "C" {
    #[link_name = "umask"]
    fn libc_umask(mask: ModeT) -> ModeT;
}

// ---------------------------------------------------------------------------- named pipe (Windows)
#[cfg(windows)]
mod pipe {
    use std::ffi::c_void;

    pub type Handle = *mut c_void;
    pub const INVALID: isize = -1;

    #[repr(C)]
    pub struct SecurityAttributes {
        pub length: u32,
        pub descriptor: *mut c_void,
        pub inherit: i32,
    }

    #[link(name = "kernel32")]
    extern "system" {
        pub fn CreateNamedPipeW(name: *const u16, open_mode: u32, pipe_mode: u32, max_instances: u32, out_size: u32,
                                in_size: u32, timeout: u32, sa: *mut SecurityAttributes) -> Handle;
        pub fn ConnectNamedPipe(h: Handle, overlapped: *mut c_void) -> i32;
        pub fn DisconnectNamedPipe(h: Handle) -> i32;
        pub fn ReadFile(h: Handle, buf: *mut u8, n: u32, read: *mut u32, overlapped: *mut c_void) -> i32;
        pub fn WriteFile(h: Handle, buf: *const u8, n: u32, written: *mut u32, overlapped: *mut c_void) -> i32;
        pub fn FlushFileBuffers(h: Handle) -> i32;
        pub fn CloseHandle(h: Handle) -> i32;
        pub fn GetLastError() -> u32;
        pub fn GetCurrentProcess() -> Handle;
        pub fn LocalFree(p: *mut c_void) -> *mut c_void;
    }

    #[link(name = "advapi32")]
    extern "system" {
        pub fn OpenProcessToken(process: Handle, access: u32, token: *mut Handle) -> i32;
        pub fn GetTokenInformation(token: Handle, class: u32, info: *mut c_void, len: u32, ret: *mut u32) -> i32;
        pub fn ConvertSidToStringSidW(sid: *mut c_void, out: *mut *mut u16) -> i32;
        pub fn ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl: *const u16, revision: u32,
                                                                   sd: *mut *mut c_void, size: *mut u32) -> i32;
    }

    pub const PIPE_ACCESS_DUPLEX: u32 = 0x3;
    pub const FILE_FLAG_FIRST_PIPE_INSTANCE: u32 = 0x0008_0000;
    pub const PIPE_REJECT_REMOTE_CLIENTS: u32 = 0x8;
    pub const PIPE_UNLIMITED_INSTANCES: u32 = 255;
    pub const ERROR_PIPE_CONNECTED: u32 = 535;
    const TOKEN_QUERY: u32 = 0x8;
    const TOKEN_USER_CLASS: u32 = 1;

    pub fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    /// The current user's SID as a string (S-1-5-21-...).
    pub fn user_sid() -> Option<String> {
        unsafe {
            let mut token: Handle = std::ptr::null_mut();
            if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) == 0 {
                return None;
            }
            let mut buf = vec![0u8; 256];
            let mut len = 0u32;
            let ok = GetTokenInformation(token, TOKEN_USER_CLASS, buf.as_mut_ptr() as *mut c_void, buf.len() as u32, &mut len);
            CloseHandle(token);
            if ok == 0 {
                return None;
            }
            // TOKEN_USER starts with SID_AND_ATTRIBUTES, whose first field is the SID pointer.
            let sid = *(buf.as_ptr() as *const *mut c_void);
            let mut out: *mut u16 = std::ptr::null_mut();
            if ConvertSidToStringSidW(sid, &mut out) == 0 || out.is_null() {
                return None;
            }
            let mut n = 0;
            while *out.add(n) != 0 {
                n += 1;
            }
            let s = String::from_utf16_lossy(std::slice::from_raw_parts(out, n));
            LocalFree(out as *mut c_void);
            Some(s)
        }
    }

    /// Owner and the only allowed user: the current user (protected DACL, nothing inherited).
    pub fn sddl_for(sid: &str) -> String {
        format!("O:{sid}D:P(A;;GA;;;{sid})")
    }

    pub struct Conn(pub usize);

    impl std::io::Read for Conn {
        fn read(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
            let mut n = 0u32;
            let ok = unsafe { ReadFile(self.0 as Handle, buf.as_mut_ptr(), buf.len() as u32, &mut n, std::ptr::null_mut()) };
            if ok == 0 {
                return Ok(0); // closed (ERROR_BROKEN_PIPE) or failed: end of this connection
            }
            Ok(n as usize)
        }
    }

    impl std::io::Write for Conn {
        fn write(&mut self, buf: &[u8]) -> std::io::Result<usize> {
            let mut n = 0u32;
            let ok = unsafe { WriteFile(self.0 as Handle, buf.as_ptr(), buf.len() as u32, &mut n, std::ptr::null_mut()) };
            if ok == 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(n as usize)
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }
}

/// The named pipe's name for this user (the backend computes the same one).
#[cfg(windows)]
pub fn pipe_name() -> String {
    let user = std::env::var("USERNAME").unwrap_or_default();
    let clean: String = user.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').collect();
    format!(r"\\.\pipe\oculiz-shell-{}", if clean.is_empty() { "user".to_string() } else { clean })
}

#[cfg(windows)]
pub fn listen(name: String, token: String, dispatch: Dispatch) -> std::io::Result<String> {
    use pipe::*;
    let sid = user_sid().ok_or_else(|| std::io::Error::new(std::io::ErrorKind::Other, "no user SID"))?;
    let sddl = sddl_for(&sid);
    let mut sd: *mut std::ffi::c_void = std::ptr::null_mut();
    let ok = unsafe { ConvertStringSecurityDescriptorToSecurityDescriptorW(wide(&sddl).as_ptr(), 1, &mut sd, std::ptr::null_mut()) };
    if ok == 0 {
        return Err(std::io::Error::last_os_error());
    }
    let sd_addr = sd as usize; // kept for the life of the process
    let wname = wide(&name);
    let make = move |first: bool| -> isize {
        let mut sa = SecurityAttributes {
            length: std::mem::size_of::<SecurityAttributes>() as u32,
            descriptor: sd_addr as *mut std::ffi::c_void,
            inherit: 0,
        };
        let mode = PIPE_ACCESS_DUPLEX | if first { FILE_FLAG_FIRST_PIPE_INSTANCE } else { 0 };
        unsafe { CreateNamedPipeW(wname.as_ptr(), mode, PIPE_REJECT_REMOTE_CLIENTS, PIPE_UNLIMITED_INSTANCES, 4096, 4096, 0, &mut sa) as isize }
    };
    // The first instance must be ours: if another process already made this pipe, refuse.
    let first = make(true);
    if first == INVALID {
        return Err(std::io::Error::last_os_error());
    }
    std::thread::Builder::new().name("oculiz-shell-pipe".into()).spawn(move || {
        let mut next = first;
        loop {
            let h = next;
            let connected = unsafe { ConnectNamedPipe(h as Handle, std::ptr::null_mut()) } != 0
                || unsafe { GetLastError() } == ERROR_PIPE_CONNECTED;
            // Always keep one instance listening.
            next = make(false);
            if connected {
                let token = token.clone();
                std::thread::spawn(move || {
                    serve(BufReader::new(Conn(h as usize)), Conn(h as usize), &token, dispatch);
                    unsafe {
                        FlushFileBuffers(h as Handle);
                        DisconnectNamedPipe(h as Handle);
                        CloseHandle(h as Handle);
                    }
                });
            } else {
                unsafe { CloseHandle(h as Handle) };
            }
            if next == INVALID {
                std::thread::sleep(std::time::Duration::from_millis(500));
                next = make(false);
                if next == INVALID {
                    return;
                }
            }
        }
    })?;
    Ok(sddl)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn a_clicks_receipt_is_in_its_own_reply_only() {
        fn act(op: &str, _req: &Value) -> bool {
            if op == "click" {
                set_click_receipt(json!({ "route": "click", "down": [70, 7] }));
            }
            true
        }
        let input = "{\"token\":\"t\"}\n{\"id\":1,\"op\":\"click\"}\n{\"id\":2,\"op\":\"key\"}\n";
        let mut out = Vec::new();
        serve(BufReader::new(Cursor::new(input)), &mut out, "t", act);
        let lines: Vec<Value> = String::from_utf8(out).unwrap().lines().map(|l| serde_json::from_str(l).unwrap()).collect();
        assert_eq!(lines[1], json!({ "id": 1, "ok": true, "click": { "route": "click", "down": [70, 7] } }));
        assert_eq!(lines[2], json!({ "id": 2, "ok": true }));
    }

    #[test]
    fn pointer_input_allowlist() {
        let m = Mods::default();
        assert_eq!(
            pointer_input(&json!({"what": "click", "x": 10.4, "y": 20.6, "pid": 7})),
            Some((7, PointerInput::Click { x: 10, y: 21, button: Button::Left, count: 1, mods: m }))
        );
        assert_eq!(
            pointer_input(&json!({"what": "click", "x": 1, "y": 2, "button": "right", "count": 2, "mods": ["shift", "ctrl"], "pid": 7})),
            Some((7, PointerInput::Click { x: 1, y: 2, button: Button::Right, count: 2, mods: Mods { shift: true, ctrl: true, ..m } }))
        );
        assert_eq!(
            pointer_input(&json!({"what": "drag", "x": 1, "y": 2, "x2": 30, "y2": 40, "pid": 7})),
            Some((7, PointerInput::Drag { x: 1, y: 2, x2: 30, y2: 40, mods: m }))
        );
        assert_eq!(pointer_input(&json!({"what": "move", "x": 5, "y": 6, "pid": 7})), Some((7, PointerInput::Move { x: 5, y: 6 })));
        assert_eq!(
            pointer_input(&json!({"what": "scroll", "dy": 3, "pid": 7})),
            Some((7, PointerInput::Scroll { at: None, dx: 0, dy: 3 }))
        );
        assert_eq!(
            pointer_input(&json!({"what": "scroll", "dx": -2, "x": 5, "y": 6, "pid": 7})),
            Some((7, PointerInput::Scroll { at: Some((5, 6)), dx: -2, dy: 0 }))
        );
        // refused: no pid, an unknown what, button, count, modifier, a point out of range, no or too much scroll
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1, "y": 2})), None);
        assert_eq!(pointer_input(&json!({"what": "teleport", "x": 1, "y": 2, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1, "y": 2, "button": "back", "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1, "y": 2, "count": 4, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1, "y": 2, "count": 0, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1, "y": 2, "mods": ["win"], "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "click", "x": 1e9, "y": 2, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "drag", "x": 1, "y": 2, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "scroll", "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "scroll", "dy": 21, "pid": 7})), None);
        assert_eq!(pointer_input(&json!({"what": "scroll", "dy": 1, "x": 5, "pid": 7})), None);
    }

    fn no_op(_: &str, _: &Value) -> bool {
        true
    }

    fn run(input: &str) -> String {
        let mut out = Vec::new();
        serve(Cursor::new(input.as_bytes().to_vec()), &mut out, "right-token", no_op);
        String::from_utf8(out).unwrap()
    }

    #[test]
    fn only_space_return_and_tab_are_allowed_keys() {
        for k in ["space", "return", "tab"] {
            assert_eq!(allowed_key(&json!({ "key": k })), Some(k));
        }
        for k in ["cmd", "delete", "escape", "a", "Return", "cmd+q", ""] {
            assert_eq!(allowed_key(&json!({ "key": k })), None, "{k}");
        }
        assert_eq!(allowed_key(&json!({})), None);
    }

    #[test]
    fn browser_input_has_its_own_allowlist_and_needs_a_pid() {
        for k in BROWSER_KEYS {
            assert_eq!(browser_input(&json!({ "what": "key", "key": k, "pid": 42 })), Some((42, BrowserInput::Key(k.to_string()))));
        }
        for k in ["a", "z", "f", "k", "0", "9"] {
            assert_eq!(browser_input(&json!({ "what": "key", "key": k, "pid": 42 })), Some((42, BrowserInput::Key(k.to_string()))), "{k}");
        }
        for k in ["cmd+shift+t", "cmd+w", "cmd+enter", "cmd+alt+i", "ctrl+cmd", "cmd+shift+3", "cmd+f5", "alt+delete"] {
            let want = (k != "ctrl+cmd").then(|| (42, BrowserInput::Key(k.to_string())));
            assert_eq!(browser_input(&json!({ "what": "key", "key": k, "pid": 42 })), want, "{k}");
        }
        for k in ["cmd+alt+escape", "cmd+alt+shift+escape", "cmd+ctrl+q", "cmd+shift+q", "cmd+alt+shift+q", "ctrl+alt+delete",
                  "ctrl+alt+forwarddelete", "ctrl+cmd+q", "shift+cmd+t", "cmd+cmd+t", "cmd+w+q", "cmd+", "+t", "cmd+volumeup", "win+l"] {
            assert_eq!(browser_input(&json!({ "what": "key", "key": k, "pid": 42 })), None, "{k}");
        }
        // the same cases the backend's rule is tested on (tests/test_any_shortcut.py)
        for row in include_str!("../../tests/fixtures/shortcuts.txt").lines() {
            let (want, k) = row.split_once(' ').unwrap();
            assert_eq!(is_combo(k), want == "yes", "{k}");
        }
        for k in ["cmd", "delete", "A", "F", "ab", "Return", "f13", "", "!", "é"] {
            assert_eq!(browser_input(&json!({ "what": "key", "key": k, "pid": 42 })), None, "{k}");
        }
        assert_eq!(browser_input(&json!({ "what": "key", "key": "enter" })), None); // no pid
        assert_eq!(browser_input(&json!({ "what": "key", "key": "enter", "pid": 0 })), None);
        assert_eq!(browser_input(&json!({ "what": "scroll", "dy": 1, "pid": 7 })), Some((7, BrowserInput::Scroll(1))));
        assert_eq!(browser_input(&json!({ "what": "scroll", "dy": -2, "pid": 7 })), Some((7, BrowserInput::Scroll(-2))));
        for dy in [0, 11, -11] {
            assert_eq!(browser_input(&json!({ "what": "scroll", "dy": dy, "pid": 7 })), None, "{dy}");
        }
        assert_eq!(browser_input(&json!({ "what": "back", "pid": 7 })), Some((7, BrowserInput::Back)));
        assert_eq!(browser_input(&json!({ "what": "type", "pid": 7 })), None);
        // phase 5's key op is unchanged
        assert_eq!(allowed_key(&json!({ "key": "escape" })), None);
    }

    #[test]
    fn type_text_is_bounded() {
        assert_eq!(type_text(&json!({ "text": "hello" })).as_deref(), Some("hello"));
        assert_eq!(type_text(&json!({ "text": "" })), None);
        assert_eq!(type_text(&json!({ "text": "x".repeat(TYPE_MAX + 1) })), None);
        assert_eq!(type_text(&json!({})), None);
    }

    #[test]
    fn a_wrong_token_is_refused_and_nothing_runs() {
        let out = run("{\"token\":\"wrong\"}\n{\"id\":1,\"op\":\"click\",\"x\":1,\"y\":2}\n");
        assert_eq!(out.trim(), "{\"error\":\"token\",\"ok\":false}");
        let out = run("{\"id\":1,\"op\":\"ping\"}\n");
        assert!(out.contains("\"ok\":false"));
    }

    #[test]
    fn the_right_token_is_let_through() {
        let out = run("{\"token\":\"right-token\"}\n{\"id\":7,\"op\":\"ping\"}\n{\"id\":8,\"op\":\"click\",\"x\":1,\"y\":2}\n");
        let lines: Vec<&str> = out.lines().collect();
        assert_eq!(lines, vec!["{\"ok\":true}", "{\"id\":7,\"ok\":true}", "{\"id\":8,\"ok\":true}"]);
    }

    #[test]
    fn key_events_carry_no_key() {
        let ev = key_event(false, true, false, true);
        let obj = ev.as_object().unwrap();
        let mut keys: Vec<&String> = obj.keys().collect();
        keys.sort();
        assert_eq!(keys, vec!["event", "mods"]);
        assert_eq!(ev["mods"], json!(["shift", "cmd"]));
    }

    /// T2 on Windows: the pipe Windows really made (read back from a client
    /// handle) is owned by the current user, and its protected DACL has one
    /// entry, which allows the current user and no one else.
    #[cfg(windows)]
    #[test]
    fn the_pipe_grants_access_only_to_the_current_user() {
        use std::ffi::c_void;
        type H = *mut c_void;
        #[link(name = "kernel32")]
        extern "system" {
            fn CreateFileW(name: *const u16, access: u32, share: u32, sa: *mut c_void, disposition: u32, flags: u32,
                           template: H) -> H;
            fn CloseHandle(h: H) -> i32;
            fn LocalFree(p: *mut c_void) -> *mut c_void;
        }
        #[link(name = "advapi32")]
        extern "system" {
            fn GetSecurityInfo(h: H, object_type: u32, info: u32, owner: *mut *mut c_void, group: *mut *mut c_void,
                               dacl: *mut *mut c_void, sacl: *mut *mut c_void, sd: *mut *mut c_void) -> u32;
            fn GetSecurityDescriptorControl(sd: *mut c_void, control: *mut u16, revision: *mut u32) -> i32;
            fn GetAclInformation(acl: *mut c_void, info: *mut c_void, len: u32, class: u32) -> i32;
            fn GetAce(acl: *mut c_void, index: u32, ace: *mut *mut c_void) -> i32;
            fn EqualSid(a: *mut c_void, b: *mut c_void) -> i32;
            fn ConvertStringSidToSidW(s: *const u16, sid: *mut *mut c_void) -> i32;
        }
        const OPEN_EXISTING: u32 = 3;
        const ACCESS: u32 = 0x8000_0000 | 0x4000_0000 | 0x0002_0000; // read, write, READ_CONTROL
        const SE_KERNEL_OBJECT: u32 = 6;
        const OWNER_AND_DACL: u32 = 0x1 | 0x4;
        const SE_DACL_PROTECTED: u16 = 0x1000;
        const ACL_SIZE_INFORMATION: u32 = 2;
        const ACCESS_ALLOWED_ACE_TYPE: u8 = 0;

        let name = format!(r"\\.\pipe\oculiz-test-{}", std::process::id());
        let sddl = listen(name.clone(), "right-token".into(), no_op).expect("pipe");
        let sid_text = pipe::user_sid().expect("user SID");
        assert_eq!(sddl, pipe::sddl_for(&sid_text));
        unsafe {
            let mut me: *mut c_void = std::ptr::null_mut();
            assert!(ConvertStringSidToSidW(pipe::wide(&sid_text).as_ptr(), &mut me) != 0);
            let h = CreateFileW(pipe::wide(&name).as_ptr(), ACCESS, 0, std::ptr::null_mut(), OPEN_EXISTING, 0,
                                std::ptr::null_mut());
            assert!(h as isize != -1, "couldn't open the pipe as its own user");
            let (mut owner, mut dacl, mut sd) = (std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null_mut());
            assert_eq!(GetSecurityInfo(h, SE_KERNEL_OBJECT, OWNER_AND_DACL, &mut owner, std::ptr::null_mut(),
                                       &mut dacl, std::ptr::null_mut(), &mut sd), 0);
            assert!(EqualSid(owner, me) != 0, "the pipe's owner isn't the current user");
            let (mut control, mut rev) = (0u16, 0u32);
            assert!(GetSecurityDescriptorControl(sd, &mut control, &mut rev) != 0);
            assert!(control & SE_DACL_PROTECTED != 0, "the DACL inherits entries");
            let mut size = [0u32; 3]; // ACL_SIZE_INFORMATION: AceCount, AclBytesInUse, AclBytesFree
            assert!(GetAclInformation(dacl, size.as_mut_ptr() as *mut c_void, 12, ACL_SIZE_INFORMATION) != 0);
            assert_eq!(size[0], 1, "the DACL must hold exactly one entry");
            let mut ace: *mut c_void = std::ptr::null_mut();
            assert!(GetAce(dacl, 0, &mut ace) != 0);
            assert_eq!(*(ace as *const u8), ACCESS_ALLOWED_ACE_TYPE);
            // ACCESS_ALLOWED_ACE: header (4 bytes), mask (4 bytes), then the SID.
            assert!(EqualSid((ace as *mut u8).add(8) as *mut c_void, me) != 0, "the entry is for someone else");
            LocalFree(sd);
            LocalFree(me);
            CloseHandle(h);
        }
    }

    #[cfg(unix)]
    #[test]
    fn the_socket_is_user_only_and_refuses_a_wrong_token() {
        use std::os::unix::fs::PermissionsExt;
        use std::os::unix::net::UnixStream;
        let path = std::env::temp_dir().join(format!("oculiz-test-{}.sock", std::process::id()));
        listen(path.clone(), "right-token".into(), no_op).unwrap();
        let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        let ask = |hello: &str| {
            let mut s = UnixStream::connect(&path).unwrap();
            s.write_all(hello.as_bytes()).unwrap();
            let mut line = String::new();
            BufReader::new(s.try_clone().unwrap()).read_line(&mut line).unwrap();
            line
        };
        assert!(ask("{\"token\":\"nope\"}\n").contains("\"ok\":false"));
        assert!(ask("{\"token\":\"right-token\"}\n").contains("\"ok\":true"));
        let _ = std::fs::remove_file(&path);
    }
}
