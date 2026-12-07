fn main() {
    // tauri.conf.json bundles this gitignored file as a resource, so a fresh
    // clone (which never has it) can't build unless an empty one exists. `{}`
    // means "no bundled OAuth credentials" to backend/oculiz_shared_credentials.py.
    let creds = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../backend/oculiz_credentials.json");
    if !creds.exists() {
        std::fs::write(&creds, "{}\n").expect("failed to create placeholder oculiz_credentials.json");
    }

    // Declares Oculiz's own custom commands (set_float_mode, set_overlay_visible,
    // resize_widget) so tauri-build auto-generates their allow-<command> ACL
    // permissions — without this, those identifiers never exist at all, and
    // referencing them in capabilities/default.json fails the build; without
    // referencing them there, remote-origin windows can never invoke them
    // ("not allowed by ACL" at runtime, silently rejected by the IPC layer).
    let attributes = tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "set_float_mode",
            "set_overlay_visible",
            "resize_widget",
            "set_quickpanel_visible",
            "set_global_hotkey",
            "get_global_hotkey",
            "show_main_window",
            "hide_main_window",
            "companion_regions",
            "companion_busy",
            "companion_focus",
            "paste_text",
            "companion_ready",
            "set_autostart",
            "autostart_status",
            "companion_capture_hidden",
            "companion_set_active",
            "companion_click",
            "companion_teach",
            "set_titlebar",
            "settings_key",
        ]),
    );
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}
