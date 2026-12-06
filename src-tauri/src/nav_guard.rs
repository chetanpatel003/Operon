//! F75: the overlay, quick panel and companion windows only ever show their own page.
//!
//! On Windows Tauri checks a command against the page's ORIGIN only (the IPC
//! request's Origin header), so those three capabilities also accept the bare
//! http://127.0.0.1:7842/ (a56a5de). Any other page on that origin loaded in one of
//! those windows would then get its commands (the companion's include clicking).
//! This guard refuses, and logs, every navigation in them that isn't to their own
//! page on the backend: http, the backend's host and port, the exact path; any query.

/// The one page a dedicated window may show; None for a window this guard doesn't cover.
pub fn own_page(label: &str) -> Option<&'static str> {
    match label {
        "overlay" => Some("/overlay.html"),
        "quickpanel" => Some("/quickpanel.html"),
        l if l.starts_with("companion-") => Some("/companion.html"),
        _ => None,
    }
}

/// May the window `label` navigate to `url`? `backend` is the backend's base URL.
pub fn allowed(label: &str, url: &tauri::Url, backend: &str) -> bool {
    let Some(page) = own_page(label) else { return true };
    let Ok(base) = tauri::Url::parse(backend) else { return false };
    url.scheme() == base.scheme()
        && url.host_str() == base.host_str()
        && url.port_or_known_default() == base.port_or_known_default()
        && url.username().is_empty()
        && url.password().is_none()
        && url.path() == page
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
    fn other_windows_are_not_guarded_here() {
        assert!(own_page("main").is_none());
        assert!(ok("main", "http://127.0.0.1:7842/library/x.html"));
    }
}
