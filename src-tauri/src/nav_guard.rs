//! F75: the overlay, quick panel, companion and main windows only ever show their own page.
//!
//! On Windows Tauri checks a command against the page's ORIGIN only (the IPC
//! request's Origin header), so those three capabilities also accept the bare
//! http://127.0.0.1:7842/ (a56a5de). Any other page on that origin loaded in one of
//! those windows would then get its commands (the companion's include clicking).
//! This guard refuses, and logs, every navigation in them that isn't to their own
//! page on the backend: http, the backend's host and port, the exact path; any query.
//!
//! The main window too: on Windows its "/{index.html}?" pattern also matches the bare
//! origin, so any top-level page there would get main's commands. Main shows "/" or
//! "/index.html". On macOS wry asks this handler for every frame as well (WebKit's
//! decidePolicyForNavigationAction has no main-frame filter in wry; on Windows it's
//! NavigationStarting, top level only), so main also allows its sandboxed preview
//! frames: the two one-time-ticket paths (security.TICKET_PATHS) with a ticket, and
//! about:blank / about:srcdoc. Those are served with the sandbox CSP, so even as a
//! top-level page they have an opaque origin and match no capability.

/// The pages a window may show; None for a window this guard doesn't cover.
pub fn own_pages(label: &str) -> Option<&'static [&'static str]> {
    match label {
        "main" => Some(&["/", "/index.html"]),
        "overlay" => Some(&["/overlay.html"]),
        "quickpanel" => Some(&["/quickpanel.html"]),
        l if l.starts_with("companion-") => Some(&["/companion.html"]),
        _ => None,
    }
}

/// Main's sandboxed preview frames (macOS asks about frames too): a one-time-ticket path
/// (backend/security.py TICKET_PATHS) carrying a ticket, or an empty frame.
fn main_frame_ok(url: &tauri::Url, same_backend: bool) -> bool {
    if url.scheme() == "about" {
        return matches!(url.path(), "blank" | "srcdoc");
    }
    if !same_backend || !url.query_pairs().any(|(k, v)| k == "ticket" && !v.is_empty()) {
        return false;
    }
    let parts: Vec<&str> = url.path().split('/').collect();
    let id_ok = |s: &str| !s.is_empty() && s != "." && s != "..";
    matches!(parts.as_slice(), ["", "api", "library", id, "file"] if id_ok(id))
        || matches!(parts.as_slice(), ["", "api", "studio", "site-preview", id] if id_ok(id))
}

/// May the window `label` navigate to `url`? `backend` is the backend's base URL.
pub fn allowed(label: &str, url: &tauri::Url, backend: &str) -> bool {
    let Some(pages) = own_pages(label) else { return true };
    let Ok(base) = tauri::Url::parse(backend) else { return false };
    let same_backend = url.scheme() == base.scheme()
        && url.host_str() == base.host_str()
        && url.port_or_known_default() == base.port_or_known_default()
        && url.username().is_empty()
        && url.password().is_none();
    (same_backend && pages.contains(&url.path())) || (label == "main" && main_frame_ok(url, same_backend))
}

/// The handler for `.on_navigation(...)`: refuses and logs anything else.
pub fn handler(label: String) -> impl Fn(&tauri::Url) -> bool + Send + 'static {
    move |url: &tauri::Url| {
        let ok = allowed(&label, url, crate::backend_url());
        if !ok {
            // Host and path only: a query could carry a token or a ticket.
            crate::log_line(&format!(
                "F75: refused navigation in {label} to {}://{}{}",
                url.scheme(),
                url.host_str().unwrap_or(""),
                url.path()
            ));
        }
        ok
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const B: &str = "http://127.0.0.1:7842";

    fn ok(label: &str, u: &str) -> bool {
        allowed(label, &tauri::Url::parse(u).unwrap(), B)
    }

    #[test]
    fn a_dedicated_window_keeps_its_own_page() {
        assert!(ok("overlay", "http://127.0.0.1:7842/overlay.html?_=1767000000"));
        assert!(ok("quickpanel", "http://127.0.0.1:7842/quickpanel.html"));
        assert!(ok("companion-0", "http://127.0.0.1:7842/companion.html?i=0&x=0&y=0&w=1&h=1&s=1&p=1&_=1"));
        assert!(ok("companion-0", "http://127.0.0.1:7842/companion.html#token=abc"));
    }

    #[test]
    fn an_overlay_navigation_to_a_saved_page_is_refused() {
        for u in [
            "http://127.0.0.1:7842/library/x.html",
            "http://127.0.0.1:7842/api/library/x.html",
            "http://127.0.0.1:7842/",
            "http://127.0.0.1:7842/index.html",
            "http://127.0.0.1:7842/companion.html", // another window's page
            "http://127.0.0.1:7842/overlay.html/../library/x.html",
            "http://localhost:7842/overlay.html",
            "http://127.0.0.1:7843/overlay.html",
            "https://127.0.0.1:7842/overlay.html",
            "http://user@127.0.0.1:7842/overlay.html",
            "https://example.com/overlay.html",
            "about:blank",
            "data:text/html,<p>x</p>",
            "javascript:alert(1)",
        ] {
            assert!(!ok("overlay", u), "overlay allowed {u}");
        }
        assert!(!ok("companion-1", "http://127.0.0.1:7842/library/x.html"));
        assert!(!ok("quickpanel", "http://127.0.0.1:7842/library/x.html"));
    }

    #[test]
    fn main_keeps_its_page_and_its_preview_frames() {
        assert!(ok("main", "http://127.0.0.1:7842/?_=1767000000"));
        assert!(ok("main", "http://127.0.0.1:7842/index.html"));
        assert!(ok("main", "http://127.0.0.1:7842/api/studio/site-preview/abc?ticket=t1#/about"));
        assert!(ok("main", "http://127.0.0.1:7842/api/library/abc/file?ticket=t1"));
        assert!(ok("main", "about:blank"));
        assert!(ok("main", "about:srcdoc"));
    }

    #[test]
    fn main_navigating_to_a_saved_page_is_refused() {
        for u in [
            "http://127.0.0.1:7842/library/x.html",
            "http://127.0.0.1:7842/api/library/abc/file", // no ticket
            "http://127.0.0.1:7842/api/library/abc/file?ticket=",
            "http://127.0.0.1:7842/api/library/abc/other?ticket=t1",
            "http://127.0.0.1:7842/api/settings?ticket=t1",
            "http://127.0.0.1:7843/api/library/abc/file?ticket=t1",
            "http://127.0.0.1:7842/overlay.html",
            "http://127.0.0.1:7842/companion.html",
            "http://localhost:7842/",
            "https://example.com/",
            "data:text/html,<p>x</p>",
            "about:config",
        ] {
            assert!(!ok("main", u), "main allowed {u}");
        }
    }

    #[test]
    fn other_windows_are_not_guarded_here() {
        assert!(own_pages("some-other").is_none());
        assert!(ok("some-other", "http://127.0.0.1:7842/library/x.html"));
    }
}
