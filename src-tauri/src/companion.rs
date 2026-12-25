//! The on-screen companion's native side (Windows).
//!
//! * One overlay window per display: transparent, always on top, never
//!   activated (WS_EX_NOACTIVATE), click-through except over the few
//!   controls the page registers as hit regions, and excluded from screen
//!   capture (WDA_EXCLUDEFROMCAPTURE) so Oculiz never sees its own drawings
//!   in the screenshots it takes.
//! * Low-level keyboard + mouse hooks:
//!     - hold the talk key (Ctrl+O by default) to talk; a quick tap still
//!       toggles the quick panel. The key itself is swallowed so apps don't
//!       also see Ctrl+O.
//!     - hold Ctrl+Win to dictate into the app you're in (Win is swallowed
//!       so the Start menu doesn't open; Ctrl+Win+<key> shortcuts still work)
//!     - double-tap Ctrl to type a question next to the cursor
//!     - Esc stops Oculiz while it's talking/drawing/guiding
//!     - clicks and scrolls are reported only while Oculiz has something on
//!       screen (to advance a guided step or clear an answer)
//! * A cursor tracker that feeds the companion's position at ~60 Hz to the
//!   window under the cursor and switches click-through per hit region.
//! * paste_text: type dictated text into the focused app via the clipboard.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicIsize, AtomicU32, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde_json::json;
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindowBuilder};

use crate::log_line;

// ---------------------------------------------------------------------------- FFI
#[repr(C)]
#[derive(Clone, Copy, Default)]
struct Point {
    x: i32,
    y: i32,
}

#[repr(C)]
struct KbdLlHookStruct {
    vk_code: u32,
    scan_code: u32,
    flags: u32,
    time: u32,
    extra_info: usize,
}

#[repr(C)]
struct MsLlHookStruct {
    pt: Point,
    mouse_data: u32,
    flags: u32,
    time: u32,
    extra_info: usize,
}

#[repr(C)]
struct Msg {
    hwnd: isize,
    message: u32,
    wparam: usize,
    lparam: isize,
    time: u32,
    pt: Point,
    private: u32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct KeybdInput {
    vk: u16,
    scan: u16,
    flags: u32,
    time: u32,
    extra_info: usize,
}

/// INPUT with the keyboard arm of its union; the union is 32 bytes on x64
/// (MOUSEINPUT is the largest member), so pad KEYBDINPUT's 24 out to that.
#[repr(C)]
#[derive(Clone, Copy)]
struct Input {
    kind: u32,
    ki: KeybdInput,
    _pad: [u8; 8],
}

type HookProc = unsafe extern "system" fn(i32, usize, isize) -> isize;

#[link(name = "user32")]
extern "system" {
    fn PostThreadMessageW(thread_id: u32, msg: u32, wparam: usize, lparam: isize) -> i32;
    fn PeekMessageW(msg: *mut Msg, hwnd: isize, min: u32, max: u32, remove: u32) -> i32;
    fn SetWindowsHookExW(id: i32, proc_: HookProc, hmod: isize, thread_id: u32) -> isize;
    fn CallNextHookEx(hhk: isize, code: i32, wparam: usize, lparam: isize) -> isize;
    fn GetMessageW(msg: *mut Msg, hwnd: isize, min: u32, max: u32) -> i32;
    fn TranslateMessage(msg: *const Msg) -> i32;
    fn DispatchMessageW(msg: *const Msg) -> isize;
    fn GetCursorPos(p: *mut Point) -> i32;
    fn GetAsyncKeyState(vk: i32) -> i16;
    fn SendInput(count: u32, inputs: *const Input, size: i32) -> u32;
    fn GetForegroundWindow() -> isize;
    fn SetForegroundWindow(hwnd: isize) -> i32;
    fn GetWindowLongPtrW(hwnd: isize, index: i32) -> isize;
    fn SetWindowLongPtrW(hwnd: isize, index: i32, value: isize) -> isize;
    fn SetWindowDisplayAffinity(hwnd: isize, affinity: u32) -> i32;
    fn ShowWindow(hwnd: isize, cmd: i32) -> i32;
    fn OpenClipboard(hwnd: isize) -> i32;
    fn CloseClipboard() -> i32;
    fn EmptyClipboard() -> i32;
    fn GetClipboardData(format: u32) -> isize;
    fn SetClipboardData(format: u32, mem: isize) -> isize;
    fn IsClipboardFormatAvailable(format: u32) -> i32;
    fn GetWindowThreadProcessId(hwnd: isize, pid: *mut u32) -> u32;
    fn AttachThreadInput(attach: u32, attach_to: u32, on: i32) -> i32;
    fn BringWindowToTop(hwnd: isize) -> i32;
    fn SetFocus(hwnd: isize) -> isize;
    fn UnhookWindowsHookEx(hhk: isize) -> i32;
    fn SetTimer(hwnd: isize, id: usize, ms: u32, func: isize) -> usize;
    fn SetWindowPos(hwnd: isize, after: isize, x: i32, y: i32, cx: i32, cy: i32, flags: u32) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn GetCurrentThreadId() -> u32;
    fn GetModuleHandleW(name: *const u16) -> isize;
    fn GlobalAlloc(flags: u32, bytes: usize) -> isize;
    fn GlobalLock(mem: isize) -> *mut u16;
    fn GlobalUnlock(mem: isize) -> i32;
}

const WH_KEYBOARD_LL: i32 = 13;
const WH_MOUSE_LL: i32 = 14;
const WM_KEYDOWN: usize = 0x100;
const WM_KEYUP: usize = 0x101;
const WM_SYSKEYDOWN: usize = 0x104;
const WM_SYSKEYUP: usize = 0x105;
const WM_LBUTTONDOWN: usize = 0x201;
const WM_RBUTTONDOWN: usize = 0x204;
const WM_MBUTTONDOWN: usize = 0x207;
const WM_MOUSEWHEEL: usize = 0x20A;
const WM_MOUSEHWHEEL: usize = 0x20E;
const LLKHF_INJECTED: u32 = 0x10;
const LLMHF_INJECTED: u32 = 0x01;
const KEYEVENTF_KEYUP: u32 = 0x2;
const INPUT_KEYBOARD: u32 = 1;
const GWL_EXSTYLE: i32 = -20;
const WS_EX_NOACTIVATE: isize = 0x0800_0000;
const WS_EX_TOOLWINDOW: isize = 0x0000_0080;
const WS_EX_TRANSPARENT: isize = 0x0000_0020;
const WS_EX_LAYERED: isize = 0x0008_0000;
const WS_EX_APPWINDOW: isize = 0x0004_0000;
const HWND_TOPMOST: isize = -1;
const SWP_NOSIZE: u32 = 0x1;
const SWP_NOMOVE: u32 = 0x2;
const SWP_NOACTIVATE: u32 = 0x10;
const SWP_FRAMECHANGED: u32 = 0x20;
const WDA_EXCLUDEFROMCAPTURE: u32 = 0x11;
const SW_SHOWNOACTIVATE: i32 = 4;
const CF_UNICODETEXT: u32 = 13;

const VK_CONTROL: u32 = 0x11;
const VK_LCONTROL: u32 = 0xA2;
const VK_RCONTROL: u32 = 0xA3;
const VK_SHIFT: u32 = 0x10;
const VK_LSHIFT: u32 = 0xA0;
const VK_RSHIFT: u32 = 0xA1;
const VK_MENU: u32 = 0x12;
const VK_LMENU: u32 = 0xA4;
const VK_RMENU: u32 = 0xA5;
const VK_LWIN: u32 = 0x5B;
const VK_RWIN: u32 = 0x5C;
const VK_ESCAPE: u32 = 0x1B;
const VK_V: u16 = 0x56;

/// Marks input Oculiz injects itself, so the hook lets it straight through.
const OCULIZ_INJECTED: usize = 0x0C17_1200;

// How long the talk/dictate chord must be held before it counts as a hold
// (a shorter press of the talk key is a tap: toggle the quick panel).
const HOLD_MS: u64 = 230;
const TAP_MAX_MS: u64 = 280;
const DOUBLE_TAP_GAP_MS: u64 = 380;

// ---------------------------------------------------------------------------- shared state
static APP: OnceLock<AppHandle> = OnceLock::new();
static EVENTS: OnceLock<Mutex<Sender<HookEvent>>> = OnceLock::new();
static BUSY: AtomicBool = AtomicBool::new(false);
/// Teaching Oculiz a skill: clicks are reported (so each step is recorded),
/// but unlike BUSY no key is ever swallowed (Esc must still work in the app
/// being taught).
static TEACHING: AtomicBool = AtomicBool::new(false);

fn want_mouse() -> bool {
    BUSY.load(Ordering::Relaxed) || TEACHING.load(Ordering::Relaxed)
}
/// The companion is switched on (set up and enabled). Until then the shell
/// is inert: Ctrl+O passes straight through to apps and the overlays stay
/// still. The overlay pages report it from their settings.
static ACTIVE: AtomicBool = AtomicBool::new(false);
/// The hook thread, so the mouse hook can be added only while it's needed.
static HOOK_TID: AtomicU32 = AtomicU32::new(0);
const WM_APP_MOUSE_HOOK: u32 = 0x8000 + 7;
/// Dev testing only (OCULIZ_COMPANION_TEST=1): accept SendInput-driven
/// shortcuts and let the overlays show up in screenshots.
static TEST_MODE: AtomicBool = AtomicBool::new(false);
static PREV_FOREGROUND: AtomicIsize = AtomicIsize::new(0);
/// The overlay currently holding keyboard focus for its type box (0 = none).
static TYPING: AtomicIsize = AtomicIsize::new(0);
static TALK_KEY: OnceLock<Mutex<Chord>> = OnceLock::new();
static KEYS: OnceLock<Mutex<KeyState>> = OnceLock::new();
static DISPLAYS: OnceLock<Mutex<Vec<Display>>> = OnceLock::new();
static REGIONS: OnceLock<Mutex<HashMap<usize, Vec<[f64; 4]>>>> = OnceLock::new();

#[derive(Clone, Copy, Debug)]
pub struct Chord {
    pub vk: u32,
    pub ctrl: bool,
    pub shift: bool,
    pub alt: bool,
    pub win: bool,
}

impl Default for Chord {
    fn default() -> Self {
        Chord { vk: 0x4F, ctrl: true, shift: false, alt: false, win: false } // Ctrl+O
    }
}

#[derive(Clone, Copy, Debug)]
struct Display {
    index: usize,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    scale: f64,
    primary: bool,
}

impl Display {
    fn contains(&self, x: i32, y: i32) -> bool {
        x >= self.x && y >= self.y && x < self.x + self.w && y < self.y + self.h
    }
}

#[derive(Default)]
struct KeyState {
    ctrl: bool,
    shift: bool,
    alt: bool,
    // talk chord
    talk_down: bool,
    // dictation (Ctrl+Win)
    win_swallowed: bool,
    dictating: bool,
    // double-tap Ctrl
    ctrl_down_at: Option<Instant>,
    other_since_ctrl: bool,
    last_tap_up: Option<Instant>,
    // Esc swallowed while busy
    esc_swallowed: bool,
}

#[derive(Debug)]
enum HookEvent {
    TalkDown,
    TalkUp,
    DictDown,
    DictUp,
    DictCancel,
    DoubleCtrl,
    Escape,
    MouseDown(i32, i32, u8),
    Wheel(i32, i32),
}

fn send(ev: HookEvent) {
    if let Some(tx) = EVENTS.get() {
        if let Ok(tx) = tx.lock() {
            let _ = tx.send(ev);
        }
    }
}

fn label(index: usize) -> String {
    format!("companion-{index}")
}

fn displays() -> Vec<Display> {
    DISPLAYS.get().and_then(|d| d.lock().ok().map(|v| v.clone())).unwrap_or_default()
}

fn display_at(x: i32, y: i32) -> Option<Display> {
    let all = displays();
    all.iter().copied().find(|d| d.contains(x, y)).or_else(|| all.first().copied())
}

fn cursor_pos() -> Point {
    let mut p = Point::default();
    unsafe {
        GetCursorPos(&mut p);
    }
    p
}

// ---------------------------------------------------------------------------- talk key binding
/// "Ctrl+KeyO" (DOM KeyboardEvent.code spelling, same as Settings) -> Chord.
pub fn parse_chord(binding: &str) -> Result<Chord, String> {
    let mut chord = Chord { vk: 0, ctrl: false, shift: false, alt: false, win: false };
    for part in binding.split('+').map(str::trim) {
        match part {
            "Ctrl" => chord.ctrl = true,
            "Shift" => chord.shift = true,
            "Alt" => chord.alt = true,
            "Meta" => chord.win = true,
            "" => {}
            code => chord.vk = vk_from_code(code)?,
        }
    }
    if chord.vk == 0 {
        return Err("no key in binding".into());
    }
    if !(chord.ctrl || chord.alt || chord.win) {
        return Err("the talk key needs Ctrl, Alt or Win with it".into());
    }
    Ok(chord)
}

fn vk_from_code(code: &str) -> Result<u32, String> {
    if let Some(l) = code.strip_prefix("Key") {
        if l.len() == 1 && l.as_bytes()[0].is_ascii_uppercase() {
            return Ok(l.as_bytes()[0] as u32);
        }
    }
    if let Some(d) = code.strip_prefix("Digit") {
        if d.len() == 1 && d.as_bytes()[0].is_ascii_digit() {
            return Ok(d.as_bytes()[0] as u32);
        }
    }
    if let Some(f) = code.strip_prefix('F') {
        if let Ok(n) = f.parse::<u32>() {
            if (1..=12).contains(&n) {
                return Ok(0x6F + n);
            }
        }
    }
    match code {
        "Space" => Ok(0x20),
        "Tab" => Ok(0x09),
        other => Err(format!("unsupported key: {other}")),
    }
}

pub fn set_talk_chord(chord: Chord) {
    let lock = TALK_KEY.get_or_init(|| Mutex::new(Chord::default()));
    if let Ok(mut c) = lock.lock() {
        *c = chord;
    }
}

fn talk_chord() -> Chord {
    TALK_KEY.get_or_init(|| Mutex::new(Chord::default())).lock().map(|c| *c).unwrap_or_default()
}

// ---------------------------------------------------------------------------- hooks
fn is_ctrl(vk: u32) -> bool {
    vk == VK_CONTROL || vk == VK_LCONTROL || vk == VK_RCONTROL
}
fn is_shift(vk: u32) -> bool {
    vk == VK_SHIFT || vk == VK_LSHIFT || vk == VK_RSHIFT
}
fn is_alt(vk: u32) -> bool {
    vk == VK_MENU || vk == VK_LMENU || vk == VK_RMENU
}
fn is_win(vk: u32) -> bool {
    vk == VK_LWIN || vk == VK_RWIN
}

/// Whether a key is physically down right now (from Windows, not from what
/// the hook happened to see — another app's hook can swallow a key-up, and a
/// stuck "Ctrl is down" would turn plain O into the talk key).
fn key_down(vk: u32) -> bool {
    unsafe { GetAsyncKeyState(vk as i32) < 0 }
}

/// Phase 5's keyboard way: one allowed key (shell_socket::KEYS), no modifiers.
pub fn press_key(key: &str) -> bool {
    let vk: u16 = match key {
        "space" => 0x20,
        "return" => 0x0D,
        "tab" => 0x09,
        _ => return false,
    };
    inject_key(vk, false);
    std::thread::sleep(Duration::from_millis(20));
    inject_key(vk, true);
    true
}

/// PR B: Windows has no secure-input lock to read from here; the backend checks the focused element (UIA) is not a
/// password field before it asks.
pub fn secure_input_active() -> bool {
    false
}

fn inject_key_ext(vk: u16, up: bool, extended: bool) {
    const KEYEVENTF_EXTENDEDKEY: u32 = 0x1;
    let mut flags = if up { KEYEVENTF_KEYUP } else { 0 };
    if extended {
        flags |= KEYEVENTF_EXTENDEDKEY;
    }
    let input = Input {
        kind: INPUT_KEYBOARD,
        ki: KeybdInput { vk, scan: 0, flags, time: 0, extra_info: OCULIZ_INJECTED },
        _pad: [0; 8],
    };
    unsafe {
        SendInput(1, &input, std::mem::size_of::<Input>() as i32);
    }
}

/// PR B (uix/own-browser): the browser driver's key, scroll (pages) and back (alt+Left), tagged OCULIZ_INJECTED.
/// main.rs has already checked the browser is in front.
/// A key's Windows virtual key (and whether it is an extended key): the shell's single keys and a combination's last part.
fn win_key(k: &str) -> Option<(u16, bool)> {
    const VK_LEFT: u16 = 0x25;
    Some(match k {
                "enter" => (0x0D, false),
                "tab" => (0x09, false),
                "space" => (0x20, false),
                "escape" => (0x1B, false),
                "backspace" => (0x08, false),
                "left" => (VK_LEFT, true),
                "up" => (0x26, true),
                "right" => (0x27, true),
                "down" => (0x28, true),
                "pageup" => (0x21, true),
                "pagedown" => (0x22, true),
                "home" => (0x24, true),
                "end" => (0x23, true),
                // fix 5: a letter's VK is its capital's code (0x41-0x5A); a digit's its own (0x30-0x39)
                s if s.len() == 1 && s.as_bytes()[0].is_ascii_lowercase() => (s.as_bytes()[0].to_ascii_uppercase() as u16, false),
                s if s.len() == 1 && s.as_bytes()[0].is_ascii_digit() => (s.as_bytes()[0] as u16, false),
                "[" => (0xDB, false),
                "]" => (0xDD, false),
                "=" => (0xBB, false), // VK_OEM_PLUS (the = / + key)
                "-" => (0xBD, false), // VK_OEM_MINUS
                "delete" | "forwarddelete" => (0x2E, true),
                "/" => (0xBF, false),
                "\\" => (0xDC, false),
                ";" => (0xBA, false),
                "'" => (0xDE, false),
                "," => (0xBC, false),
                "." => (0xBE, false),
                "`" => (0xC0, false),
                // f1 to f12: 0x70 to 0x7B
                s if s.len() > 1 && s.starts_with('f') && matches!(s[1..].parse::<u16>(), Ok(1..=12)) => (0x6F + s[1..].parse::<u16>().ok()?, false),
                // Jarvis: media and volume keys (VK_MEDIA_PLAY_PAUSE, NEXT, PREV; VK_VOLUME_UP, DOWN, MUTE)
                "mediaplaypause" => (0xB3, true),
                "medianext" => (0xB0, true),
                "mediaprev" => (0xB1, true),
                "volumeup" => (0xAF, true),
                "volumedown" => (0xAE, true),
                "volumemute" => (0xAD, true),
                _ => return None,
    })
}

pub fn browser_input(_pid: i64, input: &crate::shell_socket::BrowserInput) -> bool {
    use crate::shell_socket::BrowserInput;
    const VK_LEFT: u16 = 0x25;
    match input {
        BrowserInput::Key(k) => {
            // PR G: a combination's Windows form. cmd is ctrl; cmd+[ / cmd+] are alt+Left / alt+Right (back,
            // forward); cmd+q is alt+F4. Modifiers go down first and come up last.
            const VK_CONTROL: u16 = 0x11;
            const VK_SHIFT: u16 = 0x10;
            const VK_MENU: u16 = 0x12;
            let (mods, base): (Vec<u16>, &str) = match k.as_str() {
                "cmd+[" => (vec![VK_MENU], "left"),
                "cmd+]" => (vec![VK_MENU], "right"),
                "cmd+q" => (vec![VK_MENU], "f4"),
                "cmd+shift+z" => (vec![VK_CONTROL], "y"), // redo
                "alt+shift+left" => (vec![VK_CONTROL, VK_SHIFT], "left"), // select a word (alt on a Mac, ctrl here)
                "alt+shift+right" => (vec![VK_CONTROL, VK_SHIFT], "right"),
                _ => {
                    let parts: Vec<&str> = k.split('+').collect();
                    let (m, b) = parts.split_at(parts.len().saturating_sub(1));
                    let mut mods = Vec::new();
                    for x in m {
                        mods.push(match *x {
                            "cmd" | "ctrl" => VK_CONTROL,
                            "shift" => VK_SHIFT,
                            "alt" => VK_MENU,
                            _ => return false,
                        });
                    }
                    (mods, b.first().copied().unwrap_or(""))
                }
            };
            let (vk, ext) = match win_key(base) {
                Some(v) => v,
                None => return false,
            };
            for m in &mods {
                inject_key_ext(*m, false, false);
            }
            inject_key_ext(vk, false, ext);
            std::thread::sleep(Duration::from_millis(20));
            inject_key_ext(vk, true, ext);
            for m in mods.iter().rev() {
                inject_key_ext(*m, true, false);
            }
            true
        }
        BrowserInput::Scroll(pages) => {
            const INPUT_MOUSE: u32 = 0;
            const MOUSEEVENTF_WHEEL: u32 = 0x0800;
            let ev = MouseInputEvent {
                kind: INPUT_MOUSE,
                mi: MouseInputData { dx: 0, dy: 0, mouse_data: (-(*pages) * 120 * 3) as u32, flags: MOUSEEVENTF_WHEEL,
                                     time: 0, extra_info: OCULIZ_INJECTED },
            };
            unsafe {
                SendInput(1, &ev as *const MouseInputEvent as *const Input, std::mem::size_of::<MouseInputEvent>() as i32);
            }
            true
        }
        BrowserInput::Back => {
            const VK_MENU_U16: u16 = 0x12;
            inject_key_ext(VK_MENU_U16, false, false);
            inject_key_ext(VK_LEFT, false, true);
            std::thread::sleep(Duration::from_millis(20));
            inject_key_ext(VK_LEFT, true, true);
            inject_key_ext(VK_MENU_U16, true, false);
            true
        }
    }
}

fn inject_key(vk: u16, up: bool) {
    let input = Input {
        kind: INPUT_KEYBOARD,
        ki: KeybdInput { vk, scan: 0, flags: if up { KEYEVENTF_KEYUP } else { 0 }, time: 0, extra_info: OCULIZ_INJECTED },
        _pad: [0; 8],
    };
    unsafe {
        SendInput(1, &input, std::mem::size_of::<Input>() as i32);
    }
}

#[repr(C)]
struct MouseInputData {
    dx: i32,
    dy: i32,
    mouse_data: u32,
    flags: u32,
    time: u32,
    extra_info: usize,
}
#[repr(C)]
struct MouseInputEvent {
    kind: u32,
    mi: MouseInputData,
}

/// "Do it for me": click the highlighted control at a physical screen point
/// for the user (they asked, by pressing the button). Marked as Oculiz's own
/// input so the click isn't mistaken for theirs.
pub fn click_at(x: i32, y: i32) {
    #[link(name = "user32")]
    extern "system" {
        fn SetCursorPos(x: i32, y: i32) -> i32;
    }
    const INPUT_MOUSE: u32 = 0;
    const MOUSEEVENTF_LEFTDOWN: u32 = 0x0002;
    const MOUSEEVENTF_LEFTUP: u32 = 0x0004;
    unsafe {
        SetCursorPos(x, y);
        std::thread::sleep(Duration::from_millis(40));
        for flags in [MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP] {
            let ev = MouseInputEvent {
                kind: INPUT_MOUSE,
                mi: MouseInputData { dx: 0, dy: 0, mouse_data: 0, flags, time: 0, extra_info: OCULIZ_INJECTED },
            };
            SendInput(1, &ev as *const MouseInputEvent as *const Input, std::mem::size_of::<MouseInputEvent>() as i32);
            std::thread::sleep(Duration::from_millis(25));
        }
    }
}

fn send_mouse(flags: u32, mouse_data: u32) {
    const INPUT_MOUSE: u32 = 0;
    let ev = MouseInputEvent {
        kind: INPUT_MOUSE,
        mi: MouseInputData { dx: 0, dy: 0, mouse_data, flags, time: 0, extra_info: OCULIZ_INJECTED },
    };
    unsafe {
        SendInput(1, &ev as *const MouseInputEvent as *const Input, std::mem::size_of::<MouseInputEvent>() as i32);
    }
}

/// The pointer moved the way a real mouse moves it: an input event every app sees. SetCursorPos only jumps the cursor,
/// and apps built on Windows' pointer input never see that as movement (live, 19 Dec: a drag in Paint drew a dot at
/// the start and no line; the same path through SendInput drew it). Marked as Oculiz's own input, like its clicks.
fn move_pointer(x: i32, y: i32) {
    #[link(name = "user32")]
    extern "system" {
        fn GetSystemMetrics(index: i32) -> i32;
    }
    const INPUT_MOUSE: u32 = 0;
    const MOVE: u32 = 0x0001;
    const VIRTUALDESK: u32 = 0x4000;
    const ABSOLUTE: u32 = 0x8000;
    // the whole desktop across every monitor, in the same physical pixels the points are in
    let (vx, vy, vw, vh) = unsafe { (GetSystemMetrics(76), GetSystemMetrics(77), GetSystemMetrics(78), GetSystemMetrics(79)) };
    if vw > 1 && vh > 1 {
        let dx = ((i64::from(x - vx) * 65535 + i64::from(vw - 1) / 2) / i64::from(vw - 1)) as i32;
        let dy = ((i64::from(y - vy) * 65535 + i64::from(vh - 1) / 2) / i64::from(vh - 1)) as i32;
        let ev = MouseInputEvent {
            kind: INPUT_MOUSE,
            mi: MouseInputData { dx, dy, mouse_data: 0, flags: MOVE | ABSOLUTE | VIRTUALDESK, time: 0, extra_info: OCULIZ_INJECTED },
        };
        unsafe {
            SendInput(1, &ev as *const MouseInputEvent as *const Input, std::mem::size_of::<MouseInputEvent>() as i32);
        }
    }
    set_cursor(x, y); // exactly there, whatever the rounding of the scaled move
}

fn set_cursor(x: i32, y: i32) {
    #[link(name = "user32")]
    extern "system" {
        fn SetCursorPos(x: i32, y: i32) -> i32;
    }
    unsafe {
        SetCursorPos(x, y);
    }
}

/// The modifier keys a pointer command holds, as virtual keys (cmd is ctrl on Windows; each once).
fn mod_keys(m: &crate::shell_socket::Mods) -> Vec<u16> {
    const VK_SHIFT: u16 = 0x10;
    const VK_CONTROL: u16 = 0x11;
    const VK_MENU: u16 = 0x12;
    let mut out = Vec::new();
    if m.shift {
        out.push(VK_SHIFT);
    }
    if m.ctrl || m.cmd {
        out.push(VK_CONTROL);
    }
    if m.alt {
        out.push(VK_MENU);
    }
    out
}

/// Freefall parity: the engine's pointer commands in Drive mode (physical pixels), tagged OCULIZ_INJECTED so the
/// watch never takes them for the user's own. main.rs has already checked the request's pid is the app in front.
/// Held modifiers always come up again, last, whatever happened.
pub fn pointer(input: &crate::shell_socket::PointerInput) -> bool {
    use crate::shell_socket::{Button, PointerInput};
    const LEFTDOWN: u32 = 0x0002;
    const LEFTUP: u32 = 0x0004;
    const RIGHTDOWN: u32 = 0x0008;
    const RIGHTUP: u32 = 0x0010;
    const MIDDLEDOWN: u32 = 0x0020;
    const MIDDLEUP: u32 = 0x0040;
    const WHEEL: u32 = 0x0800;
    const HWHEEL: u32 = 0x1000;
    const NOTCH: i32 = 120;
    match input {
        PointerInput::Click { x, y, button, count, mods } => {
            let (down, up) = match button {
                Button::Left => (LEFTDOWN, LEFTUP),
                Button::Right => (RIGHTDOWN, RIGHTUP),
                Button::Middle => (MIDDLEDOWN, MIDDLEUP),
            };
            let held = mod_keys(mods);
            set_cursor(*x, *y);
            std::thread::sleep(Duration::from_millis(40));
            for k in &held {
                inject_key(*k, false);
            }
            for i in 0..*count {
                if i > 0 {
                    std::thread::sleep(Duration::from_millis(45)); // well inside the double-click time
                }
                send_mouse(down, 0);
                std::thread::sleep(Duration::from_millis(25));
                send_mouse(up, 0);
            }
            for k in held.iter().rev() {
                inject_key(*k, true);
            }
            true
        }
        PointerInput::Drag { x, y, x2, y2, mods } => {
            let held = mod_keys(mods);
            move_pointer(*x, *y);
            std::thread::sleep(Duration::from_millis(40));
            for k in &held {
                inject_key(*k, false);
            }
            send_mouse(LEFTDOWN, 0);
            std::thread::sleep(Duration::from_millis(80));
            // in steps, so the app sees a drag start and the drop target sees the pointer arrive
            const STEPS: i32 = 16;
            for s in 1..=STEPS {
                let px = x + (x2 - x) * s / STEPS;
                let py = y + (y2 - y) * s / STEPS;
                move_pointer(px, py);
                std::thread::sleep(Duration::from_millis(15));
            }
            std::thread::sleep(Duration::from_millis(80));
            send_mouse(LEFTUP, 0);
            for k in held.iter().rev() {
                inject_key(*k, true);
            }
            true
        }
        PointerInput::Move { x, y } => {
            move_pointer(*x, *y);
            true
        }
        PointerInput::Scroll { at, dx, dy } => {
            if let Some((x, y)) = at {
                set_cursor(*x, *y);
                std::thread::sleep(Duration::from_millis(30));
            }
            if *dy != 0 {
                send_mouse(WHEEL, (-*dy * NOTCH) as u32); // a positive wheel value scrolls up
            }
            if *dx != 0 {
                send_mouse(HWHEEL, (*dx * NOTCH) as u32); // a positive horizontal value scrolls right
            }
            true
        }
    }
}

/// Returns true to swallow the key.
fn on_key(vk: u32, down: bool) -> bool {
    if !ACTIVE.load(Ordering::Relaxed) {
        return false; // companion off (not set up yet): every key belongs to the user's apps
    }
    let Some(lock) = KEYS.get() else { return false };
    let Ok(mut k) = lock.lock() else { return false };
    let chord = talk_chord();
    let now = Instant::now();

    if is_ctrl(vk) {
        if down {
            if !k.ctrl {
                k.ctrl = true;
                k.ctrl_down_at = Some(now);
                k.other_since_ctrl = false;
            }
        } else {
            k.ctrl = false;
            // Double-tap Ctrl -> type box.
            let was_tap = !k.other_since_ctrl
                && k.ctrl_down_at.map(|t| now.duration_since(t) <= Duration::from_millis(TAP_MAX_MS)).unwrap_or(false);
            if was_tap {
                if k.last_tap_up.map(|t| now.duration_since(t) <= Duration::from_millis(DOUBLE_TAP_GAP_MS + TAP_MAX_MS)).unwrap_or(false) {
                    k.last_tap_up = None;
                    send(HookEvent::DoubleCtrl);
                } else {
                    k.last_tap_up = Some(now);
                }
            } else {
                k.last_tap_up = None;
            }
            if k.dictating {
                k.dictating = false;
                send(HookEvent::DictUp);
            }
            if k.talk_down && chord.ctrl {
                k.talk_down = false;
                send(HookEvent::TalkUp);
            }
        }
        return false;
    }
    if is_shift(vk) {
        k.shift = down;
        if down {
            k.other_since_ctrl = true;
        }
        return false;
    }
    if is_alt(vk) {
        k.alt = down;
        if down {
            k.other_since_ctrl = true;
        }
        return false;
    }

    if is_win(vk) {
        if down {
            if k.win_swallowed {
                return true; // auto-repeat
            }
            if key_down(VK_CONTROL) && !key_down(VK_SHIFT) && !key_down(VK_MENU) && !k.talk_down {
                k.ctrl = true;
                k.win_swallowed = true;
                k.other_since_ctrl = true;
                send(HookEvent::DictDown);
                return true;
            }
            k.other_since_ctrl = true;
            return false;
        }
        if k.win_swallowed {
            k.win_swallowed = false;
            if k.dictating {
                k.dictating = false;
                send(HookEvent::DictUp);
            } else {
                send(HookEvent::DictCancel);
            }
            return true;
        }
        return false;
    }

    // Any other key.
    if down {
        k.other_since_ctrl = true;
        k.last_tap_up = None;
    }

    if k.win_swallowed && down {
        // Ctrl+Win+<key> is a real Windows shortcut (Ctrl+Win+D, arrows...):
        // stop dictating, hand Windows its Win key back, let this key through.
        k.win_swallowed = false;
        if k.dictating {
            k.dictating = false;
        }
        send(HookEvent::DictCancel);
        inject_key(VK_LWIN as u16, false);
        return false;
    }

    if vk == chord.vk {
        let (ctrl, shift, alt) = (key_down(VK_CONTROL), key_down(VK_SHIFT), key_down(VK_MENU));
        k.ctrl = ctrl;
        let mods_match = ctrl == chord.ctrl && shift == chord.shift && alt == chord.alt && !k.win_swallowed;
        if down {
            if k.talk_down {
                return true; // auto-repeat while held
            }
            if mods_match {
                k.talk_down = true;
                send(HookEvent::TalkDown);
                return true;
            }
            return false;
        }
        if k.talk_down {
            k.talk_down = false;
            send(HookEvent::TalkUp);
            return true;
        }
        return false;
    }

    if vk == VK_ESCAPE {
        if down && BUSY.load(Ordering::Relaxed) {
            k.esc_swallowed = true;
            send(HookEvent::Escape);
            return true;
        }
        if !down && k.esc_swallowed {
            k.esc_swallowed = false;
            return true;
        }
    }
    false
}

unsafe extern "system" fn keyboard_proc(code: i32, wparam: usize, lparam: isize) -> isize {
    if code == 0 {
        let info = &*(lparam as *const KbdLlHookStruct);
        // Synthetic input (Oculiz's own Ctrl+V and Win key, or another
        // automation tool) is never treated as the user pressing keys —
        // except in dev testing (OCULIZ_COMPANION_TEST=1), which drives the
        // shortcuts with SendInput; Oculiz's own injections stay ignored.
        let injected = info.flags & LLKHF_INJECTED != 0;
        let ours = info.extra_info == OCULIZ_INJECTED;
        if !injected || (TEST_MODE.load(Ordering::Relaxed) && !ours) {
            let down = matches!(wparam, WM_KEYDOWN | WM_SYSKEYDOWN);
            let up = matches!(wparam, WM_KEYUP | WM_SYSKEYUP);
            if down && !injected && ACTIVE.load(Ordering::Relaxed) && crate::shell_socket::watching() {
                // T2: "a key was pressed" and the modifiers, never which key. Only a real key is the user taking over,
                // in dev testing too: another program's synthetic key never is.
                let (c, s, a, w) = held_mods();
                crate::shell_socket::publish(crate::shell_socket::key_event(c, s, a, w));
            }
            if (down || up) && on_key(info.vk_code, down) {
                return 1;
            }
        }
    }
    CallNextHookEx(0, code, wparam, lparam)
}

/// Ctrl, Shift, Alt, Win held right now.
fn held_mods() -> (bool, bool, bool, bool) {
    let down = |vk: u32| unsafe { GetAsyncKeyState(vk as i32) } as u16 & 0x8000 != 0;
    (down(VK_CONTROL), down(VK_SHIFT), down(VK_MENU), down(VK_LWIN) || down(0x5C))
}

/// The process of the window in front, for focus_changed events (T2).
pub fn front_pid() -> i64 {
    let mut pid = 0u32;
    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd != 0 {
            GetWindowThreadProcessId(hwnd, &mut pid);
        }
    }
    if pid == std::process::id() { 0 } else { pid as i64 }
}

unsafe extern "system" fn mouse_proc(code: i32, wparam: usize, lparam: isize) -> isize {
    if code == 0 && ACTIVE.load(Ordering::Relaxed) && crate::shell_socket::watching() {
        let info = &*(lparam as *const MsLlHookStruct);
        if info.flags & LLMHF_INJECTED == 0 {
            let b = match wparam {
                WM_LBUTTONDOWN => Some(0),
                WM_RBUTTONDOWN => Some(2),
                WM_MBUTTONDOWN => Some(1),
                _ => None,
            };
            if let Some(b) = b {
                let (c, s, a, w) = held_mods();
                crate::shell_socket::publish(crate::shell_socket::click_event(info.pt.x, info.pt.y, b, c, s, a, w));
            }
        }
    }
    if code == 0 && want_mouse() {
        let info = &*(lparam as *const MsLlHookStruct);
        // Oculiz's own clicks never count, in dev testing either (live: its double-click stopped its own task).
        if info.flags & LLMHF_INJECTED == 0 || (TEST_MODE.load(Ordering::Relaxed) && info.extra_info != OCULIZ_INJECTED) {
            match wparam {
                WM_LBUTTONDOWN => send(HookEvent::MouseDown(info.pt.x, info.pt.y, 0)),
                WM_RBUTTONDOWN => send(HookEvent::MouseDown(info.pt.x, info.pt.y, 2)),
                WM_MBUTTONDOWN => send(HookEvent::MouseDown(info.pt.x, info.pt.y, 1)),
                WM_MOUSEWHEEL | WM_MOUSEHWHEEL => send(HookEvent::Wheel(info.pt.x, info.pt.y)),
                _ => {}
            }
        }
    }
    CallNextHookEx(0, code, wparam, lparam)
}

/// Windows silently removes a low-level hook that ever takes too long to
/// answer (and other apps' hooks can starve ours), with no notification.
/// So the hooks are put back every HOOK_REFRESH_MS, between key presses.
const HOOK_REFRESH_MS: u32 = 20_000;
const WM_TIMER: u32 = 0x113;

fn run_hook_thread() {
    std::thread::Builder::new()
        .name("oculiz-hooks".into())
        .spawn(|| unsafe {
            let hmod = GetModuleHandleW(std::ptr::null());
            let mut msg: Msg = std::mem::zeroed();
            // Make sure this thread has a message queue before anyone posts to it.
            PeekMessageW(&mut msg, 0, 0, 0, 0);
            HOOK_TID.store(GetCurrentThreadId(), Ordering::Relaxed);
            let mut kb = SetWindowsHookExW(WH_KEYBOARD_LL, keyboard_proc, hmod, 0);
            // The mouse hook is only installed while Oculiz has something on
            // screen (it needs clicks then); otherwise the mouse is untouched.
            let mut ms: isize = if want_mouse() { SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, hmod, 0) } else { 0 };
            log_line(&format!("companion: hooks installed kb={} mouse={}", kb != 0, ms != 0));
            SetTimer(0, 0, HOOK_REFRESH_MS, 0);
            while GetMessageW(&mut msg, 0, 0, 0) > 0 {
                if msg.message == WM_APP_MOUSE_HOOK && msg.hwnd == 0 {
                    let want = want_mouse();
                    if want && ms == 0 {
                        ms = SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, hmod, 0);
                    } else if !want && ms != 0 {
                        UnhookWindowsHookEx(ms);
                        ms = 0;
                    }
                    continue;
                }
                if msg.message == WM_TIMER && msg.hwnd == 0 {
                    let mid_press = KEYS
                        .get()
                        .and_then(|k| k.lock().ok().map(|k| k.talk_down || k.win_swallowed || k.ctrl))
                        .unwrap_or(false);
                    if !mid_press {
                        // Old one out first: two live copies would see every key twice.
                        UnhookWindowsHookEx(kb);
                        kb = SetWindowsHookExW(WH_KEYBOARD_LL, keyboard_proc, hmod, 0);
                        let want = want_mouse();
                        if ms != 0 {
                            UnhookWindowsHookEx(ms);
                            ms = 0;
                        }
                        if want {
                            ms = SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, hmod, 0);
                        }
                        if kb == 0 || (want && ms == 0) {
                            log_line("companion: WARNING couldn't reinstall input hooks");
                        }
                    }
                    continue;
                }
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        })
        .ok();
}

// ---------------------------------------------------------------------------- event worker
fn emit_all(app: &AppHandle, name: &str, payload: serde_json::Value) {
    for d in displays() {
        let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), name, payload.clone());
    }
}

fn run_worker(app: AppHandle, rx: Receiver<HookEvent>) {
    std::thread::Builder::new()
        .name("oculiz-companion".into())
        .spawn(move || {
            // Talk: pending until held for HOLD_MS; a release before that is a tap.
            let mut talk_pressed: Option<Instant> = None;
            let mut talk_started = false;
            let mut talk_display = 0usize;
            let mut dict_pressed: Option<Instant> = None;
            let mut dict_started = false;
            loop {
                let timeout = if (talk_pressed.is_some() && !talk_started) || (dict_pressed.is_some() && !dict_started) {
                    Duration::from_millis(15)
                } else {
                    Duration::from_millis(500)
                };
                let got = rx.recv_timeout(timeout);
                if let Ok(ev) = &got {
                    if !matches!(ev, HookEvent::MouseDown(..) | HookEvent::Wheel(..)) {
                        log_line(&format!("companion: key event {ev:?}"));
                    }
                }
                match got {
                    Ok(HookEvent::TalkDown) => {
                        talk_pressed = Some(Instant::now());
                        talk_started = false;
                    }
                    Ok(HookEvent::TalkUp) => {
                        if talk_started {
                            emit_all(&app, "oc:talk-end", json!({ "monitor": talk_display }));
                        } else if talk_pressed.is_some() {
                            // A tap: the quick panel, as before.
                            let visible = app
                                .get_webview_window("quickpanel")
                                .and_then(|p| p.is_visible().ok())
                                .unwrap_or(false);
                            let _ = crate::apply_quickpanel_visibility(&app, !visible);
                        }
                        talk_pressed = None;
                        talk_started = false;
                    }
                    Ok(HookEvent::DictDown) => {
                        dict_pressed = Some(Instant::now());
                        dict_started = false;
                    }
                    Ok(HookEvent::DictUp) => {
                        if dict_started {
                            emit_all(&app, "oc:dictate-end", json!({}));
                        }
                        dict_pressed = None;
                        dict_started = false;
                    }
                    Ok(HookEvent::DictCancel) => {
                        if dict_started {
                            emit_all(&app, "oc:dictate-cancel", json!({}));
                        }
                        dict_pressed = None;
                        dict_started = false;
                    }
                    Ok(HookEvent::DoubleCtrl) => {
                        let p = cursor_pos();
                        if let Some(d) = display_at(p.x, p.y) {
                            emit_all(&app, "oc:type-open", json!({ "monitor": d.index, "x": p.x, "y": p.y }));
                        }
                    }
                    Ok(HookEvent::Escape) => emit_all(&app, "oc:escape", json!({})),
                    Ok(HookEvent::MouseDown(x, y, b)) => emit_all(&app, "oc:mouse-down", json!({ "x": x, "y": y, "button": b })),
                    Ok(HookEvent::Wheel(x, y)) => emit_all(&app, "oc:wheel", json!({ "x": x, "y": y })),
                    Err(RecvTimeoutError::Timeout) => {}
                    Err(RecvTimeoutError::Disconnected) => break,
                }
                let now = Instant::now();
                if let Some(t) = talk_pressed {
                    if !talk_started && now.duration_since(t) >= Duration::from_millis(HOLD_MS) {
                        talk_started = true;
                        let p = cursor_pos();
                        talk_display = display_at(p.x, p.y).map(|d| d.index).unwrap_or(0);
                        // Hide the quick panel if it's open: the companion takes over.
                        if let Some(panel) = app.get_webview_window("quickpanel") {
                            if panel.is_visible().unwrap_or(false) {
                                let _ = crate::apply_quickpanel_visibility(&app, false); // its page stops animating too
                            }
                        }
                        log_line(&format!("companion: talk start on display {talk_display}"));
                        emit_all(&app, "oc:talk-start", json!({ "monitor": talk_display, "x": p.x, "y": p.y }));
                    }
                }
                if let Some(t) = dict_pressed {
                    if !dict_started && now.duration_since(t) >= Duration::from_millis(HOLD_MS) {
                        dict_started = true;
                        if let Some(lock) = KEYS.get() {
                            if let Ok(mut k) = lock.lock() {
                                k.dictating = true;
                            }
                        }
                        let p = cursor_pos();
                        let d = display_at(p.x, p.y).map(|d| d.index).unwrap_or(0);
                        emit_all(&app, "oc:dictate-start", json!({ "monitor": d, "x": p.x, "y": p.y }));
                    }
                }
            }
        })
        .ok();
}

// ---------------------------------------------------------------------------- cursor + hit regions
fn run_cursor_tracker(app: AppHandle) {
    std::thread::Builder::new()
        .name("oculiz-cursor".into())
        .spawn(move || {
            let mut last = Point { x: i32::MIN, y: i32::MIN };
            let mut last_display: Option<usize> = None;
            let mut clickable: HashMap<usize, bool> = HashMap::new();
            let mut last_refresh = Instant::now();
            let mut last_sent = Instant::now();
            let mut was_wanted = false;
            loop {
                std::thread::sleep(Duration::from_millis(16));
                if last_refresh.elapsed() > Duration::from_secs(3) {
                    last_refresh = Instant::now();
                    refresh_displays(&app);
                    keep_overlays_placed(&app);
                }
                if !ACTIVE.load(Ordering::Relaxed) {
                    // Off: every overlay lets all clicks through.
                    let on: Vec<usize> = clickable.iter().filter(|(_, v)| **v).map(|(k, _)| *k).collect();
                    for idx in on {
                        set_clickable(&app, idx, false, &mut clickable);
                    }
                    std::thread::sleep(Duration::from_millis(150));
                    continue;
                }
                let p = cursor_pos();
                let Some(d) = display_at(p.x, p.y) else { continue };
                if Some(d.index) != last_display {
                    if let Some(prev) = last_display {
                        let _ = app.emit_to(tauri::EventTarget::webview_window(label(prev)), "oc:cursor-leave", json!({}));
                        set_clickable(&app, prev, false, &mut clickable);
                    }
                    last_display = Some(d.index);
                }
                // The page only hears about the mouse while Oculiz is on screen
                // (busy) or the pointer is near one of its controls (the orb):
                // the rest of the time the overlay isn't woken at all, so it
                // never repaints while the user just works. One last position
                // is sent on the way out so hover states can close.
                let wanted = BUSY.load(Ordering::Relaxed) || near_region(d.index, p, 170.0);
                if wanted && (p.x != last.x || p.y != last.y || !was_wanted || last_sent.elapsed() > Duration::from_millis(500))
                    || (!wanted && was_wanted)
                {
                    last = p;
                    last_sent = Instant::now();
                    let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), "oc:cursor", json!({ "x": p.x, "y": p.y }));
                }
                was_wanted = wanted;
                // Clickable only while the pointer is over one of the page's own controls.
                let over = REGIONS
                    .get()
                    .and_then(|r| r.lock().ok())
                    .and_then(|r| {
                        r.get(&d.index).map(|rects| {
                            rects.iter().any(|[x, y, w, h]| {
                                let (px, py) = (p.x as f64, p.y as f64);
                                px >= *x && py >= *y && px < x + w && py < y + h
                            })
                        })
                    })
                    .unwrap_or(false);
                set_clickable(&app, d.index, over, &mut clickable);
            }
        })
        .ok();
}

/// Whether the pointer is within `margin` px of one of the page's controls.
fn near_region(index: usize, p: Point, margin: f64) -> bool {
    REGIONS
        .get()
        .and_then(|r| r.lock().ok())
        .and_then(|r| {
            r.get(&index).map(|rects| {
                rects.iter().any(|[x, y, w, h]| {
                    let (px, py) = (p.x as f64, p.y as f64);
                    px >= x - margin && py >= y - margin && px < x + w + margin && py < y + h + margin
                })
            })
        })
        .unwrap_or(false)
}

fn set_clickable(app: &AppHandle, index: usize, on: bool, state: &mut HashMap<usize, bool>) {
    if state.get(&index).copied().unwrap_or(false) == on {
        return;
    }
    state.insert(index, on);
    if let Some(w) = app.get_webview_window(&label(index)) {
        set_click_through(hwnd_of(&w), !on);
    }
}

/// The overlay's extended styles, owned here rather than by tao: tao
/// recomputes a window's styles from its own flags whenever one of its
/// setters runs, which would silently drop WS_EX_TOOLWINDOW (and, worse,
/// make an overlay that should be click-through start eating clicks). So
/// after creation no tao setter is ever called on these windows.
fn overlay_ex_style(hwnd: isize, click_through: bool, activatable: bool) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let mut ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        ex |= WS_EX_TOOLWINDOW;
        ex &= !WS_EX_APPWINDOW;
        // Click-through needs LAYERED + TRANSPARENT together. LAYERED must come
        // off again to take clicks: a layered window that never had
        // SetLayeredWindowAttributes is skipped by hit-testing entirely, so
        // with LAYERED left on, clicks on the orb, pills and type box fell
        // through to the app underneath. (The page itself is drawn through
        // WebView2's composition, so dropping LAYERED doesn't change how it looks.)
        if click_through {
            ex |= WS_EX_TRANSPARENT | WS_EX_LAYERED;
        } else {
            ex &= !(WS_EX_TRANSPARENT | WS_EX_LAYERED);
        }
        if activatable {
            ex &= !WS_EX_NOACTIVATE;
        } else {
            ex |= WS_EX_NOACTIVATE;
        }
        // No frame edge either: WS_EX_WINDOWEDGE belongs to framed windows.
        ex &= !WS_EX_WINDOWEDGE;
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex);
        borderless(hwnd);
    }
}

const GWL_STYLE: i32 = -16;
const WS_POPUP: isize = 0x8000_0000u32 as i32 as isize;
const WS_VISIBLE: isize = 0x1000_0000;
const WS_CLIPSIBLINGS: isize = 0x0400_0000;
const WS_EX_WINDOWEDGE: isize = 0x0000_0100;
/// Everything that gives a window a title bar or border.
const WS_FRAME_BITS: isize = 0x00C0_0000 /* CAPTION */ | 0x0004_0000 /* THICKFRAME */ | 0x0008_0000 /* SYSMENU */
    | 0x0002_0000 /* MINIMIZEBOX */ | 0x0001_0000 /* MAXIMIZEBOX */ | 0x0080_0000 /* BORDER */ | 0x0040_0000 /* DLGFRAME */;

#[link(name = "dwmapi")]
extern "system" {
    fn DwmSetWindowAttribute(hwnd: isize, attr: u32, value: *const u32, size: u32) -> i32;
}

// ---------------------------------------------------------------------------- no window frame, ever
// While the type box has focus the overlay is the active window, and Windows
// then paints an active title bar across the top of the screen ("Oculiz
// Companion", with a close button) — even with every frame style removed,
// because the frame is drawn in response to WM_NCACTIVATE / WM_NCPAINT, and
// the window library re-adds its caption styles when it's focused. A small
// window-procedure hook on each overlay answers those messages itself: no
// non-client area, nothing painted, and caption styles can't come back.
const WM_STYLECHANGING: u32 = 0x007C;
const WM_NCCALCSIZE: u32 = 0x0083;
const WM_NCPAINT: u32 = 0x0085;
const WM_NCACTIVATE: u32 = 0x0086;
const GWLP_WNDPROC: i32 = -4;

#[repr(C)]
struct StyleStruct {
    old: u32,
    new: u32,
}

/// (overlay hwnd, its original window procedure) — one slot per display.
static WNDPROCS: [(AtomicIsize, AtomicIsize); 16] = [const { (AtomicIsize::new(0), AtomicIsize::new(0)) }; 16];

#[link(name = "user32")]
extern "system" {
    fn CallWindowProcW(prev: isize, hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> isize;
}

fn original_proc(hwnd: isize) -> isize {
    WNDPROCS
        .iter()
        .find(|(h, _)| h.load(Ordering::Relaxed) == hwnd)
        .map(|(_, p)| p.load(Ordering::Relaxed))
        .unwrap_or(0)
}

unsafe extern "system" fn overlay_wndproc(hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> isize {
    match msg {
        // Client area = the whole window: there is no frame to draw into.
        WM_NCCALCSIZE if wparam != 0 => return 0,
        WM_NCPAINT => return 0,
        // Let activation change, but paint no active/inactive caption.
        WM_NCACTIVATE => return 1,
        WM_STYLECHANGING if wparam as i32 == GWL_STYLE && lparam != 0 => {
            let s = &mut *(lparam as *mut StyleStruct);
            s.new = ((s.new as isize & !WS_FRAME_BITS) | WS_POPUP) as u32;
        }
        _ => {}
    }
    let prev = original_proc(hwnd);
    if prev == 0 {
        return 0;
    }
    CallWindowProcW(prev, hwnd, msg, wparam, lparam)
}

/// Install the hook (once per overlay). Must run on the thread that owns the window.
fn hook_frame(hwnd: isize) {
    if hwnd == 0 || original_proc(hwnd) != 0 {
        return;
    }
    let Some(slot) = WNDPROCS.iter().find(|(h, _)| h.load(Ordering::Relaxed) == 0) else { return };
    unsafe {
        let prev = GetWindowLongPtrW(hwnd, GWLP_WNDPROC);
        if prev == 0 {
            return;
        }
        // Record the original first, so the hook can always forward.
        slot.1.store(prev, Ordering::Relaxed);
        slot.0.store(hwnd, Ordering::Relaxed);
        let hook: unsafe extern "system" fn(isize, u32, usize, isize) -> isize = overlay_wndproc;
        SetWindowLongPtrW(hwnd, GWLP_WNDPROC, hook as usize as isize);
        SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED | 0x4);
    }
}

/// The overlay is a bare popup: no title bar, border or close button.
/// tao creates undecorated windows with WS_CAPTION etc. still set and hides
/// the frame by answering WM_NCCALCSIZE; on a full-screen, always-on-top
/// tool window Windows sometimes draws that frame anyway — a thin white bar
/// with a small × across the top of the screen. Removing the bits, and
/// switching off DWM's non-client rendering, means there's nothing to draw.
fn borderless(hwnd: isize) {
    unsafe {
        let style = GetWindowLongPtrW(hwnd, GWL_STYLE);
        let want = (style & !WS_FRAME_BITS) | WS_POPUP | WS_CLIPSIBLINGS | (style & WS_VISIBLE);
        if want != style {
            SetWindowLongPtrW(hwnd, GWL_STYLE, want);
            SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED | 0x4 /* NOZORDER */);
        }
        // DWMWA_NCRENDERING_POLICY (2) = DWMNCRP_DISABLED (1)
        let disabled: u32 = 1;
        DwmSetWindowAttribute(hwnd, 2, &disabled, 4);
    }
}

fn set_click_through(hwnd: isize, on: bool) {
    let activatable = TYPING.load(Ordering::Relaxed) == hwnd && hwnd != 0;
    overlay_ex_style(hwnd, on && !activatable, activatable);
}

// ---------------------------------------------------------------------------- windows
fn read_displays(app: &AppHandle) -> Vec<Display> {
    let primary_pos = app.primary_monitor().ok().flatten().map(|m| *m.position());
    let mut out = Vec::new();
    if let Ok(mons) = app.available_monitors() {
        for (i, m) in mons.iter().enumerate() {
            let p = m.position();
            let s = m.size();
            out.push(Display {
                index: i,
                x: p.x,
                y: p.y,
                w: s.width as i32,
                h: s.height as i32,
                scale: m.scale_factor(),
                primary: primary_pos.map(|pp| pp.x == p.x && pp.y == p.y).unwrap_or(i == 0),
            });
        }
    }
    out
}

fn refresh_displays(app: &AppHandle) {
    let now = read_displays(app);
    let before = displays();
    let changed = now.len() != before.len()
        || now.iter().zip(before.iter()).any(|(a, b)| a.x != b.x || a.y != b.y || a.w != b.w || a.h != b.h || (a.scale - b.scale).abs() > 0.01);
    if !changed {
        return;
    }
    log_line(&format!("companion: displays changed ({} -> {})", before.len(), now.len()));
    if let Some(lock) = DISPLAYS.get() {
        if let Ok(mut d) = lock.lock() {
            *d = now.clone();
        }
    }
    for d in &now {
        if let Some(w) = app.get_webview_window(&label(d.index)) {
            unsafe {
                place_on(hwnd_of(&w), d);
                ShowWindow(hwnd_of(&w), SW_SHOWNOACTIVATE);
            }
            let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), "oc:monitor", json!({
                "index": d.index, "x": d.x, "y": d.y, "w": d.w, "h": d.h, "scale": d.scale, "primary": d.primary
            }));
        } else {
            build_window(app, d);
        }
    }
    // Displays that went away: hide their overlays.
    for i in now.len()..before.len() {
        if let Some(w) = app.get_webview_window(&label(i)) {
            unsafe {
                ShowWindow(hwnd_of(&w), 0); // SW_HIDE
            }
        }
    }
}

/// Cover display `d` exactly. Moving a window onto a display with a
/// different scale makes Windows rescale it (WM_DPICHANGED), so the move and
/// the final size are two steps.
unsafe fn place_on(hwnd: isize, d: &Display) {
    if hwnd == 0 {
        return;
    }
    SetWindowPos(hwnd, HWND_TOPMOST, d.x, d.y, 0, 0, SWP_NOACTIVATE | SWP_NOSIZE | SWP_FRAMECHANGED);
    SetWindowPos(hwnd, HWND_TOPMOST, d.x, d.y, d.w, overlay_height(d), SWP_NOACTIVATE);
}

/// A topmost window exactly the size of a monitor makes Windows decide a
/// full-screen app is running: an auto-hidden taskbar then won't slide up and
/// notifications go quiet. The overlay stops one pixel short of the bottom so
/// it never counts as full-screen.
const OVERLAY_INSET_BOTTOM: i32 = 1;

fn overlay_height(d: &Display) -> i32 {
    (d.h - OVERLAY_INSET_BOTTOM).max(1)
}

/// Keep every overlay exactly on its display (a DPI change or a display
/// rearrangement can move or rescale it behind our back).
fn keep_overlays_placed(app: &AppHandle) {
    #[repr(C)]
    struct Rect {
        l: i32,
        t: i32,
        r: i32,
        b: i32,
    }
    #[link(name = "user32")]
    extern "system" {
        fn GetWindowRect(hwnd: isize, rect: *mut Rect) -> i32;
    }
    for d in displays() {
        if let Some(w) = app.get_webview_window(&label(d.index)) {
            let hwnd = hwnd_of(&w);
            let mut r = Rect { l: 0, t: 0, r: 0, b: 0 };
            unsafe {
                if hwnd != 0 && GetWindowRect(hwnd, &mut r) != 0 && (r.l != d.x || r.t != d.y || r.r - r.l != d.w || r.b - r.t != overlay_height(&d)) {
                    place_on(hwnd, &d);
                }
            }
        }
    }
}

fn hwnd_of(w: &tauri::WebviewWindow) -> isize {
    w.hwnd().map(|h| h.0 as isize).unwrap_or(0)
}

fn build_window(app: &AppHandle, d: &Display) {
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|t| t.as_secs())
        .unwrap_or(0);
    let url = format!(
        "{}/companion.html?i={}&x={}&y={}&w={}&h={}&s={}&p={}&_={}",
        crate::backend_url(), d.index, d.x, d.y, d.w, d.h, d.scale, if d.primary { 1 } else { 0 }, nonce
    );
    let Ok(parsed) = url.parse() else { return };
    let built = WebviewWindowBuilder::new(app, label(d.index), WebviewUrl::External(parsed))
        .on_navigation(crate::nav_guard::handler(label(d.index)))
        .initialization_script(&crate::token_script())
        .title("Oculiz Companion")
        .decorations(false)
        .transparent(true)
        .background_color(tauri::webview::Color(0, 0, 0, 0))
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .resizable(false)
        .focused(false)
        .focusable(false)
        .visible(false)
        .inner_size(400.0, 300.0)
        .build();
    let w = match built {
        Ok(w) => w,
        Err(e) => {
            log_line(&format!("companion: window {} failed: {e}", d.index));
            return;
        }
    };
    let hwnd = hwnd_of(&w);
    if hwnd != 0 {
        unsafe {
            overlay_ex_style(hwnd, true, false);
            place_on(hwnd, d);
            // Visible in the user's own screenshots and recordings. Only while
            // Oculiz takes its *own* screenshot is it hidden from capture (see
            // set_capture_hidden), so the AI sees the screen, not Oculiz's drawings.
            ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        }
        // The frame hook has to be installed by the thread that owns the window.
        let _ = app.run_on_main_thread(move || hook_frame(hwnd));
    }
    log_line(&format!("companion: window {} on display {}x{} at ({},{}) scale {}", d.index, d.w, d.h, d.x, d.y, d.scale));
}

/// Builds the overlays and starts the hooks. Call once, after the backend is up.
pub fn start(app: &AppHandle, binding: &str) {
    let _ = APP.set(app.clone());
    if std::env::var("OCULIZ_COMPANION_TEST").map(|v| v == "1").unwrap_or(false) {
        TEST_MODE.store(true, Ordering::Relaxed);
        log_line("companion: TEST MODE (injected keys accepted, overlays capturable)");
    }
    let chord = parse_chord(binding).unwrap_or_default();
    set_talk_chord(chord);
    let _ = KEYS.set(Mutex::new(KeyState::default()));
    let _ = REGIONS.set(Mutex::new(HashMap::new()));
    let ds = read_displays(app);
    let _ = DISPLAYS.set(Mutex::new(ds.clone()));
    for d in &ds {
        build_window(app, d);
    }
    let (tx, rx) = mpsc::channel();
    let _ = EVENTS.set(Mutex::new(tx));
    run_worker(app.clone(), rx);
    run_hook_thread();
    run_cursor_tracker(app.clone());
    log_line(&format!("companion: started on {} display(s), talk key {:?}", ds.len(), chord));
}

// ---------------------------------------------------------------------------- commands
fn window_index(window: &tauri::WebviewWindow) -> Option<usize> {
    window.label().strip_prefix("companion-").and_then(|s| s.parse().ok())
}

/// The page's clickable controls, in CSS px of that window -> physical.
pub fn set_regions(window: &tauri::WebviewWindow, rects: Vec<[f64; 4]>) {
    let Some(index) = window_index(window) else { return };
    let Some(d) = displays().into_iter().find(|d| d.index == index) else { return };
    let phys: Vec<[f64; 4]> = rects
        .into_iter()
        .map(|[x, y, w, h]| [d.x as f64 + x * d.scale, d.y as f64 + y * d.scale, w * d.scale, h * d.scale])
        .collect();
    if let Some(lock) = REGIONS.get() {
        if let Ok(mut r) = lock.lock() {
            r.insert(index, phys);
        }
    }
}

pub fn set_teaching(on: bool) {
    let was = TEACHING.swap(on, Ordering::Relaxed);
    if was != on {
        log_line(&format!("companion: teaching {}", if on { "on" } else { "off" }));
        let tid = HOOK_TID.load(Ordering::Relaxed);
        if tid != 0 {
            unsafe {
                PostThreadMessageW(tid, WM_APP_MOUSE_HOOK, 0, 0);
            }
        }
    }
}

pub fn set_busy(busy: bool) {
    let was = BUSY.swap(busy, Ordering::Relaxed);
    if was != busy {
        let tid = HOOK_TID.load(Ordering::Relaxed);
        if tid != 0 {
            unsafe {
                PostThreadMessageW(tid, WM_APP_MOUSE_HOOK, 0, 0);
            }
        }
    }
}

/// Switch the whole companion on or off (it's off until setup is finished).
pub fn set_active(active: bool) {
    let was = ACTIVE.swap(active, Ordering::Relaxed);
    if was != active {
        log_line(&format!("companion: {}", if active { "active" } else { "inactive (not set up or switched off)" }));
        if !active {
            set_busy(false);
        }
    }
}

const WDA_NONE: u32 = 0;
/// When the hide was asked for, so a hide that's never undone (a page
/// reload mid-turn) still clears itself.
static CAPTURE_HIDDEN_AT: OnceLock<Mutex<Option<Instant>>> = OnceLock::new();

/// Hide every overlay from screen capture while Oculiz takes its own
/// screenshot, and show them again right after. Outside that moment the
/// overlays appear in the user's screenshots like any other window.
pub fn set_capture_hidden(hidden: bool) {
    if TEST_MODE.load(Ordering::Relaxed) {
        return;
    }
    let Some(app) = APP.get() else { return };
    let slot = CAPTURE_HIDDEN_AT.get_or_init(|| Mutex::new(None));
    if let Ok(mut s) = slot.lock() {
        *s = if hidden { Some(Instant::now()) } else { None };
    }
    let affinity = if hidden { WDA_EXCLUDEFROMCAPTURE } else { WDA_NONE };
    for d in displays() {
        if let Some(w) = app.get_webview_window(&label(d.index)) {
            unsafe {
                SetWindowDisplayAffinity(hwnd_of(&w), affinity);
            }
        }
    }
    if hidden {
        // Safety net: never leave the overlays invisible to capture for long.
        std::thread::spawn(|| {
            std::thread::sleep(Duration::from_secs(12));
            let stale = CAPTURE_HIDDEN_AT
                .get()
                .and_then(|s| s.lock().ok().map(|t| t.map(|t| t.elapsed() >= Duration::from_secs(12)).unwrap_or(false)))
                .unwrap_or(false);
            if stale {
                set_capture_hidden(false);
            }
        });
    }
}

/// The type box needs real keyboard focus: let this overlay activate, take
/// focus, and remember who had it so it goes back afterwards.
pub fn set_focus(window: &tauri::WebviewWindow, focus: bool) {
    let hwnd = hwnd_of(window);
    if hwnd == 0 {
        return;
    }
    unsafe {
        if focus {
            let fg = GetForegroundWindow();
            if fg != hwnd {
                PREV_FOREGROUND.store(fg, Ordering::Relaxed);
            }
            TYPING.store(hwnd, Ordering::Relaxed);
            overlay_ex_style(hwnd, false, true);
            // Windows refuses SetForegroundWindow to a process that didn't
            // get the last input (a keyboard hook doesn't count). Joining the
            // active window's input queue for the moment of the switch is
            // the standard, reliable way around that. (Sync commands run on
            // the UI thread, which owns this window.)
            let me = GetCurrentThreadId();
            let fg_thread = if fg != 0 { GetWindowThreadProcessId(fg, std::ptr::null_mut()) } else { 0 };
            let attached = fg_thread != 0 && fg_thread != me && AttachThreadInput(me, fg_thread, 1) != 0;
            SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
            BringWindowToTop(hwnd);
            SetForegroundWindow(hwnd);
            SetFocus(hwnd);
            if attached {
                AttachThreadInput(me, fg_thread, 0);
            }
            // Keyboard focus into the page itself (WebView2 controller).
            let _ = window.set_focus();
            // In case the hook wasn't in yet: never let focusing bring a frame back.
            hook_frame(hwnd);
            borderless(hwnd);
        } else {
            TYPING.store(0, Ordering::Relaxed);
            overlay_ex_style(hwnd, true, false);
            let prev = PREV_FOREGROUND.swap(0, Ordering::Relaxed);
            if prev != 0 && prev != hwnd {
                SetForegroundWindow(prev);
            }
        }
    }
}

fn clipboard_text() -> Option<String> {
    unsafe {
        if IsClipboardFormatAvailable(CF_UNICODETEXT) == 0 {
            return None;
        }
        let h = GetClipboardData(CF_UNICODETEXT);
        if h == 0 {
            return None;
        }
        let p = GlobalLock(h);
        if p.is_null() {
            return None;
        }
        let mut len = 0usize;
        while *p.add(len) != 0 && len < 10_000_000 {
            len += 1;
        }
        let s = String::from_utf16_lossy(std::slice::from_raw_parts(p, len));
        GlobalUnlock(h);
        Some(s)
    }
}

fn set_clipboard_text(text: &str) -> bool {
    let wide: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
    unsafe {
        let h = GlobalAlloc(0x0002, wide.len() * 2); // GMEM_MOVEABLE
        if h == 0 {
            return false;
        }
        let p = GlobalLock(h);
        if p.is_null() {
            return false;
        }
        std::ptr::copy_nonoverlapping(wide.as_ptr(), p, wide.len());
        GlobalUnlock(h);
        EmptyClipboard();
        SetClipboardData(CF_UNICODETEXT, h) != 0
    }
}

fn with_clipboard<T>(f: impl FnOnce() -> T) -> Option<T> {
    for _ in 0..20 {
        unsafe {
            if OpenClipboard(0) != 0 {
                let r = f();
                CloseClipboard();
                return Some(r);
            }
        }
        std::thread::sleep(Duration::from_millis(25));
    }
    None
}

/// Types `text` into whatever app has focus: clipboard + Ctrl+V, then puts
/// the user's previous clipboard text back.
/// 23 Dec: text typed as real key presses (KEYEVENTF_UNICODE), the way Claude's computer use types (xdotool type) and
/// Freefall does. Never through the clipboard: a screenshot waiting there to be pasted into a chat stays (paste()
/// puts back only text). One line only: a line break could submit a form or send a message, so text with one is
/// refused here and the caller pastes it instead. Tagged OCULIZ_INJECTED, in short batches the app keeps up with.
pub fn type_keys(text: &str) -> bool {
    const KEYEVENTF_UNICODE: u32 = 0x4;
    if text.is_empty() || text.contains('\n') || text.contains('\r') {
        return false;
    }
    let mut batch: Vec<Input> = Vec::with_capacity(64);
    let send = |b: &mut Vec<Input>| {
        if !b.is_empty() {
            unsafe {
                SendInput(b.len() as u32, b.as_ptr(), std::mem::size_of::<Input>() as i32);
            }
            b.clear();
            std::thread::sleep(Duration::from_millis(6));
        }
    };
    for ch in text.chars() {
        let ch = if ch == '\t' { ' ' } else { ch };
        let mut buf = [0u16; 2];
        for unit in ch.encode_utf16(&mut buf).iter() {
            for up in [false, true] {
                batch.push(Input {
                    kind: INPUT_KEYBOARD,
                    ki: KeybdInput { vk: 0, scan: *unit, flags: KEYEVENTF_UNICODE | if up { KEYEVENTF_KEYUP } else { 0 },
                                     time: 0, extra_info: OCULIZ_INJECTED },
                    _pad: [0; 8],
                });
            }
        }
        if batch.len() >= 48 {
            send(&mut batch);
        }
    }
    send(&mut batch);
    true
}

pub fn paste(text: String) -> Result<(), String> {
    let previous = with_clipboard(clipboard_text).flatten();
    if with_clipboard(|| set_clipboard_text(&text)) != Some(true) {
        return Err("couldn't use the clipboard".into());
    }
    std::thread::sleep(Duration::from_millis(30));
    let ctrl_held = unsafe { GetAsyncKeyState(VK_CONTROL as i32) } < 0;
    if !ctrl_held {
        inject_key(VK_CONTROL as u16, false);
    }
    inject_key(VK_V, false);
    inject_key(VK_V, true);
    if !ctrl_held {
        inject_key(VK_CONTROL as u16, true);
    }
    if let Some(prev) = previous {
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(900));
            let _ = with_clipboard(|| set_clipboard_text(&prev));
        });
    }
    Ok(())
}

pub fn ready(window: &tauri::WebviewWindow) {
    log_line(&format!("companion: {} ready", window.label()));
}
