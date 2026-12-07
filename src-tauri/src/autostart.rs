//! F28: "Start at login" on both platforms.
//!
//! One decision (`decide`) for macOS and Windows: what to do with the login
//! item given the setting, the build and what the OS reports. The OS side is
//! the `LoginItems` trait: SMAppService (mainApp, macOS 13+) on macOS, the
//! per-user Run key on Windows. Tests fake it.
//!
//! macOS: SMAppService can't pass `--background`, so a login launch is told
//! apart by its open-application Apple event (keyAELaunchedAsLogInItem). It
//! is read during setup and logged, so a signed build at a real login shows
//! what macOS sent (oculiz-shell.log, "login launch: …").

/// What the OS says about Oculiz's login item.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Status {
    /// Registered and allowed to start at login.
    Enabled,
    /// Registered, but switched off in System Settings › Login Items:
    /// only the user can allow it there (never answered for them).
    RequiresApproval,
    NotRegistered,
    /// macOS couldn't find the service (the app isn't where it was).
    NotFound,
    /// The OS can't say (Windows: the Run entry is rewritten every launch
    /// so it follows the app if it moves).
    #[cfg_attr(not(windows), allow(dead_code))]
    Unknown,
    /// No login items here (macOS 12, Linux).
    Unsupported,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    Register,
    Unregister,
    Nothing,
    /// Dev builds and OCULIZ_EXTERNAL_BACKEND=1 never touch login items.
    SkipDev,
    SkipUnsupported,
}

pub fn decide(enabled: bool, dev_build: bool, external_backend: bool, status: Status) -> Action {
    if dev_build || external_backend {
        return Action::SkipDev;
    }
    match (enabled, status) {
        (_, Status::Unsupported) => Action::SkipUnsupported,
        (true, Status::NotRegistered | Status::NotFound | Status::Unknown) => Action::Register,
        // Already on, or the user switched it off in System Settings: leave it
        // (Settings shows a note for RequiresApproval).
        (true, Status::Enabled | Status::RequiresApproval) => Action::Nothing,
        (false, Status::Enabled | Status::RequiresApproval | Status::Unknown) => Action::Unregister,
        (false, Status::NotRegistered | Status::NotFound) => Action::Nothing,
    }
}

pub trait LoginItems {
    fn status(&self) -> Status;
    fn register(&mut self) -> Result<(), String>;
    fn unregister(&mut self) -> Result<(), String>;
}

/// Decide and act. Returns the action taken and the status afterwards.
pub fn apply(items: &mut dyn LoginItems, enabled: bool, dev_build: bool, external_backend: bool) -> Result<(Action, Status), String> {
    if dev_build || external_backend {
        return Ok((Action::SkipDev, Status::Unsupported));
    }
    let action = decide(enabled, dev_build, external_backend, items.status());
    match action {
        Action::Register => items.register()?,
        Action::Unregister => items.unregister()?,
        _ => {}
    }
    Ok((action, items.status()))
}

/// The Settings note's state: dev_build, or what the OS reports.
pub fn status_name(dev_build: bool, external_backend: bool, status: Status) -> &'static str {
    if dev_build || external_backend {
        return "dev_build";
    }
    match status {
        Status::Enabled => "enabled",
        Status::RequiresApproval => "requires_approval",
        Status::NotRegistered => "not_registered",
        Status::NotFound => "not_found",
        Status::Unknown => "unknown",
        Status::Unsupported => "unsupported",
    }
}

// Four-character codes from the Apple Event Manager headers.
pub const K_AE_OPEN_APPLICATION: u32 = u32::from_be_bytes(*b"oapp");
pub const KEY_AE_PROP_DATA: u32 = u32::from_be_bytes(*b"prdt");
pub const KEY_AE_LAUNCHED_AS_LOGIN_ITEM: u32 = u32::from_be_bytes(*b"lgit");

/// Was this launch a login item's? `event_id` is the current Apple event's
/// ID and `prop` its keyAEPropData enum value, when there are any.
pub fn launched_at_login(event_id: Option<u32>, prop: Option<u32>) -> bool {
    event_id == Some(K_AE_OPEN_APPLICATION) && prop == Some(KEY_AE_LAUNCHED_AS_LOGIN_ITEM)
}

/// Started straight into the menu bar / tray: Windows' Run entry passes
/// --background; macOS's login item is told by its Apple event.
pub fn start_hidden(args_have_background: bool, mac_login_launch: bool) -> bool {
    args_have_background || mac_login_launch
}

#[cfg(target_os = "macos")]
pub mod mac {
    use super::{LoginItems, Status, KEY_AE_PROP_DATA};
    use objc2_service_management::{SMAppService, SMAppServiceStatus};

    pub struct MainApp;

    fn available() -> bool {
        objc2::runtime::AnyClass::get(c"SMAppService").is_some()
    }

    impl LoginItems for MainApp {
        fn status(&self) -> Status {
            if !available() {
                return Status::Unsupported;
            }
            let s = unsafe { SMAppService::mainAppService().status() };
            match s {
                SMAppServiceStatus::Enabled => Status::Enabled,
                SMAppServiceStatus::RequiresApproval => Status::RequiresApproval,
                SMAppServiceStatus::NotFound => Status::NotFound,
                _ => Status::NotRegistered,
            }
        }
        fn register(&mut self) -> Result<(), String> {
            unsafe { SMAppService::mainAppService().registerAndReturnError() }
                .map_err(|e| format!("{} ({})", e.localizedDescription(), e.code()))
        }
        fn unregister(&mut self) -> Result<(), String> {
            unsafe { SMAppService::mainAppService().unregisterAndReturnError() }
                .map_err(|e| format!("{} ({})", e.localizedDescription(), e.code()))
        }
    }

    /// The current Apple event's ID and keyAEPropData enum value.
    pub fn current_apple_event() -> (Option<u32>, Option<u32>) {
        use objc2::msg_send;
        use objc2::rc::Retained;
        use objc2_foundation::{NSAppleEventDescriptor, NSAppleEventManager};
        let Some(ev) = NSAppleEventManager::sharedAppleEventManager().currentAppleEvent() else {
            return (None, None);
        };
        // Sent directly: the typed methods need the whole CoreServices crate.
        unsafe {
            let id: u32 = msg_send![&*ev, eventID];
            let param: Option<Retained<NSAppleEventDescriptor>> = msg_send![&*ev, paramDescriptorForKeyword: KEY_AE_PROP_DATA];
            let prop = param.map(|d| -> u32 { msg_send![&*d, enumCodeValue] });
            (Some(id), prop)
        }
    }
}

#[cfg(windows)]
pub mod win {
    use super::{LoginItems, Status};
    use std::os::windows::process::CommandExt;

    const CREATE_NO_WINDOW: u32 = 0x08000000;
    const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";

    /// A per-user Run entry that launches Oculiz straight into the tray.
    pub struct RunKey;

    impl LoginItems for RunKey {
        fn status(&self) -> Status {
            Status::Unknown // rewritten every launch, so it follows the app if it moves
        }
        fn register(&mut self) -> Result<(), String> {
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let value = format!("\"{}\" --background", exe.display());
            std::process::Command::new("reg")
                .args(["add", RUN_KEY, "/v", "Oculiz", "/t", "REG_SZ", "/d", &value, "/f"])
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .map(|_| ())
                .map_err(|e| e.to_string())
        }
        fn unregister(&mut self) -> Result<(), String> {
            std::process::Command::new("reg")
                .args(["delete", RUN_KEY, "/v", "Oculiz", "/f"])
                .creation_flags(CREATE_NO_WINDOW)
                .status()
                .map(|_| ())
                .map_err(|e| e.to_string())
        }
    }
}

/// This platform's login items.
pub fn platform() -> Box<dyn LoginItems> {
    #[cfg(target_os = "macos")]
    return Box::new(mac::MainApp);
    #[cfg(windows)]
    return Box::new(win::RunKey);
    #[cfg(not(any(windows, target_os = "macos")))]
    return Box::new(Unsupported);
}

#[cfg(not(any(windows, target_os = "macos")))]
struct Unsupported;
#[cfg(not(any(windows, target_os = "macos")))]
impl LoginItems for Unsupported {
    fn status(&self) -> Status {
        Status::Unsupported
    }
    fn register(&mut self) -> Result<(), String> {
        Ok(())
    }
    fn unregister(&mut self) -> Result<(), String> {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A fake OS: records the calls and moves its status like the real one.
    struct Fake {
        status: Status,
        calls: Vec<&'static str>,
        fail: bool,
    }

    impl Fake {
        fn new(status: Status) -> Self {
            Fake { status, calls: vec![], fail: false }
        }
    }

    impl LoginItems for Fake {
        fn status(&self) -> Status {
            self.status
        }
        fn register(&mut self) -> Result<(), String> {
            self.calls.push("register");
            if self.fail {
                return Err("denied".into());
            }
            if self.status != Status::Unknown {
                self.status = Status::Enabled;
            }
            Ok(())
        }
        fn unregister(&mut self) -> Result<(), String> {
            self.calls.push("unregister");
            if self.status != Status::Unknown {
                self.status = Status::NotRegistered;
            }
            Ok(())
        }
    }

    const ALL: [Status; 6] = [
        Status::Enabled,
        Status::RequiresApproval,
        Status::NotRegistered,
        Status::NotFound,
        Status::Unknown,
        Status::Unsupported,
    ];

    #[test]
    fn setting_by_status_calls_exactly_what_is_expected() {
        let cases: [(bool, Status, &[&str]); 12] = [
            (true, Status::Enabled, &[]),
            (true, Status::RequiresApproval, &[]), // never fights the user's choice in System Settings
            (true, Status::NotRegistered, &["register"]),
            (true, Status::NotFound, &["register"]),
            (true, Status::Unknown, &["register"]), // Windows: rewritten every launch
            (true, Status::Unsupported, &[]),
            (false, Status::Enabled, &["unregister"]),
            (false, Status::RequiresApproval, &["unregister"]),
            (false, Status::NotRegistered, &[]),
            (false, Status::NotFound, &[]),
            (false, Status::Unknown, &["unregister"]), // Windows: the Run entry is deleted
            (false, Status::Unsupported, &[]),
        ];
        for (enabled, status, want) in cases {
            let mut fake = Fake::new(status);
            apply(&mut fake, enabled, false, false).unwrap();
            assert_eq!(fake.calls, want, "setting {enabled}, status {status:?}");
        }
    }

    #[test]
    fn turning_it_off_removes_the_login_item() {
        let mut fake = Fake::new(Status::NotRegistered);
        assert_eq!(apply(&mut fake, true, false, false).unwrap(), (Action::Register, Status::Enabled));
        assert_eq!(apply(&mut fake, false, false, false).unwrap(), (Action::Unregister, Status::NotRegistered));
        // Every launch applies it again: nothing more to do.
        assert_eq!(apply(&mut fake, false, false, false).unwrap().0, Action::Nothing);
        assert_eq!(fake.calls, ["register", "unregister"]);
    }

    #[test]
    fn dev_builds_and_an_external_backend_never_touch_login_items() {
        for status in ALL {
            for enabled in [true, false] {
                for (dev, ext) in [(true, false), (false, true), (true, true)] {
                    let mut fake = Fake::new(status);
                    assert_eq!(apply(&mut fake, enabled, dev, ext).unwrap().0, Action::SkipDev);
                    assert!(fake.calls.is_empty(), "{status:?} dev={dev} ext={ext} called {:?}", fake.calls);
                    assert_eq!(status_name(dev, ext, status), "dev_build");
                }
            }
        }
    }

    #[test]
    fn mac_and_windows_choose_the_same_action() {
        // The one decision both platforms use: for each setting, a registered
        // item (macOS Enabled / Windows' entry, Unknown) and an absent one.
        for enabled in [true, false] {
            let mac_absent = decide(enabled, false, false, Status::NotRegistered);
            let mac_present = decide(enabled, false, false, Status::Enabled);
            let win = decide(enabled, false, false, Status::Unknown);
            if enabled {
                assert_eq!((mac_absent, win), (Action::Register, Action::Register));
                assert_eq!(mac_present, Action::Nothing);
            } else {
                assert_eq!((mac_present, win), (Action::Unregister, Action::Unregister));
                assert_eq!(mac_absent, Action::Nothing);
            }
        }
    }

    #[test]
    fn requires_approval_is_not_retried_and_shows_the_note() {
        let mut fake = Fake::new(Status::RequiresApproval);
        for _ in 0..3 {
            let (action, after) = apply(&mut fake, true, false, false).unwrap();
            assert_eq!(action, Action::Nothing);
            assert_eq!(status_name(false, false, after), "requires_approval");
        }
        assert!(fake.calls.is_empty());
    }

    #[test]
    fn a_refused_register_is_an_error_not_a_panic() {
        let mut fake = Fake::new(Status::NotRegistered);
        fake.fail = true;
        assert_eq!(apply(&mut fake, true, false, false), Err("denied".into()));
    }

    #[test]
    fn unsupported_macos_says_so() {
        let mut fake = Fake::new(Status::Unsupported);
        assert_eq!(apply(&mut fake, true, false, false).unwrap(), (Action::SkipUnsupported, Status::Unsupported));
        assert_eq!(status_name(false, false, Status::Unsupported), "unsupported");
    }

    #[test]
    fn a_login_launch_is_told_by_its_apple_event() {
        let oapp = Some(K_AE_OPEN_APPLICATION);
        assert!(launched_at_login(oapp, Some(KEY_AE_LAUNCHED_AS_LOGIN_ITEM)));
        assert!(!launched_at_login(oapp, None)); // opened by the user
        assert!(!launched_at_login(oapp, Some(u32::from_be_bytes(*b"xxxx"))));
        assert!(!launched_at_login(Some(u32::from_be_bytes(*b"odoc")), Some(KEY_AE_LAUNCHED_AS_LOGIN_ITEM)));
        assert!(!launched_at_login(None, None)); // no Apple event (Windows, a terminal launch)
        assert_eq!(K_AE_OPEN_APPLICATION, 0x6f617070);
        assert_eq!(KEY_AE_LAUNCHED_AS_LOGIN_ITEM, 0x6c676974);
    }

    #[test]
    fn hidden_start_on_either_platform() {
        assert!(start_hidden(true, false)); // Windows --background
        assert!(start_hidden(false, true)); // macOS login item
        assert!(!start_hidden(false, false)); // opened by the user
    }
}
