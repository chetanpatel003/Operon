//! T7 (phase 4): the capability files, checked with Tauri's own URL matcher.
//! Only the companion overlay (companion-*) may call input commands; every
//! capability is scoped to its own page's URL, so a page served from /api/
//! (a saved Library file, a site preview) matches none and gets no command.

#[cfg(test)]
mod tests {
    use serde_json::Value;
    use tauri::utils::acl::RemoteUrlPattern;

    const FILES: [(&str, &str); 4] = [
        ("default", include_str!("../capabilities/default.json")),
        ("overlay", include_str!("../capabilities/overlay.json")),
        ("quickpanel", include_str!("../capabilities/quickpanel.json")),
        ("companion", include_str!("../capabilities/companion.json")),
    ];

    /// Commands that make or watch input, or steer the overlay's input path.
    const INPUT: [&str; 9] = [
        "allow-companion-click",
        "allow-paste-text",
        "allow-companion-teach",
        "allow-companion-focus",
        "allow-companion-regions",
        "allow-companion-set-active",
        "allow-companion-capture-hidden",
        "allow-companion-busy",
        "allow-companion-ready",
    ];

    fn caps() -> Vec<(String, Vec<String>, Vec<RemoteUrlPattern>, Vec<String>)> {
        FILES
            .iter()
            .map(|(name, src)| {
                let v: Value = serde_json::from_str(src).expect("capability JSON");
                let windows = v["windows"].as_array().unwrap().iter().map(|w| w.as_str().unwrap().to_string()).collect();
                let urls = v["remote"]["urls"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|u| u.as_str().unwrap().parse::<RemoteUrlPattern>().expect("url pattern"))
                    .collect();
                let perms = v["permissions"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|p| p.as_str().map(String::from).unwrap_or_else(|| p["identifier"].as_str().unwrap().to_string()))
                    .collect();
                (name.to_string(), windows, urls, perms)
            })
            .collect()
    }

    fn matches(urls: &[RemoteUrlPattern], url: &str) -> bool {
        let u = url.parse().unwrap();
        urls.iter().any(|p| p.test(&u))
    }

    /// Phase 8: the Settings-only routes' key goes to the main window alone.
    #[test]
    fn only_the_main_window_gets_the_settings_key() {
        for (name, windows, urls, perms) in caps() {
            let has = perms.iter().any(|p| p == "allow-settings-key");
            if name == "default" {
                assert!(has, "the main window lacks allow-settings-key");
                assert_eq!(windows, vec!["main".to_string()]);
                assert!(!matches(&urls, "http://127.0.0.1:7842/api/companion/files/did"));
            } else {
                assert!(!has, "{name} ({windows:?}) gets the settings key");
            }
        }
    }

    #[test]
    fn only_the_companion_overlay_has_input_commands() {
        for (name, windows, _, perms) in caps() {
            let has: Vec<&str> = INPUT.iter().copied().filter(|p| perms.iter().any(|q| q == p)).collect();
            if name == "companion" {
                assert_eq!(windows, vec!["companion-*".to_string()]);
                assert_eq!(has.len(), INPUT.len(), "companion lacks {:?}", INPUT);
            } else {
                assert!(has.is_empty(), "{name} ({windows:?}) has input commands {has:?}");
                assert!(!windows.iter().any(|w| w.starts_with("companion")), "{name} names a companion window");
            }
        }
    }

    #[test]
    fn main_overlay_and_quickpanel_have_none_of_the_input_commands() {
        let all = caps();
        for w in ["main", "overlay", "quickpanel"] {
            for (name, windows, _, perms) in &all {
                if windows.iter().any(|x| x == w) {
                    for p in INPUT {
                        assert!(!perms.iter().any(|q| q == p), "{w} gets {p} from {name}");
                    }
                }
            }
        }
    }

    /// F28: the login-item commands belong to the main window's page only
    /// (Settings lives there); the overlay, quick panel, companion overlays and
    /// any saved page get neither.
    #[test]
    fn only_the_main_page_has_the_login_item_commands() {
        for (name, windows, urls, perms) in caps() {
            for p in ["allow-set-autostart", "allow-autostart-status"] {
                let has = perms.iter().any(|q| q == p);
                if name == "default" {
                    assert!(has, "main lacks {p}");
                    assert_eq!(windows, vec!["main".to_string()]);
                    assert!(!matches(&urls, "http://127.0.0.1:7842/api/library/abc123/file?ticket=x"));
                } else {
                    assert!(!has, "{name} ({windows:?}) has {p}");
                }
            }
        }
    }

    #[test]
    fn each_capability_matches_its_own_page_only() {
        let pages = [
            ("default", "http://127.0.0.1:7842/?_=1767000000"),
            ("default", "http://127.0.0.1:7842/index.html"),
            ("overlay", "http://127.0.0.1:7842/overlay.html?_=1767000000"),
            ("quickpanel", "http://127.0.0.1:7842/quickpanel.html?_=1767000000"),
            ("companion", "http://127.0.0.1:7842/companion.html?i=0&x=0&y=0&w=1440&h=900&s=1&p=1&_=1"),
        ];
        let saved = [
            "http://127.0.0.1:7842/api/library/abc123/file?ticket=x",
            "http://127.0.0.1:7842/api/studio/site-preview/tempo?ticket=x",
            "http://127.0.0.1:7842/assets/evil.html",
            "http://localhost:7842/companion.html",
            "http://127.0.0.1:7843/companion.html",
            "https://example.com/companion.html",
        ];
        // On Windows Tauri's IPC reports only the page's origin (never its path), so the
        // overlay, quick panel and companion capabilities also accept the bare origin; they
        // stay scoped by window label. The main window's capability keeps page-level scoping:
        // saved pages show inside main and must never match it.
        let dedicated = ["overlay", "quickpanel", "companion"];
        let origin_only = "http://127.0.0.1:7842";
        let not_ours = [
            "http://localhost:7842/companion.html",
            "http://127.0.0.1:7843/companion.html",
            "https://example.com/companion.html",
        ];
        for (name, _, urls, _) in caps() {
            for (owner, page) in pages {
                assert!(!matches(&urls, page) || name == owner || dedicated.contains(&name.as_str()), "{name} vs {page}");
                if name == owner {
                    assert!(matches(&urls, page), "{name} lost its own page {page}");
                }
            }
            for url in not_ours {
                assert!(!matches(&urls, url), "{name} matches {url}");
            }
            if dedicated.contains(&name.as_str()) {
                assert!(matches(&urls, origin_only), "{name} must accept Windows' origin-only IPC");
            } else {
                for url in saved {
                    assert!(!matches(&urls, url), "{name} matches {url}");
                }
            }
        }
    }

    /// F75: each dedicated window's own page passes the navigation guard and still
    /// matches its capability (so it keeps its commands); a saved page in that window
    /// is refused by the guard before it could use the origin-wide match. And what the
    /// main window's page-level pattern does with Windows' origin-only IPC: it matches.
    #[test]
    fn the_guard_keeps_each_window_on_its_own_page() {
        let b = "http://127.0.0.1:7842";
        for (name, _, urls, _) in caps() {
            let (label, page) = match name.as_str() {
                "overlay" => ("overlay", "http://127.0.0.1:7842/overlay.html?_=1"),
                "quickpanel" => ("quickpanel", "http://127.0.0.1:7842/quickpanel.html?_=1"),
                "companion" => ("companion-0", "http://127.0.0.1:7842/companion.html?i=0&_=1"),
                _ => {
                    // main: "/{index.html}?" also matches Windows' bare origin (path "/"),
                    // which is why main has the guard too.
                    assert!(matches(&urls, "http://127.0.0.1:7842"), "main vs origin");
                    ("main", "http://127.0.0.1:7842/?_=1")
                }
            };
            assert!(crate::nav_guard::allowed(label, &page.parse().unwrap(), b), "{label} guard refused its page");
            assert!(matches(&urls, page), "{name} lost its page's commands");
            let saved = "http://127.0.0.1:7842/library/x.html";
            assert!(!crate::nav_guard::allowed(label, &saved.parse().unwrap(), b), "{label} may load {saved}");
        }
    }
}
