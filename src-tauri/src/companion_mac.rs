//! The on-screen companion on macOS: the same public API as companion.rs
//! (Windows), built on macOS's own pieces.
//!
//!   * Keys and clicks: a Quartz event tap (needs Accessibility permission,
//!     which macOS asks for the first time). Hold the talk key to talk, tap
//!     it for the quick panel, double-tap Control for the type box, hold
//!     Control+Command to dictate, Esc stops Oculiz while it's on screen.
//!     The talk key and that Esc are swallowed, everything else passes.
//!   * One transparent, always-on-top overlay per display, on every Space,
//!     click-through except over the page's own controls (the cursor tracker
//!     flips that as the pointer moves, like on Windows).
//!   * Coordinates are macOS points in the global, top-left-origin space
//!     (the same space CGEvent, CGWindowList and Accessibility use), so the
//!     overlay pages get scale 1 and the backend works in points too.

#![allow(non_upper_case_globals, non_snake_case, dead_code)]

use std::collections::HashMap;
use std::ffi::{c_char, c_void};
use std::sync::atomic::{AtomicBool, AtomicI32, AtomicPtr, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde_json::json;
use tauri::{AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, WebviewUrl, WebviewWindowBuilder};

use crate::log_line;

// ---------------------------------------------------------------------------- CoreGraphics / CoreFoundation FFI
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
struct CGPoint {
    x: f64,
    y: f64,
}
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
struct CGSize {
    width: f64,
    height: f64,
}
#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
struct CGRect {
    origin: CGPoint,
    size: CGSize,
}

type CGEventRef = *mut c_void;
type CFMachPortRef = *mut c_void;
type CFTypeRef = *const c_void;
type TapCallback = extern "C" fn(proxy: *mut c_void, etype: u32, event: CGEventRef, user: *mut c_void) -> CGEventRef;

#[repr(C)]
struct CFDictionaryKeyCallBacks {
    version: isize,
    retain: *const c_void,
    release: *const c_void,
    copy_description: *const c_void,
    equal: *const c_void,
    hash: *const c_void,
}
#[repr(C)]
struct CFDictionaryValueCallBacks {
    version: isize,
    retain: *const c_void,
    release: *const c_void,
    copy_description: *const c_void,
    equal: *const c_void,
}

#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGEventTapCreate(tap: u32, place: u32, options: u32, mask: u64, callback: TapCallback, user: *mut c_void) -> CFMachPortRef;
    fn CGEventTapEnable(tap: CFMachPortRef, enable: bool);
    fn CGEventGetIntegerValueField(event: CGEventRef, field: u32) -> i64;
    fn CGEventSetIntegerValueField(event: CGEventRef, field: u32, value: i64);
    fn CGEventGetFlags(event: CGEventRef) -> u64;
    fn CGEventSetFlags(event: CGEventRef, flags: u64);
    fn CGEventGetLocation(event: CGEventRef) -> CGPoint;
    fn CGEventSetType(event: CGEventRef, t: u32);
    fn CGEventCreate(source: *const c_void) -> CGEventRef;
    fn CGEventCreateMouseEvent(source: *const c_void, t: u32, p: CGPoint, button: u32) -> CGEventRef;
    fn CGEventCreateKeyboardEvent(source: *const c_void, key: u16, down: bool) -> CGEventRef;
    fn CGEventPost(tap: u32, event: CGEventRef);
    fn CGEventPostToPid(pid: i32, event: CGEventRef);
    fn CGEventKeyboardSetUnicodeString(event: CGEventRef, length: usize, string: *const u16);
    fn CGEventSourceCreate(state_id: i32) -> *const c_void;
    fn CGEventCreateScrollWheelEvent(source: *const c_void, units: u32, wheel_count: u32, wheel1: i32, ...) -> CGEventRef;
    fn CGGetActiveDisplayList(max: u32, ids: *mut u32, count: *mut u32) -> i32;
    fn CGDisplayBounds(id: u32) -> CGRect;
    fn CGMainDisplayID() -> u32;
    fn CGPreflightScreenCaptureAccess() -> bool;
    fn CGRequestScreenCaptureAccess() -> bool;
}

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFMachPortCreateRunLoopSource(alloc: *const c_void, port: CFMachPortRef, order: isize) -> *mut c_void;
    fn CFRunLoopGetCurrent() -> *mut c_void;
    fn CFRunLoopAddSource(rl: *mut c_void, src: *mut c_void, mode: CFTypeRef);
    fn CFRunLoopRun();
    fn CFRelease(cf: CFTypeRef);
    fn CFDictionaryCreate(
        alloc: *const c_void, keys: *const CFTypeRef, values: *const CFTypeRef, n: isize,
        key_cb: *const CFDictionaryKeyCallBacks, value_cb: *const CFDictionaryValueCallBacks,
    ) -> CFTypeRef;
    static kCFRunLoopCommonModes: CFTypeRef;
    static kCFBooleanTrue: CFTypeRef;
    static kCFTypeDictionaryKeyCallBacks: CFDictionaryKeyCallBacks;
    static kCFTypeDictionaryValueCallBacks: CFDictionaryValueCallBacks;
}

#[link(name = "ApplicationServices", kind = "framework")]
extern "C" {
    fn AXIsProcessTrusted() -> bool;
    fn AXIsProcessTrustedWithOptions(options: CFTypeRef) -> bool;
    static kAXTrustedCheckOptionPrompt: CFTypeRef;
}

// Objective-C runtime, for handing focus back to the app the user was in.
#[link(name = "objc")]
extern "C" {
    fn objc_getClass(name: *const c_char) -> *mut c_void;
    fn sel_registerName(name: *const c_char) -> *mut c_void;
    fn objc_msgSend();
}
#[link(name = "AppKit", kind = "framework")]
extern "C" {}

// Event types and fields.
const kCGEventLeftMouseDown: u32 = 1;
const kCGEventLeftMouseUp: u32 = 2;
const kCGEventRightMouseDown: u32 = 3;
const kCGEventKeyDown: u32 = 10;
const kCGEventKeyUp: u32 = 11;
const kCGEventFlagsChanged: u32 = 12;
const kCGEventScrollWheel: u32 = 22;
const kCGEventOtherMouseDown: u32 = 25;
const kCGEventTapDisabledByTimeout: u32 = 0xFFFF_FFFE;
const kCGEventTapDisabledByUserInput: u32 = 0xFFFF_FFFF;
const kCGEventNull: u32 = 0;
const kCGKeyboardEventAutorepeat: u32 = 8;
const kCGKeyboardEventKeycode: u32 = 9;
const kCGMouseEventButtonNumber: u32 = 3;
const kCGEventSourceUserData: u32 = 42;
const kCGSessionEventTap: u32 = 1;
const kCGHIDEventTap: u32 = 0;

const FLAG_SHIFT: u64 = 0x0002_0000;
const FLAG_CONTROL: u64 = 0x0004_0000;
const FLAG_OPTION: u64 = 0x0008_0000;
const FLAG_COMMAND: u64 = 0x0010_0000;

const KC_ESCAPE: u32 = 53;
const KC_V: u16 = 9;

/// Marks events Oculiz posts itself (clicks, Cmd+V), so the tap ignores them.
const OCULIZ_INJECTED: i64 = 0x0C17_1200;

// Same timings as Windows.
const HOLD_MS: u64 = 230;
const TAP_MAX_MS: u64 = 280;
const DOUBLE_TAP_GAP_MS: u64 = 380;

// ---------------------------------------------------------------------------- shared state
static APP: OnceLock<AppHandle> = OnceLock::new();
static EVENTS: OnceLock<Mutex<Sender<HookEvent>>> = OnceLock::new();
static BUSY: AtomicBool = AtomicBool::new(false);
static TEACHING: AtomicBool = AtomicBool::new(false);
static ACTIVE: AtomicBool = AtomicBool::new(false);
static PERMISSION_ASKED: AtomicBool = AtomicBool::new(false);
static TAP: AtomicPtr<c_void> = AtomicPtr::new(std::ptr::null_mut());
static PREV_PID: AtomicI32 = AtomicI32::new(0);
static TALK_KEY: OnceLock<Mutex<Chord>> = OnceLock::new();
static KEYS: OnceLock<Mutex<KeyState>> = OnceLock::new();
static DISPLAYS: OnceLock<Mutex<Vec<Display>>> = OnceLock::new();
static REGIONS: OnceLock<Mutex<HashMap<usize, Vec<[f64; 4]>>>> = OnceLock::new();

fn want_mouse() -> bool {
    BUSY.load(Ordering::Relaxed) || TEACHING.load(Ordering::Relaxed)
}

/// The talk key. `key` is a macOS virtual key code; `win` means Command.
#[derive(Clone, Copy, Debug)]
pub struct Chord {
    pub key: u32,
    pub ctrl: bool,
    pub shift: bool,
    pub alt: bool,
    pub win: bool,
}

impl Default for Chord {
    fn default() -> Self {
        Chord { key: 31, ctrl: true, shift: false, alt: false, win: false } // Control+O
    }
}

#[derive(Clone, Copy, Debug)]
struct Display {
    index: usize,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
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
    cmd: bool,
    talk_down: bool,
    cmd_dict: bool,
    dictating: bool,
    ctrl_down_at: Option<Instant>,
    other_since_ctrl: bool,
    last_tap_up: Option<Instant>,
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

#[derive(Clone, Copy, Debug, Default)]
struct Point {
    x: i32,
    y: i32,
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
    unsafe {
        let e = CGEventCreate(std::ptr::null());
        if e.is_null() {
            return Point::default();
        }
        let p = CGEventGetLocation(e);
        CFRelease(e as CFTypeRef);
        Point { x: p.x.round() as i32, y: p.y.round() as i32 }
    }
}

// ---------------------------------------------------------------------------- the talk key
/// "Ctrl+KeyO", "Ctrl+Shift+Space", "Meta+F5"... (Meta = Command on a Mac).
pub fn parse_chord(binding: &str) -> Result<Chord, String> {
    let mut chord = Chord { key: u32::MAX, ctrl: false, shift: false, alt: false, win: false };
    for part in binding.split('+').map(str::trim) {
        match part {
            "Ctrl" => chord.ctrl = true,
            "Shift" => chord.shift = true,
            "Alt" => chord.alt = true,
            "Meta" => chord.win = true,
            "" => {}
            code => chord.key = keycode_from_code(code)?,
        }
    }
    if chord.key == u32::MAX {
        return Err("no key in binding".into());
    }
    if !(chord.ctrl || chord.alt || chord.win) {
        return Err("the talk key needs Control, Option or Command with it".into());
    }
    Ok(chord)
}

fn keycode_from_code(code: &str) -> Result<u32, String> {
    const LETTERS: [(char, u32); 26] = [
        ('A', 0), ('B', 11), ('C', 8), ('D', 2), ('E', 14), ('F', 3), ('G', 5), ('H', 4), ('I', 34), ('J', 38),
        ('K', 40), ('L', 37), ('M', 46), ('N', 45), ('O', 31), ('P', 35), ('Q', 12), ('R', 15), ('S', 1),
        ('T', 17), ('U', 32), ('V', 9), ('W', 13), ('X', 7), ('Y', 16), ('Z', 6),
    ];
    const DIGITS: [u32; 10] = [29, 18, 19, 20, 21, 23, 22, 26, 28, 25];
    const FKEYS: [u32; 12] = [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111];
    if let Some(l) = code.strip_prefix("Key") {
        if let Some(c) = l.chars().next().filter(|_| l.len() == 1) {
            if let Some((_, k)) = LETTERS.iter().find(|(ch, _)| *ch == c.to_ascii_uppercase()) {
                return Ok(*k);
            }
        }
    }
    if let Some(d) = code.strip_prefix("Digit") {
        if let Some(n) = d.parse::<usize>().ok().filter(|n| *n < 10 && d.len() == 1) {
            return Ok(DIGITS[n]);
        }
    }
    if let Some(f) = code.strip_prefix('F') {
        if let Ok(n) = f.parse::<usize>() {
            if (1..=12).contains(&n) {
                return Ok(FKEYS[n - 1]);
            }
        }
    }
    match code {
        "Space" => Ok(49),
        "Tab" => Ok(48),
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
    TALK_KEY.get().and_then(|c| c.lock().ok().map(|c| *c)).unwrap_or_default()
}

// ---------------------------------------------------------------------------- the event tap
/// Returns true to swallow the event.
fn on_event(etype: u32, event: CGEventRef) -> bool {
    if !ACTIVE.load(Ordering::Relaxed) {
        return false; // companion off: every key and click belongs to the user's apps
    }
    unsafe {
        if CGEventGetIntegerValueField(event, kCGEventSourceUserData) == OCULIZ_INJECTED {
            return false; // our own click or Cmd+V
        }
    }
    if crate::shell_socket::watching() {
        // T2: what the user did, for the backend's watch(): never which key.
        let flags = unsafe { CGEventGetFlags(event) };
        let (ctrl, shift, alt, cmd) =
            (flags & FLAG_CONTROL != 0, flags & FLAG_SHIFT != 0, flags & FLAG_OPTION != 0, flags & FLAG_COMMAND != 0);
        match etype {
            kCGEventLeftMouseDown | kCGEventRightMouseDown | kCGEventOtherMouseDown => {
                let p = unsafe { CGEventGetLocation(event) };
                let b = match etype {
                    kCGEventLeftMouseDown => 0,
                    kCGEventRightMouseDown => 2,
                    _ => 1,
                };
                crate::shell_socket::publish(crate::shell_socket::click_event(
                    p.x.round() as i32, p.y.round() as i32, b, ctrl, shift, alt, cmd));
            }
            kCGEventKeyDown => {
                if unsafe { CGEventGetIntegerValueField(event, kCGKeyboardEventAutorepeat) } == 0 {
                    crate::shell_socket::publish(crate::shell_socket::key_event(ctrl, shift, alt, cmd));
                }
            }
            _ => {}
        }
    }
    match etype {
        kCGEventLeftMouseDown | kCGEventRightMouseDown | kCGEventOtherMouseDown => {
            if want_mouse() {
                let p = unsafe { CGEventGetLocation(event) };
                let b = match etype {
                    kCGEventLeftMouseDown => 0,
                    kCGEventRightMouseDown => 2,
                    _ => 1,
                };
                send(HookEvent::MouseDown(p.x.round() as i32, p.y.round() as i32, b));
            }
            false
        }
        kCGEventScrollWheel => {
            if BUSY.load(Ordering::Relaxed) {
                let p = unsafe { CGEventGetLocation(event) };
                send(HookEvent::Wheel(p.x.round() as i32, p.y.round() as i32));
            }
            false
        }
        kCGEventFlagsChanged => {
            on_flags(unsafe { CGEventGetFlags(event) });
            false
        }
        kCGEventKeyDown | kCGEventKeyUp => {
            let code = unsafe { CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode) } as u32;
            let repeat = unsafe { CGEventGetIntegerValueField(event, kCGKeyboardEventAutorepeat) } != 0;
            let flags = unsafe { CGEventGetFlags(event) };
            on_key(code, etype == kCGEventKeyDown, repeat, flags)
        }
        _ => false,
    }
}

fn on_flags(flags: u64) {
    let Some(lock) = KEYS.get() else { return };
    let Ok(mut k) = lock.lock() else { return };
    let now = Instant::now();
    let (ctrl, shift, alt, cmd) =
        (flags & FLAG_CONTROL != 0, flags & FLAG_SHIFT != 0, flags & FLAG_OPTION != 0, flags & FLAG_COMMAND != 0);
    let chord = talk_chord();

    if shift && !k.shift || alt && !k.alt {
        k.other_since_ctrl = true;
    }
    k.shift = shift;
    k.alt = alt;

    // Control pressed / released: double-tap Control opens the type box.
    if ctrl && !k.ctrl {
        k.ctrl = true;
        k.ctrl_down_at = Some(now);
        k.other_since_ctrl = cmd || shift || alt;
    } else if !ctrl && k.ctrl {
        k.ctrl = false;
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
        if k.cmd_dict {
            k.cmd_dict = false;
            send(if k.dictating { HookEvent::DictUp } else { HookEvent::DictCancel });
            k.dictating = false;
        }
        if k.talk_down && chord.ctrl {
            k.talk_down = false;
            send(HookEvent::TalkUp);
        }
    }

    // Command pressed while Control is held (nothing else): dictation.
    if cmd && !k.cmd {
        k.other_since_ctrl = true;
        if ctrl && !shift && !alt && !k.talk_down {
            k.cmd_dict = true;
            send(HookEvent::DictDown);
        }
    } else if !cmd && k.cmd && k.cmd_dict {
        k.cmd_dict = false;
        send(if k.dictating { HookEvent::DictUp } else { HookEvent::DictCancel });
        k.dictating = false;
    }
    k.cmd = cmd;
}

fn on_key(code: u32, down: bool, repeat: bool, flags: u64) -> bool {
    let Some(lock) = KEYS.get() else { return false };
    let Ok(mut k) = lock.lock() else { return false };
    let chord = talk_chord();

    if down {
        k.other_since_ctrl = true;
        k.last_tap_up = None;
        if k.cmd_dict {
            // Control+Command+<key> is a real shortcut (lock screen, emoji...): not dictation.
            k.cmd_dict = false;
            k.dictating = false;
            send(HookEvent::DictCancel);
            return false;
        }
    }

    if code == chord.key {
        let mods_match = (flags & FLAG_CONTROL != 0) == chord.ctrl
            && (flags & FLAG_SHIFT != 0) == chord.shift
            && (flags & FLAG_OPTION != 0) == chord.alt
            && (flags & FLAG_COMMAND != 0) == chord.win;
        if down {
            if k.talk_down || repeat {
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

    if code == KC_ESCAPE {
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

extern "C" fn tap_callback(_proxy: *mut c_void, etype: u32, event: CGEventRef, _user: *mut c_void) -> CGEventRef {
    if etype == kCGEventTapDisabledByTimeout || etype == kCGEventTapDisabledByUserInput {
        // macOS turns a slow tap off; turn it straight back on.
        let tap = TAP.load(Ordering::Relaxed);
        if !tap.is_null() {
            unsafe { CGEventTapEnable(tap, true) };
        }
        return event;
    }
    let started = std::time::Instant::now();
    let swallow = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| on_event(etype, event))).unwrap_or(false);
    // The hook sits in front of every key and click on the Mac: a slow handler slows all of them. Say so (rarely).
    let took = started.elapsed();
    if took > Duration::from_millis(40) {
        log_line(&format!("companion: slow key/mouse handler: {} ms (event type {})", took.as_millis(), etype));
    }
    if swallow {
        unsafe { CGEventSetType(event, kCGEventNull) };
    }
    event
}

fn ask_accessibility(prompt: bool) -> bool {
    unsafe {
        if !prompt {
            return AXIsProcessTrusted();
        }
        let keys = [kAXTrustedCheckOptionPrompt];
        let values = [kCFBooleanTrue];
        let dict = CFDictionaryCreate(
            std::ptr::null(), keys.as_ptr(), values.as_ptr(), 1,
            &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks,
        );
        let ok = AXIsProcessTrustedWithOptions(dict);
        if !dict.is_null() {
            CFRelease(dict);
        }
        ok
    }
}

/// The tap thread: creates the tap (retrying until Accessibility is granted)
/// and runs its run loop forever.
fn run_tap_thread() {
    // A safe start: OCULIZ_NO_TAP=1 leaves the key and mouse hook off (no talk key, no Esc, no takeover detection), so
    // the app can be opened and looked at if the hook ever misbehaves.
    if std::env::var_os("OCULIZ_NO_TAP").is_some() {
        log_line("companion: OCULIZ_NO_TAP is set: the key and mouse hook is off");
        return;
    }
    std::thread::Builder::new()
        .name("oculiz-event-tap".into())
        .spawn(|| unsafe {
            let mask: u64 = (1 << kCGEventKeyDown)
                | (1 << kCGEventKeyUp)
                | (1 << kCGEventFlagsChanged)
                | (1 << kCGEventLeftMouseDown)
                | (1 << kCGEventRightMouseDown)
                | (1 << kCGEventOtherMouseDown)
                | (1 << kCGEventScrollWheel);
            let mut logged = false;
            let mut failed_trusted = 0u32;
            let tap = loop {
                // Live, 20 Dec: the Mac hung while Accessibility was being granted. This loop used to call
                // CGEventTapCreate every 2 s without asking first; a key tap made without permission can itself raise
                // a macOS permission request, so they piled up while System Settings was open. Ask silently
                // (AXIsProcessTrusted never prompts) and make the tap only once it is granted.
                if ask_accessibility(false) {
                    let t = CGEventTapCreate(kCGSessionEventTap, 0, 0, mask, tap_callback, std::ptr::null_mut());
                    if !t.is_null() {
                        break t;
                    }
                    failed_trusted += 1;
                    if failed_trusted == 1 {
                        log_line("companion: Accessibility is on but the key tap could not be made yet; retrying");
                    }
                } else if !logged {
                    log_line("companion: waiting for Accessibility permission (System Settings → Privacy & Security → Accessibility → Oculiz)");
                    logged = true;
                }
                // 2 s while waiting for the grant; calmer if it is granted and the tap still fails.
                std::thread::sleep(Duration::from_secs(if failed_trusted > 3 { 10 } else { 2 }));
            };
            TAP.store(tap, Ordering::Relaxed);
            let src = CFMachPortCreateRunLoopSource(std::ptr::null(), tap, 0);
            CFRunLoopAddSource(CFRunLoopGetCurrent(), src, kCFRunLoopCommonModes);
            CGEventTapEnable(tap, true);
            log_line("companion: event tap installed");
            CFRunLoopRun();
        })
        .ok();
}

// ---------------------------------------------------------------------------- posting input
fn post_tagged(e: CGEventRef) {
    if e.is_null() {
        return;
    }
    unsafe {
        CGEventSetIntegerValueField(e, kCGEventSourceUserData, OCULIZ_INJECTED);
        CGEventPost(kCGHIDEventTap, e);
        CFRelease(e as CFTypeRef);
    }
}

/// "Do it for me": click the highlighted control (points).
/// Live, 22 Dec (Amazon): a card's or bubble's region under the point made the overlay catch Oculiz's own click, so the
/// link under it never got it. While Oculiz clicks, and a moment after, the overlay lets every click through.
static HUSH_UNTIL: Mutex<Option<Instant>> = Mutex::new(None);

fn overlay_hushed() -> bool {
    HUSH_UNTIL.lock().ok().and_then(|g| *g).map_or(false, |t| Instant::now() < t)
}

/// Before an injected click: the overlay turns click-through (the cursor tracker sees it within a tick or two).
fn hush_overlay() -> Hush {
    let hush = Hush { at: Instant::now(), through: OVERLAYS_CLICKABLE.load(Ordering::Relaxed) == 0, already: overlay_hushed() };
    if let Ok(mut g) = HUSH_UNTIL.lock() {
        *g = Some(Instant::now() + Duration::from_millis(700));
    }
    std::thread::sleep(Duration::from_millis(50));
    hush
}

/// How the overlay stood when it was asked to let clicks through, for the click's receipt: nothing here is waited for.
struct Hush {
    at: Instant,
    through: bool, // none of the overlays was set to catch clicks (what the cursor tracker last asked of them)
    already: bool, // still hushed from the pointer op before (the move there)
}
/// Overlays the cursor tracker has set to catch clicks.
static OVERLAYS_CLICKABLE: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

// ---------------------------------------------------------------------------- what became of a click
// A second tap, where macOS has already chosen the window each event goes to. It only listens (it can't change or hold
// back anything), only to mouse buttons, and keeps only the numbers below, in memory.
const kCGAnnotatedSessionEventTap: u32 = 2;
const kCGEventTargetUnixProcessID: u32 = 40;
const kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent: u32 = 92;
const RECEIPT_WAIT: Duration = Duration::from_millis(60);

#[derive(Clone, Copy, Default)]
struct Routed {
    down: Option<(i64, i64)>, // (process id, window number)
    up: Option<(i64, i64)>,
    own_click: Option<Instant>, // the user's last click on one of Oculiz's own windows
}
static ROUTED: Mutex<Routed> = Mutex::new(Routed { down: None, up: None, own_click: None });
static RECEIPT_TAP: AtomicPtr<c_void> = AtomicPtr::new(std::ptr::null_mut());

extern "C" fn receipt_callback(_proxy: *mut c_void, etype: u32, event: CGEventRef, _user: *mut c_void) -> CGEventRef {
    if etype == kCGEventTapDisabledByTimeout || etype == kCGEventTapDisabledByUserInput {
        let tap = RECEIPT_TAP.load(Ordering::Relaxed);
        if !tap.is_null() {
            unsafe { CGEventTapEnable(tap, true) };
        }
        return event;
    }
    let (ours, pid, win) = unsafe {
        (
            CGEventGetIntegerValueField(event, kCGEventSourceUserData) == OCULIZ_INJECTED,
            CGEventGetIntegerValueField(event, kCGEventTargetUnixProcessID),
            CGEventGetIntegerValueField(event, kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent),
        )
    };
    let down = matches!(etype, kCGEventLeftMouseDown | kCGEventRightMouseDown | kCGEventOtherMouseDown);
    if let Ok(mut r) = ROUTED.lock() {
        match (ours, down) {
            (true, true) => r.down = Some((pid, win)),
            (true, false) => r.up = Some((pid, win)),
            (false, true) if pid == std::process::id() as i64 => r.own_click = Some(Instant::now()),
            _ => {}
        }
    }
    event
}

/// Waits for the main tap (so Accessibility is granted and nothing here can raise a permission prompt), then listens.
fn run_receipt_tap() {
    let _ = std::thread::Builder::new().name("oculiz-click-receipt".into()).spawn(|| unsafe {
        while TAP.load(Ordering::Relaxed).is_null() {
            std::thread::sleep(Duration::from_secs(2));
        }
        let mask: u64 = (1 << kCGEventLeftMouseDown)
            | (1 << kCGEventLeftMouseUp)
            | (1 << kCGEventRightMouseDown)
            | (1 << kCGEventRightMouseUp)
            | (1 << kCGEventOtherMouseDown)
            | (1 << kCGEventOtherMouseUp);
        let tap = CGEventTapCreate(kCGAnnotatedSessionEventTap, 1, 1, mask, receipt_callback, std::ptr::null_mut());
        if tap.is_null() {
            log_line("companion: no click receipts (the tap could not be made)");
            return;
        }
        RECEIPT_TAP.store(tap, Ordering::Relaxed);
        let src = CFMachPortCreateRunLoopSource(std::ptr::null(), tap, 0);
        CFRunLoopAddSource(CFRunLoopGetCurrent(), src, kCFRunLoopCommonModes);
        CGEventTapEnable(tap, true);
        CFRunLoopRun();
    });
}

/// (one of Oculiz's own windows has the keyboard, every overlay lets clicks through), asked on the main thread; None
/// when it doesn't answer in time. A panel can have the keyboard while another app is still the one in front.
fn own_windows_now() -> Option<(bool, bool)> {
    let app = APP.get()?.clone();
    let (tx, rx) = mpsc::channel();
    let asked = app.clone();
    app.run_on_main_thread(move || {
        let is = |w: &tauri::WebviewWindow, what: &[u8]| -> bool {
            let Ok(ptr) = w.ns_window() else { return false };
            unsafe {
                let f: extern "C" fn(*mut c_void, *mut c_void) -> i8 = std::mem::transmute(objc_msgSend as *const ());
                f(ptr as *mut c_void, sel_registerName(what.as_ptr() as *const c_char)) != 0
            }
        };
        let keys = asked.webview_windows().values().any(|w| is(w, b"isKeyWindow\0"));
        let through = displays()
            .into_iter()
            .filter_map(|d| asked.get_webview_window(&label(d.index)))
            .all(|w| is(&w, b"ignoresMouseEvents\0"));
        let _ = tx.send((keys, through));
    })
    .ok()?;
    rx.recv_timeout(RECEIPT_WAIT).ok()
}

/// Taken just before a press; `finish` puts what became of it in the shell's reply. Numbers only.
struct Receipt {
    hush: Hush,
    hush_ms: u64, // from the hush to the press: the receipt's own question is part of it, and gives the overlay time
    own: Option<(bool, bool)>,
    front: i64,
    own_click_ms: Option<u64>,
}

impl Receipt {
    fn begin(hush: Hush) -> Self {
        let own = own_windows_now();
        let mut own_click_ms = None;
        if let Ok(mut r) = ROUTED.lock() {
            r.down = None;
            r.up = None;
            own_click_ms = r.own_click.map(|t| t.elapsed().as_millis() as u64);
        }
        Receipt { hush, hush_ms: 0, own, front: front_pid(), own_click_ms }
    }

    /// Right before the button goes down.
    fn pressing(&mut self) {
        self.hush_ms = self.hush.at.elapsed().as_millis() as u64;
    }

    fn finish(self, route: &str) {
        let end = Instant::now() + RECEIPT_WAIT;
        let mut got = Routed::default();
        while !RECEIPT_TAP.load(Ordering::Relaxed).is_null() {
            got = ROUTED.lock().map(|r| *r).unwrap_or_default();
            if (got.down.is_some() && got.up.is_some()) || Instant::now() >= end {
                break;
            }
            std::thread::sleep(Duration::from_millis(4));
        }
        let after = own_windows_now();
        crate::shell_socket::set_click_receipt(json!({
            "route": route,
            "own": std::process::id(),
            "down": got.down.map(|(p, w)| [p, w]),
            "up": got.up.map(|(p, w)| [p, w]),
            "keys_before": self.own.map(|o| o.0),
            "through": self.own.map(|o| o.1),
            "keys_after": after.map(|o| o.0),
            "front_before": self.front,
            "front_after": front_pid(),
            "own_click_ms": self.own_click_ms,
            "hush_ms": self.hush_ms,
            "through_before": self.hush.through,
            "hushed_already": self.hush.already,
        }));
    }
}

pub fn click_at(x: i32, y: i32) {
    let mut receipt = Receipt::begin(hush_overlay());
    let p = CGPoint { x: x as f64, y: y as f64 };
    unsafe {
        post_tagged(CGEventCreateMouseEvent(std::ptr::null(), 5, p, 0)); // move there first
        std::thread::sleep(Duration::from_millis(20));
        receipt.pressing();
        post_tagged(CGEventCreateMouseEvent(std::ptr::null(), kCGEventLeftMouseDown, p, 0));
        std::thread::sleep(Duration::from_millis(30));
        post_tagged(CGEventCreateMouseEvent(std::ptr::null(), kCGEventLeftMouseUp, p, 0));
    }
    receipt.finish("click");
}

const kCGEventRightMouseUp: u32 = 4;
const kCGEventMouseMoved: u32 = 5;
const kCGEventLeftMouseDragged: u32 = 6;
const kCGEventOtherMouseUp: u32 = 26;
const kCGMouseEventClickState: u32 = 1;
fn mod_flags(m: &crate::shell_socket::Mods) -> u64 {
    (if m.shift { FLAG_SHIFT } else { 0 })
        | (if m.ctrl { FLAG_CONTROL } else { 0 })
        | (if m.alt { FLAG_OPTION } else { 0 })
        | (if m.cmd { FLAG_COMMAND } else { 0 })
}

/// One mouse event at a point, with its click count and held modifiers, tagged and posted.
fn post_mouse(t: u32, p: CGPoint, button: u32, clicks: i64, flags: u64) {
    unsafe {
        let e = CGEventCreateMouseEvent(std::ptr::null(), t, p, button);
        if e.is_null() {
            return;
        }
        if clicks > 0 {
            CGEventSetIntegerValueField(e, kCGMouseEventClickState, clicks);
        }
        if flags != 0 {
            CGEventSetFlags(e, flags);
        }
        post_tagged(e);
    }
}

/// Freefall parity: the engine's pointer commands in Drive mode (points), tagged OCULIZ_INJECTED. main.rs has already
/// checked the request's pid is the app in front. Modifiers ride on each event's flags, so nothing stays held.
pub fn pointer(input: &crate::shell_socket::PointerInput) -> bool {
    use crate::shell_socket::{Button, PointerInput};
    let hush = hush_overlay();
    match input {
        PointerInput::Click { x, y, button, count, mods } => {
            let p = CGPoint { x: *x as f64, y: *y as f64 };
            let (down, up, b) = match button {
                Button::Left => (kCGEventLeftMouseDown, kCGEventLeftMouseUp, 0),
                Button::Right => (kCGEventRightMouseDown, kCGEventRightMouseUp, 1),
                Button::Middle => (kCGEventOtherMouseDown, kCGEventOtherMouseUp, 2),
            };
            let flags = mod_flags(mods);
            let mut receipt = Receipt::begin(hush);
            post_mouse(kCGEventMouseMoved, p, 0, 0, 0);
            std::thread::sleep(Duration::from_millis(20));
            receipt.pressing();
            for i in 1..=(*count as i64) {
                post_mouse(down, p, b, i, flags);
                std::thread::sleep(Duration::from_millis(30));
                post_mouse(up, p, b, i, flags);
                std::thread::sleep(Duration::from_millis(40));
            }
            receipt.finish("pointer");
            true
        }
        PointerInput::Drag { x, y, x2, y2, mods } => {
            let flags = mod_flags(mods);
            let p = CGPoint { x: *x as f64, y: *y as f64 };
            post_mouse(kCGEventMouseMoved, p, 0, 0, 0);
            std::thread::sleep(Duration::from_millis(30));
            post_mouse(kCGEventLeftMouseDown, p, 0, 1, flags);
            std::thread::sleep(Duration::from_millis(80));
            const STEPS: i32 = 16;
            for s in 1..=STEPS {
                let q = CGPoint { x: (x + (x2 - x) * s / STEPS) as f64, y: (y + (y2 - y) * s / STEPS) as f64 };
                post_mouse(kCGEventLeftMouseDragged, q, 0, 0, flags);
                std::thread::sleep(Duration::from_millis(15));
            }
            std::thread::sleep(Duration::from_millis(80));
            post_mouse(kCGEventLeftMouseUp, CGPoint { x: *x2 as f64, y: *y2 as f64 }, 0, 1, flags);
            true
        }
        PointerInput::Move { x, y } => {
            post_mouse(kCGEventMouseMoved, CGPoint { x: *x as f64, y: *y as f64 }, 0, 0, 0);
            true
        }
        PointerInput::Scroll { at, dx, dy } => {
            if let Some((x, y)) = at {
                post_mouse(kCGEventMouseMoved, CGPoint { x: *x as f64, y: *y as f64 }, 0, 0, 0);
                std::thread::sleep(Duration::from_millis(30));
            }
            // line units, three lines a notch; a positive wheel value scrolls up (and left, on the second wheel)
            unsafe {
                post_tagged(CGEventCreateScrollWheelEvent(std::ptr::null(), 1, 2, -dy * 3, -dx * 3));
            }
            true
        }
    }
}

/// Phase 5's keyboard way: one allowed key (shell_socket::KEYS), no modifiers.
pub fn press_key(key: &str) -> bool {
    let code: u16 = match key {
        "space" => 49,
        "return" => 36,
        "tab" => 48,
        _ => return false,
    };
    tap_key_to(front_pid() as i32, code, 0); // the app in front's own process, never a panel above it
    true
}

#[link(name = "Carbon", kind = "framework")]
extern "C" {
    fn IsSecureEventInputEnabled() -> bool;
}

/// PR B: a secure text field (a password box) has keyboard input locked to it: the browser driver sends nothing.
pub fn secure_input_active() -> bool {
    unsafe { IsSecureEventInputEnabled() }
}

/// A key to one app's process (CGEventPostToPid), from a private event source, its modifier flags always set (none when
/// it has none). Live, 22 Dec: Enter posted to the system-wide stream went to whatever had the keyboard (Oculiz's own
/// panel, Spotlight) and Amazon never searched; and a key with no flags set could carry a modifier still held from the
/// key before. Sent to the app's own process, a panel that takes the keyboard while the app stays in front never gets it.
fn tap_key_to(pid: i32, code: u16, flags: u64) {
    unsafe {
        let src = CGEventSourceCreate(-1); // kCGEventSourceStatePrivate: no modifier state shared with the keyboard
        for down in [true, false] {
            let e = CGEventCreateKeyboardEvent(src, code, down);
            if e.is_null() {
                continue;
            }
            CGEventSetFlags(e, flags);
            CGEventSetIntegerValueField(e, kCGEventSourceUserData, OCULIZ_INJECTED);
            if pid > 0 {
                CGEventPostToPid(pid, e);
            } else {
                CGEventPost(kCGHIDEventTap, e);
            }
            CFRelease(e as CFTypeRef);
            if down {
                std::thread::sleep(Duration::from_millis(20));
            }
        }
        if !src.is_null() {
            CFRelease(src as CFTypeRef);
        }
    }
}

/// The most UTF-16 units one keyboard event carries (macOS drops the rest).
const UNICODE_UNITS: usize = 20;

/// Joins the character before it: a combining accent, a variation selector, an emoji's skin tone, a joiner.
fn joins(ch: char) -> bool {
    matches!(ch as u32, 0x300..=0x36F | 0x1AB0..=0x1AFF | 0x1DC0..=0x1DFF | 0x20D0..=0x20FF | 0x200D
        | 0xFE00..=0xFE0F | 0x1F3FB..=0x1F3FF)
}

/// `text` as the unit runs type_keys sends: one character as a person sees it in each (web pages drop most of a longer
/// run: live, 23 Dec, Amazon's search box stayed empty), a tab as a space (a tab would leave the field). None for empty
/// text or text with a line break: that could submit a form or send a message, so the caller pastes it instead.
fn key_chunks(text: &str) -> Option<Vec<Vec<u16>>> {
    if text.is_empty() || text.contains('\n') || text.contains('\r') {
        return None;
    }
    let mut out: Vec<Vec<u16>> = Vec::new();
    let mut joined = false; // the last character was a joiner: the next one belongs to it
    for ch in text.chars() {
        let ch = if ch == '\t' { ' ' } else { ch };
        let mut buf = [0u16; 2];
        let units = ch.encode_utf16(&mut buf);
        match out.last_mut() {
            Some(c) if (joined || joins(ch)) && c.len() + units.len() <= UNICODE_UNITS => c.extend_from_slice(units),
            _ => out.push(units.to_vec()),
        }
        joined = ch == '\u{200D}';
    }
    Some(out)
}

/// Text typed as real key events that carry the characters themselves, as the Windows shell's type_keys does. Never
/// through the clipboard: a screenshot waiting there to be pasted into a chat stays (paste() puts back only text). To
/// `pid`, the task's app (the app in front when none is given: that can be stale, or Oculiz itself), no modifiers,
/// tagged OCULIZ_INJECTED, a few ms apart so the app keeps up. False, with nothing sent, when the text can't go this way.
pub fn type_keys(text: &str, pid: i64) -> bool {
    let Some(chunks) = key_chunks(text) else { return false };
    if pid == std::process::id() as i64 {
        return false; // never into Oculiz itself
    }
    let pid = if pid > 0 { pid as i32 } else { frontmost_pid() };
    unsafe {
        let src = CGEventSourceCreate(-1); // private: no modifier state shared with the keyboard
        // every event is made before any is sent: a failure part way must not leave half the text (the caller would
        // then paste the whole of it after that half)
        let mut events: Vec<CGEventRef> = Vec::with_capacity(chunks.len() * 2);
        let mut whole = true;
        for c in &chunks {
            for down in [true, false] {
                let e = CGEventCreateKeyboardEvent(src, 0, down);
                if e.is_null() {
                    whole = false;
                    continue;
                }
                CGEventKeyboardSetUnicodeString(e, c.len(), c.as_ptr());
                CGEventSetFlags(e, 0);
                CGEventSetIntegerValueField(e, kCGEventSourceUserData, OCULIZ_INJECTED);
                events.push(e);
            }
        }
        for e in events {
            if whole {
                if pid > 0 {
                    CGEventPostToPid(pid, e);
                } else {
                    CGEventPost(kCGHIDEventTap, e);
                }
                std::thread::sleep(Duration::from_millis(2));
            }
            CFRelease(e as CFTypeRef);
        }
        if !src.is_null() {
            CFRelease(src as CFTypeRef);
        }
        whole
    }
}

#[cfg(test)]
mod type_keys_tests {
    use super::{key_chunks, UNICODE_UNITS};

    #[test]
    fn a_line_break_is_never_typed() {
        assert!(key_chunks("").is_none());
        assert!(key_chunks("hi\nthere").is_none());
        assert!(key_chunks("hi\r").is_none());
    }

    #[test]
    fn each_character_goes_in_its_own_event_and_none_is_split() {
        assert_eq!(key_chunks("Tennis").unwrap().len(), 6);
        // an accent, a skin tone and a joined family stay with their character
        assert_eq!(key_chunks("e\u{301}x").unwrap().len(), 2);
        assert_eq!(key_chunks("\u{1F44D}\u{1F3FD}\u{1F468}\u{200D}\u{1F469}").unwrap().len(), 2);
        let text = format!("{}\u{1F600}{}", "a".repeat(UNICODE_UNITS - 1), "\u{0928}\u{092E}".repeat(15));
        let got = key_chunks(&text).unwrap();
        assert!(got.iter().all(|c| !c.is_empty() && c.len() <= UNICODE_UNITS));
        assert!(got.iter().all(|c| String::from_utf16(c).is_ok()));
        assert_eq!(String::from_utf16(&got.concat()).unwrap(), text);
        assert_eq!(key_chunks("a\tb").unwrap().concat(), "a b".encode_utf16().collect::<Vec<u16>>());
    }
}

/// PR B (uix/own-browser): the browser driver's key, scroll (pages) and back (cmd+[), tagged OCULIZ_INJECTED.
/// main.rs has already checked the browser is in front and no secure field is active.
/// A key's macOS virtual key code (ANSI layout): the shell's single keys and a combination's last part.
fn mac_key_code(k: &str) -> Option<u16> {
    Some(match k {
                "enter" => 36,
                "tab" => 48,
                "space" => 49,
                "escape" => 53,
                "backspace" => 51,
                "left" => 123,
                "right" => 124,
                "down" => 125,
                "up" => 126,
                "pageup" => 116,
                "pagedown" => 121,
                "home" => 115,
                "end" => 119,
                // fix 5: letters and digits (ANSI virtual key codes)
                "0" => 29,
                "1" => 18,
                "2" => 19,
                "3" => 20,
                "4" => 21,
                "5" => 23,
                "6" => 22,
                "7" => 26,
                "8" => 28,
                "9" => 25,
                "a" => 0,
                "b" => 11,
                "c" => 8,
                "d" => 2,
                "e" => 14,
                "f" => 3,
                "g" => 5,
                "h" => 4,
                "i" => 34,
                "j" => 38,
                "k" => 40,
                "l" => 37,
                "m" => 46,
                "n" => 45,
                "o" => 31,
                "p" => 35,
                "q" => 12,
                "r" => 15,
                "s" => 1,
                "t" => 17,
                "u" => 32,
                "v" => 9,
                "w" => 13,
                "x" => 7,
                "y" => 16,
                "z" => 6,
                "[" => 33,
                "]" => 30,
                "=" => 24,
                "-" => 27,
                "/" => 44,
                "\\" => 42,
                ";" => 41,
                "'" => 39,
                "," => 43,
                "." => 47,
                "`" => 50,
                "f1" => 122,
                "f2" => 120,
                "f3" => 99,
                "f4" => 118,
                "f5" => 96,
                "f6" => 97,
                "f7" => 98,
                "f8" => 100,
                "f9" => 101,
                "f10" => 109,
                "f11" => 103,
                "f12" => 111,
                "delete" => 51,
                "forwarddelete" => 117,
                _ => return None,
    })
}

pub fn browser_input(pid: i64, input: &crate::shell_socket::BrowserInput) -> bool {
    use crate::shell_socket::BrowserInput;
    match input {
        BrowserInput::Key(k) => {
            // Windows' way of naming a Mac's: the start and end of a line or of everything are cmd with an arrow
            let k: &str = match k.as_str() {
                "shift+home" => "cmd+shift+left",
                "shift+end" => "cmd+shift+right",
                "cmd+home" => "cmd+up",
                "cmd+end" => "cmd+down",
                "cmd+shift+home" => "cmd+shift+up",
                "cmd+shift+end" => "cmd+shift+down",
                other => other,
            };
            // PR G: "cmd+shift+t" -> its modifiers as flags, then the last part's key code
            let mut flags: u64 = 0;
            let parts: Vec<&str> = k.split('+').collect();
            let (mods, base) = parts.split_at(parts.len().saturating_sub(1));
            for m in mods {
                flags |= match *m {
                    "cmd" => FLAG_COMMAND,
                    "ctrl" => FLAG_CONTROL,
                    "shift" => FLAG_SHIFT,
                    "alt" => FLAG_OPTION,
                    _ => return false,
                };
            }
            let code = match mac_key_code(base.first().copied().unwrap_or("")) {
                Some(c) => c,
                None => return false,
            };
            tap_key_to(pid as i32, code, flags);
            true
        }
        BrowserInput::Scroll(pages) => {
            unsafe {
                // pixel units; a positive wheel value scrolls up, so a page down is negative
                post_tagged(CGEventCreateScrollWheelEvent(std::ptr::null(), 0, 1, -(*pages) * 400));
            }
            true
        }
        BrowserInput::Back => {
            tap_key_to(pid as i32, 33, FLAG_COMMAND); // cmd+[
            true
        }
    }
}

fn press_cmd_v() {
    unsafe {
        let down = CGEventCreateKeyboardEvent(std::ptr::null(), KC_V, true);
        if !down.is_null() {
            CGEventSetFlags(down, FLAG_COMMAND);
        }
        post_tagged(down);
        let up = CGEventCreateKeyboardEvent(std::ptr::null(), KC_V, false);
        if !up.is_null() {
            CGEventSetFlags(up, FLAG_COMMAND);
        }
        post_tagged(up);
    }
}

fn pb_read() -> Option<String> {
    let out = std::process::Command::new("/usr/bin/pbpaste").output().ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).into_owned())
}

fn pb_write(text: &str) -> bool {
    use std::io::Write;
    let Ok(mut child) = std::process::Command::new("/usr/bin/pbcopy").stdin(std::process::Stdio::piped()).spawn() else {
        return false;
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(text.as_bytes());
    }
    child.wait().map(|s| s.success()).unwrap_or(false)
}

/// Types `text` into the app that has focus: clipboard + Cmd+V, then puts
/// the user's previous clipboard text back.
pub fn paste(text: String) -> Result<(), String> {
    let previous = pb_read();
    if !pb_write(&text) {
        return Err("couldn't use the clipboard".into());
    }
    std::thread::sleep(Duration::from_millis(40));
    press_cmd_v();
    if let Some(prev) = previous {
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(900));
            let _ = pb_write(&prev);
        });
    }
    Ok(())
}

// ---------------------------------------------------------------------------- focus (which app is in front)
unsafe fn msg0(obj: *mut c_void, sel: &[u8]) -> *mut c_void {
    let f: extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void = std::mem::transmute(objc_msgSend as *const ());
    f(obj, sel_registerName(sel.as_ptr() as *const c_char))
}

/// The process id of the app in front (not Oculiz), or 0.
fn frontmost_pid() -> i32 {
    unsafe {
        let ws_class = objc_getClass(b"NSWorkspace\0".as_ptr() as *const c_char);
        if ws_class.is_null() {
            return 0;
        }
        let ws = msg0(ws_class, b"sharedWorkspace\0");
        if ws.is_null() {
            return 0;
        }
        let app = msg0(ws, b"frontmostApplication\0");
        if app.is_null() {
            return 0;
        }
        let f: extern "C" fn(*mut c_void, *mut c_void) -> i32 = std::mem::transmute(objc_msgSend as *const ());
        let pid = f(app, sel_registerName(b"processIdentifier\0".as_ptr() as *const c_char));
        if pid as u32 == std::process::id() {
            0
        } else {
            pid
        }
    }
}

/// The app in front, for the shell socket's focus_changed events (T2).
pub fn front_pid() -> i64 {
    frontmost_pid() as i64
}

fn activate_pid(pid: i32) {
    if pid <= 0 {
        return;
    }
    unsafe {
        let cls = objc_getClass(b"NSRunningApplication\0".as_ptr() as *const c_char);
        if cls.is_null() {
            return;
        }
        let by_pid: extern "C" fn(*mut c_void, *mut c_void, i32) -> *mut c_void = std::mem::transmute(objc_msgSend as *const ());
        let app = by_pid(cls, sel_registerName(b"runningApplicationWithProcessIdentifier:\0".as_ptr() as *const c_char), pid);
        if app.is_null() {
            return;
        }
        // NSApplicationActivateIgnoringOtherApps = 1 << 1
        let activate: extern "C" fn(*mut c_void, *mut c_void, u64) -> i8 = std::mem::transmute(objc_msgSend as *const ());
        activate(app, sel_registerName(b"activateWithOptions:\0".as_ptr() as *const c_char), 2);
    }
}

fn remember_frontmost() {
    let pid = frontmost_pid();
    if pid > 0 {
        PREV_PID.store(pid, Ordering::Relaxed);
    }
}

// ---------------------------------------------------------------------------- events → overlay pages
fn emit_all(app: &AppHandle, name: &str, payload: serde_json::Value) {
    for d in displays() {
        let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), name, payload.clone());
    }
}

fn run_worker(app: AppHandle, rx: Receiver<HookEvent>) {
    std::thread::Builder::new()
        .name("oculiz-companion".into())
        .spawn(move || {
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
                            remember_frontmost();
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
                }
                if !ACTIVE.load(Ordering::Relaxed) {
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
                let wanted = BUSY.load(Ordering::Relaxed) || near_region(d.index, p, 170.0);
                if wanted && (p.x != last.x || p.y != last.y || !was_wanted || last_sent.elapsed() > Duration::from_millis(500))
                    || (!wanted && was_wanted)
                {
                    last = p;
                    last_sent = Instant::now();
                    let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), "oc:cursor", json!({ "x": p.x, "y": p.y }));
                }
                was_wanted = wanted;
                let over = !overlay_hushed() && REGIONS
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
    if on {
        OVERLAYS_CLICKABLE.fetch_add(1, Ordering::Relaxed);
    } else {
        OVERLAYS_CLICKABLE.fetch_sub(1, Ordering::Relaxed);
    }
    if on {
        // Clicking an overlay makes Oculiz the active app; remember who was,
        // so the page can hand focus straight back after the click.
        remember_frontmost();
    }
    if let Some(w) = app.get_webview_window(&label(index)) {
        let _ = w.set_ignore_cursor_events(!on);
    }
}

// ---------------------------------------------------------------------------- displays + overlay windows
fn read_displays() -> Vec<Display> {
    let mut ids = [0u32; 16];
    let mut n = 0u32;
    let mut out = Vec::new();
    unsafe {
        if CGGetActiveDisplayList(16, ids.as_mut_ptr(), &mut n) != 0 {
            return out;
        }
        let main = CGMainDisplayID();
        let mut found: Vec<(CGRect, bool)> = ids[..n as usize].iter().map(|id| (CGDisplayBounds(*id), *id == main)).collect();
        // Primary first, then left to right (the same order the backend uses).
        found.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.origin.x.partial_cmp(&b.0.origin.x).unwrap_or(std::cmp::Ordering::Equal)));
        for (i, (r, primary)) in found.into_iter().enumerate() {
            out.push(Display {
                index: i,
                x: r.origin.x.round() as i32,
                y: r.origin.y.round() as i32,
                w: r.size.width.round() as i32,
                h: r.size.height.round() as i32,
                primary,
            });
        }
    }
    out
}

fn refresh_displays(app: &AppHandle) {
    let now = read_displays();
    let before = displays();
    let changed = now.len() != before.len()
        || now.iter().zip(before.iter()).any(|(a, b)| a.x != b.x || a.y != b.y || a.w != b.w || a.h != b.h);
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
            place_on(&w, d);
            let _ = w.show();
            let _ = app.emit_to(tauri::EventTarget::webview_window(label(d.index)), "oc:monitor", json!({
                "index": d.index, "x": d.x, "y": d.y, "w": d.w, "h": d.h, "scale": 1.0, "primary": d.primary
            }));
        } else {
            build_window(app, d);
        }
    }
    for i in now.len()..before.len() {
        if let Some(w) = app.get_webview_window(&label(i)) {
            let _ = w.hide();
        }
    }
}

fn place_on(w: &tauri::WebviewWindow, d: &Display) {
    let _ = w.set_position(LogicalPosition::new(d.x as f64, d.y as f64));
    let _ = w.set_size(LogicalSize::new(d.w as f64, d.h as f64));
}

// Objective-C runtime pieces for turning the overlay into a panel.
#[link(name = "objc")]
extern "C" {
    fn objc_allocateClassPair(superclass: *mut c_void, name: *const c_char, extra: usize) -> *mut c_void;
    fn objc_registerClassPair(cls: *mut c_void);
    fn class_addMethod(cls: *mut c_void, sel: *mut c_void, imp: *const c_void, types: *const c_char) -> i8;
    fn object_setClass(obj: *mut c_void, cls: *mut c_void) -> *mut c_void;
}

extern "C" fn panel_can_become_key(_this: *mut c_void, _sel: *mut c_void) -> i8 {
    1 // borderless panels refuse by default; the type box needs the keyboard
}

/// NSPanel subclass the overlays become (created once).
static PANEL_CLASS: AtomicPtr<c_void> = AtomicPtr::new(std::ptr::null_mut());

unsafe fn panel_class() -> *mut c_void {
    let have = PANEL_CLASS.load(Ordering::Relaxed);
    if !have.is_null() {
        return have;
    }
    let name = b"OculizOverlayPanel\0".as_ptr() as *const c_char;
    let mut cls = objc_getClass(name);
    if cls.is_null() {
        let base = objc_getClass(b"NSPanel\0".as_ptr() as *const c_char);
        if base.is_null() {
            return std::ptr::null_mut();
        }
        cls = objc_allocateClassPair(base, name, 0);
        if cls.is_null() {
            return std::ptr::null_mut();
        }
        class_addMethod(
            cls,
            sel_registerName(b"canBecomeKeyWindow\0".as_ptr() as *const c_char),
            panel_can_become_key as *const c_void,
            b"c@:\0".as_ptr() as *const c_char,
        );
        objc_registerClassPair(cls);
    }
    PANEL_CLASS.store(cls, Ordering::Relaxed);
    cls
}

/// Keeps an overlay with the user everywhere: every desktop, and over other
/// apps' full-screen Spaces (a full-screen browser, say).
///
/// macOS only shows a normal app's window over another app's full-screen
/// Space if it's a non-activating panel, so the overlay window becomes one
/// (an NSPanel subclass, the same trick as the tauri-nspanel plugin). A
/// non-activating panel never makes Oculiz the active app, so it can't hold
/// the keyboard or get in the way of Cmd+Tab. (Making Oculiz an accessory
/// app instead did exactly that: the user couldn't switch tabs or windows.)
fn follow_every_space(w: &tauri::WebviewWindow) {
    const CAN_JOIN_ALL_SPACES: u64 = 1 << 0;
    const IGNORES_CYCLE: u64 = 1 << 6;
    const FULL_SCREEN_AUXILIARY: u64 = 1 << 8;
    const NONACTIVATING_PANEL: u64 = 1 << 7;
    let Ok(ptr) = w.ns_window() else { return };
    let ptr = ptr as usize;
    // AppKit must be touched on the main thread.
    let _ = w.run_on_main_thread(move || unsafe {
        let win = ptr as *mut c_void;
        let get: extern "C" fn(*mut c_void, *mut c_void) -> u64 = std::mem::transmute(objc_msgSend as *const ());
        let set: extern "C" fn(*mut c_void, *mut c_void, u64) = std::mem::transmute(objc_msgSend as *const ());
        let set_bool: extern "C" fn(*mut c_void, *mut c_void, i8) = std::mem::transmute(objc_msgSend as *const ());
        let sel = |s: &[u8]| sel_registerName(s.as_ptr() as *const c_char);

        let cls = panel_class();
        if !cls.is_null() {
            object_setClass(win, cls);
            let mask = get(win, sel(b"styleMask\0")) | NONACTIVATING_PANEL;
            set(win, sel(b"setStyleMask:\0"), mask);
            // Panels hide when their app deactivates unless told not to.
            set_bool(win, sel(b"setHidesOnDeactivate:\0"), 0);
            set_bool(win, sel(b"setFloatingPanel:\0"), 1);
            set_bool(win, sel(b"setBecomesKeyOnlyIfNeeded:\0"), 1);
        }
        let behavior = get(win, sel(b"collectionBehavior\0"))
            | CAN_JOIN_ALL_SPACES
            | IGNORES_CYCLE
            | FULL_SCREEN_AUXILIARY;
        set(win, sel(b"setCollectionBehavior:\0"), behavior);
        log_line(&format!("companion: overlay is a full-screen-capable panel: {}", !cls.is_null()));
    });
}

fn build_window(app: &AppHandle, d: &Display) {
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|t| t.as_secs())
        .unwrap_or(0);
    // Scale 1: the page's CSS pixels are macOS points, the space everything else uses.
    let url = format!(
        "{}/companion.html?i={}&x={}&y={}&w={}&h={}&s=1&p={}&_={}",
        crate::backend_url(), d.index, d.x, d.y, d.w, d.h, if d.primary { 1 } else { 0 }, nonce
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
        .visible_on_all_workspaces(true)
        .skip_taskbar(true)
        .resizable(false)
        .focused(false)
        .visible(false)
        .position(d.x as f64, d.y as f64)
        .inner_size(d.w as f64, d.h as f64)
        .build();
    let w = match built {
        Ok(w) => w,
        Err(e) => {
            log_line(&format!("companion: window {} failed: {e}", d.index));
            return;
        }
    };
    let _ = w.set_ignore_cursor_events(true);
    follow_every_space(&w);
    place_on(&w, d);
    let _ = w.show();
    log_line(&format!("companion: window {} on display {}x{} at ({},{}) (points)", d.index, d.w, d.h, d.x, d.y));
}

/// Builds the overlays and starts the event tap. Call once, after the backend is up.
pub fn start(app: &AppHandle, binding: &str) {
    let _ = APP.set(app.clone());
    let chord = parse_chord(binding).unwrap_or_default();
    set_talk_chord(chord);
    let _ = KEYS.set(Mutex::new(KeyState::default()));
    let _ = REGIONS.set(Mutex::new(HashMap::new()));
    let ds = read_displays();
    let _ = DISPLAYS.set(Mutex::new(ds.clone()));
    for d in &ds {
        build_window(app, d);
    }
    let (tx, rx) = mpsc::channel();
    let _ = EVENTS.set(Mutex::new(tx));
    run_worker(app.clone(), rx);
    run_tap_thread();
    run_receipt_tap();
    run_cursor_tracker(app.clone());
    log_line(&format!("companion: started on {} display(s), talk key {:?}", ds.len(), chord));
}

// ---------------------------------------------------------------------------- commands
fn window_index(window: &tauri::WebviewWindow) -> Option<usize> {
    window.label().strip_prefix("companion-").and_then(|s| s.parse().ok())
}

/// The page's clickable controls, in CSS px (= points) of that window -> global points.
pub fn set_regions(window: &tauri::WebviewWindow, rects: Vec<[f64; 4]>) {
    let Some(index) = window_index(window) else { return };
    let Some(d) = displays().into_iter().find(|d| d.index == index) else { return };
    let global: Vec<[f64; 4]> = rects.into_iter().map(|[x, y, w, h]| [d.x as f64 + x, d.y as f64 + y, w, h]).collect();
    if let Some(lock) = REGIONS.get() {
        if let Ok(mut r) = lock.lock() {
            r.insert(index, global);
        }
    }
}

pub fn set_teaching(on: bool) {
    if TEACHING.swap(on, Ordering::Relaxed) != on {
        log_line(&format!("companion: teaching {}", if on { "on" } else { "off" }));
    }
}

pub fn set_busy(busy: bool) {
    BUSY.store(busy, Ordering::Relaxed);
}

/// Switch the whole companion on or off. The first time it's switched on,
/// macOS is asked for the two permissions the companion needs.
pub fn set_active(active: bool) {
    let was = ACTIVE.swap(active, Ordering::Relaxed);
    if was != active {
        log_line(&format!("companion: {}", if active { "active" } else { "inactive (not set up or switched off)" }));
        if !active {
            set_busy(false);
        }
    }
    if active && !PERMISSION_ASKED.swap(true, Ordering::Relaxed) {
        std::thread::spawn(|| {
            let ax = ask_accessibility(true);
            let screen = unsafe { CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess() };
            log_line(&format!("companion: permissions accessibility={ax} screen_recording={screen}"));
        });
    }
}

/// Hide Oculiz's own windows from screen capture while it takes its own
/// picture (so the AI sees the screen, not Oculiz's drawings).
pub fn set_capture_hidden(by: crate::capture_hide::By, hidden: bool) {
    crate::capture_hide::ask(by, hidden, protect_windows);
}

fn protect_windows(hidden: bool) {
    let Some(app) = APP.get() else { return };
    let labels = displays().into_iter().map(|d| label(d.index)).chain(["overlay".into(), "quickpanel".into()]);
    for l in labels {
        if let Some(w) = app.get_webview_window(&l) {
            let _ = w.set_content_protected(hidden);
        }
    }
}

/// The windows are changed on the main thread, in the order asked: true once it has got that far.
pub fn capture_hidden_applied() -> bool {
    let Some(app) = APP.get() else { return false };
    let (tx, rx) = std::sync::mpsc::channel();
    app.run_on_main_thread(move || {
        let _ = tx.send(());
    })
    .is_ok()
        && rx.recv_timeout(Duration::from_millis(500)).is_ok()
}

/// The type box needs keyboard focus; afterwards focus goes back to the
/// app the user was in.
pub fn set_focus(window: &tauri::WebviewWindow, focus: bool) {
    if focus {
        if PREV_PID.load(Ordering::Relaxed) == 0 {
            remember_frontmost();
        }
        let _ = window.set_ignore_cursor_events(false);
        let _ = window.set_focus();
    } else {
        let prev = PREV_PID.swap(0, Ordering::Relaxed);
        activate_pid(prev);
    }
}

pub fn ready(window: &tauri::WebviewWindow) {
    log_line(&format!("companion: {} ready", window.label()));
}
